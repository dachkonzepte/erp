#!/usr/bin/python3 -I
"""Prüfung der Anmeldungen von nasbackup (NAS-Sicherung, Runde N-2, seit 1.11.61; Bauplan NAS 4.3): stündlich als root, über dk-sicherung-pruefen.timer.

Installiert als /usr/local/lib/dk-sicherung/dk_sicherung_pruefen.py (root:root 755). Fehlversuche und Sperren sieht nur root (Journal von sshd,
fail2ban) -- dieses Skript liest sie und schreibt das Ergebnis ohne Adressen nach /var/lib/dk-sicherung/pruefung/status.json, wo das ERP es liest:

- letzte Anmeldung von nasbackup (Accepted … for nasbackup) und die Fehlversuche mit Passwort seitdem (Failed password|keyboard-interactive/pam …);
- ob eine Adresse des NAS gerade in fail2ban (Jail sshd) gesperrt ist und bis wann -- gemeint ist die Adresse der letzten Anmeldung von nasbackup oder eine
  mit Fehlversuchen seitdem (NAS und Büro haben dieselbe);
- wie oft der ForceCommand (Kennung dk-nas-abholung) seit dem Beginn der letzten Abholung abgelehnt hat -- so fällt eine neue Option von UGOS nach einem
  Update binnen einer Stunde auf, nicht erst nach 26 h.

Gelesen wird das Journal der letzten 15 Tage (so lange hält der Server es). Eine Quelle, die scheitert, steht als Name unter „fehler“; der Status wird
trotzdem geschrieben. Nur Standardbibliothek, keine Datenbank, keine Shell; Adressen nur im Speicher, nie in Datei oder Ausgabe.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

INSTALLIERT = "/usr/local/lib/dk-sicherung/dk_sicherung_pruefen.py"
STATUS = "/var/lib/dk-sicherung/pruefung/status.json"
JOURNALCTL = "/usr/bin/journalctl"
FAIL2BAN = "/usr/bin/fail2ban-client"
ZEITRAUM = "-15d"
SSHD_KENNUNGEN = ("sshd", "sshd-session", "sshd-auth")   # OpenSSH ab 9.8 meldet sich als sshd-session, ab 10.0 auch sshd-auth
ABHOLUNG_KENNUNG = "dk-nas-abholung"
ZEIT = "%Y-%m-%dT%H:%M:%SZ"
WARTEN = 120   # Sekunden je Aufruf von journalctl bzw. fail2ban-client

ANGENOMMEN = re.compile(r"Accepted \S+ for nasbackup from (\S+) port [0-9]+")
FEHLVERSUCH = re.compile(r"Failed (?:password|keyboard-interactive/pam) for nasbackup from (\S+) port [0-9]+")
ABHOLUNG_START = re.compile(r"start [0-9]+ art=abholung ")
ABGELEHNT = re.compile(r"abgelehnt [0-9]+ grund=")
# fail2ban-client get sshd banip --with-time: „<Adresse> \t<Beginn> + <Sekunden> = <Ende>“, Zeiten in der Ortszeit des Servers
SPERRE = re.compile(r"(\S+)\s+[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} \+ -?[0-9]+ = ([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2})")


class QuelleFehlt(Exception):
    pass


def _zeit(t: float | None) -> str | None:
    return None if t is None else time.strftime(ZEIT, time.gmtime(t))


def journal_lesen(journalctl, kennungen, muster: str | None) -> list[tuple[float, str]]:
    """(Zeit, Meldung) aus dem Journal der letzten 15 Tage für die Kennungen, wahlweise nur Zeilen mit dem Muster."""
    befehl = [*journalctl, "-q", "--no-pager", "-o", "json", "--output-fields=MESSAGE", "--since", ZEITRAUM]
    for kennung in kennungen:
        befehl += ["-t", kennung]
    if muster:
        befehl += ["-g", muster]
    try:
        aus = subprocess.run(befehl, capture_output=True, timeout=WARTEN, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as fehler:
        raise QuelleFehlt(type(fehler).__name__) from fehler
    if aus.returncode not in (0, 1) or (aus.returncode == 1 and aus.stdout.strip()):  # 1 ohne Ausgabe: keine Einträge (mit -g)
        raise QuelleFehlt(f"rc={aus.returncode}")
    zeilen = []
    for roh in aus.stdout.splitlines():
        if not roh.strip():
            continue
        try:
            eintrag = json.loads(roh)
            zeit = int(eintrag["__REALTIME_TIMESTAMP"]) / 1_000_000
        except (ValueError, KeyError, TypeError):
            continue
        meldung = eintrag.get("MESSAGE")
        if isinstance(meldung, list):  # journalctl gibt Meldungen, die kein UTF-8 sind, als Liste von Bytes aus
            meldung = bytes(b for b in meldung if isinstance(b, int) and 0 <= b < 256).decode("utf-8", "replace")
        if isinstance(meldung, str):
            zeilen.append((zeit, meldung))
    zeilen.sort(key=lambda z: z[0])
    return zeilen


def anmeldungen_auswerten(zeilen: list[tuple[float, str]]) -> tuple[float | None, list[float], set[str]]:
    """Letzte Anmeldung von nasbackup, die Zeiten der Fehlversuche seitdem und die Adressen des NAS (nur im Speicher)."""
    letzte, adresse = None, None
    for zeit, meldung in zeilen:
        treffer = ANGENOMMEN.search(meldung)
        if treffer:
            letzte, adresse = zeit, treffer.group(1)
    fehl, adressen = [], ({adresse} if adresse else set())
    for zeit, meldung in zeilen:
        treffer = FEHLVERSUCH.search(meldung)
        if treffer and (letzte is None or zeit > letzte):
            fehl.append(zeit)
            adressen.add(treffer.group(1))
    return letzte, fehl, adressen


def ablehnungen_auswerten(zeilen: list[tuple[float, str]]) -> list[float]:
    """Zeiten der Ablehnungen des ForceCommand seit dem Beginn der letzten Abholung (ohne Abholung: im ganzen Zeitraum)."""
    beginn = None
    for zeit, meldung in zeilen:
        if ABHOLUNG_START.match(meldung):
            beginn = zeit
    return [zeit for zeit, meldung in zeilen if ABGELEHNT.match(meldung) and (beginn is None or zeit > beginn)]


def sperren_lesen(fail2ban) -> list[tuple[str, float | None]]:
    """(Adresse, Ende der Sperre) je gesperrter Adresse der Jail sshd; Ende None, wenn die Zeile nicht zu lesen ist."""
    try:
        aus = subprocess.run([*fail2ban, "get", "sshd", "banip", "--with-time"], capture_output=True, timeout=WARTEN, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as fehler:
        raise QuelleFehlt(type(fehler).__name__) from fehler
    if aus.returncode != 0:
        raise QuelleFehlt(f"rc={aus.returncode}")
    sperren = []
    for zeile in aus.stdout.decode("utf-8", "replace").splitlines():
        zeile = zeile.strip()
        if not zeile:
            continue
        treffer = SPERRE.fullmatch(zeile)
        if treffer:
            sperren.append((treffer.group(1), time.mktime(time.strptime(treffer.group(2), "%Y-%m-%d %H:%M:%S"))))
        else:
            sperren.append((zeile.split()[0], None))
    return sperren


def pruefen(journalctl=(JOURNALCTL,), fail2ban=(FAIL2BAN,), jetzt: float | None = None) -> dict:
    """Der Status -- nur Zeiten, Zahlen, ja/nein und die Namen gescheiterter Quellen (V8)."""
    jetzt = time.time() if jetzt is None else jetzt
    fehler: list[str] = []
    letzte, fehl, adressen = None, [], set()
    try:
        letzte, fehl, adressen = anmeldungen_auswerten(journal_lesen(journalctl, SSHD_KENNUNGEN, "nasbackup"))
    except QuelleFehlt:
        fehler.append("journal-sshd")
    abgelehnt: list[float] = []
    try:
        abgelehnt = ablehnungen_auswerten(journal_lesen(journalctl, (ABHOLUNG_KENNUNG,), None))
    except QuelleFehlt:
        fehler.append("journal-abholung")
    gesperrt, bis = False, None
    try:
        for adresse, ende in sperren_lesen(fail2ban):
            if adresse in adressen:
                gesperrt = True
                if ende is not None and (bis is None or ende > bis):
                    bis = ende
    except QuelleFehlt:
        fehler.append("fail2ban")
        gesperrt = None
    return {
        "fassung": 1,
        "zeit": _zeit(jetzt),
        "letzte_anmeldung": _zeit(letzte),
        "fehlversuche": len(fehl),
        "letzter_fehlversuch": _zeit(max(fehl)) if fehl else None,
        "gesperrt": gesperrt,
        "gesperrt_bis": _zeit(bis),
        "ablehnungen": len(abgelehnt),
        "letzte_ablehnung": _zeit(max(abgelehnt)) if abgelehnt else None,
        "fehler": fehler,
    }


def status_schreiben(pfad: str, status: dict) -> None:
    """Atomar: neue Datei im selben Ordner (644), dann umbenennen."""
    neu = f"{pfad}.{os.getpid()}.neu"
    with open(neu, "w", encoding="ascii", newline="\n") as f:
        f.write(json.dumps(status, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.chmod(neu, 0o644)
    os.replace(neu, pfad)


def main(*, journalctl=(JOURNALCTL,), fail2ban=(FAIL2BAN,), status: str = STATUS, uhr=time.time) -> int:
    ergebnis = pruefen(journalctl, fail2ban, uhr())
    try:
        status_schreiben(status, ergebnis)
    except OSError as fehler:
        print(f"Status nicht geschrieben: {type(fehler).__name__}", file=sys.stderr)
        return 1
    if ergebnis["fehler"]:
        print("Quelle nicht lesbar: " + ", ".join(ergebnis["fehler"]), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
