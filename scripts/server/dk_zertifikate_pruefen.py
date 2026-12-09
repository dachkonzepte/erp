#!/usr/bin/python3 -I
"""Prüfung der TLS-Zertifikate (seit 1.11.84; Archiv „Zertifikate“): täglich über dk-zertifikate-pruefen.timer, als Benutzer dkzert ohne Anmeldung.

Installiert als /usr/local/lib/dk-zertifikate/dk_zertifikate_pruefen.py (root:root 755). Liest keine Datei unter /etc/letsencrypt -- die Einheit sperrt den
Ordner zusätzlich (InaccessiblePaths), und dkzert hätte auf die privaten Schlüssel ohnehin kein Recht. Geprüft wird, was nginx tatsächlich ausliefert: je
Name ein TLS-Handshake an 127.0.0.1:443 mit dem Namen als SNI, wie ein Browser ihn macht --

- ob das Zertifikat gegen die Zertifikate des Systems (/etc/ssl/certs) und den Namen gilt, sonst die Art des Fehlers (FEHLER);
- Beginn und Ende seiner Gültigkeit (aus den DER-Bytes, auch wenn es nicht gilt) und sein Fingerabdruck (SHA-256 über die DER-Bytes) -- so sieht das ERP,
  welche Namen sich ein Zertifikat teilen, und ein erneuertes Zertifikat, das nginx nicht neu geladen hat, altert hier weiter;
- certbot: ob certbot.timer aktiviert und aktiv ist, wie der letzte Lauf von certbot.service endete und an wie vielen Prüftagen in Folge er gescheitert
  war (ein Prüftag zählt einmal, auch wenn die Prüfung an ihm mehrfach läuft; der Stand des Vortags steht in der eigenen Statusdatei).

Bewertet wird im ERP (app/zertifikate.py): Hinweis auf „Start“ und Mail, wenn weniger als ein Viertel der Laufzeit bleibt, das Zertifikat nicht gilt,
certbot.timer nicht läuft oder certbot an zwei Prüftagen in Folge gescheitert ist. Schreibt /var/lib/dk-zertifikate/status.json (644, atomar).
Nur Standardbibliothek, keine Datenbank, keine Shell; Rückgabe 0, wenn der Status geschrieben ist (auch mit Befund), sonst 1.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time

INSTALLIERT = "/usr/local/lib/dk-zertifikate/dk_zertifikate_pruefen.py"
STATUS = "/var/lib/dk-zertifikate/status.json"
ADRESSE = "127.0.0.1"
PORT = 443
# Die Namen, die nginx ausliefert (Betreiberangabe 09.12.2026: vier Zertifikate, dachkonzepte.gmbh und www.dachkonzepte.gmbh in einem).
NAMEN = ("app.dachkonzepte.gmbh", "dachkonzepte.gmbh", "www.dachkonzepte.gmbh", "kunde.dachkonzepte.gmbh", "web.dachkonzepte.gmbh")
SYSTEMCTL = "/usr/bin/systemctl"
WARTEN = 20               # Sekunden je Verbindung
SYSTEMCTL_WARTEN = 60
ZEIT = "%Y-%m-%dT%H:%M:%SZ"
# Die Fehler je Name -- das ERP kennt genau diese (app/zertifikate.py::FEHLER).
FEHLER = ("verbindung", "handshake", "zertifikat", "abgelaufen", "noch-nicht-gueltig", "name", "kette", "pruefung")
# verify_code von OpenSSL (X509_V_ERR_*) -> Fehler; jeder andere Code heißt „pruefung“ (der Code steht dabei).
CODES = {9: "noch-nicht-gueltig", 10: "abgelaufen", 62: "name",
         2: "kette", 18: "kette", 19: "kette", 20: "kette", 21: "kette"}
EIGENSCHAFTEN = ("Id", "UnitFileState", "ActiveState", "Result", "ExecMainExitTimestamp")
_WERT = re.compile(r"[a-z][a-z-]{0,29}")
_UNIX = re.compile(r"@([0-9]{1,12})")
_TAG = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class QuelleFehlt(Exception):
    pass


def _zeit(t: float | None) -> str | None:
    return None if t is None else time.strftime(ZEIT, time.gmtime(t))


# --- Gültigkeit aus den DER-Bytes (RFC 5280: Certificate -> TBSCertificate -> Validity) --------------------------------------------------------------

def _element(der: bytes, i: int) -> tuple[int, int, int]:
    """(Tag, Beginn des Inhalts, Ende des Inhalts) des DER-Elements an Stelle i."""
    if i + 2 > len(der):
        raise ValueError("zu kurz")
    tag, laenge, i = der[i], der[i + 1], i + 2
    if laenge >= 0x80:
        n = laenge & 0x7F
        if not 1 <= n <= 4 or i + n > len(der):
            raise ValueError("Länge")
        laenge, i = int.from_bytes(der[i:i + n], "big"), i + n
    if i + laenge > len(der):
        raise ValueError("Länge")
    return tag, i, i + laenge


def _zeitpunkt(tag: int, roh: bytes) -> int:
    """UTCTime (Jahr 1950–2049) oder GeneralizedTime, immer in UTC mit „Z“ (RFC 5280, 4.1.2.5) -- Sekunden seit 1970."""
    text = roh.decode("ascii")
    if tag == 0x17 and re.fullmatch(r"[0-9]{12}Z", text):
        jahr = int(text[:2])
        jahr, rest = jahr + (1900 if jahr >= 50 else 2000), text[2:]
    elif tag == 0x18 and re.fullmatch(r"[0-9]{14}Z", text):
        jahr, rest = int(text[:4]), text[4:]
    else:
        raise ValueError("Zeit")
    monat, tag_, stunde, minute, sekunde = (int(rest[k:k + 2]) for k in range(0, 10, 2))
    if not (1 <= monat <= 12 and 1 <= tag_ <= calendar.monthrange(jahr, monat)[1] and stunde <= 23 and minute <= 59 and sekunde <= 59):
        raise ValueError("Zeit")
    return calendar.timegm((jahr, monat, tag_, stunde, minute, sekunde, 0, 0, 0))


def gueltigkeit(der: bytes) -> tuple[int, int]:
    """(Beginn, Ende) der Gültigkeit eines Zertifikats in DER, Sekunden seit 1970 (UTC); ValueError, wenn es nicht diese Form hat."""
    tag, beginn, ende = _element(der, 0)
    if tag != 0x30 or ende != len(der):
        raise ValueError("Zertifikat")
    tag, i, tbs_ende = _element(der, beginn)                  # TBSCertificate
    if tag != 0x30:
        raise ValueError("TBSCertificate")
    tag, _, weiter = _element(der, i)
    if tag == 0xA0:                                           # [0] version (fehlt bei v1)
        i = weiter
    for erwartet in (0x02, 0x30, 0x30):                       # serialNumber, signature, issuer
        tag, _, i = _element(der, i)
        if tag != erwartet or i > tbs_ende:
            raise ValueError("TBSCertificate")
    tag, a, b = _element(der, i)                               # validity
    if tag != 0x30 or b > tbs_ende:
        raise ValueError("Validity")
    t1, a1, b1 = _element(der, a)
    t2, a2, b2 = _element(der, b1)
    if b2 != b:
        raise ValueError("Validity")
    return _zeitpunkt(t1, der[a1:b1]), _zeitpunkt(t2, der[a2:b2])


# --- je Name ein Handshake ------------------------------------------------------------------------------------------------------------------------

def _verbinden(name: str, adresse: str, port: int, kontext: ssl.SSLContext) -> bytes | None:
    with socket.create_connection((adresse, port), timeout=WARTEN) as roh:
        with kontext.wrap_socket(roh, server_hostname=name) as tls:
            return tls.getpeercert(binary_form=True)


def _offen() -> ssl.SSLContext:
    """Ohne Prüfung -- nur um Daten und Fingerabdruck eines Zertifikats zu lesen, das nicht gilt."""
    kontext = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    kontext.check_hostname = False
    kontext.verify_mode = ssl.CERT_NONE
    return kontext


def name_pruefen(name: str, adresse: str = ADRESSE, port: int = PORT, *, cafile: str | None = None) -> dict:
    """Der Stand eines Namens: gilt das ausgelieferte Zertifikat (sonst „fehler“, bei einem Fehler der Prüfung mit dem Code von OpenSSL), seine Daten
    und sein Fingerabdruck."""
    eintrag = {"name": name, "fehler": None, "code": None, "gueltig_ab": None, "gueltig_bis": None, "fingerabdruck": None}
    der = None
    try:
        der = _verbinden(name, adresse, port, ssl.create_default_context(cafile=cafile))
    except ssl.SSLCertVerificationError as fehler:
        code = fehler.verify_code if isinstance(fehler.verify_code, int) and not isinstance(fehler.verify_code, bool) else None
        eintrag["fehler"], eintrag["code"] = CODES.get(code, "pruefung"), code
    except ssl.SSLError:
        eintrag["fehler"] = "handshake"
        return eintrag
    except OSError:
        eintrag["fehler"] = "verbindung"
        return eintrag
    if der is None:
        try:
            der = _verbinden(name, adresse, port, _offen())
        except OSError:                                        # SSLError ist ein OSError -- der Fehler der Prüfung bleibt stehen
            return eintrag
    if not der:
        eintrag["fehler"] = eintrag["fehler"] or "zertifikat"
        return eintrag
    try:
        ab, bis = gueltigkeit(der)
    except ValueError:
        eintrag["fehler"] = eintrag["fehler"] or "zertifikat"
        return eintrag
    eintrag.update(gueltig_ab=_zeit(ab), gueltig_bis=_zeit(bis), fingerabdruck=hashlib.sha256(der).hexdigest())
    return eintrag


# --- certbot ---------------------------------------------------------------------------------------------------------------------------------------

def certbot_lesen(systemctl=(SYSTEMCTL,)) -> dict:
    """Stand von certbot.timer und certbot.service über systemctl show (ohne Rechte lesbar): aktiviert, Zustand, Ergebnis und Ende des letzten Laufs."""
    befehl = [*systemctl, "show", "--timestamp=unix", "--property=" + ",".join(EIGENSCHAFTEN), "certbot.timer", "certbot.service"]
    try:
        aus = subprocess.run(befehl, capture_output=True, timeout=SYSTEMCTL_WARTEN, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as fehler:
        raise QuelleFehlt(type(fehler).__name__) from fehler
    if aus.returncode != 0:
        raise QuelleFehlt(f"rc={aus.returncode}")
    einheiten: dict[str, dict[str, str]] = {}
    for block in aus.stdout.decode("utf-8", "replace").replace("\r", "").split("\n\n"):
        werte = dict(z.split("=", 1) for z in block.split("\n") if "=" in z)
        if werte.get("Id"):
            einheiten[werte["Id"]] = werte
    timer, dienst = einheiten.get("certbot.timer"), einheiten.get("certbot.service")
    if timer is None or dienst is None:
        raise QuelleFehlt("einheit")

    def wert(text: str) -> str:
        return text if _WERT.fullmatch(text) else ""

    ende = _UNIX.fullmatch(dienst.get("ExecMainExitTimestamp", ""))
    return {"timer_aktiviert": wert(timer.get("UnitFileState", "")), "timer_zustand": wert(timer.get("ActiveState", "")),
            "ergebnis": wert(dienst.get("Result", "")), "letzter_lauf": _zeit(int(ende.group(1))) if ende and int(ende.group(1)) > 0 else None}


def _alter_zaehler(alt: dict) -> tuple[int, str | None]:
    """Der Zähler aus dem Status des letzten Laufs -- unlesbar oder unstimmig heißt 0."""
    tage, am = alt.get("gescheitert_tage"), alt.get("gescheitert_am")
    if isinstance(tage, bool) or not isinstance(tage, int) or not 0 <= tage <= 10000:
        return 0, None
    if tage == 0:
        return 0, None
    return (tage, am) if isinstance(am, str) and _TAG.fullmatch(am) else (0, None)


def gescheitert_zaehlen(alt: dict, gescheitert: bool, heute: str) -> tuple[int, str | None]:
    """(Prüftage in Folge, an denen der letzte Lauf gescheitert war; der letzte dieser Tage) -- ein Prüftag zählt einmal."""
    tage, am = _alter_zaehler(alt)
    if not gescheitert:
        return 0, None
    if tage > 0 and am == heute:
        return tage, am
    return (tage + 1 if tage > 0 else 1), heute


def _alt_lesen(pfad: str) -> dict:
    try:
        with open(pfad, "rb") as f:
            daten = json.loads(f.read(1_000_000).decode("ascii"))
    except (OSError, ValueError):
        return {}
    certbot = daten.get("certbot") if isinstance(daten, dict) else None
    return certbot if isinstance(certbot, dict) else {}


def pruefen(*, adresse: str = ADRESSE, port: int = PORT, namen=NAMEN, cafile: str | None = None, systemctl=(SYSTEMCTL,), alt: dict | None = None,
            jetzt: float | None = None) -> dict:
    """Der Status -- je Name Zeiten, Fingerabdruck und Fehlerart, dazu der Stand von certbot; nichts aus /etc/letsencrypt."""
    jetzt = time.time() if jetzt is None else jetzt
    alt = alt or {}
    eintraege = [name_pruefen(name, adresse, port, cafile=cafile) for name in namen]
    try:
        stand = certbot_lesen(systemctl)
    except QuelleFehlt:
        tage, am = _alter_zaehler(alt)                         # unlesbar: der Zähler bleibt, wie er war -- nichts gezählt, nichts zurückgesetzt
        certbot = {"timer_aktiviert": None, "timer_zustand": None, "ergebnis": None, "letzter_lauf": None, "gescheitert_tage": tage,
                   "gescheitert_am": am, "fehler": "systemctl"}
    else:
        tage, am = gescheitert_zaehlen(alt, stand["ergebnis"] not in ("", "success"), time.strftime("%Y-%m-%d", time.gmtime(jetzt)))
        certbot = {**stand, "gescheitert_tage": tage, "gescheitert_am": am, "fehler": None}
    return {"fassung": 1, "zeit": _zeit(jetzt), "adresse": f"{adresse}:{port}", "namen": eintraege, "certbot": certbot}


def status_schreiben(pfad: str, status: dict) -> None:
    """Atomar: neue Datei im selben Ordner (644), dann umbenennen."""
    neu = f"{pfad}.{os.getpid()}.neu"
    with open(neu, "w", encoding="ascii", newline="\n") as f:
        f.write(json.dumps(status, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.chmod(neu, 0o644)
    os.replace(neu, pfad)


def zusammenfassung(status: dict, jetzt: float) -> list[str]:
    """Je Name eine Zeile und eine für certbot -- fürs Journal und den Lauf von Hand (keine Bewertung, die macht das ERP)."""
    zeilen = []
    for e in status["namen"]:
        if e["gueltig_bis"]:
            bis = calendar.timegm(time.strptime(e["gueltig_bis"], ZEIT))
            laufzeit = (bis - calendar.timegm(time.strptime(e["gueltig_ab"], ZEIT))) / 86400
            zeile = f"{e['name']}: gültig bis {e['gueltig_bis']}, noch {(bis - jetzt) / 86400:.1f} von {laufzeit:.0f} Tagen"
        else:
            zeile = f"{e['name']}: kein Zertifikat gelesen"
        if e["fehler"]:
            zeile += f" -- FEHLER {e['fehler']}" + (f" (Code {e['code']})" if e["code"] is not None else "")
        zeilen.append(zeile)
    c = status["certbot"]
    if c["fehler"]:
        zeilen.append(f"certbot: Stand nicht lesbar ({c['fehler']})")
    else:
        zeilen.append(f"certbot: timer {c['timer_aktiviert'] or '?'}/{c['timer_zustand'] or '?'}, letzter Lauf {c['letzter_lauf'] or '–'} "
                      f"{c['ergebnis'] or '?'}, gescheitert an {c['gescheitert_tage']} Prüftag(en) in Folge")
    return zeilen


def main(*, status: str = STATUS, uhr=time.time, **pruefen_mit) -> int:
    jetzt = uhr()
    ergebnis = pruefen(alt=_alt_lesen(status), jetzt=jetzt, **pruefen_mit)
    for zeile in zusammenfassung(ergebnis, jetzt):
        print(zeile)
    try:
        status_schreiben(status, ergebnis)
    except OSError as fehler:
        print(f"Status nicht geschrieben: {type(fehler).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
