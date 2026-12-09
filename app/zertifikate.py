"""Prüfung der TLS-Zertifikate im ERP (seit 1.11.85; Archiv „Zertifikate“).

Der Prüfer auf dem Server (scripts/server/dk_zertifikate_pruefen.py, täglich als dkzert) schreibt /var/lib/dk-zertifikate/status.json: je Name, ob das
Zertifikat gilt, das nginx ausliefert, seine Daten und sein Fingerabdruck, dazu der Stand von certbot. gruende() liest die Datei ohne Datenbank und
bewertet -- für den Hinweis „Zertifikate“ auf „Start“ (nur Admin, GET /api/betrieb/zertifikate) und die Mail an die Admins (scripts/sicherung_melden.py über
erp-sicherung.timer, höchstens eine je Grund und Tag, Versandart „zertifikate“):

- weniger als ein Viertel der Laufzeit übrig (Antwort a des Betriebs vom 09.12.2026) oder abgelaufen -- certbot 4.0.0 erneuert schon bei einem Drittel;
- das Zertifikat gilt nicht (Name, Kette, noch nicht gültig …) oder nginx ist über 127.0.0.1:443 nicht zu erreichen;
- certbot.timer nicht aktiviert oder nicht aktiv; certbot an zwei Prüftagen in Folge gescheitert (Antwort c -- eine kurze Störung bei Let's Encrypt soll
  keine Mail auslösen); der Stand von certbot nicht lesbar;
- die Prüfung ist seit über 26 Stunden nicht gelaufen, der Status fehlt oder ist nicht lesbar.

Namen, die sich ein Zertifikat teilen (gleicher Fingerabdruck, etwa dachkonzepte.gmbh und www), stehen in einem Grund. Ohne DK_ZERTIFIKATE_STATUS gilt im
Betrieb /var/lib/dk-zertifikate; in Entwicklung und Test (ERP_ENV development/test) ist die Prüfung dann aus -- im Betrieb fehlt nie still etwas.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .berlin_time import to_berlin, utc_jetzt
from .logging_config import im_betrieb
from .sicherung import MAX_BYTES, Grund, Kaputt, empfaenger, warnungen_mailen, zeit_text

VARIABLE = "DK_ZERTIFIKATE_STATUS"
STANDARD = Path("/var/lib/dk-zertifikate")
DATEI = "status.json"
ALT = timedelta(hours=26)            # der Prüfer läuft täglich (05:20 UTC, Persistent)
TEIL_DER_LAUFZEIT = 4                # Hinweis, wenn weniger als ein Viertel der Laufzeit bleibt (Antwort a)
GESCHEITERT_AB = 2                   # Prüftage in Folge (Antwort c)
MAIL_ART = "zertifikate"
MAIL_BETREFF = "ERP: Warnung zu den Zertifikaten"
# Die Fehler je Name, wie der Prüfer sie schreibt (scripts/server/dk_zertifikate_pruefen.py::FEHLER) -- je ein Satz ohne den Namen davor.
FEHLER = {
    "verbindung": "keine Verbindung zu nginx über {adresse}",
    "handshake": "kein TLS-Handshake über {adresse} möglich",
    "zertifikat": "das ausgelieferte Zertifikat ist nicht lesbar",
    "abgelaufen": "abgelaufen",
    "noch-nicht-gueltig": "gilt erst ab {ab}",
    "name": "passt nicht zum Namen – nginx liefert für diesen Namen ein anderes Zertifikat aus",
    "kette": "gilt nicht – die Kette ist unvollständig oder der Aussteller unbekannt",
    "pruefung": "gilt nicht (Prüfung gescheitert, Code {code})",
}
_ZEIT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_TAG = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")
_ADRESSE = re.compile(r"[0-9a-f.:\[\]]{3,60}")
_WERT = re.compile(r"[a-z-]{0,30}")
_FINGERABDRUCK = re.compile(r"[0-9a-f]{64}")
HOECHSTENS_NAMEN = 20
NAME_HOECHSTENS = 40                 # der Schlüssel einer Mail („zertifikate:abgelaufen-<Name>:<Tag>“) passt so in dispatch_key (String(80))


@dataclass(frozen=True)
class Eintrag:
    name: str
    fehler: str | None
    code: int | None
    ab: datetime | None
    bis: datetime | None
    fingerabdruck: str | None


@dataclass(frozen=True)
class Certbot:
    timer_aktiviert: str | None
    timer_zustand: str | None
    ergebnis: str | None
    letzter_lauf: datetime | None
    gescheitert_tage: int
    fehler: str | None


@dataclass(frozen=True)
class Stand:
    zeit: datetime
    adresse: str
    namen: tuple[Eintrag, ...]
    certbot: Certbot


def ordner() -> Path | None:
    wert = (os.getenv(VARIABLE) or "").strip()
    if wert:
        return Path(wert)
    return STANDARD if im_betrieb() else None


def _zeit(wert) -> datetime:
    if not isinstance(wert, str) or not _ZEIT.fullmatch(wert):
        raise Kaputt("zeit")
    try:
        return datetime.strptime(wert, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as fehler:
        raise Kaputt("zeit") from fehler


def _zeit_oder_nichts(wert) -> datetime | None:
    return None if wert is None else _zeit(wert)


def _ganz(wert, hoechstens: int) -> int:
    if isinstance(wert, bool) or not isinstance(wert, int) or not 0 <= wert <= hoechstens:
        raise Kaputt("zahl")
    return wert


def _text(wert, muster: re.Pattern) -> str | None:
    if wert is None:
        return None
    if not isinstance(wert, str) or not muster.fullmatch(wert):
        raise Kaputt("text")
    return wert


def _eintrag(daten) -> Eintrag:
    if not isinstance(daten, dict):
        raise Kaputt("eintrag")
    fehler = daten.get("fehler")
    if fehler is not None and fehler not in FEHLER:
        raise Kaputt("fehler")
    code = daten.get("code")
    code = None if code is None else _ganz(code, 100_000)
    ab, bis = _zeit_oder_nichts(daten.get("gueltig_ab")), _zeit_oder_nichts(daten.get("gueltig_bis"))
    if (ab is None) != (bis is None) or (ab is not None and bis <= ab):
        raise Kaputt("gueltigkeit")
    name = _text(daten.get("name"), _NAME) or ""
    if len(name) > NAME_HOECHSTENS:
        raise Kaputt("name")
    fingerabdruck = _text(daten.get("fingerabdruck"), _FINGERABDRUCK)
    if fehler is None and (ab is None or fingerabdruck is None):
        raise Kaputt("eintrag")         # ohne Fehler hat der Prüfer immer ein Zertifikat gelesen
    return Eintrag(name, fehler, code, ab, bis, fingerabdruck)


def _certbot(daten) -> Certbot:
    if not isinstance(daten, dict):
        raise Kaputt("certbot")
    fehler = daten.get("fehler")
    if fehler not in (None, "systemctl"):
        raise Kaputt("certbot-fehler")
    _text(daten.get("gescheitert_am"), _TAG)
    return Certbot(_text(daten.get("timer_aktiviert"), _WERT), _text(daten.get("timer_zustand"), _WERT), _text(daten.get("ergebnis"), _WERT),
                   _zeit_oder_nichts(daten.get("letzter_lauf")), _ganz(daten.get("gescheitert_tage"), 10_000), fehler)


def lesen(basis: Path) -> Stand:
    """Der Status des Prüfers; Kaputt, wenn er fehlt, zu groß ist oder nicht die erwartete Form hat."""
    try:
        with open(basis / DATEI, "rb") as f:
            roh = f.read(MAX_BYTES + 1)
    except OSError as fehler:
        raise Kaputt("fehlt") from fehler
    if len(roh) > MAX_BYTES:
        raise Kaputt("zu-gross")
    try:
        daten = json.loads(roh.decode("ascii"))
    except (UnicodeDecodeError, ValueError) as fehler:
        raise Kaputt("json") from fehler
    if not isinstance(daten, dict) or daten.get("fassung") != 1:
        raise Kaputt("fassung")
    namen = daten.get("namen")
    if not isinstance(namen, list) or not 1 <= len(namen) <= HOECHSTENS_NAMEN:
        raise Kaputt("namen")
    eintraege = tuple(_eintrag(e) for e in namen)
    if not all(e.name for e in eintraege) or len({e.name for e in eintraege}) != len(eintraege):
        raise Kaputt("namen")
    return Stand(_zeit(daten.get("zeit")), _text(daten.get("adresse"), _ADRESSE) or "", eintraege, _certbot(daten.get("certbot")))


def _namen_text(namen: list[str]) -> str:
    return namen[0] if len(namen) == 1 else ", ".join(namen[:-1]) + " und " + namen[-1]


def _datum(wert: datetime) -> str:
    return to_berlin(wert).strftime("%d.%m.%Y")


def _rest_text(rest: timedelta) -> str:
    if rest < timedelta(days=1):
        return "noch unter einem Tag"
    tage = rest.days
    return "noch 1 Tag" if tage == 1 else f"noch {tage} Tage"


def _zertifikat_gruende(stand: Stand, jetzt: datetime) -> list[Grund]:
    """Je Zertifikat (gleicher Fingerabdruck und gleicher Fehler) höchstens ein Grund zum Ablauf und einer dazu, dass es nicht gilt; Namen ohne gelesenes
    Zertifikat (keine Verbindung, kein Handshake …) je Fehler in einem Grund -- steht nginx, käme sonst je Name eine Mail."""
    gruppen: dict[tuple[str, str | None], list[Eintrag]] = {}
    for e in stand.namen:
        gruppen.setdefault((e.fingerabdruck or "", e.fehler), []).append(e)
    liste: list[Grund] = []
    for (_, fehler), eintraege in gruppen.items():
        e, namen = eintraege[0], _namen_text([x.name for x in eintraege])
        if fehler == "abgelaufen" or (e.bis is not None and e.bis <= jetzt):
            am = f" am {_datum(e.bis)}" if e.bis is not None else ""
            liste.append(Grund(f"abgelaufen-{e.name}", f"Das Zertifikat für {namen} ist{am} abgelaufen – Browser warnen vor der Seite."))
            continue
        if e.bis is not None:
            laufzeit = e.bis - e.ab
            rest = e.bis - jetzt
            if rest * TEIL_DER_LAUFZEIT < laufzeit:
                tage = round(laufzeit.total_seconds() / 86400)
                liste.append(Grund(f"ablauf-{e.name}", f"Das Zertifikat für {namen} läuft am {_datum(e.bis)} ab ({_rest_text(rest)}) – weniger als ein "
                                                       f"Viertel seiner Laufzeit von {tage} Tagen; certbot hätte es bei einem Drittel erneuern sollen."))
        if fehler is not None:
            satz = FEHLER[fehler].format(adresse=stand.adresse, ab=_datum(e.ab) if e.ab else "–", code=e.code if e.code is not None else "–")
            if fehler in ("verbindung", "handshake", "zertifikat"):
                text = f"{namen}: {satz}."
            else:
                text = f"Das Zertifikat für {namen} {satz}."
            liste.append(Grund(f"ungueltig-{e.name}", text))
    return liste


def _certbot_gruende(c: Certbot) -> list[Grund]:
    if c.fehler:
        return [Grund("certbot-unlesbar", "Der Stand von certbot war bei der letzten Prüfung nicht lesbar (systemctl) – ob certbot.timer läuft, ist "
                                          "unbekannt.")]
    liste = []
    if c.timer_aktiviert != "enabled" or c.timer_zustand != "active":
        liste.append(Grund("certbot-timer", f"certbot.timer läuft nicht (aktiviert: {c.timer_aktiviert or 'unbekannt'}, Zustand: "
                                            f"{c.timer_zustand or 'unbekannt'}) – ohne ihn erneuert certbot die Zertifikate nicht."))
    if c.gescheitert_tage >= GESCHEITERT_AB:
        lauf = f"letzter Lauf {zeit_text(c.letzter_lauf)}, " if c.letzter_lauf else ""
        liste.append(Grund("certbot-gescheitert", f"certbot ist an {c.gescheitert_tage} Prüftagen in Folge gescheitert ({lauf}Ergebnis "
                                                  f"{c.ergebnis or 'unbekannt'}) – der Grund steht im Journal des Servers."))
    return liste


def gruende(jetzt: datetime | None = None, basis: Path | None = None) -> list[Grund]:
    """Was an den Zertifikaten nicht stimmt -- leer, wenn alles stimmt oder die Prüfung aus ist (ordner() None)."""
    basis = ordner() if basis is None else basis
    if basis is None:
        return []
    jetzt = utc_jetzt() if jetzt is None else jetzt
    try:
        stand = lesen(basis)
    except Kaputt:
        return [Grund("status", "Der Status der Prüfung der Zertifikate fehlt oder ist nicht lesbar – die Prüfung ist nicht vollständig eingerichtet "
                                "(Server-Schritte Zertifikate).")]
    liste: list[Grund] = []
    if jetzt - stand.zeit > ALT:
        liste.append(Grund("pruefung-alt", f"Die Prüfung der Zertifikate ist seit über 26 Stunden nicht gelaufen (zuletzt {zeit_text(stand.zeit)})."))
    return liste + _zertifikat_gruende(stand, jetzt) + _certbot_gruende(stand.certbot)


# --- mit Datenbank: Hinweis auf „Start“ und Mail ----------------------------------------------------------------------------------------------------

def gruende_mit_mail(db: Session, jetzt: datetime | None = None, basis: Path | None = None) -> tuple[bool, list[Grund]]:
    """(eingerichtet, Gründe) für „Start“: die Gründe aus der Datei, dazu fehlende Adresse und eine gescheiterte letzte Mail."""
    from .models import EmailDispatch

    basis = ordner() if basis is None else basis
    if basis is None:
        return False, []
    liste = gruende(jetzt, basis)
    if not empfaenger(db):
        liste.append(Grund("mail-adresse", "Für die Mail zu den Zertifikaten fehlt eine Adresse: kein aktives Admin-Konto hat eine E-Mail auf seiner "
                                           "Mitarbeiterkarte."))
    letzte = db.scalars(select(EmailDispatch).where(EmailDispatch.document_type == MAIL_ART)
                        .order_by(EmailDispatch.created_at.desc(), EmailDispatch.id.desc()).limit(1)).first()
    if letzte is not None and letzte.status == "fehlgeschlagen":
        liste.append(Grund("mail-gescheitert", "Die letzte Mail zu den Zertifikaten ist gescheitert – Einzelheiten im Versandprotokoll."))
    return True, liste


def mail_text(grund: Grund, link: str) -> str:
    """Nur der Grund in einem Satz und der Weg zu „Start“ -- wie die Mail zur NAS-Sicherung."""
    return ("Hallo,\n\n"
            "im ERP gibt es eine Warnung zu den Zertifikaten:\n\n"
            f"{grund.text}\n\n"
            f"Einzelheiten auf „Start“ (nach der Anmeldung als Admin): {link}\n\n"
            "Diese Nachricht wurde automatisch vom ERP versendet -- je Grund höchstens eine am Tag, solange das Problem besteht.")


def _senden(db: Session, schluessel: str, an: list[str], grund: Grund, link: str) -> None:
    """Die Mail zu den Zertifikaten -- die Versandart steht fest im Aufruf (wie app/sicherung.py::_senden(), Wächter test_v355, test_v371)."""
    from .email_dispatch import dispatch_email

    dispatch_email(db, dispatch_key=schluessel, document_type="zertifikate", document_id=None, document_number=None, to=", ".join(an), cc=None,
                   subject=MAIL_BETREFF, body_text=mail_text(grund, link), block_parallel=False, user_id=None, user_name="System")


def melden(db: Session, jetzt: datetime | None = None, basis: Path | None = None) -> dict:
    """Je Grund aus der Datei eine Mail an die Admins, höchstens eine je Grund und Tag (Schlüssel „zertifikate:<Grund>:<Tag>“, Berlin) -- Zähler."""
    basis = ordner() if basis is None else basis
    ergebnis = {"gruende": 0, "gesendet": 0, "schon": 0, "fehler": 0, "ohne_adresse": False}
    if basis is None:
        return ergebnis
    liste = gruende(jetzt, basis)   # nur aus der Datei -- fehlende Adresse und gescheiterte Mail zeigt nur „Start“
    ergebnis["gruende"] = len(liste)
    if not liste:
        return ergebnis
    return {**ergebnis, **warnungen_mailen(db, liste, art=MAIL_ART, senden=_senden)}
