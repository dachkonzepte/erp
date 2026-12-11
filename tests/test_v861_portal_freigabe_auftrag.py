"""Kundenportal, P2g-14 (seit 1.11.72): Projektdateien beim Freigeben einem Auftrag zuordnen.

Entscheidung des Betriebs vom 03.12.2026 (Liste P2g, Punkt 14), Bauplan bestätigt am 04.12.2026 (F1 Zuordnung des Bestands wie die Vorbelegung, F2 nur
Projektdateien, F3 abgeschlossene wählbar, stornierte nicht). Geprüft: die Spalte portal_freigaben.auftrag_id mit CHECK (nur project_documents) und der
Sperre danach; Freigeben mit Auftrag nach Regel 25 (Auftrag des Projekts der Datei, fremd wie unbekannt 404, storniert 409, an anderen Quellen 422); die
Vorbelegung vom Server (0, 1, 2 Aufträge, einer storniert); die Gruppe im ERP (eintrag()) -- auch nach dem Storno; der Dialog; die Migration e9c3b5a7d1f4
auf einem Bestand unter SQLite und PostgreSQL. Die Gruppe im Portal (portal_unterlagen()) prüft die Matrix (tests/test_v822, Zeile project_documents:auftrag,
Fälle auftrag_storniert und auftrag_fremd), den Gleichlauf von ERP und Portal tests/test_v827.
"""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, insert, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import portal_freigaben as pf
from app.models import ArchiveImmutableError, CustomerDocument, DocumentCategory, EnabledModule, Order, PortalFreigabe, ProjectDocument
from app.routers import portal_freigaben
from tests.quellangebot import quell_angebot
from tests.test_v380_nummern_eindeutig import _alembic, _ok
from tests.test_v828_portal_freigaben import Welt
from tests.vorlagen_js import seitentext

PG_URL = os.getenv("ERP_TEST_POSTGRES_URL")
MIGRATION = "e9c3b5a7d1f4"
JETZT = datetime(2026, 12, 4, 9, 0)
DATUM = date(2026, 11, 20)
VORHER = "a2c6e8f1d4b7"


@pytest.fixture
def w(threaded_db_session, router_test_client):
    db = threaded_db_session
    db.add(EnabledModule(module_key="kundenportal", enabled=True))
    db.commit()
    return Welt(db, router_test_client(db, portal_freigaben.router, role="buero_auftrag", user_id=11, display_name="Auri Auftrag"))


def _auftrag(w, p, *, status="laeuft", titel="Steildach"):
    nr = f"A-{uuid.uuid4().hex[:6]}"
    o = Order(order_number=nr, project_id=p.id, source_quote_id=quell_angebot(w.db, p.id, nr), quote_number_snapshot=f"Q-{nr}", title=titel,
              customer_name="x", customer_id=p.customer_id, status=status)
    w.db.add(o)
    w.db.commit()
    return o


def _freigeben(w, kunde, ids, auftrag_id, quelle="project_documents", titel=None):
    body = {"quelle": quelle, "quelle_ids": ids}
    if titel:
        body["titel"] = titel
    if auftrag_id is not None:
        body["auftrag_id"] = auftrag_id
    return w.client.post(w.url(kunde), json=body)


def _unterlage(w, quelle, qid):
    r = w.client.get(f"/api/portal-freigaben/unterlagen?quelle={quelle}&quelle_ids={qid}")
    assert r.status_code == 200, r.text
    (u,) = r.json()
    return u


# --- Spalte, Prüfung, Sperre -----------------------------------------------------------------------------------------------------------------------

def test_auftrag_nur_an_projektdateien_check(w):
    """CHECK ck_portal_freigabe_auftrag: ein Auftrag nur an einer Freigabe der Quelle project_documents (F2)."""
    p = w.projekt(w.a)
    o = _auftrag(w, p)
    d = w.dokument(w.a)
    werte = dict(customer_id=w.a.id, art="dokument", quelle="customer_documents", quelle_id=d.id, titel="Plan", datum=d.document_date,
                 freigegeben_am=JETZT, freigegeben_von_name="Büro", auftrag_id=o.id)
    with pytest.raises(IntegrityError):
        w.db.execute(insert(PortalFreigabe).values(**werte))
    w.db.rollback()
    pd_ = w.projektdokument(p)
    w.db.execute(insert(PortalFreigabe).values(**dict(werte, quelle="project_documents", quelle_id=pd_.id)))
    w.db.commit()


def test_auftrag_der_freigabe_steht_fest(w):
    """Nach dem Freigeben ändert kein Weg den Auftrag (auch nicht auf leer) -- nur Zurücknehmen und neu freigeben."""
    p = w.projekt(w.a)
    o, o2 = _auftrag(w, p), _auftrag(w, p)
    d = w.projektdokument(p)
    assert _freigeben(w, w.a, [d.id], o.id, titel="Plan").status_code == 200
    f = w.zeilen()[0]
    for neu in (o2.id, None):
        f.auftrag_id = neu
        with pytest.raises(ArchiveImmutableError, match="Auftrag einer Freigabe steht fest"):
            w.db.flush()
        w.db.rollback()
        f = w.zeilen()[0]
    assert f.auftrag_id == o.id
    f.titel = "Plan neu"  # andere Felder bleiben änderbar (die Sperre gilt nur dem Auftrag)
    w.db.commit()


# --- Freigeben mit Auftrag (Regel 25) --------------------------------------------------------------------------------------------------------------

def test_freigeben_mit_auftrag_des_projekts(w):
    p = w.projekt(w.a)
    o = _auftrag(w, p, titel="Steildach Süd")
    d = w.projektdokument(p)
    r = _freigeben(w, w.a, [d.id], o.id, titel="Plan")
    assert r.status_code == 200, r.text
    (f,) = w.zeilen()
    assert f.auftrag_id == o.id
    (e,) = [x for x in r.json()["eintraege"] if x["id"] == f.id]
    assert (e["auftrag"], e["gruppe"], e["gruppe_unter"]) == (o.order_number, f"Auftrag {o.order_number} · Steildach Süd", "Hafenweg 3, 12345 Musterstadt")


def test_ohne_auftrag_bleibt_leer(w):
    p = w.projekt(w.a)
    _auftrag(w, p)
    d = w.projektdokument(p)
    r = _freigeben(w, w.a, [d.id], None, titel="Plan")
    assert r.status_code == 200, r.text
    (f,) = w.zeilen()
    assert f.auftrag_id is None
    (e,) = r.json()["eintraege"]
    assert (e["auftrag"], e["gruppe"], e["gruppe_unter"]) == (None, "Hafenweg 3, 12345 Musterstadt", "ohne bestimmten Auftrag")


def test_fremder_auftrag_wie_unbekannt_404(w):
    """Regel 25: ein Auftrag eines anderen Projekts (auch desselben Kunden) und ein unbekannter -- beide 404 mit demselben Text, nichts angelegt."""
    p, anderes = w.projekt(w.a), w.projekt(w.a)
    _auftrag(w, p)
    fremd = _auftrag(w, anderes)
    fremd_kunde = _auftrag(w, w.projekt(w.b))
    d = w.projektdokument(p)
    antworten = [_freigeben(w, w.a, [d.id], aid, titel="Plan") for aid in (fremd.id, fremd_kunde.id, 2_000_000_000)]
    assert [(r.status_code, r.json()["detail"]) for r in antworten] == [(404, "Auftrag nicht gefunden.")] * 3
    assert w.zeilen() == []


def test_stornierter_auftrag_409(w):
    """F3: stornierte Aufträge sind nicht wählbar -- 409 mit Grund, nichts angelegt."""
    p = w.projekt(w.a)
    o = _auftrag(w, p, status="storniert")
    d = w.projektdokument(p)
    r = _freigeben(w, w.a, [d.id], o.id, titel="Plan")
    assert (r.status_code, r.json()["detail"]) == (409, pf.MELDUNG_AUFTRAG_STORNIERT)
    assert w.zeilen() == []


@pytest.mark.parametrize("status", ["abgeschlossen", "pausiert"])
def test_abgeschlossen_und_pausiert_waehlbar(w, status):
    """F3: ein abgeschlossener Auftrag ist wählbar (Fotos nach der Abnahme), ein pausierter ebenso."""
    p = w.projekt(w.a)
    o = _auftrag(w, p, status=status)
    d = w.projektdokument(p)
    r = _freigeben(w, w.a, [d.id], o.id, titel="Plan")
    assert r.status_code == 200, r.text
    assert w.zeilen()[0].auftrag_id == o.id


@pytest.mark.parametrize("quelle", ["customer_documents", "invoices"])
def test_auftrag_nur_bei_projektdateien_422(w, quelle):
    """Das Schema lehnt einen Auftrag an jeder anderen Quelle ab (422) -- der Auftrag kommt dort aus der Kette."""
    p = w.projekt(w.a)
    o = _auftrag(w, p)
    d = w.dokument(w.a)
    r = _freigeben(w, w.a, [d.id], o.id, quelle=quelle, titel="Plan")
    assert r.status_code == 422, r.text
    assert "nur für Dateien eines Projekts" in r.text
    assert w.zeilen() == []
    with pytest.raises(pf.FreigabeNicht, match="nur für Dateien eines Projekts"):  # zweite Sicherung in der Geschäftslogik
        pf.freigeben(w.db, w.a.id, "customer_documents", [d.id], "Plan", user_id=11, user_name="Auri", auftrag_id=o.id)


def test_mehrere_dateien_ein_auftrag(w):
    p = w.projekt(w.a)
    o = _auftrag(w, p)
    d1, d2 = w.projektdokument(p), w.projektdokument(p)
    r = _freigeben(w, w.a, [d1.id, d2.id], o.id)
    assert r.status_code == 200, r.text
    assert [z.auftrag_id for z in w.zeilen()] == [o.id, o.id]


def test_eine_fremde_datei_bricht_alle_ab(w):
    """Mehrere Dateien aus zwei Projekten mit dem Auftrag des einen: 404, keine Freigabe (alles oder nichts)."""
    p, q = w.projekt(w.a), w.projekt(w.a)
    o = _auftrag(w, p)
    d1, d2 = w.projektdokument(p), w.projektdokument(q)
    r = _freigeben(w, w.a, [d1.id, d2.id], o.id)
    assert r.status_code == 404, r.text
    assert w.zeilen() == []


# --- Vorbelegung vom Server ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("stati, vorbelegt", [
    ((), None),
    (("laeuft",), 0),
    (("laeuft", "laeuft"), None),
    (("storniert", "laeuft"), 1),
    (("storniert",), None),
    (("abgeschlossen",), 0),
])
def test_vorbelegung(w, stati, vorbelegt):
    """Liste: jeder nicht stornierte Auftrag des Projekts in der Reihenfolge des Anlegens; vorbelegt nur der einzige, sonst keiner."""
    p = w.projekt(w.a)
    auftraege = [_auftrag(w, p, status=s) for s in stati]
    d = w.projektdokument(p)
    u = _unterlage(w, "project_documents", d.id)
    erwartet = [o for o in auftraege if o.status != "storniert"]
    assert [x["id"] for x in u["auftraege"]] == [o.id for o in erwartet]
    assert u["vorbelegt"] == (auftraege[vorbelegt].id if vorbelegt is not None else None)


def test_text_der_auswahl(w):
    p = w.projekt(w.a)
    o1 = _auftrag(w, p, titel="Steildach")
    o2 = _auftrag(w, p, titel="", status="abgeschlossen")
    o3 = _auftrag(w, p, titel="Gaube", status="pausiert")
    d = w.projektdokument(p)
    assert [x["text"] for x in _unterlage(w, "project_documents", d.id)["auftraege"]] == [
        f"{o1.order_number} · Steildach", f"{o2.order_number} (abgeschlossen)", f"{o3.order_number} · Gaube (pausiert)"]


def test_andere_quellen_ohne_auswahl(w):
    d = w.dokument(w.a)
    u = _unterlage(w, "customer_documents", d.id)
    assert (u["auftraege"], u["vorbelegt"]) == (None, None)


# --- Gruppe im ERP nach dem Storno -----------------------------------------------------------------------------------------------------------------

def test_gruppe_bleibt_nach_dem_storno(w):
    """Wie jede andere Unterlage eines Auftrags: der Storno lässt die Freigabe stehen, unter derselben Gruppe (Antwort an den Betrieb)."""
    p = w.projekt(w.a)
    o = _auftrag(w, p, titel="Steildach")
    d = w.projektdokument(p)
    _freigeben(w, w.a, [d.id], o.id, titel="Plan")
    o.status = "storniert"
    w.db.commit()
    (e,) = w.client.get(w.url(w.a)).json()["eintraege"]
    assert (e["gruppe"], e["zustand"]) == (f"Auftrag {o.order_number} · Steildach", "wird_vorbereitet")


def test_auftrag_eines_anderen_projekts_ist_keine_gruppe(w):
    """Zweite Sicherung wie in portal_unterlagen(): steht (am Freigeben vorbei) der Auftrag eines anderen Projekts an der Freigabe, nennt eintrag() keinen."""
    p, q = w.projekt(w.a), w.projekt(w.a)
    fremd = _auftrag(w, q)
    d = w.projektdokument(p)
    w.db.execute(insert(PortalFreigabe).values(customer_id=w.a.id, art="dokument", quelle="project_documents", quelle_id=d.id, titel="Plan",
                                               datum=d.document_date, freigegeben_am=JETZT, freigegeben_von_name="Büro", auftrag_id=fremd.id))
    w.db.commit()
    (e,) = w.client.get(w.url(w.a)).json()["eintraege"]
    assert (e["auftrag"], e["gruppe_unter"]) == (None, "ohne bestimmten Auftrag")


# --- Dialog ----------------------------------------------------------------------------------------------------------------------------------------

def test_dialog_feld_auftrag():
    """Das Feld „Auftrag im Portal“ steht nur mit einer Liste vom Server; gesendet wird auftrag_id nur mit gewähltem Auftrag; „Wieder freigeben“ lädt die
    Liste vorher; an den Dateien kommt sie aus GET /api/portal-freigaben/unterlagen."""
    t = seitentext("_im_portal.html")[0]
    assert '<div class="ip-feld" id="imPortalAuftragBlock" hidden><label for="imPortalAuftragFeld">Auftrag im Portal</label><select id="imPortalAuftragFeld">' in t
    assert "block.hidden = !liste;" in t and "mitAuftrag: Array.isArray(a.auftraege)" in t
    assert "gewaehlt ? {auftrag_id: Number(gewaehlt)} : {}" in t
    assert "auftraege: info.auftraege, vorbelegt: info.vorbelegt" in t
    assert "ohne.selected = !optionen.some(o => o.selected);" in t
    c = seitentext("customer.html")[0]
    assert "return imPortalWiederOeffnen({kunde:customerId," in c and "imPortalOeffnen({kunde:customerId,quelle:e.quelle" not in c


# --- Migration e9c3b5a7d1f4 auf einem Bestand ------------------------------------------------------------------------------------------------------

def _probe(url, engine):
    # Seit 1.12.0 Kunde, Projekt, Angebot und Auftrag als Core-Insert (tests/bestand_alt.py): das ORM von heute schreibt die Spalten der E-Rechnung,
    # die es auf dem Stand VORHER noch nicht gibt.
    from tests.bestand_alt import auftrag_mit_nummer

    def auftrag(engine, nummer):
        with Session(engine) as db:
            return auftrag_mit_nummer(db, order_number=nummer)
    _ok(_alembic(url, "upgrade", VORHER))
    with Session(engine) as db:
        kat = db.scalar(select(DocumentCategory.id).order_by(DocumentCategory.id).limit(1))
        if kat is None:
            k = DocumentCategory(key="Sonstiges", label="Sonstiges")
            db.add(k)
            db.flush()
            kat = k.id
        db.commit()
    eins = auftrag(engine, "AUF-EINS")                     # ein Auftrag -> zugeordnet
    zwei = auftrag(engine, "AUF-ZWEI-1")                   # zwei laufende -> ohne
    storno = auftrag(engine, "AUF-STORNO-1")               # einer storniert, einer läuft -> der laufende
    nur_storno = auftrag(engine, "AUF-NUR-STORNO")         # nur storniert -> ohne
    with Session(engine) as db:
        def weiterer(b, nr, status="laeuft"):
            return auftrag_mit_nummer(db, order_number=nr, customer_id=b["customer"], project_id=b["project"], status=status)["order"]
        weiterer(zwei, "AUF-ZWEI-2")
        storno_laufend = weiterer(storno, "AUF-STORNO-2")
        dok = {}
        for name, b in (("eins", eins), ("zwei", zwei), ("storno", storno), ("nur_storno", nur_storno)):
            d = ProjectDocument(project_id=b["project"], category_id=kat, category="Sonstiges", original_filename="plan.pdf",
                                stored_filename=f"{name}-{uuid.uuid4().hex}", content_type="application/pdf", file_size=10)
            db.add(d)
            db.flush()
            dok[name] = d.id
        kd = CustomerDocument(customer_id=eins["customer"], category_id=kat, category="Sonstiges", original_filename="k.pdf",
                              stored_filename=f"k-{uuid.uuid4().hex}", content_type="application/pdf", file_size=10)
        db.add(kd)
        db.commit()
        kd_id = kd.id
    with engine.begin() as c:
        c.execute(text("UPDATE orders SET status = 'storniert' WHERE order_number IN ('AUF-STORNO-1', 'AUF-NUR-STORNO')"))
        einfuegen = text("INSERT INTO portal_freigaben (customer_id, art, quelle, quelle_id, titel, datum, freigegeben_am, freigegeben_von_name, "
                         "zurueckgenommen_am) VALUES (:k, 'dokument', :q, :i, :t, :d, :fa, 'Büro', :z)")
        zeilen = [("eins", eins, dok["eins"], None), ("zwei", zwei, dok["zwei"], None), ("storno", storno, dok["storno"], None),
                  ("storno_zurueck", storno, dok["storno"], datetime(2026, 11, 21, 10, 0)), ("nur_storno", nur_storno, dok["nur_storno"], None)]
        for name, b, qid, zurueck in zeilen:
            c.execute(einfuegen, {"k": b["customer"], "q": "project_documents", "i": qid, "t": name, "z": zurueck, "d": DATUM, "fa": JETZT})
        c.execute(einfuegen, {"k": eins["customer"], "q": "customer_documents", "i": kd_id, "t": "kunde", "z": None, "d": DATUM, "fa": JETZT})
    erg = _ok(_alembic(url, "upgrade", MIGRATION))
    assert ("Freigaben von Projektdateien: 5, davon einem Auftrag zugeordnet: 3, ohne bestimmten Auftrag: 2 "
            "(im Portal, nicht zurückgenommen: 4, davon zugeordnet: 2)") in erg.stdout + erg.stderr
    with engine.begin() as c:
        stand = dict(c.execute(text("SELECT titel, auftrag_id FROM portal_freigaben ORDER BY id")).all())
        assert stand == {"eins": eins["order"], "zwei": None, "storno": storno_laufend, "storno_zurueck": storno_laufend, "nur_storno": None, "kunde": None}
    with pytest.raises(IntegrityError):  # CHECK: kein Auftrag an anderen Quellen
        with engine.begin() as c:
            c.execute(text("UPDATE portal_freigaben SET auftrag_id = :o WHERE titel = 'kunde'"), {"o": eins["order"]})
    if not url.startswith("sqlite"):  # Fremdschlüssel (die Test-SQLite der Probe prüft keine -- Kindprozess ohne PRAGMA, tests/test_v739)
        with pytest.raises(IntegrityError):
            with engine.begin() as c:
                c.execute(text("UPDATE portal_freigaben SET auftrag_id = 2000000000 WHERE titel = 'zwei'"))
    else:
        with engine.connect() as c:
            fks = c.execute(text("SELECT \"table\", \"from\", \"to\" FROM pragma_foreign_key_list('portal_freigaben')")).all()
            assert ("orders", "auftrag_id", "id") in fks
    _ok(_alembic(url, "downgrade", VORHER))
    with engine.connect() as c:
        spalten = {r[1] for r in c.execute(text("PRAGMA table_info(portal_freigaben)"))} if url.startswith("sqlite") else set(
            c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'portal_freigaben' AND table_schema = current_schema()"))
            .scalars())
        assert "auftrag_id" not in spalten
        assert c.execute(text("SELECT count(*) FROM portal_freigaben")).scalar() == 6
    _ok(_alembic(url, "upgrade", "head"))


def test_migration_auf_einem_bestand_sqlite(tmp_path):
    url = f"sqlite:///{(tmp_path / 'auftrag.db').as_posix()}"
    engine = create_engine(url)
    try:
        _probe(url, engine)
    finally:
        engine.dispose()


def test_migration_auf_einem_bestand_postgresql():
    if not PG_URL:
        pytest.skip("ERP_TEST_POSTGRES_URL nicht gesetzt -- PostgreSQL-Testlauf ist bewusst opt-in.")
    schema = f"pgtest_mig_auftrag_{uuid.uuid4().hex[:8]}"
    admin = create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path={schema}"
    engine = create_engine(PG_URL, connect_args={"options": f"-csearch_path={schema}", "application_name": schema})
    try:
        _probe(url, engine)
        with engine.connect() as c:  # die Funktion trägt nach dem Upgrade die neue Fassung (Text wie in app/portal/unterlagen.py)
            quelle = c.execute(text("SELECT prosrc FROM pg_proc WHERE proname = 'portal_unterlagen' AND pronamespace = current_schema()::regnamespace"))
            assert "fa.order_number" in quelle.scalar()
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = :s AND pid <> pg_backend_pid()"),
                         {"s": schema})
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()
