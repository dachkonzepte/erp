"""Version 1.11.92 -- überall 25 MB (Antwort 2 des Betriebs vom 10.12.2026: „Überall 25 MB: die Grenzen der App (Kunde, Projekt, Objekt 50 MB; Abnahme und
Mangel zusammen 30 MB) auf 25 MB senken, Dialoge entsprechend.“).

    nginx         die Grenze steht in scripts/server/nginx-erp.conf (client_max_body_size 25M = 25 MiB); der Baustein prüft dieselbe (test_v878)
    je Datei      Kunde, Projekt (auch der Lieferschein der Arbeitsvorbereitung), Objekt (auch aus /mobil): MAX_UPLOAD_BYTES = 25 MiB wie nginx; die
                  Meldung 413 nennt die Grenze aus der Konstante („Datei ist größer als 25 MB.“), keine Zahl von Hand
    zusammen      Abnahme und Mangel zählen wie ihre Grenze je Datei (15 MB) in 1.000.000 Bytes: MAX_TOTAL_BYTES = 25.000.000 -- mit dem Rahmen je Datei und
                  den übrigen Feldern bleibt eine Anfrage darunter auch unter der Grenze von nginx; der Dialog nennt „zusammen 25 MB“
    Wächter       keine Grenze der App fürs Hochladen (MAX_…BYTES unter app/) liegt über der von nginx
"""

import ast
import io
import re
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.datastructures import Headers, UploadFile

ROOT = Path(__file__).resolve().parent.parent
MIB = 1024 * 1024
RAHMEN = 512  # je Eintrag eines FormData, wie der Baustein schätzt (app/templates/_speichern.html)
FELDER = 64 * 1024  # die übrigen Felder eines Formulars (Text), großzügig


def _nginx() -> int:
    conf = (ROOT / "scripts" / "server" / "nginx-erp.conf").read_text(encoding="utf-8")
    m = re.findall(r"client_max_body_size (\d+)M;", conf)
    assert len(m) == 1, m
    return int(m[0]) * MIB


def _grenzen() -> dict[str, int]:
    """Jede Konstante MAX_…BYTES auf Modulebene unter app/ mit ihrem Wert (über den Import, nicht den Text)."""
    import importlib

    werte = {}
    for datei in sorted((ROOT / "app").rglob("*.py")):
        baum = ast.parse(datei.read_text(encoding="utf-8"))
        namen = [z.id for k in baum.body if isinstance(k, ast.Assign) for z in k.targets
                 if isinstance(z, ast.Name) and re.fullmatch(r"MAX_\w*BYTES", z.id)]
        if not namen:
            continue
        modul = importlib.import_module(".".join(datei.relative_to(ROOT).with_suffix("").parts))
        for name in namen:
            werte[f"{modul.__name__}.{name}"] = getattr(modul, name)
    return werte


def test_keine_grenze_ueber_der_von_nginx():
    grenze = _nginx()
    werte = _grenzen()
    assert len(werte) >= 15, sorted(werte)  # der Wächter findet sie (Gegenprobe gegen ein leeres Ergebnis)
    assert {n: w for n, w in werte.items() if w > grenze} == {}


@pytest.mark.parametrize("modul", ["app.customer_documents", "app.project_documents", "app.property_documents"])
def test_je_datei_25_mib_wie_nginx(modul):
    import importlib

    assert importlib.import_module(modul).MAX_UPLOAD_BYTES == 25 * MIB == _nginx()


@pytest.mark.parametrize("modul", ["app.acceptances", "app.defects"])
def test_zusammen_25_mb_und_mit_rahmen_unter_nginx(modul):
    import importlib

    m = importlib.import_module(modul)
    assert m.MAX_TOTAL_BYTES == 25_000_000
    assert m.MAX_TOTAL_BYTES + m.MAX_FILES * RAHMEN + FELDER <= _nginx()  # was die App zusammen annimmt, nimmt auch nginx an


def test_dialoge_nennen_25_mb():
    """Die Dialoge von Abnahme und Mangel lesen max_total_mb aus den Optionen (_abnahme.html, _maengel.html) -- dort steht jetzt 25."""
    from app import acceptances, defects

    assert acceptances.MAX_TOTAL_BYTES // 1_000_000 == defects.MAX_TOTAL_BYTES // 1_000_000 == 25
    for vorlage, ausdruck in (("_abnahme.html", "${acceptanceOptions.max_total_mb} MB"), ("_maengel.html", "${o.max_total_mb} MB")):
        assert ausdruck in (ROOT / "app" / "templates" / vorlage).read_text(encoding="utf-8"), vorlage
    for datei, funktion in (("acceptances.py", "acceptance_options"), ("defects.py", "defect_options")):
        quelle = (ROOT / "app" / datei).read_text(encoding="utf-8")
        rumpf = quelle[quelle.index(f"def {funktion}("):]
        assert '"max_total_mb": MAX_TOTAL_BYTES // 1_000_000' in rumpf[:rumpf.index("\ndef ")], datei


ROUTER_413 = ["customers.py", "field_view.py", "projects.py", "property_documents.py", "work_preparation.py"]


@pytest.mark.parametrize("router", ROUTER_413)
def test_meldung_nennt_die_grenze_aus_der_konstante(router):
    """Jede 413 der fünf Wege mit MAX_UPLOAD_BYTES nennt die Grenze aus der Konstante -- keine Zahl von Hand (bis 1.11.91 „50 MB“)."""
    quelle = (ROOT / "app" / "routers" / router).read_text(encoding="utf-8")
    meldungen = re.findall(r'status_code=413,\s*detail=(f?"[^"]*")', quelle)
    assert meldungen, router
    assert all(m == 'f"Datei ist größer als {MAX_UPLOAD_BYTES // (1024 * 1024)} MB."' for m in meldungen), meldungen


def test_keine_50_mb_und_keine_30_mb_mehr_unter_app():
    treffer = [f"{p.relative_to(ROOT)}: {z.strip()}" for p in sorted((ROOT / "app").rglob("*")) if p.suffix in (".py", ".html")
               for z in p.read_text(encoding="utf-8").splitlines() if re.search(r"\b(50|30) MB\b", z)]
    assert treffer == []


def test_kunde_ueber_25_mb_wird_abgelehnt_mit_der_grenze(tmp_path):
    """Echter Aufruf: eine Datei mit 25 MiB + 1 Byte an den Weg der Kundenakte -> 413 „Datei ist größer als 25 MB.“, nichts abgelegt."""
    from sqlalchemy.orm import sessionmaker

    import app.customer_documents as customer_documents
    from app.database import Base
    from app.models import Customer, CustomerDocument
    from app.routers.customers import upload_customer_document
    from tests.aufraeumen import wegwerf_engine

    engine = wegwerf_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    alt = customer_documents.CUSTOMER_ROOT
    customer_documents.CUSTOMER_ROOT = tmp_path / "customer_files"
    try:
        kunde = Customer(name="Grenze Kunde", last_name="Grenze Kunde")
        db.add(kunde)
        db.commit()
        upload = UploadFile(filename="gross.pdf", file=io.BytesIO(b"\0" * (25 * MIB + 1)), headers=Headers({"content-type": "application/pdf"}))
        with pytest.raises(HTTPException) as fehler:
            upload_customer_document(kunde.id, upload, "Sonstiges", None, None, None, db)
        assert (fehler.value.status_code, fehler.value.detail) == (413, "Datei ist größer als 25 MB.")
        assert db.query(CustomerDocument).count() == 0
        assert not (tmp_path / "customer_files").exists() or not any((tmp_path / "customer_files").rglob("*.*"))
    finally:
        customer_documents.CUSTOMER_ROOT = alt
        db.close()
