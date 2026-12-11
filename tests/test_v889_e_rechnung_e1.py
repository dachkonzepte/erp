"""E-Rechnung, Stufe E1 (seit 1.12.0): Stammdaten und Schnappschuss.

Befund vom 11.12.2026 (Archiv der Berichte, befund_e_rechnung_b8799ddd.txt), Antworten des Betriebs B1–B12. Geprüft:
- Kunde: „umsatzsteuerlich“ (ungeklärt ab Werk), USt-IdNr und Leitweg-ID geprüft und normalisiert; der Vorschlag gilt erst nach einem Klick.
- Auftrag: „Leistung für das Unternehmen des Kunden“ (leer = wie der Kunde) und die Anschrift einzeln, gleich mit dem Text.
- Pflicht: Unternehmer mit Sitz in Deutschland -> Pflicht, kein Unternehmer oder Ausland -> keine, sonst ungeklärt.
- Rechnung: friert beim Festschreiben Anschrift, Pflicht mit Grund, USt-IdNr und Leitweg-ID ein; der Storno die Anschrift der stornierten Rechnung.
- Steuerschlüssel mit Kategorie (S nur über 0 %), Codes der Einheiten, Prüfliste der Rechnung (nur Hinweis).
- Migration 0e20e19f780d auf einem Bestand (Anschrift nur, wo der Text passt; Kategorien; Codes), unter PostgreSQL samt downgrade.
"""

from __future__ import annotations

import importlib.util
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from app import e_rechnung as er
from app.invoices import create_schlussrechnung, create_storno_draft
from app.models import Customer, CustomerProfile, EinheitCode, GeneralSettings, Invoice, Order, OrderItem, TaxKey
from app.orders import customer_snapshot, order_to_dict
from app.routers import customers as customers_router
from app.routers import e_rechnung as e_router
from app.routers import orders as orders_router
from app.routers import tax_keys as tax_router
from tests.leistungszeitraum import festschreiben
from tests.test_v133_invoices import make_order_with_item

ROOT = Path(__file__).resolve().parent.parent
MIGRATION_DATEI = next((ROOT / "alembic" / "versions").glob("0e20e19f780d_*.py"))


# --- Regeln ohne Datenbank -------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, code", [
    ("Deutschland", "DE"), ("deutschland", "DE"), (" Deutschland ", "DE"), ("DE", "DE"), ("de", "DE"), ("Österreich", "AT"),
    ("Großbritannien", "GB"), ("Niederlande", "NL"), ("", None), (None, None), ("Atlantis", None), ("XX", None),
])
def test_laendercode(text, code):
    assert er.laendercode(text) == code


@pytest.mark.parametrize("eingabe, erwartet", [
    ("DE123456789", "DE123456789"), ("de 123 456 789", "DE123456789"), ("DE.123.456.789", "DE123456789"), ("ATU12345678", "ATU12345678"),
    ("NL123456789B01", "NL123456789B01"), ("", None), ("   ", None), (None, None),
])
def test_ust_id_normal(eingabe, erwartet):
    assert er.ust_id_normal(eingabe) == erwartet


@pytest.mark.parametrize("eingabe", ["DE12345678", "DE1234567890", "D123456789", "123456789", "DEABCDEFGHI", "DE-123456789"])
def test_ust_id_abgelehnt(eingabe):
    with pytest.raises(ValueError, match="USt-IdNr"):
        er.ust_id_normal(eingabe)


@pytest.mark.parametrize("eingabe, erwartet", [
    ("04011000-1234512345-06", "04011000-1234512345-06"),     # Beispiel der Formatspezifikation Leitweg-ID
    ("991-33333TEST-33", "991-33333TEST-33"),                 # Leitweg-ID für Tests (XRechnung)
    ("991-33333test-33", "991-33333TEST-33"),
    (" 04011000-1234512345-06 ", "04011000-1234512345-06"),
    ("", None), (None, None),
])
def test_leitweg_normal(eingabe, erwartet):
    assert er.leitweg_normal(eingabe) == erwartet


@pytest.mark.parametrize("eingabe, meldung", [
    ("04011000-1234512345-07", "Prüfziffer"), ("991-33333TEST-34", "Prüfziffer"), ("04011000_1234512345_06", "Leitweg-ID"),
    ("1-06", "Leitweg-ID"), ("04011000-1234512345", "Leitweg-ID"), ("0401100012345678901234-06", "Leitweg-ID"),
])
def test_leitweg_abgelehnt(eingabe, meldung):
    with pytest.raises(ValueError, match=meldung):
        er.leitweg_normal(eingabe)


@pytest.mark.parametrize("kategorie, satz, passt", [
    ("S", Decimal("19"), True), ("S", Decimal("7"), True), ("S", Decimal("0"), False), ("AE", Decimal("0"), True), ("AE", Decimal("19"), False),
    ("Z", Decimal("0"), True), ("E", Decimal("0"), True), ("O", Decimal("0"), True), ("Q", Decimal("0"), False), (None, Decimal("19"), True),
])
def test_kategorie_zum_satz(kategorie, satz, passt):
    assert (er.kategorie_grund(kategorie, satz) is None) is passt


@pytest.mark.parametrize("eingabe, erwartet", [("h87", "H87"), (" MTK ", "MTK"), ("LS", "LS"), ("", None), (None, None)])
def test_einheit_code(eingabe, erwartet):
    assert er.einheit_code_normal(eingabe) == erwartet


@pytest.mark.parametrize("eingabe", ["H", "H876", "H-7", "mtk2"])
def test_einheit_code_abgelehnt(eingabe):
    with pytest.raises(ValueError):
        er.einheit_code_normal(eingabe)


def _kunde(status=er.UST_UNGEKLAERT, *, land="Deutschland", verbraucher=True, kategorie="Privatkunde"):
    k = Customer(name="K", last_name="K", country=land, is_consumer=verbraucher, ust_status=status)
    k.profile = CustomerProfile(customer_number="K-1", category=kategorie)
    return k


@pytest.mark.parametrize("verbraucher, kategorie, erwartet", [
    (True, "Privatkunde", er.UST_KEIN_UNTERNEHMER), (False, "Privatkunde", er.UST_UNTERNEHMER), (True, "Gewerbekunde", er.UST_UNTERNEHMER),
    (True, "Hausverwaltung", er.UST_UNTERNEHMER), (True, "WEG", er.UST_UNTERNEHMER), (True, "Öffentlicher Auftraggeber", er.UST_UNTERNEHMER),
    (True, "Sonstige", er.UST_KEIN_UNTERNEHMER),
])
def test_vorschlag(verbraucher, kategorie, erwartet):
    assert er.vorschlag(_kunde(verbraucher=verbraucher, kategorie=kategorie)) == erwartet


@pytest.mark.parametrize("fuer, status, land, erwartet", [
    (None, er.UST_UNTERNEHMER, "Deutschland", er.PFLICHT),
    (None, er.UST_KEIN_UNTERNEHMER, "Deutschland", er.KEINE_PFLICHT),
    (None, er.UST_UNGEKLAERT, "Deutschland", er.PFLICHT_UNGEKLAERT),
    (None, None, "Deutschland", er.PFLICHT_UNGEKLAERT),              # vor dem ersten Flush (nur server_default)
    (True, er.UST_UNGEKLAERT, "Deutschland", er.PFLICHT),            # der Auftrag entscheidet
    (True, er.UST_KEIN_UNTERNEHMER, "Deutschland", er.PFLICHT),
    (False, er.UST_UNTERNEHMER, "Deutschland", er.KEINE_PFLICHT),    # das private Dach eines Unternehmers
    (None, er.UST_UNTERNEHMER, "Österreich", er.KEINE_PFLICHT),      # Sitz im Ausland
    (None, er.UST_UNTERNEHMER, "Atlantis", er.PFLICHT_UNGEKLAERT),   # Land ohne Code
    (True, er.UST_UNTERNEHMER, "", er.PFLICHT_UNGEKLAERT),
])
def test_pflicht(fuer, status, land, erwartet):
    stand = er.pflicht(Order(fuer_unternehmen=fuer), _kunde(status, land=land))
    assert stand.wert == erwartet and stand.grund


# --- Kunde über die Schnittstelle ------------------------------------------------------------------------------------------------------------

def _neu(client, **werte):
    return client.post("/api/customers", json={"last_name": "Muster GmbH", **werte})


def test_kunde_anlegen_und_aendern(threaded_db_session, router_test_client):
    client = router_test_client(threaded_db_session, customers_router.router)
    r = _neu(client)
    assert r.status_code == 200 and r.json()["ust_status"] == "ungeklaert" and r.json()["ust_id"] is None
    kid = r.json()["id"]
    r = client.put(f"/api/customers/{kid}", json={"ust_status": "unternehmer", "ust_id": "de 123 456 789", "leitweg_id": "991-33333test-33"})
    assert r.status_code == 200, r.text
    assert (r.json()["ust_status"], r.json()["ust_id"], r.json()["leitweg_id"]) == ("unternehmer", "DE123456789", "991-33333TEST-33")
    # Teil-Update: weggelassen bleibt, ausdrücklich leer leert -- außer dem Status (Pflicht)
    r = client.put(f"/api/customers/{kid}", json={"notes": "x"})
    assert r.json()["ust_status"] == "unternehmer" and r.json()["ust_id"] == "DE123456789"
    assert client.put(f"/api/customers/{kid}", json={"ust_status": None}).status_code == 422
    r = client.put(f"/api/customers/{kid}", json={"ust_id": "", "leitweg_id": None})
    assert (r.json()["ust_id"], r.json()["leitweg_id"]) == (None, None)


@pytest.mark.parametrize("werte, feld", [
    ({"ust_status": "privat"}, "Umsatzsteuerlich"), ({"ust_id": "DE12345"}, "USt-IdNr"), ({"leitweg_id": "991-33333TEST-34"}, "Prüfziffer"),
    ({"ust_id": "D" * 21}, ""), ({"leitweg_id": "1" * 51}, ""),
])
def test_kunde_falsche_angaben_422(threaded_db_session, router_test_client, werte, feld):
    client = router_test_client(threaded_db_session, customers_router.router)
    r = _neu(client, **werte)
    assert r.status_code == 422 and feld in r.text
    assert threaded_db_session.query(Customer).count() == 0


# --- Auftrag ---------------------------------------------------------------------------------------------------------------------------------

def _auftrag(db, *, status=er.UST_UNTERNEHMER, ust_id="DE123456789", leitweg=None, einheit="m²"):
    order, _ = make_order_with_item(db)
    kunde = db.get(Customer, order.customer_id)
    kunde.street, kunde.postal_code, kunde.city, kunde.country = "Dachweg 1", "52531", "Übach", "Deutschland"
    kunde.ust_status, kunde.ust_id, kunde.leitweg_id = status, ust_id, leitweg
    for key, value in customer_snapshot(kunde).items():
        setattr(order, key, value)
    if einheit != "m²":
        db.query(OrderItem).filter(OrderItem.order_id == order.id).update({"unit": einheit})
    db.commit()
    return order


def test_schnappschuss_einzeln_gleich_dem_text(db_session):
    kunde = Customer(name="K", last_name="K", street="Dachweg 1", postal_code="52531", city="Übach", country="Deutschland")
    s = customer_snapshot(kunde)
    assert s["customer_address"] == "Dachweg 1, 52531 Übach"
    assert (s["customer_street"], s["customer_postal_code"], s["customer_city"], s["customer_country"]) == ("Dachweg 1", "52531", "Übach", "Deutschland")


def test_auftrag_fuer_unternehmen(threaded_db_session, router_test_client):
    db = threaded_db_session
    order = _auftrag(db, status=er.UST_KEIN_UNTERNEHMER)
    client = router_test_client(db, orders_router.router)
    r = client.get(f"/api/orders/{order.id}")
    assert r.json()["fuer_unternehmen"] is None and r.json()["kunde_ust_status"] == "kein_unternehmer"
    assert r.json()["e_rechnung"]["wert"] == "keine_pflicht"
    r = client.put(f"/api/orders/{order.id}", json={"fuer_unternehmen": True})
    assert r.status_code == 200, r.text
    assert r.json()["fuer_unternehmen"] is True and r.json()["e_rechnung"]["wert"] == "pflicht"
    r = client.put(f"/api/orders/{order.id}", json={"title": "Neu"})  # weggelassen bleibt
    assert r.json()["fuer_unternehmen"] is True
    r = client.put(f"/api/orders/{order.id}", json={"fuer_unternehmen": None})  # zurück auf „wie der Kunde“
    assert r.json()["fuer_unternehmen"] is None and r.json()["e_rechnung"]["wert"] == "keine_pflicht"


# --- Rechnung --------------------------------------------------------------------------------------------------------------------------------

def test_festschreiben_friert_ein_storno_spiegelt(db_session):
    order = _auftrag(db_session, leitweg="991-33333TEST-33")
    rechnung = festschreiben(db_session, create_schlussrechnung(db_session, order))
    assert (rechnung.customer_street, rechnung.customer_postal_code, rechnung.customer_city, rechnung.customer_country) == \
        ("Dachweg 1", "52531", "Übach", "Deutschland")
    assert (rechnung.e_rechnung, rechnung.kunde_ust_id, rechnung.kunde_leitweg_id) == ("pflicht", "DE123456789", "991-33333TEST-33")
    assert rechnung.e_rechnung_grund == "Kunde: Unternehmer."
    # Danach ändert sich am Kunden etwas -- die Rechnung bleibt
    kunde = db_session.get(Customer, order.customer_id)
    kunde.ust_status, kunde.ust_id, kunde.street = er.UST_KEIN_UNTERNEHMER, None, "Neuer Weg 2"
    db_session.commit()
    db_session.refresh(rechnung)
    assert (rechnung.e_rechnung, rechnung.kunde_ust_id, rechnung.customer_street) == ("pflicht", "DE123456789", "Dachweg 1")
    storno = create_storno_draft(db_session, rechnung)
    assert storno.customer_street == "Dachweg 1"  # die Anschrift der stornierten Rechnung, nicht die von heute
    entwurf = er.stand(db_session, storno)
    assert (entwurf["wert"], entwurf["kunde_ust_id"]) == ("pflicht", "DE123456789")  # der Entwurf zeigt, was das Festschreiben einfriert
    storno = festschreiben(db_session, storno)
    assert storno.customer_street == "Dachweg 1"
    # Der Storno korrigiert genau diese Rechnung: dieselbe Angabe, USt-IdNr und Leitweg-ID wie sie -- nicht der Kunde von heute (Festlegung 1.12.0)
    assert (storno.e_rechnung, storno.kunde_ust_id, storno.kunde_leitweg_id) == ("pflicht", "DE123456789", "991-33333TEST-33")
    assert storno.e_rechnung_grund == "Wie die stornierte Rechnung (Kunde: Unternehmer.)"


def test_storno_einer_rechnung_vor_1_12_0(db_session):
    """Eine stornierte Rechnung ohne Angabe (vor 1.12.0 festgeschrieben): der Storno nach ihrem Kunden von jetzt."""
    order = _auftrag(db_session, status=er.UST_KEIN_UNTERNEHMER, ust_id=None)
    rechnung = festschreiben(db_session, create_schlussrechnung(db_session, order))
    db_session.execute(text("UPDATE invoices SET e_rechnung = NULL, e_rechnung_grund = NULL WHERE id = :i"), {"i": rechnung.id})
    db_session.commit()
    db_session.expire_all()
    storno = festschreiben(db_session, create_storno_draft(db_session, db_session.get(Invoice, rechnung.id)))
    assert (storno.e_rechnung, storno.e_rechnung_grund) == ("keine_pflicht", "Kunde: kein Unternehmer.")


def test_stand_im_entwurf_und_festgeschrieben(threaded_db_session, router_test_client):
    db = threaded_db_session
    order = _auftrag(db, einheit="lfm")
    entwurf = create_schlussrechnung(db, order)
    client = router_test_client(db, e_router.router)
    s = client.get(f"/api/invoices/{entwurf.id}/e-rechnung").json()
    assert s["festgeschrieben"] is False and s["wert"] == "pflicht" and s["kunde_ust_id"] == "DE123456789"
    assert any("Einheit „lfm“ ohne Code" in p for p in s["pruefliste"]), s["pruefliste"]
    rechnung = festschreiben(db, entwurf)
    s = client.get(f"/api/invoices/{rechnung.id}/e-rechnung").json()
    assert s["festgeschrieben"] is True and s["wert"] == "pflicht" and s["pruefliste"] == [] and s["grund"] == "Kunde: Unternehmer."
    db.execute(text("UPDATE invoices SET e_rechnung = NULL, e_rechnung_grund = NULL WHERE id = :i"), {"i": rechnung.id})
    db.commit()
    s = client.get(f"/api/invoices/{rechnung.id}/e-rechnung").json()
    assert s["wert"] is None and "vor 1.12.0" in s["text"]
    assert client.get("/api/invoices/999999/e-rechnung").status_code == 404


def _firma_voll(db):
    g = db.get(GeneralSettings, 1)
    g.company_name, g.street, g.postal_code, g.city, g.country = "Dach GmbH", "Hauptstr. 1", "52531", "Übach", "Deutschland"
    g.email, g.phone, g.iban, g.vat_id = "info@example.invalid", "02451 0", "DE00 0000 0000 0000 0000 00", "DE999999999"
    db.commit()


def test_pruefliste(db_session):
    db = db_session
    order = _auftrag(db, status=er.UST_UNGEKLAERT, einheit="lfm")
    entwurf = create_schlussrechnung(db, order)
    punkte = er.pruefliste(db, entwurf)
    assert "Kunde: umsatzsteuerlich ungeklärt – in der Kundenakte festlegen." in punkte
    assert "Einheit „lfm“ ohne Code (Einstellungen → E-Rechnung)." in punkte
    assert any(p.startswith("Unternehmensdaten:") for p in punkte)
    _firma_voll(db)
    db.add(EinheitCode(einheit="lfm", code="MTR"))
    kunde = db.get(Customer, order.customer_id)
    kunde.ust_status = er.UST_UNTERNEHMER
    db.commit()
    assert er.pruefliste(db, entwurf) == []
    # Anschrift unvollständig, Land ohne Code
    order.customer_postal_code, order.customer_country = None, "Atlantis"
    db.commit()
    assert er.pruefliste(db, entwurf) == ["Anschrift des Kunden: PLZ fehlt.", "Anschrift des Kunden: Land „Atlantis“ ohne Ländercode."]
    # Bestand: nur der Text
    order.customer_street = order.customer_postal_code = order.customer_city = None
    db.commit()
    assert er.pruefliste(db, entwurf) == ["Anschrift des Kunden nur als Text (Auftrag vor 1.12.0) – Straße, PLZ und Ort fehlen einzeln."]


def test_pruefliste_steuerschluessel_und_13b(db_session):
    db = db_session
    _firma_voll(db)
    order = _auftrag(db, ust_id=None)
    schluessel = TaxKey(label="§13b Test", vat_rate=Decimal("0"), ust_kategorie=None)
    db.add(schluessel)
    db.flush()
    order.tax_key_id, order.vat_rate = schluessel.id, Decimal("0")
    db.commit()
    entwurf = create_schlussrechnung(db, order)
    assert er.pruefliste(db, entwurf) == ["Steuerschlüssel „§13b Test“ ohne Kategorie für die E-Rechnung (Einstellungen → Steuerschlüssel)."]
    schluessel.ust_kategorie = "AE"
    db.commit()
    assert er.pruefliste(db, entwurf) == ["§ 13b: USt-IdNr des Kunden fehlt (Kundenakte)."]
    db.get(Customer, order.customer_id).ust_id = "DE123456789"
    db.commit()
    assert er.pruefliste(db, entwurf) == []


# --- Steuerschlüssel, Einheiten, Kunden ungeklärt ----------------------------------------------------------------------------------------

def test_steuerschluessel_mit_kategorie(threaded_db_session, router_test_client):
    client = router_test_client(threaded_db_session, tax_router.router)
    assert client.post("/api/tax-keys", json={"label": "Null", "vat_rate": "0", "ust_kategorie": "S"}).status_code == 422
    assert client.post("/api/tax-keys", json={"label": "Voll", "vat_rate": "19", "ust_kategorie": "Z"}).status_code == 422
    assert client.post("/api/tax-keys", json={"label": "Q", "vat_rate": "0", "ust_kategorie": "Q"}).status_code == 422
    r = client.post("/api/tax-keys", json={"label": "Reverse", "vat_rate": "0", "ust_kategorie": "ae"})
    assert r.status_code == 200 and r.json()["ust_kategorie"] == "AE"
    kid = r.json()["id"]
    # Volles Formular: ohne Kategorie 422 (nicht still geleert), leer = noch nicht festgelegt
    assert client.put(f"/api/tax-keys/{kid}", json={"label": "Reverse", "vat_rate": "0"}).status_code == 422
    assert client.put(f"/api/tax-keys/{kid}", json={"label": "Reverse", "vat_rate": "19", "ust_kategorie": "AE"}).status_code == 422
    r = client.put(f"/api/tax-keys/{kid}", json={"label": "Reverse", "vat_rate": "0", "ust_kategorie": ""})
    assert r.status_code == 200 and r.json()["ust_kategorie"] is None


def test_vorgaben_der_grunddaten(db_session):
    codes = er.einheit_codes(db_session)
    assert codes == er.VORGABE_EINHEITEN
    kategorien = {t.label: t.ust_kategorie for t in db_session.query(TaxKey)}
    assert kategorien == {"Privat": "S", "Gewerbe": "S", "§13b Bauleistungen (Reverse Charge)": "AE", "Solar (Nullsteuersatz)": "Z"}


def test_einheiten(threaded_db_session, router_test_client):
    db = threaded_db_session
    _auftrag(db, einheit="lfm")
    client = router_test_client(db, e_router.router)
    liste = {e["einheit"]: e for e in client.get("/api/e-rechnung/einheiten").json()}
    assert liste["lfm"] == {"einheit": "lfm", "code": None, "in_auswahlliste": False, "benutzt": True}
    assert liste["Stück"]["code"] == "H87" and liste["Stück"]["in_auswahlliste"] is True
    r = client.post("/api/e-rechnung/einheiten", json={"einheit": "lfm", "code": "mtr"})  # klein -> groß; mit Leerzeichen zu lang (3)
    assert r.status_code == 200 and {e["einheit"]: e["code"] for e in r.json()}["lfm"] == "MTR"
    assert client.post("/api/e-rechnung/einheiten", json={"einheit": "lfm", "code": "MT-R"}).status_code == 422
    r = client.post("/api/e-rechnung/einheiten", json={"einheit": "lfm", "code": None})
    assert {e["einheit"]: e["code"] for e in r.json()}["lfm"] is None
    buero = router_test_client(db, e_router.router, role="buero_auftrag")
    assert buero.get("/api/e-rechnung/einheiten").status_code == 200
    assert buero.post("/api/e-rechnung/einheiten", json={"einheit": "lfm", "code": "MTR"}).status_code == 403
    assert router_test_client(db, e_router.router, role="field").get("/api/e-rechnung/einheiten").status_code == 403


def _kunde_db(db, name, *, verbraucher=True, kategorie="Privatkunde", status=er.UST_UNGEKLAERT, archiv=False):
    from datetime import datetime
    k = Customer(name=name, last_name=name, is_consumer=verbraucher, ust_status=status, archiviert_am=None)
    db.add(k)
    db.flush()
    db.add(CustomerProfile(customer_id=k.id, customer_number=f"K-{k.id}", category=kategorie))
    db.commit()
    if archiv:
        k.archiviert_am = datetime(2026, 12, 1)
        db.commit()
    return k.id


def test_kunden_ungeklaert_und_vorschlag(threaded_db_session, router_test_client):
    db = threaded_db_session
    privat = _kunde_db(db, "Privat")
    firma = _kunde_db(db, "Firma", kategorie="Gewerbekunde")
    gesetzt = _kunde_db(db, "Gesetzt", status=er.UST_UNTERNEHMER)
    archiv = _kunde_db(db, "Archiv", archiv=True)
    client = router_test_client(db, e_router.router, role="buero_auftrag")
    liste = client.get("/api/e-rechnung/kunden-ungeklaert").json()
    assert [(k["id"], k["vorschlag"]) for k in liste] == [(firma, "unternehmer"), (privat, "kein_unternehmer")]
    assert client.post("/api/e-rechnung/kunden-vorschlag", json={"customer_ids": [privat, 999999]}).status_code == 404
    assert client.post("/api/e-rechnung/kunden-vorschlag", json={"customer_ids": [privat, archiv]}).status_code == 409
    assert db.get(Customer, privat).ust_status == er.UST_UNGEKLAERT  # nichts gespeichert
    r = client.post("/api/e-rechnung/kunden-vorschlag", json={"customer_ids": [privat, firma, gesetzt]})
    assert r.json() == {"uebernommen": 2, "unveraendert": 1}
    db.expire_all()
    assert [db.get(Customer, i).ust_status for i in (privat, firma, gesetzt)] == ["kein_unternehmer", "unternehmer", "unternehmer"]
    assert client.get("/api/e-rechnung/kunden-ungeklaert").json() == []
    assert client.post("/api/e-rechnung/kunden-vorschlag", json={"customer_ids": []}).status_code == 422


# --- Migration -------------------------------------------------------------------------------------------------------------------------------

def _migration():
    spec = importlib.util.spec_from_file_location("mig_e_rechnung", MIGRATION_DATEI)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


def test_migration_anschrift_nur_wo_der_text_passt(db_session):
    db = db_session
    passt = _auftrag(db)
    kunde = db.get(Customer, passt.customer_id)
    db.execute(text("UPDATE orders SET customer_street = NULL, customer_postal_code = NULL, customer_city = NULL, customer_country = NULL, "
                    "customer_address = 'Dachweg 1, 52531 Übach'"))
    db.commit()
    mig = _migration()
    assert mig.anschrift_uebernehmen(db.connection()) == 1
    db.commit()
    db.expire_all()
    o = db.get(Order, passt.id)
    assert (o.customer_street, o.customer_postal_code, o.customer_city, o.customer_country) == ("Dachweg 1", "52531", "Übach", "Deutschland")
    # Der Kunde ist umgezogen, der Text des Auftrags nicht: dann bleibt die Anschrift einzeln leer
    kunde.street = "Neuer Weg 2"
    db.execute(text("UPDATE orders SET customer_street = NULL, customer_postal_code = NULL, customer_city = NULL, customer_country = NULL"))
    db.commit()
    assert mig.anschrift_uebernehmen(db.connection()) == 0
    db.commit()
    db.expire_all()
    assert db.get(Order, passt.id).customer_street is None


def test_migration_kategorien(db_session):
    db = db_session
    db.execute(text("UPDATE tax_keys SET ust_kategorie = NULL"))
    db.add_all([TaxKey(label="Ermäßigt", vat_rate=Decimal("7")), TaxKey(label="Frei", vat_rate=Decimal("0"))])
    db.commit()
    _migration().kategorien_setzen(db.connection())
    db.commit()
    db.expire_all()
    assert {t.label: t.ust_kategorie for t in db.query(TaxKey)} == {
        "Privat": "S", "Gewerbe": "S", "§13b Bauleistungen (Reverse Charge)": "AE", "Solar (Nullsteuersatz)": "Z", "Ermäßigt": "S", "Frei": None}
    assert _migration().VORGABE_EINHEITEN == er.VORGABE_EINHEITEN  # eingefroren in der Migration, gleich der Vorgabe von heute


def test_migration_unter_postgresql():
    from tests.bestand_alt import auftrag
    from tests.test_v380_nummern_eindeutig import _alembic, _ok
    from tests.test_v800_portal_funktionen import PG_URL
    if not PG_URL:
        pytest.skip("ERP_TEST_POSTGRES_URL nicht gesetzt -- PostgreSQL-Testlauf ist bewusst opt-in.")
    schema = f"pgtest_mig_erechnung_{uuid.uuid4().hex[:8]}"
    admin = create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path={schema}"
    engine = create_engine(PG_URL, connect_args={"options": f"-csearch_path={schema}", "application_name": schema})
    try:
        _ok(_alembic(url, "upgrade", "b3d7f1a9c5e2"))
        from sqlalchemy.orm import Session
        with Session(engine) as db:
            a = auftrag(db, number="E1-A")
            b = auftrag(db, number="E1-B")
            db.execute(text("UPDATE orders SET customer_address = 'Dachweg 1, 52531 Uebach' WHERE id = :i"), {"i": a.id})
            db.execute(text("UPDATE orders SET customer_address = 'Alter Weg 9, 52531 Uebach' WHERE id = :i"), {"i": b.id})
            for label, satz in (("Privat", 19), ("§13b Bauleistungen", 0), ("Solar (Nullsteuersatz)", 0), ("Frei", 0)):
                db.execute(text("INSERT INTO tax_keys (label, vat_rate, is_default, archived, sort_order, created_at) "
                                "VALUES (:l, :s, false, false, 10, '2026-09-01 08:00:00')"), {"l": label, "s": satz})
            db.commit()
        _ok(_alembic(url, "upgrade", "0e20e19f780d"))
        with engine.begin() as c:
            assert c.execute(text("SELECT DISTINCT ust_status FROM customers")).scalars().all() == ["ungeklaert"]
            zeilen = dict(c.execute(text("SELECT id, customer_street FROM orders")).all())
            assert zeilen == {a.id: "Dachweg 1", b.id: None}
            assert dict(c.execute(text("SELECT label, ust_kategorie FROM tax_keys")).all()) == {
                "Privat": "S", "§13b Bauleistungen": "AE", "Solar (Nullsteuersatz)": "Z", "Frei": None}
            assert dict(c.execute(text("SELECT einheit, code FROM einheit_codes")).all()) == er.VORGABE_EINHEITEN
        _ok(_alembic(url, "downgrade", "b3d7f1a9c5e2"))
        with engine.connect() as c:
            spalten = {s["name"] for s in inspect(c).get_columns("invoices")}
            assert not spalten & {"e_rechnung", "kunde_ust_id", "customer_street"}
            assert "einheit_codes" not in inspect(c).get_table_names()
        _ok(_alembic(url, "upgrade", "head"))
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = :s AND pid <> pg_backend_pid()"),
                         {"s": schema})
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


# --- Seiten ----------------------------------------------------------------------------------------------------------------------------------

def _vorlage(name):
    return (ROOT / "app" / "templates" / name).read_text(encoding="utf-8")


def test_seiten():
    kunde = _vorlage("customer.html")
    assert "auswahlWert(el('ustStatus'),customer.ust_status||'ungeklaert')" in kunde
    assert "ust_status:v('ustStatus'),ust_id:nv('ustId'),leitweg_id:nv('leitwegId')" in kunde
    assert "ust_status:v('ustStatus'),ust_id:n(v('ustId')),leitweg_id:n(v('leitwegId'))" in _vorlage("master_data_form.html")
    akte = _vorlage("akte.html")
    assert "fuer_unternehmen:{ja:true,nein:false}[el('fuerUnternehmen').value]??null" in akte
    assert 'id="fuerUnternehmen" data-dokument' in akte  # nach der Schlussrechnung gesperrt wie alles, was aufs Dokument geht
    rechnung = _vorlage("invoice_detail.html")
    zeigen = rechnung[rechnung.index("function eRechnungZeigen("):rechnung.index("\n}\n", rechnung.index("function eRechnungZeigen("))]
    assert "innerHTML" not in zeigen and "textContent" in zeigen  # die Prüfliste nur als Text
    assert "api('/api/invoices/'+invoiceId+'/e-rechnung')" in rechnung
    einstellungen = _vorlage("settings.html")
    assert "'e-rechnung'" in einstellungen and "api('/api/e-rechnung/kunden-vorschlag'" in einstellungen
    assert "ust_kategorie:v('tkKategorie')||null" in einstellungen
