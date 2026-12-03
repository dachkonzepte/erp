"""Kundenportal, P2g-12 (seit 1.11.69): zwei Freigaben eines Kunden tragen nie denselben Titel.

Der Titel einer Freigabe ist im Portal Überschrift und Dateiname (app/portal/routen.py::dateiname()). Zwei Fotos derselben Kategorie vom selben Tag hießen bis
1.11.68 beide „Bilder / Fotos vom 03.12.2026“ (Rauchtest P2f, Liste des Betriebs vom 03.12.2026, Punkt 12). Seit 1.11.69 bekommt ein Titel, den der Kunde
schon hat, die kleinste freie Nummer ab 2 (app/portal_freigaben.py::eindeutiger_titel()) -- beim Freigeben von Hand, mehrere auf einmal und in den Regeln.
Zurückgenommene zählen nicht; die neue Fassung eines Angebots heißt wie die alte (die Regel nimmt die alte zuerst zurück).
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select

from app import portal_freigaben as pf
from app.models import EnabledModule, PortalFreigabe, ProjectDocument, Quote
from app.portal.routen import dateiname
from app.routers import kundenportal, portal_freigaben
from tests.portal_webseite import webseite_setzen
from tests.test_v828_portal_freigaben import Welt
from tests.test_v829_portal_regeln import Regeln


@pytest.mark.parametrize("titel, vergeben, erwartet", [
    ("Fotos vom 03.12.2026", set(), "Fotos vom 03.12.2026"),
    ("Fotos vom 03.12.2026", {"fotos vom 03.12.2026"}, "Fotos vom 03.12.2026 (2)"),
    ("Fotos vom 03.12.2026", {"fotos vom 03.12.2026", "fotos vom 03.12.2026 (2)"}, "Fotos vom 03.12.2026 (3)"),
    ("Fotos vom 03.12.2026 (2)", {"fotos vom 03.12.2026 (2)"}, "Fotos vom 03.12.2026 (3)"),  # nie „… (2) (2)“
    ("FOTOS vom 03.12.2026", {"fotos vom 03.12.2026"}, "FOTOS vom 03.12.2026 (2)"),  # ohne Groß- und Kleinschreibung (Dateinamen)
    ("Fotos vom 03.12.2026 (2)", set(), "Fotos vom 03.12.2026 (2)"),  # frei bleibt frei
])
def test_eindeutiger_titel(titel, vergeben, erwartet):
    vergeben = set(vergeben)
    assert pf.eindeutiger_titel(titel, vergeben) == erwartet
    assert erwartet.casefold() in vergeben  # mehrere auf einmal: der neue Titel ist danach vergeben


def test_langer_titel_gekuerzt_vor_der_nummer():
    lang = "x" * 120
    neu = pf.eindeutiger_titel(lang, {lang})
    assert len(neu) == 120 and neu.endswith(" (2)") and neu.startswith("x" * 116)
    assert pf.eindeutiger_titel("y" * 130, set()) == "y" * 120


@pytest.fixture
def w(threaded_db_session, router_test_client):
    db = threaded_db_session
    db.add(EnabledModule(module_key="kundenportal", enabled=True))
    db.commit()
    return Welt(db, router_test_client(db, portal_freigaben.router, role="buero_auftrag", user_id=11, display_name="Auri Auftrag"))


def _projektfoto(w, p):
    d = ProjectDocument(project_id=p.id, category_id=w.kategorie.id, category=w.kategorie.label, original_filename="IMG_0001.jpg",
                        stored_filename=f"p{datetime.now().timestamp()}-{id(object())}", content_type="image/jpeg", file_size=10, document_date=date(2026, 12, 3))
    w.db.add(d)
    w.db.commit()
    return d


def test_zwei_fotos_derselben_kategorie_vom_selben_tag(w):
    p = w.projekt(w.a)
    eins, zwei = _projektfoto(w, p), _projektfoto(w, p)
    basis = f"{w.kategorie.label} vom 03.12.2026"
    assert w.freigeben(w.a, "project_documents", [eins.id]).status_code == 200
    assert w.freigeben(w.a, "project_documents", [zwei.id]).status_code == 200
    titel = {f.quelle_id: f.titel for f in w.zeilen()}
    assert titel == {eins.id: basis, zwei.id: f"{basis} (2)"}
    # auch der Dateiname im Portal unterscheidet sich (Content-Disposition)
    assert dateiname(titel[eins.id], "image/jpeg") != dateiname(titel[zwei.id], "image/jpeg")


def test_mehrere_auf_einmal_nummeriert(w):
    fotos = w.fotos(w.projekt(w.a), 3)
    r = w.freigeben(w.a, "service_report_photos", fotos)
    assert r.status_code == 200, r.text
    titel = sorted(f.titel for f in w.zeilen())
    tag = w.zeilen()[0].datum.strftime("%d.%m.%Y")
    assert titel == [f"Foto vom {tag}", f"Foto vom {tag} (2)", f"Foto vom {tag} (3)"]


def test_titel_von_hand_doppelt(w):
    eins, zwei = w.dokument(w.a), w.dokument(w.a)
    w.freigeben(w.a, "customer_documents", [eins.id], titel="Dachplan Süd")
    r = w.freigeben(w.a, "customer_documents", [zwei.id], titel="Dachplan Süd")
    assert r.status_code == 200 and sorted(f.titel for f in w.zeilen()) == ["Dachplan Süd", "Dachplan Süd (2)"]


def test_zurueckgenommene_zaehlen_nicht(w):
    eins, zwei = w.dokument(w.a), w.dokument(w.a)
    w.freigeben(w.a, "customer_documents", [eins.id], titel="Dachplan")
    fid = w.zeilen()[0].id
    assert w.client.post(w.url(w.a, f"/{fid}/zuruecknehmen"), json={}).status_code == 200
    w.freigeben(w.a, "customer_documents", [zwei.id], titel="Dachplan")
    assert [(f.quelle_id, f.titel, f.zurueckgenommen_am is None) for f in w.zeilen()] == [(eins.id, "Dachplan", False), (zwei.id, "Dachplan", True)]


def test_je_kunde(w):
    eins, zwei = w.dokument(w.a), w.dokument(w.b)
    w.freigeben(w.a, "customer_documents", [eins.id], titel="Dachplan")
    w.freigeben(w.b, "customer_documents", [zwei.id], titel="Dachplan")
    assert [f.titel for f in w.zeilen()] == ["Dachplan", "Dachplan"]  # ein anderer Kunde sieht den ersten nie


@pytest.fixture
def r(threaded_db_session, router_test_client):
    db = threaded_db_session
    webseite_setzen(db)
    db.add(EnabledModule(module_key="kundenportal", enabled=True))
    db.commit()
    return Regeln(db, router_test_client(db, portal_freigaben.router, kundenportal.router, role="buero_auftrag", user_id=11, display_name="Auri Auftrag"))


def test_neue_fassung_heisst_wie_die_alte(r):
    q = r.db.scalar(select(Quote).where(Quote.project_id == r.p.id))
    s1 = r.ablage("angebot", q.id)
    r.versand("angebot", q.id, ablage=s1, am=datetime(2026, 11, 20, 9))
    assert r.anwenden().neu == 1
    s2 = r.ablage("angebot", q.id)
    r.versand("angebot", q.id, ablage=s2, am=datetime(2026, 11, 21, 9))
    stand = r.anwenden()
    assert (stand.neu, stand.ueberholt) == (1, 1)
    r.db.expire_all()
    alt, neu = (r.db.scalar(select(PortalFreigabe).where(PortalFreigabe.quelle_id == s.id)) for s in (s1, s2))
    assert alt.zurueckgenommen_am is not None and neu.zurueckgenommen_am is None
    assert neu.titel == alt.titel  # nicht „… (2)“: die alte Fassung ist zuerst zurückgenommen


def test_regeln_nummerieren_neben_einer_von_hand(r):
    """Steht dieselbe Unterlagenart mit demselben Titel schon von Hand im Portal, bekommt die der Regel eine Nummer."""
    d = r.dokument(r.a)
    r.freigeben(r.a, "customer_documents", [d.id], titel="Angebot")
    q = r.db.scalar(select(Quote).where(Quote.project_id == r.p.id))
    s1 = r.ablage("angebot", q.id)
    r.versand("angebot", q.id, ablage=s1, am=datetime(2026, 11, 20, 9))
    assert r.anwenden().neu == 1
    r.db.expire_all()
    assert r.db.scalar(select(PortalFreigabe.titel).where(PortalFreigabe.quelle_id == s1.id, PortalFreigabe.quelle == "sent_documents")) == "Angebot (2)"
