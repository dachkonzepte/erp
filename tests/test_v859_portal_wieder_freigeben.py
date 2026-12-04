"""Kundenportal, P2g-13 (seit 1.11.70): „Wieder freigeben“ an einer zurückgenommenen Freigabe in der Kundenakte.

Liste des Betriebs vom 03.12.2026, Punkt 13: Kundenakte -> Im Portal -> „Zurückgenommen“: Knopf „Wieder freigeben“, mit Eintrag in Verlauf/Protokoll wie
beim Freigeben. Gebaut als neues Freigeben über denselben Dialog und denselben Endpunkt (app/portal_freigaben.py::freigeben(): neue Zeile, Änderungshistorie
„Freigabe im Kundenportal“); die zurückgenommene Zeile bleibt als Nachweis. Ob der Knopf steht, sagt der Server (wieder_freigeben(): nur die jüngste Zeile
je Quelle, nur von einer Person zurückgenommen, nicht schon wieder im Portal, Kette gilt heute für diesen Kunden -- sonst mit Grund).
"""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import select, update

from app import portal_freigaben as pf
from app.models import AuditLog, Customer, EnabledModule, PortalFreigabe, Quote
from app.routers import kundenportal, portal_freigaben
from tests.portal_webseite import webseite_setzen
from tests.test_v828_portal_freigaben import Welt
from tests.test_v829_portal_regeln import Regeln
from tests.vorlagen_js import seitentext


@pytest.fixture
def w(threaded_db_session, router_test_client):
    db = threaded_db_session
    db.add(EnabledModule(module_key="kundenportal", enabled=True))
    db.commit()
    return Welt(db, router_test_client(db, portal_freigaben.router, role="buero_auftrag", user_id=11, display_name="Auri Auftrag"))


def _eintrag(w, kunde, fid):
    return next(e for e in w.client.get(w.url(kunde)).json()["eintraege"] if e["id"] == fid)


def _zuruecknehmen(w, kunde, fid):
    r = w.client.post(w.url(kunde, f"/{fid}/zuruecknehmen"), json={"grund": "falsche Datei"})
    assert r.status_code == 200, r.text


def test_zurueckgenommen_laesst_sich_wieder_freigeben_mit_historie(w):
    d = w.dokument(w.a)
    w.freigeben(w.a, "customer_documents", [d.id], titel="Dachplan Süd")
    alt = w.zeilen()[0].id
    assert _eintrag(w, w.a, alt)["wieder_freigeben"] is False  # sichtbar: kein Knopf
    _zuruecknehmen(w, w.a, alt)
    e = _eintrag(w, w.a, alt)
    assert (e["zustand"], e["wieder_freigeben"], e["wieder_grund"]) == ("zurueckgenommen", True, None)
    vorher = w.db.scalar(select(AuditLog.id).where(AuditLog.entity_type == "Freigabe im Kundenportal").order_by(AuditLog.id.desc()).limit(1))
    r = w.freigeben(w.a, "customer_documents", [d.id], titel=e["titel"])  # derselbe Weg wie der Dialog
    assert r.status_code == 200, r.text
    zeilen = w.zeilen()
    assert [(z.id == alt, z.titel, z.zurueckgenommen_am is None, z.freigegeben_von_user_id) for z in zeilen] == [
        (True, "Dachplan Süd", False, 11), (False, "Dachplan Süd", True, 11)]  # die alte Zeile bleibt, die neue mit demselben Titel
    neu = w.db.scalars(select(AuditLog).where(AuditLog.entity_type == "Freigabe im Kundenportal", AuditLog.id > vorher,
                                              AuditLog.entity_id == str(zeilen[1].id)).order_by(AuditLog.id)).all()
    assert neu and {a.action for a in neu} == {"angelegt"}  # die Historie wie beim Freigeben
    stand = w.client.get(w.url(w.a)).json()["eintraege"]
    assert [x["wieder_freigeben"] for x in stand if x["id"] == alt] == [False]  # schon wieder im Portal: kein Knopf, kein Grund
    assert [x["wieder_grund"] for x in stand if x["id"] == alt] == [None]


def test_nur_die_juengste_zeile_je_quelle(w):
    d = w.dokument(w.a)
    w.freigeben(w.a, "customer_documents", [d.id], titel="Plan")
    erste = w.zeilen()[0].id
    _zuruecknehmen(w, w.a, erste)
    w.freigeben(w.a, "customer_documents", [d.id], titel="Plan")
    zweite = w.zeilen()[1].id
    _zuruecknehmen(w, w.a, zweite)
    assert (_eintrag(w, w.a, erste)["wieder_freigeben"], _eintrag(w, w.a, zweite)["wieder_freigeben"]) == (False, True)


def _projektdatei_zurueckgenommen(w):
    p = w.projekt(w.a)
    d = w.projektdokument(p)
    w.freigeben(w.a, "project_documents", [d.id])
    fid = w.zeilen()[-1].id
    _zuruecknehmen(w, w.a, fid)
    return p, d, fid


def test_mit_grund_projekt_im_archiv(w):
    p, _d, fid = _projektdatei_zurueckgenommen(w)
    p.archived = True
    w.db.commit()
    e = _eintrag(w, w.a, fid)
    assert (e["wieder_freigeben"], e["wieder_grund"]) == (False, "Projekt im Archiv")


def test_mit_grund_anderer_kunde(w):
    p, _d, fid = _projektdatei_zurueckgenommen(w)
    p.customer_id = w.b.id
    w.db.commit()
    e = _eintrag(w, w.a, fid)
    assert (e["wieder_freigeben"], e["wieder_grund"]) == (False, pf.MELDUNG_ANDERER_KUNDE)


def test_noch_beim_anderen_kunden_freigegeben(w):
    p, d, fid = _projektdatei_zurueckgenommen(w)
    p.customer_id = w.b.id
    w.db.commit()
    w.freigeben(w.b, "project_documents", [d.id])
    p.customer_id = w.a.id  # zurück zum ersten Kunden: beim zweiten ruht sie noch
    w.db.commit()
    e = _eintrag(w, w.a, fid)
    assert e["wieder_freigeben"] is False and "noch bei" in e["wieder_grund"]


@pytest.mark.parametrize("feld, wert, grund", [("content_type", "text/plain", pf.MELDUNG_TYP), ("file_size", pf.HOECHSTENS_BYTES + 1, pf.MELDUNG_GROESSE)])
def test_mit_grund_typ_und_groesse(w, feld, wert, grund):
    """Dieselben Prüfungen wie beim Freigeben -- hier nachgestellt an der Datei (in der Oberfläche ändert sich ihr Typ nicht)."""
    d = w.dokument(w.a)
    w.freigeben(w.a, "customer_documents", [d.id], titel="Plan")
    fid = w.zeilen()[0].id
    _zuruecknehmen(w, w.a, fid)
    setattr(d, feld, wert)
    w.db.commit()
    e = _eintrag(w, w.a, fid)
    assert (e["wieder_freigeben"], e["wieder_grund"]) == (False, grund)


def test_im_archiv_kein_knopf(w):
    d = w.dokument(w.a)
    w.freigeben(w.a, "customer_documents", [d.id], titel="Plan")
    fid = w.zeilen()[0].id
    _zuruecknehmen(w, w.a, fid)
    w.db.execute(update(Customer).where(Customer.id == w.a.id).values(archiviert_am=datetime(2026, 12, 3, 9)))
    w.db.commit()
    e = _eintrag(w, w.a, fid)
    assert (e["wieder_freigeben"], e["wieder_grund"]) == (False, None)


@pytest.fixture
def r(threaded_db_session, router_test_client):
    db = threaded_db_session
    webseite_setzen(db)
    db.add(EnabledModule(module_key="kundenportal", enabled=True))
    db.commit()
    return Regeln(db, router_test_client(db, portal_freigaben.router, kundenportal.router, role="buero_auftrag", user_id=11, display_name="Auri Auftrag"))


def test_vom_system_ueberholt_kein_knopf(r):
    q = r.db.scalar(select(Quote).where(Quote.project_id == r.p.id))
    s1 = r.ablage("angebot", q.id)
    r.versand("angebot", q.id, ablage=s1, am=datetime(2026, 11, 20, 9))
    r.anwenden()
    s2 = r.ablage("angebot", q.id)
    r.versand("angebot", q.id, ablage=s2, am=datetime(2026, 11, 21, 9))
    r.anwenden()
    alt = r.db.scalar(select(PortalFreigabe.id).where(PortalFreigabe.quelle_id == s1.id))
    e = next(x for x in r.client.get(r.url(r.a)).json()["eintraege"] if x["id"] == alt)
    assert (e["zustand"], e["wieder_freigeben"], e["wieder_grund"]) == ("zurueckgenommen", False, None)


def test_seite_knopf_nur_nach_dem_server():
    text = seitentext("customer.html")[0]
    assert "e.wieder_freigeben&&!d.kunde_archiv?[ipKnopf('Wieder freigeben','ip-wieder',e.id)]:[]" in text
    assert "lässt sich nicht wieder freigeben: '+e.wieder_grund" in text
    rumpf = text[text.index("aktion('ip-wieder'"):text.index("async function freigabenUndPortalLaden(")]
    assert "if(!e||!e.wieder_freigeben)return;" in rumpf and "return imPortalWiederOeffnen({kunde:customerId,quelle:e.quelle,ids:[e.quelle_id],titel:e.titel" in rumpf
    # seit 1.11.72 (P2g-14) über imPortalWiederOeffnen(): bei einer Projektdatei zuerst die Aufträge zur Wahl vom Server
    assert "data-lesen" not in rumpf and "lesen:true" not in rumpf  # im Archiv blendet nurLesen() den Knopf aus
