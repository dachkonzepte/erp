"""1.11.56 (Entscheidung des Betriebs 30.11.2026 zu F1–F3 aus 1.11.55): Zugang einer Mahnung per E-Mail.

Eine Mahnung per E-Mail ist hinausgegangen (Mahnstufe erreicht), wenn unter An stand: eine Adresse des Kunden -- Feld „E-Mail“ ODER „E-Mail 2“ --, oder
die Adresse eines empfangsbevollmächtigten Beteiligten des Projekts (wie bei der nachgetragenen Zustellung: seine Vollmacht wird beim Versand festgehalten,
DispatchAuthorization). CC zählt nie. Sonst zählt die Mail ab „Empfang bestätigt“ -- am bestätigten Tag (app/email_dispatch.py::zugang_am()). Eine
nachgetragene Zustellung bleibt, wie sie war. Die Prüfabfrage (scripts/pruefabfrage_mahnungen_an_kunden.sql) zählt dazu die Mails aus 1.11.55, deren
Vermerk nach der neuen Regel anders lauten würde.
"""

from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import func, select

from app import project_participants as participants_module
from app.berlin_time import berlin_today
from app.dunning_charges import default_start_proposal
from app.email_dispatch import (adresse_unter_an, adressen_der_felder, document_reached_on, mails_an_andere_adresse, parse_recipients,
                                record_dispatch_outcome, record_manual_delivery, zugang_am)
from app.invoices import invoice_customer
from app.models import Contact, Customer, DispatchAuthorization, EmailDispatch
from app.portal_freigaben import kandidaten
from app.project_participants import add_participant, role_label, store_power_of_attorney
from app.reminders import compute_reminder_status, reached_map, reminder_to_dict, reminders_to_dicts
from app.routers.email_dispatches import router as dispatch_router
from app.routers.reminders import router as reminders_router
from tests.befund_vor_echtbetrieb import pg_sitzung
from tests.test_v153_mahnwesen import db_session
from tests.test_v845_mahnung_an_kunden import ANDERE, KUNDE, _abfragen, _mahnung, _postausgang, _senden

ZWEITE = "zweite@example.com"
HV = "verwaltung@hv-muster.example"
PDF = b"%PDF-1.4\n% Vollmacht\n%%EOF\n"


def _zweite(db, invoice, adresse=ZWEITE):
    invoice_customer(invoice).email_2 = adresse
    db.commit()


def _beteiligter(db, invoice, *, email=HV, authorized=True, name="Hausverwaltung Muster", role="hausverwaltung", project=None):
    contact = Contact(kind="firma", company_name=name, email=email)
    db.add(contact)
    db.flush()
    return add_participant(db, project or invoice.order.project, contact, role=role, authorized_recipient=authorized)


def _vollmachten(db, dispatch) -> list[DispatchAuthorization]:
    return db.scalars(select(DispatchAuthorization).where(DispatchAuthorization.dispatch_id == dispatch.id)
                      .order_by(DispatchAuthorization.id)).all()


@pytest.fixture
def vollmacht_ordner(tmp_path, monkeypatch):
    monkeypatch.setattr(participants_module, "POWER_OF_ATTORNEY_ROOT", tmp_path / "vollmachten")
    return tmp_path / "vollmachten"


# --- E-Mail 2 (1.11.56-2) -----------------------------------------------------------------------------------------------------

def test_e_mail_2_des_kunden_zaehlt():
    db = db_session()
    invoice, reminder = _mahnung(db)
    _zweite(db, invoice)
    d = _senden(db, reminder, ZWEITE.upper())
    assert d.delivered_to_client is True
    assert reached_map(db, [reminder]) == {reminder.id: berlin_today()}
    assert compute_reminder_status(db, invoice)["current_level"] == 1


def test_e_mail_2_nur_unter_cc_zaehlt_nicht():
    db = db_session()
    invoice, reminder = _mahnung(db)
    _zweite(db, invoice)
    d = _senden(db, reminder, ANDERE, cc=ZWEITE)
    assert d.delivered_to_client is False and reached_map(db, [reminder]) == {}


def test_ein_ungueltiger_teil_laesst_die_uebrigen_adressen_gelten():
    """1.11.55 verwarf ein Feld mit einem ungültigen Teil ganz; seit 1.11.56 zählt jede gültige Adresse des Felds."""
    assert adressen_der_felder(f"{KUNDE}; kaputt", None, f"Zwei <{ZWEITE}>, {KUNDE.upper()}") == [KUNDE, ZWEITE]
    assert adresse_unter_an(f"{ANDERE}; kaputt", [ANDERE]) is True
    assert adresse_unter_an(("kaputt", ZWEITE), [ZWEITE]) is True
    assert adresse_unter_an((None, ""), [KUNDE]) is False


# --- Empfangsbevollmächtigte (1.11.56-3) ----------------------------------------------------------------------------------------

def test_empfangsbevollmaechtigter_unter_an_zaehlt_mit_festgehaltener_vollmacht(vollmacht_ordner):
    db = db_session()
    invoice, reminder = _mahnung(db)
    hv = _beteiligter(db, invoice)
    store_power_of_attorney(db, hv, filename="vollmacht.pdf", data=PDF, user_name="Büro")
    d = _senden(db, reminder, HV.upper())
    assert d.delivered_to_client is False                       # nicht der Kunde ...
    [v] = _vollmachten(db, d)                                    # ... aber seine Vollmacht ist festgehalten
    assert (v.participant_id, v.recipient_email, v.note) == (hv.id, HV.upper(), None)
    assert v.sent_document_id is not None and v.poa_sha256 == hv.poa_sha256
    assert reached_map(db, [reminder]) == {reminder.id: berlin_today()}
    assert mails_an_andere_adresse(db, "mahnung", [reminder.id]) == set()
    assert reminder_to_dict(reminder)["an_andere_adresse"] is False


def test_empfangsbevollmaechtigter_ohne_vollmacht_datei_zaehlt_wie_bei_der_nachgetragenen_zustellung():
    db = db_session()
    invoice, reminder = _mahnung(db, suffix="0001")
    _i2, nachgetragen = _mahnung(db, suffix="0002")
    hv = _beteiligter(db, invoice)
    hv2 = _beteiligter(db, _i2)
    d = _senden(db, reminder, HV)
    [v] = _vollmachten(db, d)
    assert v.note == "Keine Vollmacht hinterlegt." and v.sent_document_id is None
    record_manual_delivery(db, dispatch_key="test-zustellung-0001", document_type="mahnung", document_id=nachgetragen.id,
                           channel="einschreiben", delivered_on=berlin_today(), note="Einschreiben an die Verwaltung",
                           participant_ids=[hv2.id])
    assert set(reached_map(db, [reminder, nachgetragen])) == {reminder.id, nachgetragen.id}
    assert hv.id != hv2.id


def test_empfangsbevollmaechtigter_mit_archiviertem_kontakt_zaehlt_nicht():
    """1.11.56 zählte ihn wie bei der nachgetragenen Zustellung; seit 1.11.58 (Entscheidung 30.11.2026) zählt ein archivierter Beteiligter nicht als
    empfangsbevollmächtigt -- keine Vollmacht festgehalten, kein Zugang (test_v848)."""
    db = db_session()
    invoice, reminder = _mahnung(db)
    hv = _beteiligter(db, invoice)
    hv.contact.archived = True
    db.commit()
    assert _vollmachten(db, _senden(db, reminder, HV)) == []
    assert reached_map(db, [reminder]) == {}


def test_beteiligter_ohne_empfangsvollmacht_zaehlt_nicht():
    db = db_session()
    invoice, reminder = _mahnung(db)
    _beteiligter(db, invoice, authorized=False)
    d = _senden(db, reminder, HV)
    assert _vollmachten(db, d) == [] and reached_map(db, [reminder]) == {}
    assert mails_an_andere_adresse(db, "mahnung", [reminder.id]) == {reminder.id}


def test_empfangsbevollmaechtigter_nur_unter_cc_zaehlt_nicht():
    db = db_session()
    invoice, reminder = _mahnung(db)
    _beteiligter(db, invoice)
    d = _senden(db, reminder, ANDERE, cc=HV)
    assert _vollmachten(db, d) == [] and reached_map(db, [reminder]) == {}


def test_empfangsbevollmaechtigter_eines_anderen_projekts_zaehlt_nicht():
    db = db_session()
    invoice, reminder = _mahnung(db, suffix="0001")
    anderes, _r2 = _mahnung(db, suffix="0002")
    _beteiligter(db, invoice, project=anderes.order.project)
    d = _senden(db, reminder, HV)
    assert _vollmachten(db, d) == [] and reached_map(db, [reminder]) == {}


def test_empfangsbevollmaechtigter_aus_dem_kundenstamm_mit_der_adresse_von_heute():
    """Ein Beteiligter mit Verweis auf einen anderen Kunden: seine Adresse kommt live aus dessen Stammsatz (wie participant_info())."""
    db = db_session()
    invoice, reminder = _mahnung(db)
    verwalter = Customer(name="Verwalter Kunde", last_name="Verwalter Kunde", email="alt@verwalter.example")
    db.add(verwalter)
    db.flush()
    contact = Contact(customer_id=verwalter.id)
    db.add(contact)
    db.flush()
    add_participant(db, invoice.order.project, contact, role="hausverwaltung", authorized_recipient=True)
    verwalter.email = "neu@verwalter.example"
    db.commit()
    assert _vollmachten(db, _senden(db, reminder, "alt@verwalter.example")) == []
    assert [v.recipient_email for v in _vollmachten(db, _senden(db, reminder, "neu@verwalter.example"))] == ["neu@verwalter.example"]
    assert reminder.id in reached_map(db, [reminder])


def test_ohne_festgehaltene_vollmacht_geht_nichts_hinaus():
    """Scheitert das Festhalten der Vollmacht, wird nicht gesendet (wie bei den Briefen der Anzeigen: before_send)."""
    db = db_session()
    invoice, reminder = _mahnung(db)
    _beteiligter(db, invoice)
    with _postausgang() as smtp, patch("app.email_dispatch.freeze_authorization", side_effect=OSError("Platte voll")):
        with pytest.raises(ValueError, match="Nachweise zum Versand"):
            from app.reminders import send_reminder_email
            send_reminder_email(db, reminder, to_email=HV)
    assert not smtp.return_value.__enter__.return_value.send_message.called and not smtp.return_value.send_message.called
    d = db.scalars(select(EmailDispatch).where(EmailDispatch.document_type == "mahnung")).one()
    assert d.status == "fehlgeschlagen" and reached_map(db, [reminder]) == {}


# --- „Empfang bestätigt“ (1.11.56-4) --------------------------------------------------------------------------------------------

def _vor_tagen(db, d, tage):
    """Der Versand liegt tage zurück -- direkt in der Datenbank (ein Protokolleintrag ist über das ORM unveränderlich)."""
    from sqlalchemy import update
    db.execute(update(EmailDispatch).where(EmailDispatch.id == d.id).values(
        created_at=d.created_at - timedelta(days=tage), finished_at=d.finished_at - timedelta(days=tage)).execution_options(synchronize_session=False))
    db.commit()
    db.refresh(d)


def test_empfang_bestaetigt_zaehlt_ab_dem_bestaetigten_tag_auch_fuer_verzugsbeginn_und_portal():
    db = db_session()
    invoice, reminder = _mahnung(db)
    d = _senden(db, reminder, ANDERE)
    _vor_tagen(db, d, 5)
    assert reminder.reminder_number not in (default_start_proposal(db, invoice).get("source_text") or "")
    bestaetigt = berlin_today() - timedelta(days=2)
    record_dispatch_outcome(db, d.id, outcome="empfangen", outcome_on=bestaetigt, note="Rückruf der Buchhaltung")
    assert reached_map(db, [reminder]) == {reminder.id: bestaetigt}
    assert zugang_am(d, _ergebnis(db, d), False) == bestaetigt
    vorschlag = default_start_proposal(db, invoice)
    assert vorschlag["basis"] == "mahnung" and vorschlag["starts_on"] == bestaetigt
    assert ("reminders", reminder.id) in {(k.quelle, k.quelle_id) for k in kandidaten(db, invoice_customer(invoice))[0]}
    status = compute_reminder_status(db, invoice)
    assert status["current_level"] == 1 and status["pending"] is None
    assert reminder_to_dict(reminder)["an_andere_adresse"] is False


def _ergebnis(db, d):
    from app.email_dispatch import dispatch_outcomes
    return dispatch_outcomes(db, [d.id]).get(d.id)


def test_als_unzustellbar_vermerkt_zaehlt_nie():
    db = db_session()
    _invoice, reminder = _mahnung(db)
    d = _senden(db, reminder, KUNDE)
    record_dispatch_outcome(db, d.id, outcome="unzustellbar", outcome_on=berlin_today(), note="Rückläufer: Postfach voll")
    assert reached_map(db, [reminder]) == {}


def test_nachgetragene_zustellung_mit_empfang_bestaetigt_bleibt_wie_sie_war():
    """1.11.55-7 (bestätigt): an einen Beteiligten ohne Empfangsvollmacht nachgetragen zählt nicht -- auch nicht mit „Empfang bestätigt“."""
    db = db_session()
    invoice, reminder = _mahnung(db)
    architekt = _beteiligter(db, invoice, authorized=False, name="Architekturbüro Plan", role="architekt_planer")
    ergebnis = record_manual_delivery(db, dispatch_key="test-zustellung-0002", document_type="mahnung", document_id=reminder.id,
                                      channel="bote", delivered_on=berlin_today(), note="Bote an das Architekturbüro",
                                      participant_ids=[architekt.id])
    assert ergebnis.dispatch.delivered_to_client is False
    record_dispatch_outcome(db, ergebnis.dispatch.id, outcome="empfangen", outcome_on=berlin_today(), note="Quittung")
    assert reached_map(db, [reminder]) == {}


def test_bestand_ohne_vermerk_zaehlt_weiter_wie_bisher():
    db = db_session()
    _invoice, reminder = _mahnung(db, email="ganz.anders@example.com")
    from tests.mahnung import zustellen
    d = zustellen(db, reminder, channel="smtp")
    assert d.delivered_to_client is None
    assert document_reached_on(db, "mahnung", [reminder]) == {reminder.id: berlin_today()}


# --- Rückfrage: was als Zugang zählt, vom Server ------------------------------------------------------------------------------

def test_zugang_adressen_fuer_die_rueckfrage():
    db = db_session()
    invoice, reminder = _mahnung(db)
    _zweite(db, invoice, f"{ZWEITE}; {KUNDE.upper()}")          # doppelt fällt weg
    _beteiligter(db, invoice)
    _beteiligter(db, invoice, authorized=False, email="ohne@vollmacht.example", name="Architekturbüro Plan", role="architekt_planer")
    erwartet = [{"adresse": KUNDE, "wer": "E-Mail des Kunden"}, {"adresse": ZWEITE, "wer": "E-Mail 2 des Kunden"},
                {"adresse": HV, "wer": f"Hausverwaltung Muster ({role_label('hausverwaltung')}), empfangsbevollmächtigt"}]
    assert reminder_to_dict(reminder)["zugang_adressen"] == erwartet
    assert reminders_to_dicts(db, [reminder])[0]["zugang_adressen"] == erwartet


def test_zugang_adressen_nur_an_festgeschriebenen_mahnungen():
    from app.reminders import create_reminder
    from tests.test_v153_mahnwesen import make_sent_overdue_invoice
    db = db_session()
    invoice, reminder = _mahnung(db, suffix="0001")
    entwurf = create_reminder(db, make_sent_overdue_invoice(db, suffix="0002"))
    assert reminder_to_dict(entwurf)["zugang_adressen"] == []
    assert reminder_to_dict(reminder)["zugang_adressen"] == [{"adresse": KUNDE, "wer": "E-Mail des Kunden"}]


def test_router_liefert_zugang_und_haelt_die_vollmacht_fest(threaded_db_session, router_test_client):
    db = threaded_db_session
    invoice, reminder = _mahnung(db)
    _beteiligter(db, invoice)
    client = router_test_client(db, reminders_router, dispatch_router)
    liste = {r["id"]: r for r in client.get("/api/reminders").json()}
    assert [z["adresse"] for z in liste[reminder.id]["zugang_adressen"]] == [KUNDE, HV]
    with _postausgang():
        body = client.post(f"/api/reminders/{reminder.id}/send-email",
                           json={"to_email": HV, "cc_email": None, "dispatch_key": "mahnung-zugang-test-0001"}).json()
    assert body["reached_on"] == berlin_today().isoformat() and body["an_andere_adresse"] is False
    [zeile] = client.get(f"/api/email-dispatches?document_type=mahnung&document_id={reminder.id}").json()["items"]
    assert zeile["delivered_to_client"] is False
    assert [(a["contact_name"], a["recipient_email"]) for a in zeile["authorizations"]] == [("Hausverwaltung Muster", HV)]


# --- Prüfabfrage (angepasst 1.11.56) ------------------------------------------------------------------------------------------

def _vermerkt_aus_1_11_55(db, reminder, an):
    """Eine Mail aus 1.11.55: Vermerk nur nach „E-Mail“, keine Vollmacht festgehalten -- direkt im Protokoll nachgestellt."""
    import uuid
    from datetime import datetime
    row = EmailDispatch(dispatch_key=f"test-{uuid.uuid4()}", message_ref=str(uuid.uuid4()), status="gesendet", channel="graph_oauth2",
                        document_type="mahnung", document_id=reminder.id, document_number=reminder.reminder_number, to_recipients=an,
                        subject="Mahnung", finished_at=datetime.utcnow(), delivered_to_client=False)
    db.add(row)
    db.commit()
    return row


def _bestand(db, reminder, an):
    import uuid
    from datetime import datetime
    row = EmailDispatch(dispatch_key=f"test-{uuid.uuid4()}", message_ref=str(uuid.uuid4()), status="gesendet", channel="smtp",
                        document_type="mahnung", document_id=reminder.id, document_number=reminder.reminder_number, to_recipients=an,
                        subject="Mahnung", finished_at=datetime.utcnow(), delivered_to_client=None)
    db.add(row)
    db.commit()
    return row


def _pruefabfrage(db):
    i1, b_zweite = _mahnung(db, suffix="0001")
    i2, b_hv = _mahnung(db, suffix="0002")
    _i3, b_anders = _mahnung(db, suffix="0003")
    _i4, b_bestaetigt = _mahnung(db, suffix="0004")
    i5, v_zweite = _mahnung(db, suffix="0005")
    i6, v_hv = _mahnung(db, suffix="0006")
    _i7, v_anders = _mahnung(db, suffix="0007")
    _zweite(db, i1)
    _beteiligter(db, i2)
    _zweite(db, i5)
    _beteiligter(db, i6)
    _bestand(db, b_zweite, ZWEITE)                      # Bestand an E-Mail 2: zählt heute -- nicht genannt
    _bestand(db, b_hv, HV)                              # Bestand an einen Empfangsbevollmächtigten -- nicht genannt
    _bestand(db, b_anders, ANDERE)                      # Bestand an eine andere Adresse -- genannt
    d = _bestand(db, b_bestaetigt, ANDERE)              # ... mit „Empfang bestätigt“ -- nicht genannt
    record_dispatch_outcome(db, d.id, outcome="empfangen", outcome_on=berlin_today(), note=None)
    _vermerkt_aus_1_11_55(db, v_zweite, ZWEITE)         # 1.11.55 an E-Mail 2: hätte nach 1.11.56 gezählt -- genannt
    _vermerkt_aus_1_11_55(db, v_hv, HV)                 # 1.11.55 an den Empfangsbevollmächtigten -- genannt
    _vermerkt_aus_1_11_55(db, v_anders, ANDERE)         # 1.11.55 an eine andere Adresse -- bleibt, nicht genannt
    _senden(db, v_anders, HV)                           # 1.11.56, dort kein Empfangsbevollmächtigter: gezählt (nicht zu unterscheiden), nicht genannt
    bestand, bestand_liste, vermerkt, vermerkt_liste = _abfragen(db)
    assert bestand == [(4, 1)]
    assert [z[:2] for z in bestand_liste] == [(b_anders.reminder_number, 1)]
    assert vermerkt == [(4, 2)]
    assert [z[:2] for z in vermerkt_liste] == [(v_zweite.reminder_number, 1), (v_hv.reminder_number, 1)]
    # Der Vermerk aus 1.11.55 bleibt: die Mail an E-Mail 2 zählt nicht -- nur die Prüfabfrage nennt sie.
    assert v_zweite.id not in reached_map(db, [v_zweite])
    assert db.scalar(select(func.count()).select_from(DispatchAuthorization)) == 0


def test_pruefabfrage_bestand_und_vermerk_aus_1_11_55():
    _pruefabfrage(db_session())


def test_postgresql_zugang_und_pruefabfrage(vollmacht_ordner):
    with pg_sitzung("n3_pruefabfrage") as db:
        _pruefabfrage(db)
    with pg_sitzung("n3_zugang") as db:
        i1, an_zweite = _mahnung(db, suffix="0001")
        i2, an_hv = _mahnung(db, suffix="0002")
        _i3, bestaetigt = _mahnung(db, suffix="0003")
        _zweite(db, i1)
        hv = _beteiligter(db, i2)
        store_power_of_attorney(db, hv, filename="vollmacht.pdf", data=PDF, user_name="Büro")
        _senden(db, an_zweite, ZWEITE)
        [v] = _vollmachten(db, _senden(db, an_hv, HV))
        assert v.sent_document_id is not None
        d = _senden(db, bestaetigt, ANDERE)
        _vor_tagen(db, d, 3)
        assert reached_map(db, [an_zweite, an_hv, bestaetigt]) == {an_zweite.id: berlin_today(), an_hv.id: berlin_today()}
        tag = berlin_today() - timedelta(days=1)
        record_dispatch_outcome(db, d.id, outcome="empfangen", outcome_on=tag, note=None)
        assert reached_map(db, [bestaetigt]) == {bestaetigt.id: tag}
        assert mails_an_andere_adresse(db, "mahnung", [an_zweite.id, an_hv.id, bestaetigt.id]) == {bestaetigt.id}


# --- Oberfläche -------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("zugang, an, erwartet", [
    ([KUNDE, ZWEITE], ZWEITE, True),
    ([KUNDE, ZWEITE], f"{ANDERE}; Zwei <{ZWEITE.upper()}>", True),
    ([KUNDE, HV], HV, True),
    ([KUNDE, ZWEITE], ANDERE, False),
    ([], KUNDE, False),
    ([f"{KUNDE}; {ZWEITE}"], ZWEITE, True),
])
def test_rueckfrage_im_mahnwesen_mit_der_liste_wie_der_server(zugang, an, erwartet):
    import json

    from tests.node_lauf import NODE, node_ausfuehren
    from tests.test_v333_auswahl_inaktiv import js_funktion

    if NODE is None:
        pytest.skip("node fehlt")
    funktion = js_funktion("_email_dispatch.html", "zugangUnterAn")  # seit 1.11.57 im Baustein (1.11.56 in mahnwesen.html)
    assert node_ausfuehren(funktion + f"\nconsole.log(JSON.stringify(zugangUnterAn({json.dumps(an)},{json.dumps(zugang)})));") is erwartet
    assert adresse_unter_an(tuple(zugang), parse_recipients(an, label="An")) is erwartet


def test_seiten_nennen_e_mail_2_vollmacht_und_empfang_bestaetigt():
    """Der Aufbau (geprüft im Klicktest klicktest_mahnung_an_kunden): Rückfrage mit der Liste vom Server, Versandverlauf mit Vollmacht und bestätigtem
    Empfang, nach „Empfang bestätigt“ die Liste neu."""
    from tests.test_v333_auswahl_inaktiv import js_funktion

    senden = js_funktion("mahnwesen.html", "sendReminderEmail")
    assert "zugang_adressen" in senden and "z.wer" in senden
    zeile = js_funktion("_email_dispatch.html", "_dhRow")
    assert "!(d.authorizations || []).length" in zeile and "d.outcome.outcome === 'empfangen'" in zeile
    assert "nachVersandergebnis(id)" in js_funktion("mahnwesen.html", "toggleReminderHistory")
    assert "await reload()" in js_funktion("mahnwesen.html", "nachVersandergebnis")
    assert "Empfang bestätigt" in js_funktion("invoice_detail.html", "reminderReachText")
