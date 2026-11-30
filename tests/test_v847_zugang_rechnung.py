"""1.11.57 (Entscheidung des Betriebs 30.11.2026, F1 aus 1.11.55): dieselbe Regel für den Zugang einer Rechnung per E-Mail wie für die Mahnung (1.11.56).

Eine Rechnung -- auch ein Storno, Art „rechnung“ -- ist per E-Mail beim Kunden zugegangen, wenn unter An eine Adresse des Kunden („E-Mail“, „E-Mail 2“) oder
eines empfangsbevollmächtigten Beteiligten des Projekts stand (Vollmacht beim Versand festgehalten), sonst ab „Empfang bestätigt“. CC zählt nie. Der Zugang
zählt für die 30-Tage-Regel des Verzugsbeginns (app/dunning_charges.py::invoice_reached_on()) und die Freigabe im Kundenportal. Bestand ohne Vermerk und
nachgetragene Zustellung wie bisher; andere Dokumentarten unverändert. Prüfabfrage scripts/pruefabfrage_rechnungen_an_kunden.sql.
"""

import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.berlin_time import berlin_today
from app.dunning_charges import default_start_proposal, invoice_reached_on
from app.email_dispatch import adresse_unter_an, parse_recipients, record_dispatch_outcome, record_manual_delivery
from app.invoices import create_storno_draft, invoice_customer, invoice_to_dict, send_invoice_email
from app.models import EmailDispatch
from app.portal_freigaben import kandidaten
from app.project_participants import role_label, store_power_of_attorney
from app.routers.email_dispatches import router as dispatch_router
from app.routers.invoices import router as invoices_router
from tests.befund_vor_echtbetrieb import pg_sitzung
from tests.leistungszeitraum import festschreiben
from tests.test_v153_mahnwesen import db_session, make_sent_overdue_invoice
from tests.test_v845_mahnung_an_kunden import ANDERE, KUNDE, _postausgang, _smtp
from tests.test_v846_zugang_per_mail import HV, PDF, ZWEITE, _beteiligter, _ergebnis, _vollmachten, _vor_tagen, vollmacht_ordner  # noqa: F401

PRUEFABFRAGE = Path(__file__).resolve().parents[1] / "scripts" / "pruefabfrage_rechnungen_an_kunden.sql"


def _rechnung(db, *, email=KUNDE, suffix="0001", verbraucher=True, email_2=None):
    _smtp(db)
    invoice = make_sent_overdue_invoice(db, suffix=suffix)
    kunde = invoice_customer(invoice)
    kunde.email, kunde.email_2, kunde.is_consumer = email, email_2, verbraucher
    db.commit()
    return invoice


def _senden(db, invoice, an, cc=None):
    with _postausgang():
        send_invoice_email(db, invoice, to_email=an, cc_email=cc)
    return db.scalars(select(EmailDispatch).where(EmailDispatch.document_type == "rechnung", EmailDispatch.document_id == invoice.id)
                      .order_by(EmailDispatch.id.desc())).first()


def _zugang(invoice) -> tuple:
    d = invoice_to_dict(invoice)
    return d["reached_on"], d["an_andere_adresse"]


# --- Regel ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("an, feld", [(KUNDE, "email"), (ZWEITE.upper(), "email_2")])
def test_rechnung_an_e_mail_oder_e_mail_2_des_kunden_ist_zugegangen(an, feld):
    db = db_session()
    invoice = _rechnung(db, email_2=ZWEITE)
    d = _senden(db, invoice, an)
    assert d.delivered_to_client is True
    assert invoice_reached_on(db, invoice) == berlin_today()
    assert _zugang(invoice) == (berlin_today(), False)


def test_rechnung_an_eine_andere_adresse_ist_nicht_zugegangen():
    db = db_session()
    invoice = _rechnung(db, verbraucher=False)
    d = _senden(db, invoice, ANDERE)
    assert d.status == "gesendet" and d.delivered_to_client is False
    assert invoice_reached_on(db, invoice) is None
    assert _zugang(invoice) == (None, True)
    vorschlag = default_start_proposal(db, invoice)
    assert vorschlag["starts_on"] is None and "Zugang der Rechnung nicht festgehalten" in vorschlag["reason"]
    assert ("invoices", invoice.id) not in {(k.quelle, k.quelle_id) for k in kandidaten(db, invoice_customer(invoice))[0]}


def test_rechnung_kunde_nur_unter_cc_zaehlt_nicht():
    db = db_session()
    invoice = _rechnung(db, email_2=ZWEITE)
    d = _senden(db, invoice, ANDERE, cc=f"{KUNDE}, {ZWEITE}")
    assert d.delivered_to_client is False and invoice_reached_on(db, invoice) is None


def test_rechnung_an_empfangsbevollmaechtigten_ist_zugegangen(vollmacht_ordner):
    db = db_session()
    invoice = _rechnung(db)
    hv = _beteiligter(db, invoice)
    store_power_of_attorney(db, hv, filename="vollmacht.pdf", data=PDF, user_name="Büro")
    d = _senden(db, invoice, HV)
    [v] = _vollmachten(db, d)
    assert (v.participant_id, v.recipient_email, v.sent_document_id is not None) == (hv.id, HV, True)
    assert d.delivered_to_client is False and _zugang(invoice) == (berlin_today(), False)


def test_rechnung_beteiligter_ohne_empfangsvollmacht_zaehlt_nicht():
    db = db_session()
    invoice = _rechnung(db)
    _beteiligter(db, invoice, authorized=False)
    assert _vollmachten(db, _senden(db, invoice, HV)) == [] and _zugang(invoice) == (None, True)


def test_empfang_bestaetigt_zugang_ab_dem_tag_fuer_die_dreissig_tage_regel_und_das_portal():
    db = db_session()
    invoice = _rechnung(db, verbraucher=False)
    d = _senden(db, invoice, ANDERE)
    _vor_tagen(db, d, 5)
    tag = berlin_today() - timedelta(days=2)
    record_dispatch_outcome(db, d.id, outcome="empfangen", outcome_on=tag, note="Rückruf der Buchhaltung")
    assert invoice_reached_on(db, invoice) == tag and _zugang(invoice) == (tag, False)
    vorschlag = default_start_proposal(db, invoice)
    faellig = invoice.due_date or invoice.invoice_date
    assert vorschlag["basis"] == "dreissig_tage" and vorschlag["starts_on"] == max(tag, faellig) + timedelta(days=31)
    assert ("invoices", invoice.id) in {(k.quelle, k.quelle_id) for k in kandidaten(db, invoice_customer(invoice))[0]}


def test_storno_folgt_derselben_regel():
    db = db_session()
    invoice = _rechnung(db)
    storno = festschreiben(db, create_storno_draft(db, invoice))
    assert storno.invoice_type == "storno" and invoice_customer(storno).email == KUNDE
    _senden(db, storno, ANDERE)
    assert invoice_reached_on(db, storno) is None
    _senden(db, storno, KUNDE)
    assert invoice_reached_on(db, storno) == berlin_today()


def test_bestand_ohne_vermerk_zaehlt_wie_bisher():
    db = db_session()
    invoice = _rechnung(db)
    _bestand(db, invoice, ANDERE)
    assert invoice_reached_on(db, invoice) == berlin_today()


@pytest.mark.parametrize("an_den_auftraggeber, zugegangen", [(True, True), (False, False)])
def test_nachgetragene_zustellung_unveraendert(an_den_auftraggeber, zugegangen):
    db = db_session()
    invoice = _rechnung(db, email=None)
    architekt = _beteiligter(db, invoice, authorized=False, name="Architekturbüro Plan", role="architekt_planer")
    record_manual_delivery(db, dispatch_key=f"test-zustellung-{uuid.uuid4().hex[:8]}", document_type="rechnung", document_id=invoice.id,
                           channel="einschreiben", delivered_on=berlin_today(), note="Einschreiben", to_client=an_den_auftraggeber,
                           participant_ids=[] if an_den_auftraggeber else [architekt.id])
    assert (invoice_reached_on(db, invoice) is not None) is zugegangen


# --- Rechnungsseite: was zählt, vom Server ----------------------------------------------------------------------------------------

def test_zugang_adressen_an_der_rechnung_und_im_entwurf_leer():
    db = db_session()
    invoice = _rechnung(db, email_2=ZWEITE)
    _beteiligter(db, invoice)
    assert invoice_to_dict(invoice)["zugang_adressen"] == [
        {"adresse": KUNDE, "wer": "E-Mail des Kunden"}, {"adresse": ZWEITE, "wer": "E-Mail 2 des Kunden"},
        {"adresse": HV, "wer": f"Hausverwaltung Muster ({role_label('hausverwaltung')}), empfangsbevollmächtigt"}]
    entwurf = create_storno_draft(db, _rechnung(db, suffix="0002"))
    assert entwurf.status == "entwurf"
    assert {k: invoice_to_dict(entwurf)[k] for k in ("reached_on", "an_andere_adresse", "zugang_adressen")} == {
        "reached_on": None, "an_andere_adresse": False, "zugang_adressen": []}


def test_router_meldet_zugang_der_rechnung(threaded_db_session, router_test_client):
    db = threaded_db_session
    invoice = _rechnung(db)
    client = router_test_client(db, invoices_router, dispatch_router)
    assert [z["adresse"] for z in client.get(f"/api/invoices/{invoice.id}").json()["zugang_adressen"]] == [KUNDE]
    with _postausgang():
        body = client.post(f"/api/invoices/{invoice.id}/send-email",
                           json={"to_email": ANDERE, "cc_email": None, "dispatch_key": "rechnung-zugang-test-0001"}).json()
    assert body["reached_on"] is None and body["an_andere_adresse"] is True
    zeilen = client.get(f"/api/email-dispatches?document_type=rechnung&document_id={invoice.id}").json()["items"]
    assert [z["delivered_to_client"] for z in zeilen] == [False]


# --- Prüfabfrage --------------------------------------------------------------------------------------------------------------

def _bestand(db, invoice, an):
    row = EmailDispatch(dispatch_key=f"test-{uuid.uuid4()}", message_ref=str(uuid.uuid4()), status="gesendet", channel="smtp",
                        document_type="rechnung", document_id=invoice.id, document_number=invoice.invoice_number, to_recipients=an,
                        subject="Rechnung", finished_at=datetime.utcnow(), delivered_to_client=None)
    db.add(row)
    db.commit()
    return row


def _abfragen(db) -> list[list[tuple]]:
    roh = "\n".join(z for z in PRUEFABFRAGE.read_text(encoding="utf-8").splitlines() if not z.lstrip().startswith("--"))
    return [[tuple(z) for z in db.execute(text(s)).all()] for s in roh.split(";") if s.strip()]


def _pruefabfrage(db):
    a = _rechnung(db, suffix="0001")
    b = _rechnung(db, suffix="0002", email_2=ZWEITE)
    c = _rechnung(db, suffix="0003")
    e = _rechnung(db, suffix="0004")
    f = _rechnung(db, suffix="0005")
    neu = _rechnung(db, suffix="0006")
    _beteiligter(db, c)
    _bestand(db, a, KUNDE)                     # an den Kunden -- nicht genannt
    _bestand(db, b, ZWEITE)                    # an E-Mail 2 -- nicht genannt
    _bestand(db, c, HV)                        # an den Empfangsbevollmächtigten -- nicht genannt
    _bestand(db, e, ANDERE)                    # an eine andere Adresse -- genannt
    d = _bestand(db, f, ANDERE)                # ... mit „Empfang bestätigt“ -- nicht genannt
    record_dispatch_outcome(db, d.id, outcome="empfangen", outcome_on=berlin_today(), note=None)
    _senden(db, neu, ANDERE)                   # seit 1.11.57 vermerkt -- nicht im Bestand
    zahlen, liste = _abfragen(db)
    assert zahlen == [(5, 1)]
    assert [z[:2] for z in liste] == [(e.invoice_number, "schluss")]


def test_pruefabfrage_rechnungen():
    _pruefabfrage(db_session())


def test_postgresql_regel_und_pruefabfrage():
    with pg_sitzung("n4_pruefabfrage") as db:
        _pruefabfrage(db)
    with pg_sitzung("n4_regel") as db:
        an_andere = _rechnung(db, suffix="0001")
        an_zweite = _rechnung(db, suffix="0002", email_2=ZWEITE)
        _senden(db, an_andere, ANDERE)
        _senden(db, an_zweite, ZWEITE)
        assert (invoice_reached_on(db, an_andere), invoice_reached_on(db, an_zweite)) == (None, berlin_today())
        d = db.scalars(select(EmailDispatch).where(EmailDispatch.document_id == an_andere.id, EmailDispatch.document_type == "rechnung")).one()
        record_dispatch_outcome(db, d.id, outcome="empfangen", outcome_on=berlin_today(), note=None)
        assert invoice_reached_on(db, an_andere) == berlin_today() and _ergebnis(db, d).outcome == "empfangen"


# --- Oberfläche ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("zugang, an, erwartet", [
    ([KUNDE, ZWEITE], ZWEITE, True),
    ([KUNDE], f"Kunde <{KUNDE.upper()}>", True),
    ([KUNDE, HV], f"{ANDERE}; {HV}", True),
    ([KUNDE, ZWEITE], ANDERE, False),
    ([], KUNDE, False),
])
def test_rueckfrage_aus_dem_baustein_liest_an_wie_der_server(zugang, an, erwartet):
    import json

    from tests.node_lauf import NODE, node_ausfuehren
    from tests.test_v333_auswahl_inaktiv import js_funktion

    if NODE is None:
        pytest.skip("node fehlt")
    funktion = js_funktion("_email_dispatch.html", "zugangUnterAn")
    assert node_ausfuehren(funktion + f"\nconsole.log(JSON.stringify(zugangUnterAn({json.dumps(an)},{json.dumps(zugang)})));") is erwartet
    assert adresse_unter_an(tuple(zugang), parse_recipients(an, label="An")) is erwartet


def test_rechnungsseite_fragt_und_nennt_den_zugang():
    """Der Aufbau (geprüft im Klicktest klicktest_rechnung_an_kunden): Rückfrage vor dem Senden, Hinweis, neu laden nach „Empfang bestätigt“; die Rückfrage
    liegt im Baustein, den Mahnwesen und Rechnungsseite einbinden."""
    from tests.test_v333_auswahl_inaktiv import js_funktion
    from tests.vorlagen_js import bindet_ein

    senden = js_funktion("invoice_detail.html", "sendInvoiceEmail")
    assert senden.index("zugangUnterAn(toEmail,zugang.map(z=>z.adresse))") < senden.index("postEmailDispatch(")
    assert "invoice.an_andere_adresse" in js_funktion("invoice_detail.html", "zugangHintHtml")
    assert "await reload()" in js_funktion("invoice_detail.html", "nachVersandergebnis")
    for seite in ("invoice_detail.html", "mahnwesen.html"):
        assert bindet_ein(seite, "_email_dispatch.html")
    import re
    from tests.test_v333_auswahl_inaktiv import TEMPLATES
    assert re.search(r"function zugangUnterAn\s*\(", (TEMPLATES / "mahnwesen.html").read_text(encoding="utf-8")) is None  # nur noch im Baustein
