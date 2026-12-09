"""Überwachung der NAS-Sicherung (Runde N-2, seit 1.11.62; Bauplan NAS 4.5 und 4.6; Archiv „NAS-Sicherung“).

Drei Statusdateien schreiben drei Benutzer auf dem Server, je in einen eigenen Ordner unter /var/lib/dk-sicherung (V8: nur Zeiten, Zahlen und Rückgaben):
- sicherung/status.json -- scripts/server/backup.sh (tobias) nach jedem Lauf,
- abholung/status.json  -- der ForceCommand scripts/server/dk_nas_abholung.py (nasbackup) nach jeder Abholung,
- pruefung/status.json  -- scripts/server/dk_sicherung_pruefen.py (root) stündlich.
gruende() liest sie ohne Datenbank und nennt, was nicht stimmt -- für den Hinweis auf „Start“ (nur Admin, GET /api/betrieb/sicherung) und die Mail an die
Admins (scripts/sicherung_melden.py, stündlich über erp-sicherung.timer, höchstens eine je Grund und Tag). Ohne DK_SICHERUNG_STATUS gilt im Betrieb
/var/lib/dk-sicherung; in Entwicklung und Test (ERP_ENV development/test) ist die Überwachung dann aus -- im Betrieb fehlt nie still etwas: eine fehlende
oder kaputte Datei ist selbst ein Grund.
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

from .berlin_time import berlin_today, to_berlin, utc_jetzt
from .logging_config import im_betrieb

VARIABLE = "DK_SICHERUNG_STATUS"
STANDARD = Path("/var/lib/dk-sicherung")
TEILE = {"sicherung": "der Sicherung", "abholung": "der Abholung durch das NAS", "pruefung": "der Prüfung der Anmeldungen"}
ALT = timedelta(hours=26)              # Sicherung und Abholung laufen täglich
PRUEFUNG_ALT = timedelta(hours=2)      # die Prüfung läuft stündlich
NICHT_ABGEHOLT = timedelta(hours=6)    # so lange darf eine Sicherung warten, bis das NAS sie holt (Sicherung 02:00 UTC, Abholung 05:30 Berlin)
MAX_BYTES = 65536
_ZEIT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_STEMPEL = re.compile(r"[0-9]{8}-[0-9]{6}")
_QUELLE = re.compile(r"[a-z0-9-]{1,40}")
MAIL_ART = "sicherung"
# Seit 1.11.64: Art einer Sicherung im Status -- „zeitplan“ nur aus der Zeile des Zeitplans (backup.sh --zeitplan), sonst „hand“ (update.sh, von Hand).
SICHERUNG_ARTEN = frozenset({"zeitplan", "hand"})
MAIL_BETREFF = "ERP: Warnung zur NAS-Sicherung"


@dataclass(frozen=True)
class Grund:
    art: str
    text: str


class Kaputt(ValueError):
    pass


def ordner() -> Path | None:
    wert = (os.getenv(VARIABLE) or "").strip()
    if wert:
        return Path(wert)
    return STANDARD if im_betrieb() else None


def _zeit(wert) -> datetime | None:
    if not isinstance(wert, str) or not _ZEIT.fullmatch(wert):
        raise Kaputt("zeit")
    return datetime.strptime(wert, "%Y-%m-%dT%H:%M:%SZ")


def _zeit_oder_nichts(wert) -> datetime | None:
    return None if wert is None else _zeit(wert)


def _zahl(wert) -> int:
    if isinstance(wert, bool) or not isinstance(wert, int) or not -1 <= wert <= 1_000_000:
        raise Kaputt("zahl")
    return wert


def zeit_text(wert: datetime | None) -> str:
    """Ein gespeicherter Zeitpunkt (naives UTC) in Berliner Zeit (Regel 20)."""
    return to_berlin(wert).strftime("%d.%m.%Y, %H:%M Uhr") if wert else "–"


def lesen(basis: Path, teil: str) -> dict:
    """Der Status eines Teils als dict; Kaputt, wenn er fehlt, zu groß ist oder nicht die erwartete Form hat."""
    pfad = basis / teil / "status.json"
    try:
        with open(pfad, "rb") as f:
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
    return daten


def _lauf(daten: dict) -> tuple[dict | None, dict | None]:
    """(letzte, gelungen) aus dem Status der Sicherung oder der Abholung, Zeiten als datetime."""
    letzte, gelungen = daten.get("letzte"), daten.get("gelungen")
    if letzte is not None:
        if not isinstance(letzte, dict):
            raise Kaputt("letzte")
        letzte = {"beginn": _zeit(letzte.get("beginn")), "ende": _zeit(letzte.get("ende")), "rc": _zahl(letzte.get("rc"))}
    if gelungen is not None:
        if not isinstance(gelungen, dict):
            raise Kaputt("gelungen")
        gelungen = {"beginn": _zeit(gelungen.get("beginn")), "ende": _zeit(gelungen.get("ende"))}
    return letzte, gelungen


def _sicherung(daten: dict) -> tuple[dict | None, dict | None, dict | None]:
    """Seit 1.11.64: (letzte, gelungen, zeitplan) aus dem Status der Sicherung -- die letzte mit ihrer Art, dazu die letzte gelungene aus dem Zeitplan
    (fehlt sie, gab es noch keine)."""
    letzte, gelungen = _lauf(daten)
    if letzte is not None:
        art = daten["letzte"].get("art")
        if art not in SICHERUNG_ARTEN:
            raise Kaputt("art")
        letzte["art"] = art
    zeitplan = daten.get("zeitplan")
    if zeitplan is not None:
        if not isinstance(zeitplan, dict):
            raise Kaputt("zeitplan")
        zeitplan = {"beginn": _zeit(zeitplan.get("beginn")), "ende": _zeit(zeitplan.get("ende"))}
    return letzte, gelungen, zeitplan


def _pruefung(daten: dict) -> dict:
    fehler = daten.get("fehler")
    if not isinstance(fehler, list) or not all(isinstance(f, str) and _QUELLE.fullmatch(f) for f in fehler):
        raise Kaputt("fehler")
    gesperrt = daten.get("gesperrt")
    if gesperrt not in (True, False, None):
        raise Kaputt("gesperrt")
    return {"zeit": _zeit(daten.get("zeit")), "fehlversuche": _zahl(daten.get("fehlversuche")),
            "letzter_fehlversuch": _zeit_oder_nichts(daten.get("letzter_fehlversuch")), "gesperrt": gesperrt,
            "gesperrt_bis": _zeit_oder_nichts(daten.get("gesperrt_bis")), "ablehnungen": _zahl(daten.get("ablehnungen")),
            "letzte_ablehnung": _zeit_oder_nichts(daten.get("letzte_ablehnung")), "fehler": fehler}


def _anzahl(n: int, eins: str, mehr: str) -> str:
    return eins if n == 1 else f"{n} {mehr}"


def gruende(jetzt: datetime | None = None, basis: Path | None = None) -> list[Grund]:
    """Was an der Sicherung nicht stimmt, aus den drei Statusdateien -- leer, wenn alles stimmt oder die Überwachung aus ist (ordner() None)."""
    basis = ordner() if basis is None else basis
    if basis is None:
        return []
    jetzt = utc_jetzt() if jetzt is None else jetzt
    liste: list[Grund] = []
    stand: dict[str, object] = {}
    for teil, name in TEILE.items():
        try:
            daten = lesen(basis, teil)
            stand[teil] = {"pruefung": _pruefung, "sicherung": _sicherung}.get(teil, _lauf)(daten)
        except Kaputt:
            liste.append(Grund(f"status-{teil}", f"Der Status {name} fehlt oder ist nicht lesbar – die Überwachung der Sicherung ist nicht vollständig "
                                                 "eingerichtet (Server-Schritte N-2)."))

    if "sicherung" in stand:
        letzte, gelungen, _ = stand["sicherung"]
        if letzte is not None and letzte["rc"] != 0:
            liste.append(Grund("sicherung-fehler", f"Die letzte Sicherung ist abgebrochen ({zeit_text(letzte['ende'])}, Rückgabe {letzte['rc']})."))
        if gelungen is None:
            liste.append(Grund("sicherung-alt", "Es gibt noch keine gelungene Sicherung."))
        elif jetzt - gelungen["ende"] > ALT:
            liste.append(Grund("sicherung-alt", f"Seit über 26 Stunden keine gelungene Sicherung (zuletzt {zeit_text(gelungen['ende'])})."))

    if "abholung" in stand:
        letzte, gelungen = stand["abholung"]
        if letzte is not None and letzte["rc"] != 0:
            liste.append(Grund("abholung-fehler", f"Die letzte Abholung durch das NAS ist mit Fehler beendet ({zeit_text(letzte['ende'])}, "
                                                  f"Rückgabe {letzte['rc']})."))
        if gelungen is None:
            liste.append(Grund("abholung-alt", "Das NAS hat noch keine Sicherung abgeholt."))
        elif jetzt - gelungen["beginn"] > ALT:
            liste.append(Grund("abholung-alt", f"Seit über 26 Stunden hat das NAS keine Sicherung abgeholt (zuletzt {zeit_text(gelungen['ende'])})."))
        elif "sicherung" in stand and stand["sicherung"][2] is not None:
            # seit 1.11.64 nur die nächtliche Sicherung aus dem Zeitplan -- update.sh sichert auch tagsüber, das NAS holt erst um 05:30 Uhr ab
            gesichert = stand["sicherung"][2]["ende"]
            if gelungen["beginn"] < gesichert and jetzt - gesichert > NICHT_ABGEHOLT:
                liste.append(Grund("nicht-abgeholt", f"Die nächtliche Sicherung von {zeit_text(gesichert)} hat das NAS seit über 6 Stunden nicht "
                                                     "abgeholt."))

    if "pruefung" in stand:
        p = stand["pruefung"]
        if jetzt - p["zeit"] > PRUEFUNG_ALT:
            liste.append(Grund("pruefung-alt", f"Die Prüfung der Anmeldungen ist seit über 2 Stunden nicht gelaufen (zuletzt {zeit_text(p['zeit'])})."))
        if p["fehler"]:
            liste.append(Grund("pruefung-unvollstaendig", f"Die Prüfung der Anmeldungen konnte nicht alles lesen ({', '.join(p['fehler'])})."))
        if p["fehlversuche"] > 0:
            liste.append(Grund("fehlversuche", f"{_anzahl(p['fehlversuche'], 'Ein Fehlversuch', 'Fehlversuche')} mit dem Passwort von nasbackup seit "
                                               f"der letzten Anmeldung (zuletzt {zeit_text(p['letzter_fehlversuch'])})."))
        if p["gesperrt"]:
            bis = f" bis {zeit_text(p['gesperrt_bis'])}" if p["gesperrt_bis"] else ""
            liste.append(Grund("gesperrt", f"Die Adresse des NAS ist in fail2ban gesperrt{bis} – damit auch SSH aus dem Büro. Entsperren über die Konsole "
                                           "im IONOS Cloud Panel (Archiv „NAS-Sicherung“, Abschnitt „Entsperren“)."))
        if p["ablehnungen"] > 0:
            liste.append(Grund("ablehnungen", f"{_anzahl(p['ablehnungen'], 'Ein Aufruf', 'Aufrufe')} von nasbackup seit der letzten Abholung "
                                              f"abgelehnt (zuletzt {zeit_text(p['letzte_ablehnung'])}) – der Grund steht im Journal des Servers."))
    return liste


# --- mit Datenbank: Adresse und Versand der Mail ---------------------------------------------------------------------------------------------------

def empfaenger(db: Session) -> list[str]:
    """Die E-Mail auf der Mitarbeiterkarte jedes aktiven Admin-Kontos (NAS-13), ohne doppelte, nach Adresse."""
    from .models import AppUser, Employee, EmployeeProfile
    from .permissions import ROLE_ADMIN

    adressen = db.scalars(
        select(EmployeeProfile.email)
        .join(Employee, Employee.id == EmployeeProfile.employee_id)
        .join(AppUser, AppUser.employee_id == Employee.id)
        .where(AppUser.role == ROLE_ADMIN, AppUser.active.is_(True), EmployeeProfile.email.is_not(None))
        .order_by(EmployeeProfile.email.nulls_last(), EmployeeProfile.id)
    ).all()
    gesehen, liste = set(), []
    for adresse in adressen:
        adresse = (adresse or "").strip()
        if adresse and adresse.lower() not in gesehen:
            gesehen.add(adresse.lower())
            liste.append(adresse)
    return liste


def gruende_mit_mail(db: Session, jetzt: datetime | None = None, basis: Path | None = None) -> tuple[bool, list[Grund]]:
    """(eingerichtet, Gründe) für „Start“: die Gründe aus den Dateien, dazu fehlende Adresse und eine gescheiterte letzte Mail."""
    from .models import EmailDispatch

    basis = ordner() if basis is None else basis
    if basis is None:
        return False, []
    liste = gruende(jetzt, basis)
    if not empfaenger(db):
        liste.append(Grund("mail-adresse", "Für die Mail zur Sicherung fehlt eine Adresse: kein aktives Admin-Konto hat eine E-Mail auf seiner "
                                           "Mitarbeiterkarte."))
    letzte = db.scalars(select(EmailDispatch).where(EmailDispatch.document_type == MAIL_ART)
                        .order_by(EmailDispatch.created_at.desc(), EmailDispatch.id.desc()).limit(1)).first()
    if letzte is not None and letzte.status == "fehlgeschlagen":
        liste.append(Grund("mail-gescheitert", "Die letzte Mail zur Sicherung ist gescheitert – Einzelheiten im Versandprotokoll."))
    return True, liste


def mail_text(grund: Grund, link: str) -> str:
    """Nur der Grund in einem Satz und der Weg zu „Start“ (Bauplan NAS 4.6) -- keine Adresse, kein Pfad."""
    return ("Hallo,\n\n"
            "im ERP gibt es eine Warnung zur NAS-Sicherung:\n\n"
            f"{grund.text}\n\n"
            f"Einzelheiten auf „Start“ (nach der Anmeldung als Admin): {link}\n\n"
            "Diese Nachricht wurde automatisch vom ERP versendet -- je Grund höchstens eine am Tag, solange das Problem besteht.")


def _senden(db: Session, schluessel: str, an: list[str], grund: Grund, link: str) -> None:
    """Die Mail zur NAS-Sicherung -- die Versandart steht fest im Aufruf: eine Art aus einer Variablen könnte eine Aufgaben-Mail oder ein Dokument mit
    „Kopie an:“ sein (Wächter test_v355, test_v371); darum sendet jedes Modul selbst, gemeinsam ist nur warnungen_mailen()."""
    from .email_dispatch import dispatch_email

    dispatch_email(db, dispatch_key=schluessel, document_type="sicherung", document_id=None, document_number=None, to=", ".join(an), cc=None,
                   subject=MAIL_BETREFF, body_text=mail_text(grund, link), block_parallel=False, user_id=None, user_name="System")


def warnungen_mailen(db: Session, liste: list[Grund], *, art: str, senden) -> dict:
    """Je Grund eine Mail an die Admins (empfaenger()) über senden(db, schluessel, an, grund, link) des Moduls, höchstens eine je Grund und Tag
    (Schlüssel „<art>:<Grund>:<Tag>“, Berlin) -- Zähler gesendet, schon, fehler, ohne_adresse. Seit 1.11.85 auch für die Zertifikate
    (app/zertifikate.py), bis dahin in melden()."""
    from .models import EmailDispatch
    from .settings import load_general_settings

    ergebnis = {"gesendet": 0, "schon": 0, "fehler": 0, "ohne_adresse": False}
    an = empfaenger(db)
    if not an:
        ergebnis["ohne_adresse"] = True
        return ergebnis
    base = (load_general_settings(db).public_base_url or "").strip().rstrip("/")
    link = f"{base}/" if base else "im ERP unter „Start“"
    tag = berlin_today().strftime("%Y%m%d")
    for grund in liste:
        schluessel = f"{art}:{grund.art}:{tag}"
        if db.scalar(select(EmailDispatch.id).where(EmailDispatch.dispatch_key == schluessel)) is not None:
            ergebnis["schon"] += 1          # heute schon versucht -- gesendet oder gescheitert, beides nicht noch einmal
            continue
        try:
            senden(db, schluessel, an, grund, link)
        except Exception:  # noqa: BLE001 -- ein gescheiterter Versand (auch DispatchConflict) steht im Versandprotokoll, „Start“ zeigt ihn; die
            ergebnis["fehler"] += 1  # übrigen Gründe gehen trotzdem hinaus
            continue
        ergebnis["gesendet"] += 1
    return ergebnis


def melden(db: Session, jetzt: datetime | None = None, basis: Path | None = None) -> dict:
    """Je Grund aus den Dateien eine Mail an die Admins, höchstens eine je Grund und Tag (Schlüssel „sicherung:<Grund>:<Tag>“, Berlin) -- Zähler."""
    basis = ordner() if basis is None else basis
    ergebnis = {"gruende": 0, "gesendet": 0, "schon": 0, "fehler": 0, "ohne_adresse": False}
    if basis is None:
        return ergebnis
    liste = gruende(jetzt, basis)   # nur aus den Dateien -- fehlende Adresse und gescheiterte Mail zeigt nur „Start“
    ergebnis["gruende"] = len(liste)
    if not liste:
        return ergebnis
    return {**ergebnis, **warnungen_mailen(db, liste, art=MAIL_ART, senden=_senden)}
