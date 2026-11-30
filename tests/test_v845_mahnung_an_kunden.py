"""1.11.55 (Nebenbefund N2): eine Mahnung per E-Mail zählt nur, wenn unter An eine Adresse des Kunden aus dem Kundenstamm stand.

Festgehalten beim Versand in email_dispatches.delivered_to_client (app/email_dispatch.py::NUR_AN_DEN_KUNDEN), danach fest; eine Mail an eine
andere Adresse ist nicht hinausgegangen (reached_client()) -- Mahnstufe, Folgestufe, Ersatz, Verzugsbeginn und Portal folgen daraus. Mails von vor
1.11.55 (leer), nachgetragene Zustellungen und jede andere Dokumentart wie bisher.

Seit 1.11.56 (Entscheidung 30.11.2026) erweitert -- E-Mail 2, Empfangsbevollmächtigte, Zugang ab „Empfang bestätigt“: tests/test_v846_zugang_per_mail.py.
"""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select, text

from app.berlin_time import berlin_today
from app.dunning_charges import default_start_proposal
from app.email_dispatch import (NUR_AN_DEN_KUNDEN, adresse_unter_an, document_reached_on, mails_an_andere_adresse,
                                parse_recipients, record_dispatch_outcome)
from app.email_sending import update_smtp_settings
from app.invoices import invoice_customer, send_invoice_email
from app.models import EmailDispatch, Reminder
from app.portal_freigaben import kandidaten
from app.reminders import (compute_reminder_status, create_reminder, finalize_and_send_reminder, list_invoices_needing_attention,
                           reached_map, reminder_to_dict, reminders_to_dicts, replaceable, send_reminder_email)
from app.routers.email_dispatches import router as dispatch_router
from app.routers.reminders import router as reminders_router
from tests.befund_vor_echtbetrieb import pg_sitzung
from tests.mahnung import frist_ablaufen, zustellen
from tests.test_v153_mahnwesen import db_session, make_sent_overdue_invoice

KUNDE = "kunde@example.com"
ANDERE = "buchhaltung@andere.example"


def _smtp(db):
    update_smtp_settings(db, host="smtp.example.com", port=587, username="buero@example.com", encryption="starttls",
                         sender_email="buero@example.com", sender_name="Test GmbH", password="geheim123")


@contextmanager
def _postausgang():
    with patch("app.email_sending.smtplib.SMTP") as smtp:
        yield smtp


def _mahnung(db, email=KUNDE, suffix="0001"):
    """Überfällige Rechnung, Kunde mit dieser E-Mail, 1. Mahnung festgeschrieben, nie hinausgegangen."""
    _smtp(db)
    invoice = make_sent_overdue_invoice(db, suffix=suffix)
    invoice_customer(invoice).email = email
    db.commit()
    reminder = finalize_and_send_reminder(db, create_reminder(db, invoice))
    return invoice, reminder


def _senden(db, reminder, an, cc=None):
    with _postausgang():
        send_reminder_email(db, reminder, to_email=an, cc_email=cc)
    return db.scalars(select(EmailDispatch).where(EmailDispatch.document_type == "mahnung", EmailDispatch.document_id == reminder.id)
                      .order_by(EmailDispatch.id.desc())).first()


# --- Regel ---------------------------------------------------------------------------------------------------------------------

def test_an_den_kunden_gebundene_dokumentarten():
    # bis 1.11.56 nur die Mahnung, 1.11.57 dazu die Rechnung, seit 1.11.58 Angebot, Auftragsbestätigung und Vertrag (Freigabe im Kundenportal)
    assert set(NUR_AN_DEN_KUNDEN) == {"mahnung", "rechnung", "angebot", "auftrag", "vertrag"}


@pytest.mark.parametrize("kunde, an, erwartet", [
    (KUNDE, [KUNDE], True),
    (KUNDE, ["Kunde@Example.COM"], True),
    (KUNDE, [ANDERE, KUNDE], True),
    (f"{ANDERE}; {KUNDE}", [KUNDE], True),          # mehrere Adressen im Kundenstamm wie beim Versand
    (f"Kunde <{KUNDE}>", [KUNDE], True),
    (KUNDE, [ANDERE], False),
    (KUNDE, ["kunde@example.co"], False),            # kein Teiltext
    (None, [KUNDE], False),
    ("", [KUNDE], False),
    ("kaputt", ["kaputt"], False),                    # ungültige Adresse im Kundenstamm zählt nie
])
def test_adresse_unter_an(kunde, an, erwartet):
    assert adresse_unter_an(kunde, an) is erwartet


def test_mail_an_die_adresse_des_kunden_erreicht_die_stufe():
    db = db_session()
    invoice, reminder = _mahnung(db)
    d = _senden(db, reminder, KUNDE)
    assert d.delivered_to_client is True
    assert reached_map(db, [reminder]) == {reminder.id: berlin_today()}
    status = compute_reminder_status(db, invoice)
    assert status["current_level"] == 1 and status["pending"] is None
    assert reminder_to_dict(reminder)["an_andere_adresse"] is False
    assert mails_an_andere_adresse(db, "mahnung", [reminder.id]) == set()


def test_mail_an_eine_andere_adresse_erreicht_die_stufe_nicht():
    db = db_session()
    invoice, reminder = _mahnung(db)
    d = _senden(db, reminder, ANDERE)
    assert d.status == "gesendet" and d.delivered_to_client is False
    assert reminder.email_sent_at is not None          # versendet ist sie -- nur nicht beim Kunden
    assert reached_map(db, [reminder]) == {}
    status = compute_reminder_status(db, invoice)
    assert status["current_level"] == 0
    assert status["pending"]["id"] == reminder.id and status["pending"]["an_andere_adresse"] is True
    eins = reminder_to_dict(reminder)
    assert eins["reached_on"] is None and eins["an_andere_adresse"] is True
    assert reminders_to_dicts(db, [reminder])[0]["an_andere_adresse"] is True
    zeile = next(r for r in list_invoices_needing_attention(db) if r["invoice_id"] == invoice.id)
    assert zeile["pending"]["an_andere_adresse"] is True and zeile["current_level"] == 0
    assert mails_an_andere_adresse(db, "mahnung", [reminder.id]) == {reminder.id}


def test_kunde_nur_unter_cc_zaehlt_nicht():
    db = db_session()
    _invoice, reminder = _mahnung(db)
    d = _senden(db, reminder, ANDERE, cc=KUNDE)
    assert d.cc_recipients == KUNDE and d.delivered_to_client is False
    assert reached_map(db, [reminder]) == {}


def test_kunde_ohne_e_mail_zaehlt_per_mail_nie():
    db = db_session()
    _invoice, reminder = _mahnung(db, email=None)
    d = _senden(db, reminder, ANDERE)
    assert d.delivered_to_client is False
    assert reached_map(db, [reminder]) == {}


def test_festgehalten_beim_versand_eine_spaetere_aenderung_im_kundenstamm_aendert_nichts():
    db = db_session()
    inv_a, an_kunden = _mahnung(db, suffix="0001")
    inv_b, an_andere = _mahnung(db, suffix="0002")
    _senden(db, an_kunden, KUNDE)
    _senden(db, an_andere, ANDERE)
    invoice_customer(inv_a).email = "neu@example.com"
    invoice_customer(inv_b).email = ANDERE              # jetzt wäre ANDERE die Adresse des Kunden
    db.commit()
    assert reached_map(db, [an_kunden, an_andere]) == {an_kunden.id: berlin_today()}


def test_erneut_an_die_adresse_des_kunden_dann_erreicht():
    db = db_session()
    invoice, reminder = _mahnung(db)
    _senden(db, reminder, ANDERE)
    _senden(db, reminder, KUNDE)
    assert reached_map(db, [reminder]) == {reminder.id: berlin_today()}
    assert reminder_to_dict(reminder)["an_andere_adresse"] is False
    assert compute_reminder_status(db, invoice)["current_level"] == 1


def test_empfang_bestaetigt_mail_an_eine_andere_adresse_zaehlt_ab_dem_bestaetigten_tag():
    """Bis 1.11.55 zählte sie auch dann nicht (1.11.55-6); seit 1.11.56 (Entscheidung 30.11.2026) ab dem Tag des bestätigten Empfangs, nicht ab dem
    Versand."""
    from datetime import timedelta

    db = db_session()
    _invoice, reminder = _mahnung(db)
    d = _senden(db, reminder, ANDERE)
    from tests.test_v846_zugang_per_mail import _vor_tagen
    _vor_tagen(db, d, 3)
    assert reached_map(db, [reminder]) == {}
    bestaetigt = berlin_today() - timedelta(days=1)
    record_dispatch_outcome(db, d.id, outcome="empfangen", outcome_on=bestaetigt, note="Antwort der Buchhaltung")
    assert reached_map(db, [reminder]) == {reminder.id: bestaetigt}


def test_nie_hinausgegangen_laesst_sich_ersetzen():
    db = db_session()
    invoice, reminder = _mahnung(db)
    _senden(db, reminder, ANDERE)
    assert [r.id for r in replaceable(invoice, reached_map(db, invoice.reminders), 1)] == [reminder.id]
    neu = finalize_and_send_reminder(db, create_reminder(db, invoice, 1))
    db.refresh(reminder)
    assert reminder.replaced_by_id == neu.id


# --- Was unverändert bleibt -----------------------------------------------------------------------------------------------------

def test_bestand_ohne_vermerk_zaehlt_wie_bisher():
    """Eine Mail von vor 1.11.55 trägt nichts (leer) -- auch an eine andere Adresse zählt sie wie bisher."""
    db = db_session()
    _invoice, reminder = _mahnung(db, email="ganz.anders@example.com")
    d = zustellen(db, reminder, channel="smtp")
    assert d.delivered_to_client is None and d.to_recipients == "kunde@example.com"
    assert reminder.id in reached_map(db, [reminder])


@pytest.mark.parametrize("an_den_auftraggeber, erreicht", [(True, True), (False, False)])
def test_nachgetragene_zustellung_unveraendert(an_den_auftraggeber, erreicht):
    db = db_session()
    _invoice, reminder = _mahnung(db, email=None)
    zustellen(db, reminder, channel="einschreiben", to_client=an_den_auftraggeber)
    assert (reminder.id in reached_map(db, [reminder])) is erreicht


def test_andere_dokumentarten_wie_bisher():
    """Eine Checkliste: eine Mail an eine andere Adresse kommt wie bisher an (kein Vermerk). Bis 1.11.56 prüfte der Test die Rechnung, 1.11.57 die
    Auftragsbestätigung -- seit 1.11.57 bzw. 1.11.58 gilt für sie dieselbe Regel wie für die Mahnung (test_v847, test_v848)."""
    from types import SimpleNamespace

    from app.email_dispatch import dispatch_email

    db = db_session()
    _smtp(db)
    with _postausgang():
        dispatch_email(db, dispatch_key="checkliste-test-0001", document_type="checkliste", document_id=1, document_number="1",
                       to=ANDERE, cc=None, subject="Checkliste", body_text="Anbei.")
    d = db.scalars(select(EmailDispatch).where(EmailDispatch.document_type == "checkliste")).one()
    assert d.delivered_to_client is None
    assert 1 in document_reached_on(db, "checkliste", [SimpleNamespace(id=1, email_sent_at=None)])


# --- Was daran hängt -----------------------------------------------------------------------------------------------------------

def test_verzugsbeginn_nur_aus_einer_mahnung_beim_kunden():
    db = db_session()
    inv_a, an_andere = _mahnung(db, suffix="0001")
    inv_b, an_kunden = _mahnung(db, suffix="0002")
    _senden(db, an_andere, ANDERE)
    _senden(db, an_kunden, KUNDE)
    assert an_andere.reminder_number not in (default_start_proposal(db, inv_a).get("source_text") or "")
    vorschlag = default_start_proposal(db, inv_b)
    assert vorschlag["basis"] == "mahnung" and an_kunden.reminder_number in vorschlag["source_text"]


def test_portal_gibt_nur_die_mahnung_beim_kunden_von_selbst_frei():
    db = db_session()
    inv_a, an_andere = _mahnung(db, suffix="0001")
    inv_b, an_kunden = _mahnung(db, suffix="0002")
    _senden(db, an_andere, ANDERE)
    _senden(db, an_kunden, KUNDE)
    mahnungen = {(k.quelle, k.quelle_id) for k in kandidaten(db, invoice_customer(inv_a))[0] if k.regel == "mahnung"}
    mahnungen |= {(k.quelle, k.quelle_id) for k in kandidaten(db, invoice_customer(inv_b))[0] if k.regel == "mahnung"}
    assert mahnungen == {("reminders", an_kunden.id)}


def test_folgestufe_erst_nach_der_mahnung_beim_kunden():
    """Die 2. Stufe rechnet ab der Frist der 1., die hinausging -- eine Mail an eine andere Adresse hält sie nicht offen."""
    db = db_session()
    invoice, reminder = _mahnung(db)
    _senden(db, reminder, ANDERE)
    frist_ablaufen(db, reminder)
    status = compute_reminder_status(db, invoice)
    assert (status["current_level"], status["next_level"]) == (0, 1)
    _senden(db, reminder, KUNDE)
    status = compute_reminder_status(db, invoice)
    assert (status["current_level"], status["next_level"]) == (1, 2)


# --- Router ---------------------------------------------------------------------------------------------------------------------

def test_router_meldet_andere_adresse(threaded_db_session, router_test_client):
    db = threaded_db_session
    invoice, reminder = _mahnung(db)
    client = router_test_client(db, reminders_router, dispatch_router)
    with _postausgang():
        body = client.post(f"/api/reminders/{reminder.id}/send-email", json={"to_email": ANDERE, "cc_email": None, "dispatch_key": "mahnung-n2-test-0001"}).json()
    assert body["reached_on"] is None and body["an_andere_adresse"] is True
    status = client.get(f"/api/invoices/{invoice.id}/reminder-status").json()
    assert status["pending"]["an_andere_adresse"] is True
    zeilen = client.get(f"/api/email-dispatches?document_type=mahnung&document_id={reminder.id}").json()["items"]
    assert [z["delivered_to_client"] for z in zeilen] == [False]
    ueberfaellig = {r["invoice_id"]: r for r in client.get("/api/reminders/overdue").json()}
    assert ueberfaellig[invoice.id]["pending"]["an_andere_adresse"] is True


# --- Prüfabfrage für den Bestand (scripts/pruefabfrage_mahnungen_an_kunden.sql) -------------------------------------------------

PRUEFABFRAGE = Path(__file__).resolve().parents[1] / "scripts" / "pruefabfrage_mahnungen_an_kunden.sql"


def _abfragen(db) -> list[list[tuple]]:
    """Die Anweisungen der Datei, wörtlich (ohne Kommentarzeilen), je Ergebnis die Zeilen -- unter SQLite und PostgreSQL."""
    roh = "\n".join(z for z in PRUEFABFRAGE.read_text(encoding="utf-8").splitlines() if not z.lstrip().startswith("--"))
    return [[tuple(z) for z in db.execute(text(s)).all()] for s in roh.split(";") if s.strip()]


def _pruefabfrage_bestand(db):
    _i1, alt_an_kunden = _mahnung(db, suffix="0001")
    _i2, alt_anders = _mahnung(db, email="ganz.anders@example.com", suffix="0002")
    _i3, neu_anders = _mahnung(db, suffix="0003")
    zustellen(db, alt_an_kunden, channel="smtp")        # Bestand: An kunde@example.com, Kunde kunde@example.com
    zustellen(db, alt_anders, channel="smtp")           # Bestand: An kunde@example.com, Kunde ganz.anders@…
    zustellen(db, alt_anders, channel="einschreiben")   # nachgetragen -- nicht gezählt
    _senden(db, neu_anders, ANDERE)                     # seit 1.11.55 vermerkt -- nicht im Bestand (Ergebnis 1 und 2)
    zahlen, liste, vermerkt, vermerkt_liste = _abfragen(db)  # seit 1.11.56 vier Ergebnisse (3 und 4: Vermerk aus 1.11.55, test_v846)
    assert zahlen == [(2, 1)]
    assert [z[:2] for z in liste] == [(alt_anders.reminder_number, 1)]
    assert vermerkt == [(1, 0)] and vermerkt_liste == []
    assert db.scalar(select(Reminder.id).where(Reminder.id == neu_anders.id)) == neu_anders.id  # nichts geändert


def test_pruefabfrage_zaehlt_nur_bestand_ohne_adresse_des_kunden():
    _pruefabfrage_bestand(db_session())


def test_postgresql_regel_und_pruefabfrage():
    """Unter PostgreSQL (Wegwerf-Schema): eine Mail an eine andere Adresse zählt nicht, an den Kunden zählt; die Prüfabfrage läuft."""
    with pg_sitzung("n2_mahnung") as db:
        _pruefabfrage_bestand(db)
    with pg_sitzung("n2_regel") as db:
        _i1, an_andere = _mahnung(db, suffix="0001")
        _i2, an_kunden = _mahnung(db, suffix="0002")
        _senden(db, an_andere, ANDERE)
        _senden(db, an_kunden, KUNDE.upper())
        assert reached_map(db, [an_andere, an_kunden]) == {an_kunden.id: berlin_today()}
        assert mails_an_andere_adresse(db, "mahnung", [an_andere.id, an_kunden.id]) == {an_andere.id}


# --- Rückfrage im Mahnwesen: dieselbe Lesart wie der Server (ohne Prüfung der Adresse) -------------------------------------------

@pytest.mark.parametrize("kunde, an, erwartet", [
    (KUNDE, KUNDE, True),
    (KUNDE, "Kunde@Example.COM", True),
    (KUNDE, f"{ANDERE}; {KUNDE}", True),
    (f"{ANDERE}; {KUNDE}", KUNDE, True),
    (KUNDE, f"Kunde <{KUNDE}>", True),
    (f"Kunde <{KUNDE}>", KUNDE, True),
    (KUNDE, f"{ANDERE}\n{KUNDE}", True),
    (KUNDE, ANDERE, False),
    (KUNDE, "kunde@example.co", False),
    ("", KUNDE, False),
    (None, KUNDE, False),
])
def test_rueckfrage_im_mahnwesen_liest_an_wie_der_server(kunde, an, erwartet):
    import json

    from tests.node_lauf import NODE, node_ausfuehren
    from tests.test_v333_auswahl_inaktiv import js_funktion

    if NODE is None:
        pytest.skip("node fehlt")
    # bis 1.11.55 kundeUnterAn(an, kunde) in mahnwesen.html, 1.11.56 zugangUnterAn() dort, seit 1.11.57 im Baustein für Mahnwesen und Rechnungsseite
    funktion = js_funktion("_email_dispatch.html", "zugangUnterAn")
    assert node_ausfuehren(funktion + f"\nconsole.log(JSON.stringify(zugangUnterAn({json.dumps(an)},{json.dumps([kunde])})));") is erwartet
    assert adresse_unter_an(kunde, parse_recipients(an, label="An")) is erwartet  # so liest der Server An beim Versand


def test_rueckfrage_vor_dem_senden_und_hinweise_auf_den_seiten():
    """Der Aufbau (geprüft im Klicktest klicktest_mahnung_an_kunden): Rückfrage vor dem Senden, Status, E-Mail-Spalte, Rechnungsseite,
    Versandverlauf."""
    from tests.test_v333_auswahl_inaktiv import js_funktion

    senden = js_funktion("mahnwesen.html", "sendReminderEmail")
    assert senden.index("zugangUnterAn(toEmail, zugang.map(z => z.adresse))") < senden.index("postEmailDispatch(")
    assert "if(r.an_andere_adresse)" in js_funktion("mahnwesen.html", "statusPill")
    assert "r.an_andere_adresse" in js_funktion("mahnwesen.html", "emailStatusLabel")
    assert "r.an_andere_adresse" in js_funktion("invoice_detail.html", "reminderReachText")
    assert "d.delivered_to_client === false" in js_funktion("_email_dispatch.html", "_dhRow")
