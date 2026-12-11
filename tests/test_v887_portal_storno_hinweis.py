"""Kundenportal: Hinweis „Auftrag storniert am TT.MM.JJJJ“ an der Gruppe (seit 1.11.99, Arbeitsliste Nr. 9).

Entscheidung des Betriebs vom 11.12.2026: die Unterlagen eines später stornierten Auftrags bleiben im Portal sichtbar; an ihrer Gruppe steht „Auftrag
storniert am TT.MM.JJJJ“ (löst die Festlegung 1.11.72-10 „kein Hinweis im Portal“ ab). Geprüft: die Regel des Hinweises im Portal und im ERP gleich
(app/portal/bereiche.py::storno_hinweis(), app/portal_freigaben.py::storno_hinweis()); die Gruppen der Unterlagen und Fotos tragen ihn, Rechnungen und
Termine nicht; der Reiter „Im Portal“ der Kundenakte (eintrag()) mit dem Tag des Stornos in Berlin, ohne Historie ohne Tag, nach „Storno zurücknehmen“
ohne Hinweis; beide Seiten setzen den Text nur als Text; die Migration b3d7f1a9c5e2 unter PostgreSQL (DROP und CREATE, das Recht des Portals geht dabei
verloren und kommt mit scripts/portal_rechte.py --setzen wieder -- wie update.sh). Die Spalten storniert und storniert_am von portal_unterlagen() prüft die
Matrix (tests/test_v822, Fall auftrag_storniert), den Gleichlauf von ERP und Portal tests/test_v827.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, text

from app import portal_freigaben as pf
from app.auftragsstatus import status_aendern, storno_zuruecknehmen
from app.berlin_time import berlin_today
from app.models import OrderStatusChange
from app.portal import bereiche, rechte
from tests.test_v380_nummern_eindeutig import _alembic, _ok
from tests.test_v800_portal_funktionen import PG_URL, TESTROLLE
from tests.test_v861_portal_freigabe_auftrag import _auftrag, _freigeben, w  # noqa: F401 -- w: Fixture (Welt mit Modul und Router)
from tests.vorlagen_js import seitentext

MIGRATION = "b3d7f1a9c5e2"
VORHER = "c4a8e2f6b9d1"
PORTAL_JS = "app/portal/seiten/portal.js"


# --- Die Regel: Portal und ERP gleich ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("auftrag, storniert, am, erwartet", [
    ("A-1", True, date(2026, 12, 4), "Auftrag storniert am 04.12.2026"),
    ("A-1", True, None, "Auftrag storniert"),          # vor 1.9.124 storniert: keine Historie, kein Tag
    ("A-1", False, None, ""),
    ("A-1", None, None, ""),                            # Zeilen ohne die Spalte (Rechnungen, Termine)
    ("A-1", False, date(2026, 12, 4), ""),              # nur „heute storniert“ zählt
    (None, True, date(2026, 12, 4), ""),                # ohne Auftrag keine Gruppe eines Auftrags
    ("", True, date(2026, 12, 4), ""),
])
def test_hinweis_gleich_in_portal_und_erp(auftrag, storniert, am, erwartet):
    assert bereiche.storno_hinweis(auftrag, storniert, am) == pf.storno_hinweis(auftrag, storniert, am) == erwartet


def _u(freigabe, art, auftrag, *, storniert=None, am=None, objekt="Musterweg 12"):
    return {"freigabe": freigabe, "art": art, "titel": f"T{freigabe}", "datum": date(2026, 11, 20), "auftrag": auftrag, "betreff": "Dach" if auftrag else None,
            "objekt": objekt, "storniert": storniert, "storniert_am": am}


def test_gruppen_der_unterlagen_und_fotos_tragen_den_hinweis():
    zeilen = [_u(1, "angebot", "A-1", storniert=True, am=date(2026, 12, 4)), _u(2, "auftrag", "A-2", storniert=False),
              _u(3, "foto", "A-1", storniert=True, am=date(2026, 12, 4)), _u(4, "dokument", None, objekt=None),
              _u(5, "vertrag", "A-1", storniert=True, am=date(2026, 12, 4))]
    d = bereiche.unterlagen(zeilen)
    assert [(g["titel"], g["hinweis"], [z["freigabe"] for z in g["zeilen"]]) for g in d["unterlagen"]] == [
        ("Auftrag A-1 · Dach", "Auftrag storniert am 04.12.2026", [1, 5]), ("Auftrag A-2 · Dach", "", [2]), ("Allgemeine Unterlagen", "", [4])]
    assert [(g["titel"], g["hinweis"]) for g in d["fotos"]] == [("Auftrag A-1 · Dach", "Auftrag storniert am 04.12.2026")]


def test_rechnungen_ohne_hinweis():
    """Nur portal_unterlagen() liefert storniert -- die Gruppen der Rechnungen bleiben ohne den Schlüssel (Antwort wie bis 1.11.98)."""
    zeile = {"freigabe": 1, "art": "rechnung", "titel": "Schlussrechnung", "nummer": "R-1", "datum": date(2026, 11, 20), "faellig": date(2026, 12, 4),
             "betrag": 100, "zustand": "bezahlt", "offen": 0, "ueberfaellig": False, "bezug": None, "zu_freigabe": None, "auftrag": "A-1", "betreff": "Dach",
             "objekt": "Musterweg 12"}
    (g,) = bereiche.rechnungen([zeile])["gruppen"]
    assert "hinweis" not in g and set(g) == {"titel", "unter", "zahl_text", "zeilen"}


# --- Reiter „Im Portal“ der Kundenakte (eintrag()) ---------------------------------------------------------------------------------------------------

def _hinweis(w):
    (e,) = w.client.get(w.url(w.a)).json()["eintraege"]
    return e["gruppe"], e["gruppe_hinweis"]


def test_im_erp_tag_des_stornos_und_zuruecknehmen(w):
    p = w.projekt(w.a)
    o = _auftrag(w, p, titel="Steildach")
    d = w.projektdokument(p)
    assert _freigeben(w, w.a, [d.id], o.id, titel="Plan").status_code == 200
    assert _hinweis(w) == (f"Auftrag {o.order_number} · Steildach", "")
    status_aendern(w.db, o.id, "storniert", "Kunde hat abgesagt", user_name="Büro")  # der echte Weg: Historie mit dem Zeitpunkt von jetzt
    heute = berlin_today().strftime("%d.%m.%Y")
    assert _hinweis(w) == (f"Auftrag {o.order_number} · Steildach", f"Auftrag storniert am {heute}")
    storno_zuruecknehmen(w.db, o.id, "Versehen", user_name="Admin")
    assert _hinweis(w)[1] == ""


def test_im_erp_ohne_historie_und_tag_in_berlin(w):
    p = w.projekt(w.a)
    o = _auftrag(w, p, titel="Steildach")
    d = w.projektdokument(p)
    assert _freigeben(w, w.a, [d.id], o.id, titel="Plan").status_code == 200
    o.status = "storniert"  # vor 1.9.124: storniert ohne Historie
    w.db.commit()
    assert _hinweis(w)[1] == "Auftrag storniert"
    for am in (datetime(2026, 11, 30, 8, 0), datetime(2026, 12, 3, 23, 30)):  # der jüngste zählt; 23:30 UTC = 04.12. in Berlin
        w.db.add(OrderStatusChange(order_id=o.id, old_status="laeuft", new_status="storniert", changed_at=am, changed_by_name="Test"))
    w.db.commit()
    assert _hinweis(w)[1] == "Auftrag storniert am 04.12.2026"


# --- Die Seiten setzen den Text nur als Text -------------------------------------------------------------------------------------------------------

def test_portal_und_kundenakte_zeigen_den_hinweis_als_text():
    js = open(PORTAL_JS, encoding="utf-8").read()
    assert "if (g.hinweis) links.append(neu('p', 'leise gruppe-hinweis', g.hinweis));" in js
    c = seitentext("customer.html")[0]
    assert "const s=e.gruppe+'\\n'+e.gruppe_unter+'\\n'+(e.gruppe_hinweis||'');" in c
    assert "h.textContent=e.gruppe_hinweis;" in c
    assert not re.search(r"innerHTML[^;]*gruppe_hinweis", c)


# --- Migration b3d7f1a9c5e2 unter PostgreSQL -------------------------------------------------------------------------------------------------------

def _rueckgabe(c):
    return c.execute(text("SELECT pg_get_function_result(p.oid) FROM pg_proc p WHERE p.proname = 'portal_unterlagen' "
                          "AND p.pronamespace = current_schema()::regnamespace")).scalars().all()


def test_migration_unter_postgresql_mit_rechten():
    if not PG_URL:
        pytest.skip("ERP_TEST_POSTGRES_URL nicht gesetzt -- PostgreSQL-Testlauf ist bewusst opt-in.")
    schema = f"pgtest_mig_storno_{uuid.uuid4().hex[:8]}"
    admin = create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path={schema}"
    engine = create_engine(PG_URL, connect_args={"options": f"-csearch_path={schema}", "application_name": schema})
    try:
        with engine.connect() as c:  # im eigenen Schema (Regel 27: die Verwaltungsverbindung darf nur Schemas anlegen und löschen)
            if c.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": TESTROLLE}).first() is None:
                pytest.skip(f"Testrolle {TESTROLLE} fehlt (siehe tests/test_v799_portal_rechte.py)")
        _ok(_alembic(url, "upgrade", VORHER))
        with engine.begin() as c:
            assert rechte.setzen(c, rolle=TESTROLLE, schema=schema) is not None
            assert rechte.pruefen(c, rolle=TESTROLLE, schema=schema) == []
            (alt,) = _rueckgabe(c)
            assert "storniert" not in alt
        _ok(_alembic(url, "upgrade", MIGRATION))
        with engine.begin() as c:
            (neu,) = _rueckgabe(c)
            assert neu.endswith("objekt text, storniert boolean, storniert_am date)"), neu
            fehlt = rechte.pruefen(c, rolle=TESTROLLE, schema=schema)
            assert any("portal_unterlagen" in z for z in fehlt), fehlt  # DROP nimmt das Recht mit -- update.sh gibt es neu
            rechte.setzen(c, rolle=TESTROLLE, schema=schema)
            assert rechte.pruefen(c, rolle=TESTROLLE, schema=schema) == []
            assert c.execute(text(f"SELECT has_function_privilege('{TESTROLLE}', 'portal_unterlagen(text)', 'EXECUTE')")).scalar() is True
            assert c.execute(text("SELECT has_function_privilege('public', 'portal_unterlagen(text)', 'EXECUTE')")).scalar() is False
        _ok(_alembic(url, "downgrade", VORHER))
        with engine.begin() as c:
            assert _rueckgabe(c) == [alt]
            assert c.execute(text("SELECT has_function_privilege('public', 'portal_unterlagen(text)', 'EXECUTE')")).scalar() is False
        _ok(_alembic(url, "upgrade", "head"))
        with engine.begin() as c:
            assert _rueckgabe(c) == [neu]
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = :s AND pid <> pg_backend_pid()"),
                         {"s": schema})
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()
