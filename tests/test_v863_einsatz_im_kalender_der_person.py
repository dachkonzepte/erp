"""Version 1.11.74 (W2, K-6, K-8): Einsätze der Plantafel im Kalender einer Person -- gegen die Graph-Attrappe (tests/outlook_attrappe.py).

    Schalter    „Einsätze im Kalender“ am Konto: Vorgabe aus, nur Admin, nur mit Postfach und Mitarbeiter (422), je Mitarbeiter an einem Konto (409, auch
                ein inaktives), weggelassen = unverändert
    Termine     jeder Einsatz der Person (Baustelle und Kranvermietung) je Folge ihrer Tage ein Termin in ihrem Kalender (Besitzer das Konto), Inhalt wie
                im Kalender des Krans, geht sofort hinaus; Ändern verschiebt, Herausnehmen, Löschen und Storno nehmen ihn heraus
    K-8         eine Kranvermietung mit Bediener steht zweimal: am Kran und bei der Person
    Konto       Schalter aus, deaktivieren, Postfach weg -> alle Termine der Plantafel aus diesem Kalender; Schalter an, wieder aktiv -> die Einsätze ab
                heute; Mitarbeiter gewechselt -> die Einsätze der neuen Person; Löschen sperren sie nicht, sie gehen mit
    führend     in Outlook geändert oder gelöscht -> der nächste Abgleich des Kontos stellt den Stand der Plantafel her; der Büro-Kalender ändert nichts
    Tafel       in „Personen“ kein zweiter Termin neben dem Balken
    Cron        der Abgleich des Kontos zieht die Einsätze ab heute nach
    Migration   b7d4f2a8c6e3
"""

import os
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, func, select, text

from app.auftragsstatus import status_aendern, storno_zuruecknehmen
from app.berlin_time import berlin_today
from app.kran_kalender import konten_der_personen
from app.konto_loeschen import verwendungen
from app.main import create_customer
from app.models import AppUser, CalendarEvent, OutlookDeleteOrder
from app.outlook_calendar_sync import postfach_des_kontos, sync_postfach
from app.planning import personen_termine
from app.routers.calendar_events import PLANTAFEL_TERMIN
from app.routers.users import router as users_router
from app.schemas import CustomerCreate
from tests.test_v090_planning_board import setup_order
from tests.test_v297_outlook_calendar_sync import _make_user
from tests.test_v380_nummern_eindeutig import _alembic, _ok
from tests.test_v563_konflikte_beim_speichern import MONTAG, _kolonne, _person
from tests.test_v375_rechnungen_sperren import pg  # noqa: F401  (pg ist eine Fixture: Wegwerf-Schema, Regel 27)
from tests.test_v579_geraete_postfach import KRAN, welt  # noqa: F401  (welt ist eine Fixture)

MIGRATION = "b7d4f2a8c6e3"
VORHER = "e9c3b5a7d1f4"
PG_URL = os.getenv("ERP_TEST_POSTGRES_URL")
TOM, MIA = "tom@x.de", "mia@x.de"


@pytest.fixture
def w(welt):
    welt.ms.postfach(TOM)
    welt.ms.postfach(MIA)
    welt.tom = _person(welt.db, "M-T", "Tom")
    welt.mia = _person(welt.db, "M-M", "Mia")
    welt.konto = _make_user(welt.db, username="tom", mailbox=TOM, role="field")
    assert _setzen(welt, employee_id=welt.tom.id, einsaetze_im_kalender=True).status_code == 200
    return welt


def _konto(w, konto=None):
    w.db.expire_all()
    return w.db.get(AppUser, (konto or w.konto).id)


def _setzen(w, konto=None, client=None, **werte):
    """PUT /api/users/{id} wie die Seite: alle Felder des Formulars, dazu die geänderten."""
    k = _konto(w, konto)
    body = {"username": k.username, "display_name": k.display_name, "employee_id": k.employee_id, "role": k.role, "active": k.active,
            "outlook_mailbox": k.outlook_mailbox, "einsaetze_im_kalender": k.einsaetze_im_kalender, **werte}
    return (client or w.client).put(f"/api/users/{k.id}", json=body)


def _tag(n):
    return (MONTAG + timedelta(days=n)).isoformat()


def _einsatz(w, personen=None, *, von=0, bis=2, order=None, **mehr):
    """Ein Einsatz mit Kolonne (Tom, wenn nichts anderes gesagt) -- ohne Gerät."""
    order = order or setup_order(w.db, uuid.uuid4().hex[:6])
    team = _kolonne(w.db, uuid.uuid4().hex[:4], personen if personen is not None else [w.tom])
    r = w.client.post("/api/planning/slots", json={"order_id": order.id, "team_id": team.id, "start_date": von if isinstance(von, str) else _tag(von),
                                                   "end_date": bis if isinstance(bis, str) else _tag(bis), "planned_hours": "1", "geraete": [], **mehr})
    assert r.status_code == 200, r.text
    return r.json()


def _termine(w, slot_id, *, konto=None):
    w.db.expire_all()
    abfrage = select(CalendarEvent).where(CalendarEvent.planning_slot_id == slot_id)
    if konto is not None:
        abfrage = abfrage.where(CalendarEvent.owner_user_id == konto.id)
    return list(w.db.scalars(abfrage.order_by(CalendarEvent.start_at, CalendarEvent.id)))


def _outlook(w, adresse=TOM):
    """Die Termine im Postfach der Attrappe: (Betreff, ganztägig, erster Tag, Tag nach dem letzten bzw. Ende, showAs)."""
    return sorted((e["subject"], e.get("isAllDay"), e["start"]["dateTime"][:10], e["end"]["dateTime"][:10], e.get("showAs"))
                  for e in w.ms.postfach(adresse).events.values())


def _lauf(w, konto=None):
    return sync_postfach(w.db, postfach_des_kontos(_konto(w, konto)))


# --- Schalter --------------------------------------------------------------------------------------------------------------------------------

def test_vorgabe_aus_und_nur_der_admin(w):
    neu = _make_user(w.db, username="neu", mailbox=None)
    assert neu.einsaetze_im_kalender is False
    anlegen = w.client.post("/api/users", json={"username": "lea", "password": "Passwort123", "display_name": "Lea", "role": "field"})
    assert anlegen.status_code == 200 and anlegen.json()["einsaetze_im_kalender"] is False, anlegen.text
    buero = w.bauen(w.db, users_router, role="buero_finanzen")
    assert _setzen(w, neu, client=buero, einsaetze_im_kalender=True).status_code == 403
    assert _konto(w, neu).einsaetze_im_kalender is False


def test_nur_mit_postfach_und_mitarbeiter(w):
    ohne_postfach = _make_user(w.db, username="ohne", mailbox=None)
    r = _setzen(w, ohne_postfach, employee_id=w.mia.id, einsaetze_im_kalender=True)
    assert r.status_code == 422 and "Postfach und einen verknüpften Mitarbeiter" in r.json()["detail"], r.text
    ohne_mitarbeiter = _make_user(w.db, username="ohne2", mailbox=MIA)
    assert _setzen(w, ohne_mitarbeiter, einsaetze_im_kalender=True).status_code == 422
    # das Postfach wegnehmen, solange der Schalter an ist: 422 -- zusammen mit dem Schalter geht es
    assert _setzen(w, outlook_mailbox=None).status_code == 422
    assert (_konto(w).outlook_mailbox, _konto(w).einsaetze_im_kalender) == (TOM, True)
    anlegen = w.client.post("/api/users", json={"username": "lea", "password": "Passwort123", "display_name": "Lea", "role": "field",
                                                "einsaetze_im_kalender": True})
    assert anlegen.status_code == 422 and w.db.scalar(select(AppUser).where(AppUser.username == "lea")) is None


def test_je_mitarbeiter_an_einem_konto(w):
    zweites = _make_user(w.db, username="tom2", mailbox="tom2@x.de")
    r = _setzen(w, zweites, employee_id=w.tom.id, einsaetze_im_kalender=True)
    assert r.status_code == 409 and "„tom“" in r.json()["detail"], r.text
    assert _setzen(w, active=False).status_code == 200  # auch ein inaktives zählt: würde es wieder aktiv, stünden die Einsätze in zwei Kalendern
    assert _setzen(w, zweites, employee_id=w.tom.id, einsaetze_im_kalender=True).status_code == 409
    assert _setzen(w, zweites, employee_id=w.tom.id).status_code == 200  # dasselbe Konto ohne Schalter: frei


def test_weggelassen_bleibt(w):
    k = _konto(w)
    r = w.client.put(f"/api/users/{k.id}", json={"username": k.username, "display_name": "Tom T.", "employee_id": k.employee_id, "role": k.role,
                                                  "active": True, "outlook_mailbox": TOM})
    assert r.status_code == 200 and r.json()["einsaetze_im_kalender"] is True, r.text
    assert _konto(w).einsaetze_im_kalender is True


def test_zwei_konten_mit_schalter_keins(w):
    """Stünden doch zwei Konten derselben Person mit Schalter (von Hand in der Datenbank), steht der Einsatz in keinem -- nie in zwei."""
    zweites = _make_user(w.db, username="tom2", mailbox="tom2@x.de")
    zweites.employee_id, zweites.einsaetze_im_kalender = w.tom.id, True
    w.db.commit()
    assert konten_der_personen(w.db, {w.tom.id}) == {}
    e = _einsatz(w)
    assert [t for t in _termine(w, e["id"]) if t.owner_user_id is not None] == []


# --- Termine ---------------------------------------------------------------------------------------------------------------------------------

def test_einsatz_steht_im_kalender_der_person_und_geht_hinaus(w):
    e = _einsatz(w)
    [t] = _termine(w, e["id"])
    assert (t.owner_user_id, t.resource_id, t.all_day, t.external_source, t.show_as) == (w.konto.id, None, True, "erp", "tentative")
    assert (t.start_at, t.end_at) == (datetime(2026, 11, 2), datetime(2026, 11, 4))
    assert t.title == f"vorläufig: {e['order_number']} · {e['project_name']}" and "Besetzung: Tom Test" in t.notes and "Aus der Plantafel" in t.notes
    assert t.outlook_event_id and t.outlook_postfach == TOM
    assert _outlook(w) == [(t.title, True, "2026-11-02", "2026-11-05", "tentative")]


def test_ohne_schalter_kein_termin(w):
    assert _setzen(w, einsaetze_im_kalender=False).status_code == 200
    e = _einsatz(w)
    assert _termine(w, e["id"]) == [] and _outlook(w) == []


def test_je_folge_ihrer_tage_ein_termin(w):
    e = _einsatz(w, [w.mia], besetzung=[{"employee_id": w.mia.id}, {"employee_id": w.tom.id, "tage": [_tag(0), _tag(2)]}])
    assert [(t.start_at.date(), t.end_at.date()) for t in _termine(w, e["id"], konto=w.konto)] == [(MONTAG, MONTAG), (MONTAG + timedelta(days=2),) * 2]
    assert len(_outlook(w)) == 2


def test_kranvermietung_steht_beim_kran_und_beim_bediener(w):
    """K-8: im Büro-Kalender steht sie dann zweimal -- am Kran und bei der Person; mit Uhrzeit auch bei der Person mit Uhrzeit."""
    kunde = create_customer(CustomerCreate(last_name="Kranmieter"), w.db)
    r = w.client.post("/api/planning/slots", json={"art": "kranvermietung", "customer_id": kunde.id, "employee_ids": [w.tom.id],
                                                    "geraete": [{"resource_id": w.kran.id}], "start_date": _tag(1), "end_date": _tag(1),
                                                    "zeit_von": "08:00", "zeit_bis": "12:00"})
    assert r.status_code == 200, r.text
    termine = _termine(w, r.json()["id"])
    assert sorted((t.resource_id is not None, t.owner_user_id) for t in termine) == [(False, w.konto.id), (True, None)]
    [bei_tom] = [t for t in termine if t.owner_user_id == w.konto.id]
    assert bei_tom.title == "vorläufig: Kranvermietung · Kranmieter" and "Bediener: Tom Test" in bei_tom.notes
    assert (bei_tom.all_day, bei_tom.start_at, bei_tom.end_at) == (False, datetime(2026, 11, 3, 8), datetime(2026, 11, 3, 12))
    assert len(_outlook(w)) == 1 and len(w.ms.postfach(KRAN).events) == 1
    zeilen = [z for z in w.client.get("/api/calendar-events").json() if z["title"] == bei_tom.title]
    assert len(zeilen) == 2


def test_aendern_verschiebt_den_termin_und_fest(w):
    e = _einsatz(w)
    [vorher] = _termine(w, e["id"])
    kennung, termin_id = vorher.outlook_event_id, vorher.id
    r = w.client.put(f"/api/planning/slots/{e['id']}", json={"start_date": _tag(7), "end_date": _tag(8), "status": "fest", "trotzdem_planen": True})
    assert r.status_code == 200, r.text
    [t] = _termine(w, e["id"])
    assert (t.id, t.outlook_event_id, t.start_at.date(), t.end_at.date(), t.show_as) == (termin_id, kennung, MONTAG + timedelta(days=7),
                                                                                          MONTAG + timedelta(days=8), "busy")
    assert t.title == f"{e['order_number']} · {e['project_name']}"
    assert _outlook(w) == [(t.title, True, "2026-11-09", "2026-11-11", "busy")]


def test_herausnehmen_loeschen_und_storno(w):
    e = _einsatz(w, [w.tom, w.mia])
    assert len(_termine(w, e["id"], konto=w.konto)) == 1
    r = w.client.put(f"/api/planning/slots/{e['id']}", json={"employee_ids": [w.mia.id]})
    assert r.status_code == 200, r.text
    assert _termine(w, e["id"]) == [] and _outlook(w) == []
    assert w.db.scalar(select(OutlookDeleteOrder.id)) is None  # abgearbeitet
    order = setup_order(w.db, "storno")
    e = _einsatz(w, order=order)
    status_aendern(w.db, order.id, "storniert", "Kunde hat abgesagt")
    assert _termine(w, e["id"]) == [] and _outlook(w) == []
    storno_zuruecknehmen(w.db, order.id, "versehentlich")
    assert len(_termine(w, e["id"])) == 1 and len(_outlook(w)) == 1
    assert w.client.delete(f"/api/planning/slots/{e['id']}").status_code == 200
    assert _termine(w, e["id"]) == [] and _outlook(w) == []


# --- Konto -----------------------------------------------------------------------------------------------------------------------------------

def _heute_plus(n):
    return (berlin_today() + timedelta(days=n)).isoformat()


def test_schalter_aus_nimmt_alle_heraus_an_zieht_die_kuenftigen_nach(w):
    vorbei = _einsatz(w, von=_heute_plus(-20), bis=_heute_plus(-19))
    kuenftig = _einsatz(w, von=_heute_plus(10), bis=_heute_plus(11))
    assert len(_outlook(w)) == 2
    assert _setzen(w, einsaetze_im_kalender=False).status_code == 200
    assert _termine(w, vorbei["id"]) == [] and _termine(w, kuenftig["id"]) == [] and _outlook(w) == []  # auch der vergangene
    assert _setzen(w, einsaetze_im_kalender=True).status_code == 200
    assert _termine(w, vorbei["id"]) == [] and len(_termine(w, kuenftig["id"])) == 1  # ein vergangener bekommt keinen neuen
    assert len(_outlook(w)) == 1


def test_deaktivieren_und_wieder_aktiv(w):
    kuenftig = _einsatz(w, von=_heute_plus(3), bis=_heute_plus(3))
    assert w.client.post(f"/api/users/{w.konto.id}/deaktivieren").status_code == 200
    assert _termine(w, kuenftig["id"]) == [] and _outlook(w) == []
    assert _setzen(w, active=True).status_code == 200
    assert len(_termine(w, kuenftig["id"])) == 1 and len(_outlook(w)) == 1
    assert _setzen(w, active=False).status_code == 200  # auch über das Formular
    assert _termine(w, kuenftig["id"]) == [] and _outlook(w) == []


def test_postfach_weg_nimmt_heraus(w):
    e = _einsatz(w)
    assert len(_outlook(w)) == 1
    assert _setzen(w, outlook_mailbox=None, einsaetze_im_kalender=False).status_code == 200
    assert _termine(w, e["id"]) == [] and _outlook(w) == []


def test_mitarbeiter_gewechselt(w):
    bei_tom = _einsatz(w, von=_heute_plus(5), bis=_heute_plus(5))
    bei_mia = _einsatz(w, [w.mia], von=_heute_plus(6), bis=_heute_plus(6))
    assert [len(_termine(w, e["id"])) for e in (bei_tom, bei_mia)] == [1, 0]
    assert _setzen(w, employee_id=w.mia.id).status_code == 200
    assert [len(_termine(w, e["id"])) for e in (bei_tom, bei_mia)] == [0, 1]
    assert _outlook(w) == [(f"vorläufig: {bei_mia['order_number']} · {bei_mia['project_name']}", True, _heute_plus(6), _heute_plus(7), "tentative")]


def test_konto_loeschen_sperren_sie_nicht(w):
    e = _einsatz(w)
    assert len(_outlook(w)) == 1
    assert verwendungen(w.db, w.konto.id) == []
    w.client.post("/api/calendar-events", json={"title": "Zahnarzt", "start_at": "2026-11-05T09:00:00", "end_at": "2026-11-05T10:00:00",
                                                 "owner_user_id": w.konto.id})
    assert verwendungen(w.db, w.konto.id) == ["Kalendertermine"]  # ein eigener Termin sperrt weiter
    zahnarzt = w.db.scalar(select(CalendarEvent).where(CalendarEvent.title == "Zahnarzt"))
    w.db.delete(zahnarzt)
    w.db.commit()
    assert w.client.delete(f"/api/users/{w.konto.id}").status_code == 200
    assert _termine(w, e["id"]) == [] and [t for t in _outlook(w) if "Zahnarzt" not in t[0]] == []
    assert w.db.scalar(select(OutlookDeleteOrder.id)) is None


# --- Plantafel führend, Büro-Kalender, Tafel, Cron ------------------------------------------------------------------------------------------

def test_in_outlook_geaendert_oder_geloescht_stellt_der_abgleich_her(w):
    e = _einsatz(w)
    [t] = _termine(w, e["id"])
    titel = t.title
    w.ms.postfach(TOM).aendern(t.outlook_event_id, subject="Bin krank")
    assert _lauf(w)["plantafel"] == 1
    assert _outlook(w) == [(titel, True, "2026-11-02", "2026-11-05", "tentative")]
    w.ms.postfach(TOM).loeschen(_termine(w, e["id"])[0].outlook_event_id)
    assert _lauf(w)["plantafel"] == 1
    [neu] = _termine(w, e["id"])
    assert neu.id == t.id and _outlook(w) == [(titel, True, "2026-11-02", "2026-11-05", "tentative")]
    assert _lauf(w)["plantafel"] == 0  # danach Ruhe


def test_buero_kalender_aendert_ihn_nicht(w):
    e = _einsatz(w)
    [t] = _termine(w, e["id"])
    r = w.client.put(f"/api/calendar-events/{t.id}", json={"title": "anders"})
    assert r.status_code == 409 and r.json()["detail"] == PLANTAFEL_TERMIN == "Dieser Termin kommt aus der Plantafel (Einsatz) – bitte dort ändern oder löschen."
    assert w.client.delete(f"/api/calendar-events/{t.id}").status_code == 409


def test_tafel_zeigt_ihn_nicht_neben_dem_balken(w):
    _einsatz(w)
    w.client.post("/api/calendar-events", json={"title": "Zahnarzt", "start_at": "2026-11-03T09:00:00", "end_at": "2026-11-03T10:00:00",
                                                 "owner_user_id": w.konto.id})
    _mit_konto, termine = personen_termine(w.db, {w.tom.id}, MONTAG, MONTAG + timedelta(days=6))
    assert [t["titel"] for t in termine] == ["Zahnarzt"]


def test_der_abgleich_des_kontos_zieht_nach(w):
    """Ein Schalter, der ohne den Weg über die Benutzerverwaltung an ist (oder ein Postfach, das erst später antwortet): der Abgleich des Kontos legt die
    Termine der Einsätze ab heute an, ein vergangener bekommt keinen."""
    assert _setzen(w, einsaetze_im_kalender=False).status_code == 200
    vorbei = _einsatz(w, von=_heute_plus(-9), bis=_heute_plus(-8))
    kuenftig = _einsatz(w, von=_heute_plus(4), bis=_heute_plus(5))
    k = _konto(w)
    k.einsaetze_im_kalender = True
    w.db.commit()
    zaehler = _lauf(w)
    assert zaehler["pushed_created"] == 1, repr(sorted(zaehler.items()))
    assert _termine(w, vorbei["id"]) == [] and len(_termine(w, kuenftig["id"])) == 1 and len(_outlook(w)) == 1


# --- Migration b7d4f2a8c6e3 ------------------------------------------------------------------------------------------------------------------

def _probe(url, engine):
    from tests.test_v633_besetzung_je_einsatz import _bestand
    _ok(_alembic(url, "upgrade", VORHER))
    b = _bestand(engine)
    with engine.begin() as c:
        konto = c.execute(text("INSERT INTO app_users (username, password_hash, display_name, role, active, outlook_mailbox, created_at, updated_at) "
                               "VALUES ('tom', 'x', 'Tom', 'field', :a, 'tom@x.de', '2026-09-01', '2026-09-01') RETURNING id"), {"a": True}).scalar()
        geraet = c.execute(text("INSERT INTO operational_resources (resource_number, resource_type, name, active, created_at, updated_at) "
                                "VALUES ('K-9', 'Kran', 'Kran', :a, '2026-09-01', '2026-09-01') RETURNING id"), {"a": True}).scalar()
        c.execute(text("INSERT INTO calendar_events (title, start_at, end_at, all_day, owner_user_id, is_private, external_source, created_at, updated_at) "
                       "VALUES ('Zahnarzt', '2026-11-03 08:00:00', '2026-11-03 10:00:00', :f, :k, :f, 'erp', '2026-09-01', '2026-09-01')"),
                  {"f": False, "k": konto})
    _ok(_alembic(url, "upgrade", MIGRATION))
    with engine.begin() as c:
        assert c.execute(text("SELECT einsaetze_im_kalender FROM app_users")).scalars().all() in ([False], [0])  # der Bestand bleibt aus
        for titel, spalte, besitzer, kennung in (("Einsatz Tom", "owner_user_id", konto, "AAA"), ("Einsatz Kran", "resource_id", geraet, "BBB")):
            c.execute(text(f"INSERT INTO calendar_events (title, start_at, end_at, all_day, {spalte}, is_private, external_source, planning_slot_id, "
                           "outlook_event_id, outlook_postfach, created_at, updated_at) VALUES (:t, '2026-11-02 00:00:00', '2026-11-04 00:00:00', :w, :b, "
                           ":f, 'erp', :s, :k, :p, '2026-09-01', '2026-09-01')"),
                      {"t": titel, "w": True, "f": False, "b": besitzer, "s": b["slots"][0], "k": kennung, "p": "tom@x.de" if kennung == "AAA" else "kran@x.de"})
    _ok(_alembic(url, "downgrade", VORHER))
    with engine.connect() as c:
        spalten = {r[1] for r in c.execute(text("PRAGMA table_info(app_users)"))} if url.startswith("sqlite") else set(
            c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'app_users' AND table_schema = current_schema()"))
            .scalars())
        assert "einsaetze_im_kalender" not in spalten and "outlook_mailbox" in spalten
        assert c.execute(text("SELECT title FROM calendar_events ORDER BY id")).scalars().all() == ["Zahnarzt", "Einsatz Kran"]
        assert c.execute(text("SELECT postfach, outlook_event_id FROM outlook_delete_orders")).all() == [("tom@x.de", "AAA")]
    _ok(_alembic(url, "upgrade", "head"))


def test_migration_auf_einem_bestand_sqlite(tmp_path):
    url = f"sqlite:///{(tmp_path / 'person.db').as_posix()}"
    engine = create_engine(url)
    try:
        _probe(url, engine)
    finally:
        engine.dispose()


def test_migration_auf_einem_bestand_postgresql():
    if not PG_URL:
        pytest.skip("ERP_TEST_POSTGRES_URL nicht gesetzt -- PostgreSQL-Testlauf ist bewusst opt-in.")
    schema = f"pgtest_mig_person_{uuid.uuid4().hex[:8]}"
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


def test_seite_benutzer_sendet_den_schalter():
    """Die Seite: ein Häkchen im Formular, gefüllt beim Bearbeiten, gesendet mit den übrigen Feldern; die Liste nennt es am Mitarbeiter."""
    from tests import vorlagen_js as vj
    seite = vj.TEMPLATES.joinpath("users.html").read_text(encoding="utf-8")
    assert '<input id="einsaetzeImKalender" type="checkbox">' in seite
    assert "document.getElementById('einsaetzeImKalender').checked=!!u.einsaetze_im_kalender" in seite
    assert "einsaetze_im_kalender:document.getElementById('einsaetzeImKalender').checked" in seite
    assert 'data-einsaetze="${u.id}">Einsätze im Kalender</div>' in seite


# --- Gleichzeitig: Nachziehen und Speichern (PostgreSQL) ---------------------------------------------------------------------------------------

def test_postgresql_nachziehen_wartet_auf_das_speichern(pg):
    """Ein Speichern (hier: der Schalter am Konto, konto_abgleichen()) hält die Sperre der Arbeitsvorbereitung bis zu seinem Commit; der Abgleich des
    Kontos (nachziehen()) wartet darauf und sieht danach den Termin -- ein Termin, nicht zwei."""
    from decimal import Decimal

    from app.kran_kalender import konto_abgleichen, nachziehen
    from app.models import Employee
    from app.outlook_calendar_sync import Postfach
    from app.planning import create_slot
    from tests.test_v375_rechnungen_sperren import _run, _vorbereiten
    Session, order_id = pg
    tag = berlin_today() + timedelta(days=10)

    def aufbauen(s):
        tom = Employee(first_name="Tom", last_name="Test", employee_group="gewerblich", hourly_wage=Decimal("20"), weekly_hours=Decimal("40"))
        s.add(tom)
        s.flush()
        konto = AppUser(username="tom", display_name="Tom", role="field", active=True, password_hash="x", outlook_mailbox=TOM, employee_id=tom.id)
        s.add(konto)
        s.commit()
        slot = create_slot(s, order_id=order_id, team_id=None, start_date=tag, end_date=tag, besetzung=[{"employee_id": tom.id, "tage": None}],
                           planned_hours=Decimal("1"), trotzdem_planen=True)
        konto.einsaetze_im_kalender = True  # ohne den Weg über die Benutzerverwaltung: noch kein Termin
        s.commit()
        return {"konto": konto.id, "slot": slot.id}
    w = _vorbereiten(Session, aufbauen)

    def speichern(s):
        konto_abgleichen(s, s.get(AppUser, w["konto"]))
        s.commit()

    def abgleich(s):
        nachziehen(s, Postfach(TOM, konto=s.get(AppUser, w["konto"])))
        s.commit()
        return s.scalar(select(func.count()).select_from(CalendarEvent).where(CalendarEvent.planning_slot_id == w["slot"]))
    _, zweite = _run(Session, speichern, abgleich)
    assert zweite == 1
