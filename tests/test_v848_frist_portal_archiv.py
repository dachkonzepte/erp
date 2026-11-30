"""1.11.58 (Entscheidungen des Betriebs vom 30.11.2026 zu F1, F2 aus 1.11.57 und zu archivierten Beteiligten).

F1: die nächste Mahnstufe wird frühestens fällig, wenn ab dem Zugang der Mahnung die volle Frist abgelaufen ist (app/reminders.py::frist_ab_zugang());
    das gedruckte Fristende der Mahnung bleibt.
F2: die automatische Freigabe im Kundenportal für Angebot, Auftragsbestätigung und Vertrag folgt derselben Zugangsregel wie Mahnung und Rechnung
    (NUR_AN_DEN_KUNDEN, app/portal_freigaben.py::_an_den_kunden()); eine Mail ohne Vermerk (vor 1.11.58) bleibt, wie sie war.
Archiv: ein archivierter Beteiligter zählt nicht als empfangsbevollmächtigt -- per E-Mail und bei der nachgetragenen Zustellung, Stand beim Versand bzw.
    Nachtragen; ein späteres Archivieren ändert keinen festgehaltenen Zugang. Prüfabfrage scripts/pruefabfrage_archivierte_bevollmaechtigte.sql.
"""

import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text, update

from app.berlin_time import berlin_today
from app.email_dispatch import NUR_AN_DEN_KUNDEN, Zugangsadressen, record_dispatch_outcome, record_manual_delivery, zugang_adressen
from app.invoices import InvoiceBlocked, invoice_customer
from app.models import Contact, DispatchAuthorization, EmailDispatch, OrderContract, Quote
from app.orders import send_order_email
from app.portal_freigaben import kandidaten
from app.projects import send_quote_email
from app.reminders import compute_reminder_status, create_block_reason, create_reminder, reached_map, reminder_to_dict
from tests.befund_vor_echtbetrieb import pg_sitzung
from tests.mahnung import frist_ablaufen, zustellen
from tests.test_v153_mahnwesen import db_session
from tests.test_v845_mahnung_an_kunden import ANDERE, KUNDE, _mahnung, _postausgang, _senden
from tests.test_v846_zugang_per_mail import HV, ZWEITE, _beteiligter, _vollmachten, _vor_tagen

PRUEFABFRAGE = Path(__file__).resolve().parents[1] / "scripts" / "pruefabfrage_archivierte_bevollmaechtigte.sql"


def _de(tag):
    return tag.strftime("%d.%m.%Y")


# --- F1: Frist ab dem Zugang -------------------------------------------------------------------------------------------------

def _abgelaufen(db, suffix="0001"):
    """1. Mahnung, Mahndatum vor 17 Tagen, Frist 7 Tage bis vor 10 Tagen (gedruckt), noch nicht zugegangen."""
    invoice, reminder = _mahnung(db, suffix=suffix)
    frist_ablaufen(db, reminder, tage_her=10, frist=7)
    return invoice, reminder


def test_zugang_am_mahndatum_naechste_stufe_wie_bisher():
    db = db_session()
    invoice, reminder = _abgelaufen(db)
    zustellen(db, reminder, on=reminder.reminder_date)
    status = compute_reminder_status(db, invoice)
    assert status["next_due_on"] == reminder.new_due_date + timedelta(days=1) and status["is_due_now"] is True
    assert create_block_reason(db, invoice) is None


def test_spaeter_zugang_volle_frist_ab_dem_zugang_das_gedruckte_ende_bleibt():
    db = db_session()
    invoice, reminder = _abgelaufen(db)
    gedruckt, heute = reminder.new_due_date, berlin_today()
    zustellen(db, reminder, on=heute - timedelta(days=5))
    status = compute_reminder_status(db, invoice)
    assert status["next_due_on"] == heute + timedelta(days=3) and status["is_due_now"] is False
    grund = create_block_reason(db, invoice)
    assert grund.endswith(f"{reminder.reminder_number} endet laut Mahnung am {_de(gedruckt)}, ab dem Zugang am {_de(heute - timedelta(days=5))} "
                          f"läuft die volle Frist von 7 Tagen bis zum {_de(heute + timedelta(days=2))}."), grund
    assert f"erst ab dem {_de(heute + timedelta(days=3))} möglich" in grund
    with pytest.raises(InvoiceBlocked):
        create_reminder(db, invoice)
    db.refresh(reminder)
    assert reminder.new_due_date == gedruckt and reminder_to_dict(reminder)["new_due_date"] == gedruckt


def test_mail_nach_dem_mahndatum_frist_ab_dem_versand():
    """Festgeschrieben vor 17 Tagen, heute per E-Mail an den Kunden: die nächste Stufe erst nach sieben Tagen ab heute."""
    db = db_session()
    invoice, reminder = _abgelaufen(db)
    _senden(db, reminder, KUNDE)
    assert compute_reminder_status(db, invoice)["next_due_on"] == berlin_today() + timedelta(days=8)


def test_empfang_bestaetigt_frist_ab_dem_bestaetigten_tag():
    db = db_session()
    invoice, reminder = _abgelaufen(db)
    d = _senden(db, reminder, ANDERE)
    _vor_tagen(db, d, 9)
    tag = berlin_today() - timedelta(days=4)
    record_dispatch_outcome(db, d.id, outcome="empfangen", outcome_on=tag, note=None)
    assert compute_reminder_status(db, invoice)["next_due_on"] == tag + timedelta(days=8)


# --- F2: Freigabe im Kundenportal --------------------------------------------------------------------------------------------

def _vorgang(db, suffix="0001"):
    """Kunde (E-Mail, E-Mail 2), Auftrag mit Kunde, sein Quell-Angebot (beauftragt, versendbar)."""
    invoice, _reminder = _mahnung(db, suffix=suffix)
    kunde = invoice_customer(invoice)
    kunde.email_2 = ZWEITE
    order = invoice.order
    order.customer_id = kunde.id
    db.commit()
    return kunde, order, db.get(Quote, order.source_quote_id)


def _portal(db, kunde):
    liste, vorschlaege, _j = kandidaten(db, kunde)
    return {k.regel for k in liste}, {v["art"] for v in vorschlaege}


def _angebot(db, quote, an):
    with _postausgang():
        send_quote_email(db, quote, to_email=an)
    return db.scalars(select(EmailDispatch).where(EmailDispatch.document_type == "angebot").order_by(EmailDispatch.id.desc())).first()


def test_an_den_kunden_gebundene_arten_und_ihre_adressen():
    db = db_session()
    kunde, order, quote = _vorgang(db)
    contract = OrderContract(order_id=order.id)
    db.add(contract)
    db.commit()
    erwartet = Zugangsadressen(kunde=(KUNDE, ZWEITE), project_id=order.project_id)
    assert NUR_AN_DEN_KUNDEN["angebot"](db, quote.id) == erwartet
    assert NUR_AN_DEN_KUNDEN["auftrag"](db, order.id) == erwartet
    assert NUR_AN_DEN_KUNDEN["vertrag"](db, contract.id) == erwartet


def test_angebot_an_e_mail_2_wird_im_portal_freigegeben():
    db = db_session()
    kunde, _order, quote = _vorgang(db)
    d = _angebot(db, quote, ZWEITE)
    assert d.delivered_to_client is True and "angebot" in _portal(db, kunde)[0]


def test_auftrag_an_empfangsbevollmaechtigten_wird_im_portal_freigegeben():
    db = db_session()
    kunde, order, _quote = _vorgang(db)
    hv = _beteiligter(db, order.invoices[0])
    with _postausgang():
        send_order_email(db, order, to_email=HV)
    d = db.scalars(select(EmailDispatch).where(EmailDispatch.document_type == "auftrag")).one()
    assert d.delivered_to_client is False and [v.participant_id for v in _vollmachten(db, d)] == [hv.id]
    assert "auftrag" in _portal(db, kunde)[0]


def test_angebot_an_andere_adresse_vorschlag_bis_empfang_bestaetigt():
    db = db_session()
    kunde, _order, quote = _vorgang(db)
    d = _angebot(db, quote, ANDERE)
    assert _portal(db, kunde) == (set(), {"angebot"})
    record_dispatch_outcome(db, d.id, outcome="empfangen", outcome_on=berlin_today(), note="Rückruf")
    assert "angebot" in _portal(db, kunde)[0]


def test_angebot_bestand_ohne_vermerk_wie_bisher():
    """Eine Mail von vor 1.11.58 trägt keinen Vermerk: sie zählt im Portal wie bisher nur mit der Adresse aus „E-Mail“ von heute unter An."""
    db = db_session()
    kunde, _order, quote = _vorgang(db)
    d = _angebot(db, quote, ZWEITE)
    db.execute(update(EmailDispatch).where(EmailDispatch.id == d.id).values(delivered_to_client=None).execution_options(synchronize_session=False))
    db.commit()
    assert _portal(db, kunde) == (set(), {"angebot"})              # E-Mail 2 zählte bis 1.11.57 nicht
    d2 = _angebot(db, quote, KUNDE)
    db.execute(update(EmailDispatch).where(EmailDispatch.id == d2.id).values(delivered_to_client=None).execution_options(synchronize_session=False))
    db.commit()
    assert "angebot" in _portal(db, kunde)[0]


@pytest.mark.parametrize("bevollmaechtigt, freigegeben", [(True, True), (False, False)])
def test_angebot_nachgetragen_an_beteiligten(bevollmaechtigt, freigegeben):
    """Nachgetragen an einen Empfangsbevollmächtigten zählt jetzt wie bei Mahnung und Rechnung (bis 1.11.57 im Portal nur an den Auftraggeber)."""
    db = db_session()
    kunde, order, quote = _vorgang(db)
    p = _beteiligter(db, order.invoices[0], authorized=bevollmaechtigt)
    record_manual_delivery(db, dispatch_key=f"test-zustellung-{uuid.uuid4().hex[:8]}", document_type="angebot", document_id=quote.id,
                           channel="persoenlich", delivered_on=berlin_today(), note="Übergeben", participant_ids=[p.id])
    assert ("angebot" in _portal(db, kunde)[0]) is freigegeben


# --- Archivierte Beteiligte ---------------------------------------------------------------------------------------------------

def _archivieren(db, participant):
    participant.contact.archived = True
    participant.contact.archived_at = datetime.utcnow()
    db.commit()


def test_archivierter_bevollmaechtigter_nachgetragen_zaehlt_nicht():
    """Bis 1.11.57 hielt die nachgetragene Zustellung auch die Vollmacht eines archivierten Beteiligten fest (Regel aus 1.8.41)."""
    db = db_session()
    invoice, reminder = _mahnung(db)
    hv = _beteiligter(db, invoice)
    _archivieren(db, hv)
    ergebnis = record_manual_delivery(db, dispatch_key="test-zustellung-arch-1", document_type="mahnung", document_id=reminder.id,
                                      channel="bote", delivered_on=berlin_today(), note="Bote an die Verwaltung", participant_ids=[hv.id])
    assert _vollmachten(db, ergebnis.dispatch) == [] and reached_map(db, [reminder]) == {}


def test_spaeter_archiviert_aendert_keinen_zugang():
    db = db_session()
    i1, per_mail = _mahnung(db, suffix="0001")
    i2, nachgetragen = _mahnung(db, suffix="0002")
    hv1, hv2 = _beteiligter(db, i1), _beteiligter(db, i2)
    _senden(db, per_mail, HV)
    record_manual_delivery(db, dispatch_key="test-zustellung-arch-2", document_type="mahnung", document_id=nachgetragen.id,
                           channel="bote", delivered_on=berlin_today(), note="Bote", participant_ids=[hv2.id])
    _archivieren(db, hv1)
    _archivieren(db, hv2)
    assert set(reached_map(db, [per_mail, nachgetragen])) == {per_mail.id, nachgetragen.id}


def test_rueckfrage_nennt_keinen_archivierten():
    db = db_session()
    invoice, reminder = _mahnung(db)
    _archivieren(db, _beteiligter(db, invoice))
    assert reminder_to_dict(reminder)["zugang_adressen"] == [{"adresse": KUNDE, "wer": "E-Mail des Kunden"}]


def test_briefe_halten_keine_vollmacht_eines_archivierten_fest():
    from app.notice_letters import _authorized_snapshot

    db = db_session()
    invoice, _reminder = _mahnung(db)
    aktiv = _beteiligter(db, invoice)
    alt = _beteiligter(db, invoice, email="alt@hv-alt.example", name="Hausverwaltung Alt")
    _archivieren(db, alt)
    d = EmailDispatch(dispatch_key=f"test-{uuid.uuid4()}", message_ref=str(uuid.uuid4()), status="in_arbeit", channel="smtp",
                      document_type="behinderungsanzeige", document_id=1, document_number="AUF-1 · Fassung 1",
                      to_recipients=KUNDE, cc_recipients=f"{HV}, alt@hv-alt.example", subject="Behinderungsanzeige", created_at=datetime.utcnow(),
                      created_by_name="Büro")
    db.add(d)
    db.flush()
    _authorized_snapshot(db, d, kind="behinderungsanzeige", checklist_id=1, project_id=invoice.order.project_id, user_id=None, user_name="Büro")
    assert [v.participant_id for v in _vollmachten(db, d)] == [aktiv.id]


def test_zustellung_nachtragen_nennt_archivierte_nicht_bevollmaechtigt():
    from tests.test_v333_auswahl_inaktiv import js_funktion

    assert "p.authorized && p.archived ? 'archiviert – zählt nicht als empfangsbevollmächtigt'" in js_funktion("_email_dispatch.html", "loadDeliveryRecipients")


# --- Prüfabfrage --------------------------------------------------------------------------------------------------------------

def _abfragen(db) -> list[list[tuple]]:
    roh = "\n".join(z for z in PRUEFABFRAGE.read_text(encoding="utf-8").splitlines() if not z.lstrip().startswith("--"))
    return [[tuple(z) for z in db.execute(text(s)).all()] for s in roh.split(";") if s.strip()]


def _vorher_archiviert(db, participant, dispatch):
    """Bestand von vor 1.11.58: der Kontakt war beim Versand schon archiviert (heute hielte der Versand keine Vollmacht mehr fest)."""
    participant.contact.archived = True
    participant.contact.archived_at = dispatch.created_at - timedelta(days=1)
    db.commit()


def _pruefabfrage(db):
    i1, nur_sie = _mahnung(db, suffix="0001")
    i2, bestaetigt = _mahnung(db, suffix="0002")
    i3, spaeter = _mahnung(db, suffix="0003")
    hv1, hv2, hv3 = _beteiligter(db, i1), _beteiligter(db, i2), _beteiligter(db, i3)
    d1 = _senden(db, nur_sie, HV)                 # nur durch die Vollmacht zugegangen -- genannt
    d2 = _senden(db, bestaetigt, HV)              # mit „Empfang bestätigt“ -- gezählt, nicht genannt
    record_dispatch_outcome(db, d2.id, outcome="empfangen", outcome_on=berlin_today(), note=None)
    _senden(db, spaeter, HV)                      # erst danach archiviert -- nicht gezählt
    _vorher_archiviert(db, hv1, d1)
    _vorher_archiviert(db, hv2, d2)
    _archivieren(db, hv3)
    zahlen, liste = _abfragen(db)
    assert zahlen == [(2, 1)]
    assert [z[:3] for z in liste] == [("mahnung", nur_sie.reminder_number, "smtp")]
    assert reached_map(db, [nur_sie]) == {nur_sie.id: berlin_today()}   # die festgehaltene Vollmacht bleibt -- nur gezählt
    assert db.scalar(select(DispatchAuthorization.id).where(DispatchAuthorization.dispatch_id == d1.id)) is not None


def test_pruefabfrage_archivierte_bevollmaechtigte():
    _pruefabfrage(db_session())


def test_postgresql_pruefabfrage_und_portal():
    with pg_sitzung("n5_pruefabfrage") as db:
        _pruefabfrage(db)
    with pg_sitzung("n5_leer") as db:
        assert _abfragen(db) == [[(0, 0)], []]
    with pg_sitzung("n5_portal") as db:
        kunde, _order, quote = _vorgang(db)
        d = _angebot(db, quote, ANDERE)
        assert _portal(db, kunde) == (set(), {"angebot"})
        record_dispatch_outcome(db, d.id, outcome="empfangen", outcome_on=berlin_today(), note=None)
        assert "angebot" in _portal(db, kunde)[0]


def test_rueckfrage_nennt_archivierte_ueber_den_server_nicht():
    """zugang_adressen() direkt: ein archivierter Empfangsbevollmächtigter fehlt."""
    db = db_session()
    invoice, _reminder = _mahnung(db)
    aktiv = _beteiligter(db, invoice)
    _archivieren(db, _beteiligter(db, invoice, email="alt@hv-alt.example", name="Hausverwaltung Alt"))
    assert [z["adresse"] for z in zugang_adressen(db, Zugangsadressen(kunde=(KUNDE,), project_id=invoice.order.project_id))] == [KUNDE, HV]
    assert aktiv.contact.archived is False
    assert db.scalar(select(Contact.id).where(Contact.email == "alt@hv-alt.example", Contact.archived.is_(True))) is not None
