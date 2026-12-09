"""Version 1.11.62 (NAS-Sicherung, Runde N-2, Teil 3): die Warnungen der Sicherung im ERP -- app/sicherung.py liest die drei Statusdateien (Sicherung,
Abholung, Prüfung der Anmeldungen) ohne Datenbank, GET /api/betrieb/sicherung gibt die Gründe nur dem Admin, „Start“ zeigt sie, und
scripts/sicherung_melden.py (erp-sicherung.timer, stündlich) schickt je Grund höchstens eine Mail am Tag an die Admins (Versandart „sicherung“).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app import sicherung as s
from app.email_dispatch import DISPATCH_TYPES, OHNE_FIRMENANGABEN
from app.email_sending import update_smtp_settings
from app.models import AppUser, EmailDispatch, Employee, EmployeeProfile
from app.routers.betrieb import router as betrieb_router
from app import berlin_time

ROOT = Path(__file__).resolve().parents[1]
JETZT = datetime(2026, 12, 2, 10, 0, 0)          # naives UTC, 11:00 Uhr in Berlin


def _z(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _schreiben(basis: Path, teil: str, daten) -> None:
    (basis / teil).mkdir(parents=True, exist_ok=True)
    (basis / teil / "status.json").write_text(daten if isinstance(daten, str) else json.dumps(daten), encoding="ascii")


def _lauf(ende: datetime, rc: int = 0, gelungen: datetime | None = None, stempel: bool = False, art: str = "zeitplan",
          zeitplan: datetime | None = None) -> dict:
    """Status der Abholung, mit stempel=True der Sicherung -- seit 1.11.64 mit Art und der letzten gelungenen aus dem Zeitplan (gelingt ein Lauf aus
    dem Zeitplan, ist er es selbst, sonst „zeitplan“)."""
    letzte = {"beginn": _z(ende - timedelta(minutes=2)), "ende": _z(ende), "rc": rc}
    g = ende if rc == 0 else gelungen
    gel = None if g is None else {"beginn": _z(g - timedelta(minutes=2)), "ende": _z(g)}
    if not stempel:
        return {"fassung": 1, "letzte": letzte, "gelungen": gel}
    letzte.update(stempel="20261202-020000", art=art)
    if gel:
        gel["stempel"] = "20261202-020000"
    z = ende if rc == 0 and art == "zeitplan" else zeitplan
    plan = None if z is None else {"beginn": _z(z - timedelta(minutes=2)), "ende": _z(z), "stempel": "20261202-020000"}
    return {"fassung": 1, "letzte": letzte, "gelungen": gel, "zeitplan": plan}


def _pruefung(zeit: datetime = JETZT - timedelta(minutes=55), **mehr) -> dict:
    daten = {"fassung": 1, "zeit": _z(zeit), "letzte_anmeldung": _z(JETZT - timedelta(hours=5)), "fehlversuche": 0, "letzter_fehlversuch": None,
             "gesperrt": False, "gesperrt_bis": None, "ablehnungen": 0, "letzte_ablehnung": None, "fehler": []}
    daten.update(mehr)
    return daten


@pytest.fixture
def basis(tmp_path):
    """Alles in Ordnung: Sicherung 02:00 UTC, Abholung 04:30 UTC, Prüfung vor 55 Minuten."""
    b = tmp_path / "dk-sicherung"
    _schreiben(b, "sicherung", _lauf(datetime(2026, 12, 2, 2, 5), stempel=True))
    _schreiben(b, "abholung", _lauf(datetime(2026, 12, 2, 4, 31)))
    _schreiben(b, "pruefung", _pruefung())
    return b


def _arten(b, jetzt=JETZT):
    return [g.art for g in s.gruende(jetzt, b)]


# --- 1. Ordner -------------------------------------------------------------------------------------------------------------------------------------

def test_ordner(monkeypatch, tmp_path):
    monkeypatch.setenv("DK_SICHERUNG_STATUS", str(tmp_path))
    assert s.ordner() == tmp_path
    monkeypatch.delenv("DK_SICHERUNG_STATUS")
    monkeypatch.setenv("ERP_ENV", "test")
    assert s.ordner() is None and s.gruende(JETZT) == []                     # Entwicklung und Test: Überwachung aus
    monkeypatch.setenv("ERP_ENV", "production")
    assert s.ordner() == Path("/var/lib/dk-sicherung")
    monkeypatch.delenv("ERP_ENV")
    assert s.ordner() == Path("/var/lib/dk-sicherung")                       # ohne ERP_ENV gilt der Betrieb


# --- 2. Gründe aus den Dateien -----------------------------------------------------------------------------------------------------------------------

def test_alles_in_ordnung(basis):
    assert s.gruende(JETZT, basis) == []


def test_status_fehlt(tmp_path):
    assert _arten(tmp_path) == ["status-sicherung", "status-abholung", "status-pruefung"]


@pytest.mark.parametrize("teil, daten", [
    ("sicherung", "{kaputt"), ("sicherung", "[]"), ("sicherung", {"fassung": 2, "letzte": None, "gelungen": None}),
    ("sicherung", {"fassung": 1, "letzte": {"beginn": "gestern", "ende": "heute", "rc": 0}, "gelungen": None}),
    ("sicherung", {"fassung": 1, "letzte": {"beginn": "2026-12-02T02:00:00Z", "ende": "2026-12-02T02:05:00Z", "rc": 0}, "gelungen": None}),  # ohne Art
    ("sicherung", {"fassung": 1, "letzte": {"art": "nachts", "beginn": "2026-12-02T02:00:00Z", "ende": "2026-12-02T02:05:00Z", "rc": 0},
                   "gelungen": None}),
    ("sicherung", {"fassung": 1, "letzte": None, "gelungen": None, "zeitplan": "2026-12-02T02:05:00Z"}),
    ("sicherung", {"fassung": 1, "letzte": None, "gelungen": None, "zeitplan": {"beginn": "2026-12-02T02:00:00Z", "ende": "spät"}}),
    ("abholung", {"fassung": 1, "letzte": {"beginn": "2026-12-02T04:30:00Z", "ende": "2026-12-02T04:31:00Z", "rc": "0"}, "gelungen": None}),
    ("abholung", {"fassung": 1, "letzte": None, "gelungen": "2026-12-02T04:31:00Z"}),
    ("pruefung", {**_pruefung(), "fehler": ["<b>x</b>"]}), ("pruefung", {**_pruefung(), "gesperrt": "ja"}),
    ("pruefung", {**_pruefung(), "fehlversuche": True}), ("pruefung", "ZU-GROSS"),
    ("pruefung", {**_pruefung(), "zeit": None}),
])
def test_status_kaputt(basis, teil, daten):
    _schreiben(basis, teil, "x" * 70000 if daten == "ZU-GROSS" else daten)   # über 64 KB
    assert _arten(basis) == [f"status-{teil}"]


def test_sicherung_mit_fehler_und_zu_alt(basis):
    _schreiben(basis, "sicherung", _lauf(datetime(2026, 12, 2, 2, 1), rc=2, gelungen=datetime(2026, 11, 30, 2, 5), stempel=True))
    gruende = s.gruende(JETZT, basis)
    assert [g.art for g in gruende] == ["sicherung-fehler", "sicherung-alt"]
    assert gruende[0].text == "Die letzte Sicherung ist abgebrochen (02.12.2026, 03:01 Uhr, Rückgabe 2)."
    assert gruende[1].text == "Seit über 26 Stunden keine gelungene Sicherung (zuletzt 30.11.2026, 03:05 Uhr)."


def test_noch_keine_sicherung_und_keine_abholung(basis):
    _schreiben(basis, "sicherung", {"fassung": 1, "letzte": None, "gelungen": None})
    _schreiben(basis, "abholung", {"fassung": 1, "letzte": None, "gelungen": None})
    assert _arten(basis) == ["sicherung-alt", "abholung-alt"]


def test_abholung_mit_fehler(basis):
    _schreiben(basis, "abholung", _lauf(datetime(2026, 12, 2, 4, 31), rc=23, gelungen=datetime(2026, 12, 2, 1, 0)))   # gelungen vor der Sicherung
    gruende = s.gruende(JETZT, basis)
    assert [g.art for g in gruende] == ["abholung-fehler", "nicht-abgeholt"]
    assert gruende[0].text == "Die letzte Abholung durch das NAS ist mit Fehler beendet (02.12.2026, 05:31 Uhr, Rückgabe 23)."


def test_abholung_zu_alt(basis):
    _schreiben(basis, "abholung", _lauf(datetime(2026, 11, 30, 4, 31)))
    assert _arten(basis) == ["abholung-alt"]                                  # nicht zusätzlich „nicht abgeholt“


@pytest.mark.parametrize("jetzt, erwartet", [
    (datetime(2026, 12, 3, 7, 0), []),                                       # Sicherung 02:05, noch keine 6 h her
    (datetime(2026, 12, 3, 8, 6), ["nicht-abgeholt"]),                       # über 6 h, die letzte Abholung war davor
])
def test_nicht_abgeholt(basis, jetzt, erwartet):
    _schreiben(basis, "sicherung", _lauf(datetime(2026, 12, 3, 2, 5), stempel=True))
    _schreiben(basis, "abholung", _lauf(datetime(2026, 12, 3, 1, 0)))                       # abgeholt, aber vor der neuen Sicherung
    _schreiben(basis, "pruefung", _pruefung(zeit=jetzt - timedelta(minutes=5)))
    assert _arten(basis, jetzt) == erwartet


def test_pruefung(basis):
    _schreiben(basis, "pruefung", _pruefung(zeit=JETZT - timedelta(hours=3), fehlversuche=1, letzter_fehlversuch=_z(JETZT - timedelta(hours=4)),
                                            gesperrt=True, gesperrt_bis=_z(JETZT + timedelta(hours=1)), ablehnungen=3,
                                            letzte_ablehnung=_z(JETZT - timedelta(hours=2)), fehler=["fail2ban"]))
    gruende = {g.art: g.text for g in s.gruende(JETZT, basis)}
    assert list(gruende) == ["pruefung-alt", "pruefung-unvollstaendig", "fehlversuche", "gesperrt", "ablehnungen"]
    assert gruende["pruefung-alt"] == "Die Prüfung der Anmeldungen ist seit über 2 Stunden nicht gelaufen (zuletzt 02.12.2026, 08:00 Uhr)."
    assert gruende["fehlversuche"].startswith("Ein Fehlversuch mit dem Passwort von nasbackup seit der letzten Anmeldung (zuletzt 02.12.2026, 07:00 Uhr)")
    assert gruende["gesperrt"].startswith("Die Adresse des NAS ist in fail2ban gesperrt bis 02.12.2026, 12:00 Uhr – damit auch SSH aus dem Büro.")
    assert gruende["ablehnungen"].startswith("3 Aufrufe von nasbackup seit der letzten Abholung abgelehnt (zuletzt 02.12.2026, 09:00 Uhr)")


def test_gesperrt_ohne_ende_und_mehrere_fehlversuche(basis):
    _schreiben(basis, "pruefung", _pruefung(fehlversuche=8, letzter_fehlversuch=_z(JETZT - timedelta(minutes=9)), gesperrt=True))
    gruende = {g.art: g.text for g in s.gruende(JETZT, basis)}
    assert gruende["fehlversuche"].startswith("8 Fehlversuche mit dem Passwort")
    assert gruende["gesperrt"].startswith("Die Adresse des NAS ist in fail2ban gesperrt – damit auch SSH")


def test_texte_ohne_adressen_und_pfade(basis):
    _schreiben(basis, "pruefung", _pruefung(fehlversuche=2, letzter_fehlversuch=_z(JETZT), gesperrt=True, ablehnungen=1, letzte_ablehnung=_z(JETZT),
                                            fehler=["journal-sshd"]))
    _schreiben(basis, "sicherung", _lauf(JETZT, rc=1, stempel=True))
    for g in s.gruende(JETZT, basis):
        assert "/" not in g.text.replace("N-2", "") and "status.json" not in g.text and "192." not in g.text, g.text


# --- 3. Mit Datenbank: Adresse, gescheiterte Mail, Versand ---------------------------------------------------------------------------------------

def _admin(db, mail: str | None = "admin@example.invalid", aktiv: bool = True, rolle: str = "admin") -> AppUser:
    ma = Employee(first_name="Ada", last_name="Admin", active=True)
    db.add(ma)
    db.flush()
    if mail is not None:
        db.add(EmployeeProfile(employee_id=ma.id, email=mail))
    konto = AppUser(username=f"konto{ma.id}", password_hash="x", display_name="Ada", employee_id=ma.id, role=rolle, active=aktiv)
    db.add(konto)
    db.commit()
    return konto


def test_empfaenger(db_session):
    _admin(db_session, "b@example.invalid")
    _admin(db_session, "A@example.invalid")
    _admin(db_session, "a@example.invalid")
    _admin(db_session, None)
    _admin(db_session, "inaktiv@example.invalid", aktiv=False)
    _admin(db_session, "buero@example.invalid", rolle="buero_finanzen")
    assert s.empfaenger(db_session) == ["A@example.invalid", "b@example.invalid"]


def test_gruende_mit_mail(db_session, basis):
    eingerichtet, liste = s.gruende_mit_mail(db_session, JETZT, basis)
    assert eingerichtet and [g.art for g in liste] == ["mail-adresse"]
    assert liste[0].text == ("Für die Mail zur Sicherung fehlt eine Adresse: kein aktives Admin-Konto hat eine E-Mail auf seiner Mitarbeiterkarte.")
    _admin(db_session)
    assert s.gruende_mit_mail(db_session, JETZT, basis) == (True, [])
    db_session.add(EmailDispatch(dispatch_key="sicherung:x:20261202", message_ref="m", status="fehlgeschlagen", channel="smtp", document_type="sicherung",
                                 to_recipients="a@example.invalid", subject="x", created_at=JETZT, created_by_name="System"))
    db_session.commit()
    assert [g.art for g in s.gruende_mit_mail(db_session, JETZT, basis)[1]] == ["mail-gescheitert"]


def test_gruende_mit_mail_ohne_ueberwachung(db_session, monkeypatch):
    monkeypatch.delenv("DK_SICHERUNG_STATUS", raising=False)
    monkeypatch.setenv("ERP_ENV", "test")
    assert s.gruende_mit_mail(db_session, JETZT) == (False, [])


@pytest.fixture
def mailserver(db_session):
    update_smtp_settings(db_session, host="smtp.example.invalid", port=587, username="erp@example.invalid", encryption="starttls",
                         sender_email="erp@example.invalid", sender_name="ERP", password="geheim123")
    with patch("app.email_dispatch.send_message") as gesendet:
        yield gesendet


def test_melden_je_grund_einmal_am_tag(db_session, basis, mailserver):
    _admin(db_session)
    _schreiben(basis, "sicherung", _lauf(JETZT - timedelta(hours=1), rc=2, gelungen=JETZT - timedelta(hours=8), stempel=True))
    _schreiben(basis, "pruefung", _pruefung(fehlversuche=3, letzter_fehlversuch=_z(JETZT)))
    assert s.melden(db_session, JETZT, basis) == {"gruende": 2, "gesendet": 2, "schon": 0, "fehler": 0, "ohne_adresse": False}
    assert mailserver.call_count == 2
    assert s.melden(db_session, JETZT, basis) == {"gruende": 2, "gesendet": 0, "schon": 2, "fehler": 0, "ohne_adresse": False}
    assert mailserver.call_count == 2
    eintraege = db_session.scalars(select(EmailDispatch).order_by(EmailDispatch.id)).all()
    assert [e.document_type for e in eintraege] == ["sicherung", "sicherung"] and all(e.document_id is None for e in eintraege)
    assert [e.dispatch_key.rsplit(":", 1)[0] for e in eintraege] == ["sicherung:sicherung-fehler", "sicherung:fehlversuche"]
    assert all(e.subject == s.MAIL_BETREFF and e.to_recipients == "admin@example.invalid" for e in eintraege)


def test_melden_nur_der_grund_und_der_link(db_session, basis, mailserver):
    _admin(db_session)
    _schreiben(basis, "abholung", _lauf(datetime(2026, 11, 29, 4, 31)))
    s.melden(db_session, JETZT, basis)
    nachricht = mailserver.call_args.kwargs["body_text"]
    assert "Seit über 26 Stunden hat das NAS keine Sicherung abgeholt" in nachricht
    assert "Geschäftsführer" not in nachricht and "Handelsregister" not in nachricht       # Mail an Mitarbeiter: ohne Firmenangaben
    assert "sicherung" in OHNE_FIRMENANGABEN and "sicherung" in DISPATCH_TYPES


def test_melden_ohne_grund_ohne_adresse(db_session, basis, mailserver):
    assert s.melden(db_session, JETZT, basis)["gruende"] == 0
    _schreiben(basis, "pruefung", _pruefung(ablehnungen=1, letzte_ablehnung=_z(JETZT)))
    assert s.melden(db_session, JETZT, basis) == {"gruende": 1, "gesendet": 0, "schon": 0, "fehler": 0, "ohne_adresse": True}
    assert mailserver.call_count == 0


# --- 4. Schnittstelle, Seite, Einheiten, Skript ---------------------------------------------------------------------------------------------------

def test_schnittstelle(threaded_db_session, router_test_client, basis, monkeypatch):
    # die Route liest die Uhr selbst: fest auf JETZT wie der Aufbau (bis 03.12.2026 die echte Uhr -- der Test wurde rot, sobald die Sicherung
    # des Aufbaus vom 02.12. über 26 Stunden alt war)
    monkeypatch.setattr(berlin_time, "_utc_now", lambda: JETZT.replace(tzinfo=timezone.utc))
    monkeypatch.setenv("DK_SICHERUNG_STATUS", str(basis))
    client = router_test_client(threaded_db_session, betrieb_router)
    antwort = client.get("/api/betrieb/sicherung")
    assert antwort.status_code == 200
    # seit 1.11.81 dazu der Hinweis „Meldungen des NAS ansehen“ (Mittwoch, 02.12.2026: die Woche ab Montag, 30.11.; test_v869)
    from app.nas_meldungen import TEXT
    assert antwort.json() == {"eingerichtet": True, "gruende": [{"art": "mail-adresse", "text": s.gruende_mit_mail(threaded_db_session, JETZT, basis)[1][0].text}],
                              "nas_woche": "2026-11-30", "nas_text": TEXT}


def test_startseite_zeigt_nur_dem_admin_und_nur_als_text():
    text = (ROOT / "app" / "templates" / "dashboard.html").read_text(encoding="utf-8")
    assert 'id="sicherungHinweis"' in text and 'id="sicherungListe"' in text
    funktion = text[text.index("async function sicherungHinweis()"):]
    funktion = funktion[:funktion.index("\n}\n")]
    assert "if(authStatus.user.role!=='admin')return;" in funktion and funktion.index("role!=='admin'") < funktion.index("api('/api/betrieb/sicherung')")
    zeigen = text[text.index("function sicherungZeigen("):]
    zeigen = zeigen[:zeigen.index("\n}\n")]
    assert "textContent=g.text" in zeigen and "innerHTML" not in zeigen
    assert "await sicherungHinweis();" in text


def test_einheiten_der_mail():
    dienst = [z.strip() for z in (ROOT / "scripts/server/erp-sicherung.service").read_text(encoding="utf-8").splitlines() if z.strip() and z[0] != "#"]
    assert "User=tobias" in dienst and "ExecStart=/bin/bash -c 'set -a; source .env; set +a; exec .venv/bin/python scripts/sicherung_melden.py'" in dienst
    timer = [z.strip() for z in (ROOT / "scripts/server/erp-sicherung.timer").read_text(encoding="utf-8").splitlines() if z.strip() and z[0] != "#"]
    assert "OnCalendar=*-*-* *:10:00" in timer and "Persistent=true" in timer


def test_skript_ohne_database_url():
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "sicherung_melden.py")], capture_output=True, text=True, encoding="utf-8",
                       env={**env, "PYTHONIOENCODING": "utf-8"}, timeout=120)
    assert r.returncode == 2 and "DATABASE_URL fehlt" in r.stderr


# --- 5. Grenzen, Rolle, Versandprotokoll (seit 1.11.62) -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("vor, alt", [(timedelta(hours=25, minutes=59), False), (timedelta(hours=26, minutes=1), True)])
def test_grenze_26_stunden(basis, vor, alt):
    _schreiben(basis, "sicherung", _lauf(JETZT - vor, stempel=True))
    _schreiben(basis, "abholung", _lauf(JETZT - vor + timedelta(minutes=3)))
    assert ("sicherung-alt" in _arten(basis)) is alt
    _schreiben(basis, "sicherung", _lauf(JETZT - timedelta(hours=1), stempel=True))
    _schreiben(basis, "abholung", _lauf(JETZT - vor + timedelta(minutes=2)))       # Beginn genau „vor“ zurück
    assert ("abholung-alt" in _arten(basis)) is alt


@pytest.mark.parametrize("vor, alt", [(timedelta(hours=1, minutes=59), False), (timedelta(hours=2, minutes=1), True)])
def test_grenze_pruefung_2_stunden(basis, vor, alt):
    _schreiben(basis, "pruefung", _pruefung(zeit=JETZT - vor))
    assert ("pruefung-alt" in _arten(basis)) is alt


def test_schnittstelle_nur_fuer_den_admin():
    """Jede Route des Routers nimmt die Abhängigkeit des Admins -- require_min_role(ROLE_ADMIN), keine andere Rolle."""
    text = (ROOT / "app" / "routers" / "betrieb.py").read_text(encoding="utf-8")
    assert "_admin_dep = Depends(require_min_role(ROLE_ADMIN))" in text
    assert text.count("@router.") == text.count("_admin: AppUser = _admin_dep") == 3   # seit 1.11.81 dazu „Erledigt“ des Hinweises zum NAS,
    # seit 1.11.85 die Warnungen zu den Zertifikaten


def test_mailtext_genau(db_session, basis, mailserver):
    _admin(db_session)
    _schreiben(basis, "abholung", _lauf(datetime(2026, 11, 29, 4, 31)))
    s.melden(db_session, JETZT, basis)
    assert mailserver.call_args.kwargs["body_text"] == (
        "Hallo,\n\nim ERP gibt es eine Warnung zur NAS-Sicherung:\n\n"
        "Seit über 26 Stunden hat das NAS keine Sicherung abgeholt (zuletzt 29.11.2026, 05:31 Uhr).\n\n"
        "Einzelheiten auf „Start“ (nach der Anmeldung als Admin): im ERP unter „Start“\n\n"
        "Diese Nachricht wurde automatisch vom ERP versendet -- je Grund höchstens eine am Tag, solange das Problem besteht.")
    assert mailserver.call_args.kwargs["subject"] == "ERP: Warnung zur NAS-Sicherung"


def test_melden_nach_gescheitertem_versand_nicht_noch_einmal(db_session, basis, mailserver):
    _admin(db_session)
    _schreiben(basis, "pruefung", _pruefung(ablehnungen=1, letzte_ablehnung=_z(JETZT)))
    mailserver.side_effect = OSError("Server weg")
    assert s.melden(db_session, JETZT, basis)["fehler"] == 1
    mailserver.side_effect = None
    assert s.melden(db_session, JETZT, basis) == {"gruende": 1, "gesendet": 0, "schon": 1, "fehler": 0, "ohne_adresse": False}
    assert [g.art for g in s.gruende_mit_mail(db_session, JETZT, basis)[1]] == ["ablehnungen", "mail-gescheitert"]


def test_versandprotokoll_nur_fuer_den_admin_ohne_ergebnis(threaded_db_session, router_test_client):
    from app.email_dispatch import INTERNE_MAILS, list_dispatches
    from app.routers.email_dispatches import router as versand_router

    assert INTERNE_MAILS == frozenset({"aufgabe", "sicherung", "zertifikate"})   # seit 1.11.85 auch die Warnung zu den Zertifikaten
    db = threaded_db_session
    eintrag = EmailDispatch(dispatch_key="sicherung:ablehnungen:20261202", message_ref="m-1", status="in_arbeit", channel="smtp",
                            document_type="sicherung", to_recipients="a@example.invalid", subject="x", created_at=datetime(2026, 1, 1),
                            created_by_name="System")
    db.add(eintrag)
    db.commit()
    assert [d["document_type"] for d in list_dispatches(db, include_task_mails=True)["items"]] == ["sicherung"]
    assert list_dispatches(db, include_task_mails=False)["items"] == []
    client = router_test_client(db, versand_router)
    assert client.post(f"/api/email-dispatches/{eintrag.id}/outcome", data={"outcome": "empfangen", "outcome_on": "2026-01-02"}).status_code == 404
    antwort = client.post(f"/api/email-dispatches/{eintrag.id}/resolve", json={"outcome": "gesendet", "note": "im Postausgang gesehen"})
    assert antwort.status_code == 200, antwort.text                                   # ohne Dokument: kein Fehler am leeren document_id


# --- 6. seit 1.11.64: „nicht abgeholt“ nur aus der Sicherung des Zeitplans -----------------------------------------------------------------------

def test_sicherung_von_hand_loest_nicht_abgeholt_nicht_aus(basis):
    """update.sh sichert auch tagsüber (01.12. 13:26 UTC) -- eine solche Sicherung zählt für „seit 26 h“, nie für „nicht abgeholt“."""
    jetzt = datetime(2026, 12, 2, 20, 0)
    _schreiben(basis, "sicherung", _lauf(datetime(2026, 12, 2, 13, 26), stempel=True, art="hand", zeitplan=datetime(2026, 12, 2, 2, 5)))
    _schreiben(basis, "pruefung", _pruefung(zeit=jetzt - timedelta(minutes=5)))
    assert _arten(basis, jetzt) == []                                       # Abholung 04:31 nach der nächtlichen Sicherung 02:05


def test_nur_die_naechtliche_sicherung_zaehlt(basis):
    jetzt = datetime(2026, 12, 3, 9, 0)
    _schreiben(basis, "sicherung", _lauf(datetime(2026, 12, 3, 8, 30), stempel=True, art="hand", zeitplan=datetime(2026, 12, 3, 2, 5)))
    _schreiben(basis, "abholung", _lauf(datetime(2026, 12, 3, 1, 0)))
    _schreiben(basis, "pruefung", _pruefung(zeit=jetzt - timedelta(minutes=5)))
    gruende = s.gruende(jetzt, basis)
    assert [g.art for g in gruende] == ["nicht-abgeholt"]
    assert gruende[0].text == "Die nächtliche Sicherung von 03.12.2026, 03:05 Uhr hat das NAS seit über 6 Stunden nicht abgeholt."


def test_ohne_sicherung_aus_dem_zeitplan_kein_nicht_abgeholt(basis):
    jetzt = datetime(2026, 12, 2, 20, 0)
    _schreiben(basis, "sicherung", _lauf(datetime(2026, 12, 2, 13, 26), stempel=True, art="hand"))
    _schreiben(basis, "abholung", _lauf(datetime(2026, 12, 2, 1, 0)))
    _schreiben(basis, "pruefung", _pruefung(zeit=jetzt - timedelta(minutes=5)))
    assert _arten(basis, jetzt) == []


@pytest.mark.parametrize("art", ["hand", "zeitplan"])
def test_jede_sicherung_zaehlt_fuer_26_stunden_und_fehler(basis, art):
    _schreiben(basis, "sicherung", _lauf(JETZT - timedelta(hours=1), rc=2, gelungen=JETZT - timedelta(hours=27), stempel=True, art=art))
    assert _arten(basis) == ["sicherung-fehler", "sicherung-alt"]
    _schreiben(basis, "sicherung", _lauf(JETZT - timedelta(hours=1), stempel=True, art=art))
    assert _arten(basis) == []
