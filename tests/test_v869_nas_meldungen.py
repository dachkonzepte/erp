"""Version 1.11.81 (NAS-Sicherung N-3c, NAS-7): der Hinweis „Meldungen des NAS ansehen“ auf „Start“ -- ab Montag (Europe/Berlin) für die Admins, bis einer
„Erledigt“ klickt, einmal je Woche für alle; nur, wo die Überwachung der Sicherung eingerichtet ist. Archiv „NAS-Sicherung“, „Umsetzung 1.11.81“;
Klicktest scripts/klicktest_nas_meldungen.py.
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app import berlin_time
from app import nas_meldungen as nm
from app.models import AuditLog, NasMeldungenErledigt
from app.routers.betrieb import router as betrieb_router
from tests.test_v380_nummern_eindeutig import _alembic, _ok

ROOT = Path(__file__).resolve().parents[1]
MONTAG = date(2026, 12, 7)
MIGRATION = "c4a8e2f6b9d1"
VORHER = "b7d4f2a8c6e3"
PG_URL = os.getenv("ERP_TEST_POSTGRES_URL")


@pytest.fixture
def eingerichtet(monkeypatch, tmp_path):
    """Die Überwachung ist eingerichtet (DK_SICHERUNG_STATUS) -- die Statusdateien braucht der Hinweis nicht."""
    monkeypatch.setenv("DK_SICHERUNG_STATUS", str(tmp_path / "dk-sicherung"))


def _uhr(monkeypatch, utc: datetime) -> None:
    monkeypatch.setattr(berlin_time, "_utc_now", lambda: utc.replace(tzinfo=timezone.utc))


def _eintraege(db) -> list[tuple]:
    return db.execute(select(AuditLog.action, AuditLog.entity_type, AuditLog.entity_id, AuditLog.entity_label, AuditLog.actor_name)
                      .where(AuditLog.entity_type == nm.ART).order_by(AuditLog.id)).all()


# --- 1. Woche und Fälligkeit ----------------------------------------------------------------------------------------------------------------------

def test_woche_von():
    assert [nm.woche_von(MONTAG + timedelta(days=n)) for n in range(8)] == [MONTAG] * 7 + [MONTAG + timedelta(days=7)]


def test_ohne_ueberwachung_kein_hinweis(db_session, monkeypatch):
    monkeypatch.delenv("DK_SICHERUNG_STATUS", raising=False)
    monkeypatch.setenv("ERP_ENV", "test")
    assert nm.faellig(db_session, MONTAG) is None and nm.stand(db_session, MONTAG) == {"nas_woche": None, "nas_text": None}
    with pytest.raises(nm.NichtEingerichtet):
        nm.erledigen(db_session, MONTAG, user_id=None, user_name="Anna", heute=MONTAG)
    assert db_session.scalar(select(func.count()).select_from(NasMeldungenErledigt)) == 0


def test_ab_montag_die_ganze_woche_bis_erledigt(db_session, eingerichtet):
    for n in range(7):                                                  # Montag bis Sonntag: dieselbe Woche, solange nicht erledigt
        assert nm.faellig(db_session, MONTAG + timedelta(days=n)) == MONTAG
    assert nm.stand(db_session, MONTAG + timedelta(days=5)) == {"nas_woche": MONTAG, "nas_text": nm.TEXT}
    nm.erledigen(db_session, MONTAG, user_id=None, user_name="Anna Admin", heute=MONTAG + timedelta(days=2))   # am Mittwoch erledigt
    assert [nm.faellig(db_session, MONTAG + timedelta(days=n)) for n in range(7)] == [None] * 7
    assert nm.faellig(db_session, MONTAG + timedelta(days=7)) == MONTAG + timedelta(days=7)                  # nächster Montag: wieder da


def test_montag_nach_berliner_zeit(db_session, eingerichtet, monkeypatch):
    _uhr(monkeypatch, datetime(2026, 12, 6, 23, 30))                     # Montag 00:30 Uhr in Berlin, in UTC noch Sonntag
    assert nm.faellig(db_session) == MONTAG
    nm.erledigen(db_session, MONTAG, user_id=None, user_name="Anna Admin")
    _uhr(monkeypatch, datetime(2026, 12, 13, 22, 59))                    # Sonntag 23:59 Uhr in Berlin
    assert nm.faellig(db_session) is None
    _uhr(monkeypatch, datetime(2026, 12, 13, 23, 0))                     # Montag 00:00 Uhr in Berlin
    assert nm.faellig(db_session) == MONTAG + timedelta(days=7)


def test_andere_woche_abgelehnt(db_session, eingerichtet):
    for woche in (MONTAG - timedelta(days=7), MONTAG + timedelta(days=1), MONTAG + timedelta(days=7)):
        with pytest.raises(nm.WocheVorbei):
            nm.erledigen(db_session, woche, user_id=None, user_name="Anna", heute=MONTAG + timedelta(days=3))
    assert db_session.scalar(select(func.count()).select_from(NasMeldungenErledigt)) == 0 and _eintraege(db_session) == []


def test_einmal_fuer_alle_mit_eintrag_in_der_historie(db_session, eingerichtet):
    nm.erledigen(db_session, MONTAG, user_id=None, user_name="Anna Admin", heute=MONTAG)
    nm.erledigen(db_session, MONTAG, user_id=None, user_name="Bernd Admin", heute=MONTAG)      # ein zweiter Admin, später: nichts mehr zu tun
    zeilen = db_session.execute(select(NasMeldungenErledigt.woche)).scalars().all()
    assert zeilen == [MONTAG]
    assert _eintraege(db_session) == [("nachgesehen und erledigt", "NAS-Meldungen", "2026-12-07", "Woche ab 07.12.2026", "Anna Admin")]


def test_zugleich_nur_ein_eintrag(db_session, eingerichtet, monkeypatch):
    """Zwei Admins klicken zugleich: beide sehen die Woche offen (faellig() vor dem Einfügen), der zweite scheitert an UNIQUE(woche) -- kein zweiter Eintrag,
    keine Ausnahme."""
    monkeypatch.setattr(nm, "faellig", lambda db, heute=None: nm.woche_von(heute))
    nm.erledigen(db_session, MONTAG, user_id=None, user_name="Anna Admin", heute=MONTAG)
    nm.erledigen(db_session, MONTAG, user_id=None, user_name="Bernd Admin", heute=MONTAG)
    assert db_session.scalar(select(func.count()).select_from(NasMeldungenErledigt)) == 1
    assert [z[-1] for z in _eintraege(db_session)] == ["Anna Admin"]


def test_tabelle_eine_zeile_je_woche(db_session):
    db_session.add(NasMeldungenErledigt(woche=MONTAG, erledigt_am=datetime(2026, 12, 7, 8, 0)))
    db_session.commit()
    db_session.add(NasMeldungenErledigt(woche=MONTAG, erledigt_am=datetime(2026, 12, 7, 9, 0)))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_text_ohne_inhalt_aus_ugos():
    assert nm.TEXT.startswith("Einmal je Woche in UGOS nachsehen") and "<" not in nm.TEXT and "http" not in nm.TEXT


# --- 2. Schnittstelle ----------------------------------------------------------------------------------------------------------------------------

def test_schnittstelle(threaded_db_session, router_test_client, eingerichtet, monkeypatch):
    _uhr(monkeypatch, datetime(2026, 12, 9, 8, 0))                      # Mittwoch, 09:00 Uhr in Berlin
    admin = router_test_client(threaded_db_session, betrieb_router, user_id=7, display_name="Anna Admin")
    antwort = admin.get("/api/betrieb/sicherung").json()
    assert (antwort["nas_woche"], antwort["nas_text"]) == ("2026-12-07", nm.TEXT)
    assert admin.post("/api/betrieb/nas-meldungen/erledigt", json={"woche": "2026-11-30"}).json() == {"detail": nm.VERALTET}
    assert admin.post("/api/betrieb/nas-meldungen/erledigt", json={"woche": "2026-11-30"}).status_code == 409
    assert admin.post("/api/betrieb/nas-meldungen/erledigt", json={"woche": "2026-12-07", "mehr": 1}).status_code == 422
    assert admin.post("/api/betrieb/nas-meldungen/erledigt", json={}).status_code == 422
    r = admin.post("/api/betrieb/nas-meldungen/erledigt", json={"woche": "2026-12-07"})
    assert r.status_code == 200 and (r.json()["nas_woche"], r.json()["nas_text"]) == (None, None) and "gruende" in r.json()
    assert admin.post("/api/betrieb/nas-meldungen/erledigt", json={"woche": "2026-12-07"}).status_code == 200      # zweiter Klick: nichts mehr
    assert admin.get("/api/betrieb/sicherung").json()["nas_woche"] is None
    assert [(a, n) for a, _, _, _, n in _eintraege(threaded_db_session)] == [("nachgesehen und erledigt", "Anna Admin")]
    assert threaded_db_session.scalar(select(AuditLog.actor_user_id).where(AuditLog.entity_type == nm.ART)) == 7


@pytest.mark.parametrize("rolle", ["buero_finanzen", "buero_auftrag", "field"])
def test_schnittstelle_nur_fuer_den_admin(threaded_db_session, router_test_client, eingerichtet, rolle):
    client = router_test_client(threaded_db_session, betrieb_router, role=rolle)
    assert client.get("/api/betrieb/sicherung").status_code == 403
    assert client.post("/api/betrieb/nas-meldungen/erledigt", json={"woche": nm.woche_von(berlin_time.berlin_today()).isoformat()}).status_code == 403
    assert threaded_db_session.scalar(select(func.count()).select_from(NasMeldungenErledigt)) == 0


def test_schnittstelle_ohne_ueberwachung(threaded_db_session, router_test_client, monkeypatch):
    monkeypatch.delenv("DK_SICHERUNG_STATUS", raising=False)
    monkeypatch.setenv("ERP_ENV", "test")
    admin = router_test_client(threaded_db_session, betrieb_router)
    assert admin.get("/api/betrieb/sicherung").json() == {"eingerichtet": False, "gruende": [], "nas_woche": None, "nas_text": None}
    r = admin.post("/api/betrieb/nas-meldungen/erledigt", json={"woche": nm.woche_von(berlin_time.berlin_today()).isoformat()})
    assert r.status_code == 409 and r.json() == {"detail": nm.NICHT_EINGERICHTET}


# --- 3. Seite -----------------------------------------------------------------------------------------------------------------------------------

def test_startseite():
    text = (ROOT / "app" / "templates" / "dashboard.html").read_text(encoding="utf-8")
    assert ('<div class="portal-stau hidden" id="nasMeldungen" role="status"><div class="portal-stau-text"><strong>Meldungen des NAS ansehen</strong>'
            '<div id="nasMeldungenText"></div></div><button type="button" class="secondary" data-klick="nas-meldungen-erledigt">Erledigt</button>'
            '<span class="portal-stau-meldung" id="nasMeldungenMeldung"></span></div>') in text
    zeigen = text[text.index("function sicherungZeigen("):]
    zeigen = zeigen[:zeigen.index("\n}\n")]
    assert "nasWoche=(d&&d.nas_woche)||null;" in zeigen and "getElementById('nasMeldungenText').textContent=(d&&d.nas_text)||'';" in zeigen
    assert "getElementById('nasMeldungen').classList.toggle('hidden',!nasWoche);" in zeigen and "innerHTML" not in zeigen
    erledigen = text[text.index("async function nasMeldungenErledigen("):]
    erledigen = erledigen[:erledigen.index("\n}\n")]
    # gesendet wird die Woche, die der Hinweis zeigt -- abschließend (Regel 29), im Bereich, den die Antwort ersetzt
    assert "const body=JSON.stringify({woche:nasWoche});" in erledigen
    assert "abschliessen('sicherung',()=>api('/api/betrieb/nas-meldungen/erledigt',{method:'POST'" in erledigen
    assert "{anwenden:sicherungZeigen}" in erledigen and "catch(e){meldung.textContent=e.message;await sicherungHinweis()}" in erledigen
    assert "aktion('nas-meldungen-erledigt',nasMeldungenErledigen);" in text
    # gefragt wird nur als Admin -- dieselbe Anfrage wie die Warnungen der Sicherung (test_v852)
    hinweis = text[text.index("async function sicherungHinweis()"):]
    assert hinweis.index("role!=='admin'") < hinweis.index("api('/api/betrieb/sicherung')")


# --- 4. Migration c4a8e2f6b9d1 ------------------------------------------------------------------------------------------------------------------

def _probe(url, engine):
    _ok(_alembic(url, "upgrade", VORHER))
    assert "nas_meldungen_erledigt" not in inspect(engine).get_table_names()
    _ok(_alembic(url, "upgrade", MIGRATION))
    insp = inspect(engine)
    assert {c["name"]: c["nullable"] for c in insp.get_columns("nas_meldungen_erledigt")} == {"id": False, "woche": False, "erledigt_am": False}
    assert ["woche"] in [u["column_names"] for u in insp.get_unique_constraints("nas_meldungen_erledigt")]
    with engine.begin() as c:
        c.execute(text("INSERT INTO nas_meldungen_erledigt (woche, erledigt_am) VALUES ('2026-12-07', '2026-12-07 08:00:00')"))
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(text("INSERT INTO nas_meldungen_erledigt (woche, erledigt_am) VALUES ('2026-12-07', '2026-12-07 09:00:00')"))
    _ok(_alembic(url, "downgrade", VORHER))
    assert "nas_meldungen_erledigt" not in inspect(engine).get_table_names()
    _ok(_alembic(url, "upgrade", "head"))


def test_migration_sqlite(tmp_path):
    url = f"sqlite:///{(tmp_path / 'nas.db').as_posix()}"
    engine = create_engine(url)
    try:
        _probe(url, engine)
    finally:
        engine.dispose()


def test_migration_postgresql():
    if not PG_URL:
        pytest.skip("ERP_TEST_POSTGRES_URL nicht gesetzt -- PostgreSQL-Testlauf ist bewusst opt-in.")
    schema = f"pgtest_mig_nas_{uuid.uuid4().hex[:8]}"
    admin = create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path={schema}"
    engine = create_engine(PG_URL, connect_args={"options": f"-csearch_path={schema}", "application_name": schema})
    try:
        _probe(url, engine)
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = :n"), {"n": schema})
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()
