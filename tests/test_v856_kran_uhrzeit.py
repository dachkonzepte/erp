"""Version 1.11.67 (W1 Variante A, Entscheidungen K-1 bis K-3 und K-7 vom 30.11.2026; N2 und N3 aus dem Befund Kran-Kalender): eine Kranvermietung mit
Uhrzeit von–bis.

    Regel        nur an einer Kranvermietung mit genau einem Tag, beide Werte oder keiner, Stunde und Minute, „bis“ nach „von“ (app/kran_uhrzeit.py) --
                 Schema und Server mit denselben Sätzen. Ändern: ein zweiter Tag ohne geleerte Uhrzeit 422; geleert ganztägig; ein anderer Tag behält sie.
    Warnungen    zwei mit Uhrzeit ohne Überschneidung warnen nicht (Kran, Bediener), mit Überschneidung schon; gegen Ganztägiges der ganze Tag (K-2).
    Termine      ein Termin am Kran mit Uhrzeit zählt gegen eine Kranvermietung mit Uhrzeit nach Überschneidung, sonst als ganzer Tag; ein Termin bis 00:00
                 zählt den Folgetag nicht (N2).
    Tag-Aktionen Verschieben behält die Uhrzeit, Umsetzen auf einen Tag auch; ein Tag dazu macht ganztägig mit Hinweis, Rückgängig stellt sie wieder her (K-3).
    Kalender     der Termin im Kran-Kalender mit Uhrzeit, showAs „tentative“ bei vorläufig, „busy“ bei fest (K-7); Übernehmen behält die Uhrzeit (N3).
    Anzeige      slot_to_dict (zeit_von, zeit_bis, zeit_text), „Heute“ (angaben.uhrzeit), Balken, title, Dialog (node).
    Migration    a2c6e8f1d4b7: zwei Spalten an planning_slots, eine an calendar_events -- auf einem Bestand, hin und zurück (SQLite, PostgreSQL).
Im Browser: scripts/klicktest_kran_uhrzeit.py.
"""

import json
import os
import uuid
from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import create_engine, select, text, update

from app.berlin_time import berlin_today
from app.heute import einsatz_details
from app.kran_uhrzeit import (MITTERNACHT_BIS, UHRZEIT_EIN_TAG, UHRZEIT_FOLGE, UHRZEIT_MINUTEN, UHRZEIT_NUR_KRAN, UHRZEIT_PAAR, termin_uhrzeit,
                              ueberschneiden)
from app.main import create_customer
from app.models import CalendarEvent, PlanningSlot
from app.planning import einsatz_konflikte, geraete_termine
from app.schemas import CustomerCreate
from app.tag_aktionen import UHRZEIT_ENTFALLEN
from tests.test_v090_planning_board import setup_order
from tests.test_v380_nummern_eindeutig import _alembic, _ok
from tests.test_v399_teil_updates_geld import im_browser, nur_mit_node
from tests.test_v579_geraete_postfach import KRAN, _lauf
from tests.test_v579_geraete_postfach import welt as postfach_welt  # noqa: F401  (Fixture)
from tests.test_v633_besetzung_je_einsatz import _person
from tests.test_v640_kranvermietung import MONTAG, _miete, welt  # noqa: F401  (Fixture)

MIGRATION = "a2c6e8f1d4b7"
VORHER = "f6b1d8e3a925"
PG_URL = os.getenv("ERP_TEST_POSTGRES_URL")
DIENSTAG = MONTAG + timedelta(days=1)
MITTWOCH = MONTAG + timedelta(days=2)


def _tag(d: date) -> str:
    return d.isoformat()


def _vermietung(w, von="08:00", bis="12:00", tag=MONTAG, **mehr):
    """Eine Kranvermietung an einem Tag mit Uhrzeit (von/bis None: ganztägig)."""
    body = _miete(w, start_date=_tag(tag), end_date=_tag(tag), **mehr)
    if von is not None:
        body.update(zeit_von=von, zeit_bis=bis)
    r = w["client"].post("/api/planning/slots", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _slot(w, slot_id) -> PlanningSlot:
    w["db"].expire_all()
    return w["db"].get(PlanningSlot, slot_id)


# --- Regel ------------------------------------------------------------------------------------------------------------------------------------

def test_anlegen_mit_uhrzeit(welt):
    e = _vermietung(welt)
    assert (e["zeit_von"], e["zeit_bis"], e["zeit_text"]) == ("08:00", "12:00", "08:00–12:00")
    s = _slot(welt, e["id"])
    assert (s.zeit_von, s.zeit_bis) == (time(8), time(12))
    ganz = _vermietung(welt, None, None, tag=MITTWOCH)
    assert (ganz["zeit_von"], ganz["zeit_bis"], ganz["zeit_text"]) == (None, None, None)


@pytest.mark.parametrize("mehr, satz", [
    ({"zeit_von": "08:00"}, UHRZEIT_PAAR),
    ({"zeit_bis": "12:00"}, UHRZEIT_PAAR),
    ({"zeit_von": "12:00", "zeit_bis": "08:00"}, UHRZEIT_FOLGE),
    ({"zeit_von": "08:00", "zeit_bis": "08:00"}, UHRZEIT_FOLGE),
    ({"zeit_von": "08:00:30", "zeit_bis": "12:00"}, UHRZEIT_MINUTEN),
    ({"zeit_von": "08:00", "zeit_bis": "12:00", "end_date": "2026-11-03"}, UHRZEIT_EIN_TAG),
])
def test_anlegen_abgelehnt(welt, mehr, satz):
    body = {**_miete(welt, start_date=_tag(MONTAG), end_date=_tag(MONTAG)), **mehr}
    r = welt["client"].post("/api/planning/slots", json=body)
    assert r.status_code == 422 and satz in r.text, r.text


def test_baustelle_ohne_uhrzeit(welt):
    r = welt["client"].post("/api/planning/slots", json={"order_id": welt["a"].id, "team_id": welt["nord"].id, "start_date": _tag(MONTAG),
                                                         "end_date": _tag(MONTAG), "zeit_von": "08:00", "zeit_bis": "12:00"})
    assert r.status_code == 422 and UHRZEIT_NUR_KRAN in r.text, r.text


def test_aendern(welt):
    client = welt["client"]
    e = _vermietung(welt)
    url = f"/api/planning/slots/{e['id']}"
    r = client.put(url, json={"zeit_von": "09:00"})
    assert r.status_code == 422 and UHRZEIT_PAAR in r.text, r.text
    r = client.put(url, json={"end_date": _tag(DIENSTAG)})  # ein zweiter Tag, die Uhrzeit bleibt stehen -> abgelehnt, nichts geändert
    assert r.status_code == 422 and r.json()["detail"] == UHRZEIT_EIN_TAG, r.text
    assert (_slot(welt, e["id"]).end_date, _slot(welt, e["id"]).zeit_von) == (MONTAG, time(8))
    r = client.post(f"{url}/pruefen", json={"end_date": _tag(DIENSTAG)})  # Prüfen im Dialog ebenso
    assert r.status_code == 422 and r.json()["detail"] == UHRZEIT_EIN_TAG, r.text
    r = client.put(url, json={"zeit_von": "10:00", "zeit_bis": "14:30"})
    assert r.status_code == 200 and r.json()["zeit_text"] == "10:00–14:30", r.text
    r = client.put(url, json={"start_date": _tag(MITTWOCH), "end_date": _tag(MITTWOCH)})  # ein anderer Tag behält sie
    assert r.status_code == 200 and (r.json()["start_date"], r.json()["zeit_text"]) == (_tag(MITTWOCH), "10:00–14:30"), r.text
    r = client.put(url, json={"end_date": _tag(MITTWOCH + timedelta(days=1)), "zeit_von": None, "zeit_bis": None})  # geleert: ganztägig, zwei Tage
    assert r.status_code == 200 and (r.json()["end_date"], r.json()["zeit_von"]) == (_tag(MITTWOCH + timedelta(days=1)), None), r.text


def test_hilfen():
    assert ueberschneiden(datetime(2026, 11, 2, 8), datetime(2026, 11, 2, 12), datetime(2026, 11, 2, 11), datetime(2026, 11, 2, 14))
    assert not ueberschneiden(datetime(2026, 11, 2, 8), datetime(2026, 11, 2, 12), datetime(2026, 11, 2, 12), datetime(2026, 11, 2, 16))

    class T:  # ein Termin
        def __init__(self, a, b, ganz=False):
            self.start_at, self.end_at, self.all_day = a, b, ganz
    assert termin_uhrzeit(T(datetime(2026, 11, 4, 7, 15), datetime(2026, 11, 4, 11))) == (time(7, 15), time(11))
    assert termin_uhrzeit(T(datetime(2026, 11, 4, 18), datetime(2026, 11, 5))) == (time(18), MITTERNACHT_BIS)  # bis Mitternacht: 23:59
    assert termin_uhrzeit(T(datetime(2026, 11, 4, 18), datetime(2026, 11, 5, 8))) is None  # über zwei Tage: ganztägig
    assert termin_uhrzeit(T(datetime(2026, 11, 4), datetime(2026, 11, 4), ganz=True)) is None


# --- Warnungen (K-2) -----------------------------------------------------------------------------------------------------------------------------

def test_zwei_mit_uhrzeit_ohne_ueberschneidung_warnen_nicht(welt):
    db, tom = welt["db"], welt["tom"]
    erste = _vermietung(welt, "08:00", "12:00", employee_ids=[tom.id])
    zweite = _vermietung(welt, "12:00", "16:00", employee_ids=[tom.id])  # endet die eine, wenn die andere beginnt: keine Überschneidung
    for e in (erste, zweite):
        assert einsatz_konflikte(db, _slot(welt, e["id"]))["warnungen"] == []
    body = {**_miete(welt, start_date=_tag(MONTAG), end_date=_tag(MONTAG), employee_ids=[tom.id]), "zeit_von": "11:00", "zeit_bis": "13:00"}
    r = welt["client"].post("/api/planning/slots", json=body)  # überschneidet beide: Kran und Bediener doppelt
    assert r.status_code == 409 and sorted({w["type"] for w in r.json()["warnungen"]}) == ["employee", "resource"], r.text


def test_gegen_ganztaegiges_zaehlt_der_ganze_tag(welt):
    client, tom = welt["client"], welt["tom"]
    _vermietung(welt, "08:00", "12:00", employee_ids=[tom.id])
    # ganztägige Kranvermietung am selben Kran
    r = client.post("/api/planning/slots", json=_miete(welt, start_date=_tag(MONTAG), end_date=_tag(MONTAG)))
    assert r.status_code == 409 and [w["type"] for w in r.json()["warnungen"]] == ["resource"], r.text
    # Tom nachmittags auf einer ganztägigen Baustelle: gewarnt (K-2)
    r = client.post("/api/planning/slots", json={"order_id": welt["a"].id, "team_id": None, "besetzung": [{"employee_id": tom.id}],
                                                  "start_date": _tag(MONTAG), "end_date": _tag(MONTAG)})
    assert r.status_code == 409 and [w["type"] for w in r.json()["warnungen"]] == ["employee"], r.text


def test_zustand_im_dialog(welt):
    client, tom = welt["client"], welt["tom"]
    _vermietung(welt, "08:00", "12:00", employee_ids=[tom.id])
    body = {**_miete(welt, start_date=_tag(MONTAG), end_date=_tag(MONTAG), employee_ids=[tom.id]), "zeit_von": "13:00", "zeit_bis": "16:00"}
    p = client.post("/api/planning/slots/pruefen", json=body).json()
    kran = next(g for g in p["geraete"] if g["id"] == welt["kran"])
    person = next(x for x in p["personen"] if x["id"] == tom.id)
    assert (kran["zustand"], kran["text"]) == ("belegt", "vermietet 02.11. 08:00–12:00")
    assert (person["zustand"], person["text"]) == ("belegt", "Kranvermietung 02.11. 08:00–12:00")
    assert p["warnungen"] == []
    p = client.post("/api/planning/slots/pruefen", json={**body, "zeit_von": "11:00"}).json()
    assert [g["zustand"] for g in p["geraete"] if g["id"] == welt["kran"]] == ["doppelt"]
    assert [x["zustand"] for x in p["personen"] if x["id"] == tom.id] == ["doppelt"]


# --- Termine am Kran (N2, Uhrzeit) -----------------------------------------------------------------------------------------------------------

def _termin(w, titel, von, bis):
    r = w.client.post("/api/calendar-events", json={"title": titel, "start_at": von.isoformat(), "end_at": bis.isoformat(), "resource_id": w.kran.id})
    assert r.status_code == 200, r.text
    return r.json()


def _kunde(w):
    return create_customer(CustomerCreate(last_name=f"Mieter {uuid.uuid4().hex[:4]}"), w.db)


def _pw_vermietung(w, tag, von=None, bis=None, **mehr):
    body = {"art": "kranvermietung", "customer_id": _kunde(w).id, "geraete": [{"resource_id": w.kran.id}], "start_date": _tag(tag), "end_date": _tag(tag),
            **mehr}
    if von:
        body.update(zeit_von=von, zeit_bis=bis)
    return w.client.post("/api/planning/slots", json=body)


def test_termin_bis_mitternacht_zaehlt_den_folgetag_nicht(postfach_welt):  # noqa: F811
    """N2: ein Termin Montag 18:00 bis Dienstag 00:00 belegt den Montag, nicht den Dienstag (bis 1.11.66 warnte der Dienstag)."""
    w = postfach_welt
    _termin(w, "Abends", datetime(2026, 11, 2, 18), datetime(2026, 11, 3))
    r = _pw_vermietung(w, DIENSTAG)
    assert r.status_code == 200, r.text
    r = _pw_vermietung(w, MONTAG)
    assert r.status_code == 409 and [x["label"] for x in r.json()["warnungen"]] == ["Kran 30 m · Termin: Abends"], r.text


def test_termin_mit_uhrzeit_nach_ueberschneidung(postfach_welt):  # noqa: F811
    w = postfach_welt
    _termin(w, "Kran an Meier", datetime(2026, 11, 2, 8), datetime(2026, 11, 2, 10))
    assert _pw_vermietung(w, MONTAG, "10:00", "14:00").status_code == 200  # beginnt, wenn der Termin endet
    r = _pw_vermietung(w, MONTAG, "09:00", "11:00", trotzdem_planen=False)
    assert r.status_code == 409 and "Kran 30 m · Termin: Kran an Meier" in [x["label"] for x in r.json()["warnungen"]], r.text
    r = _pw_vermietung(w, MONTAG)  # ganztägig: der ganze Tag
    assert r.status_code == 409 and "Kran 30 m · Termin: Kran an Meier" in [x["label"] for x in r.json()["warnungen"]], r.text
    # im Dialog: ohne Überschneidung „belegt“ mit der Uhrzeit des Termins
    body = {"art": "kranvermietung", "customer_id": _kunde(w).id, "geraete": [{"resource_id": w.kran.id}], "start_date": _tag(MONTAG),
            "end_date": _tag(MONTAG), "zeit_von": "14:00", "zeit_bis": "16:00"}
    p = w.client.post("/api/planning/slots/pruefen", json=body).json()
    [kran] = [g for g in p["geraete"] if g["id"] == w.kran.id]
    assert kran["zustand"] == "belegt" and "Termin Kran an Meier 02.11. 08:00–10:00" in kran["text"], kran


# --- Tag-Aktionen (K-3) -------------------------------------------------------------------------------------------------------------------------

def test_tag_dazu_macht_ganztaegig_rueckgaengig_stellt_her(welt):
    client = welt["client"]
    e = _vermietung(welt, employee_ids=[welt["tom"].id])
    body = {"order_id": e["order_id"], "tag": _tag(DIENSTAG), "resource_id": welt["kran"]}
    p = client.post("/api/planning/tag-setzen", json={**body, "pruefen": True}).json()  # Prüfen nennt es, schreibt nichts
    hinweis = UHRZEIT_ENTFALLEN.format(zeit="08:00–12:00")
    assert p["hinweis"] == hinweis and _slot(welt, e["id"]).zeit_von == time(8), p
    r = client.post("/api/planning/tag-setzen", json=body)
    assert r.status_code == 200, r.text
    a = r.json()
    assert (a["aktion"], a["hinweis"]) == ("verlaengert", hinweis)
    s = _slot(welt, e["id"])
    assert (s.start_date, s.end_date, s.zeit_von, s.zeit_bis) == (MONTAG, DIENSTAG, None, None)
    schritte = a["umkehrung"]["body"]["schritte"]
    assert schritte[-1] == {"art": "uhrzeit", "slot_id": e["id"], "zeit_von": "08:00", "zeit_bis": "12:00"}  # zuletzt: erst die Tage, dann die Uhrzeit
    r = client.post(a["umkehrung"]["pfad"], json=a["umkehrung"]["body"])
    assert r.status_code == 200, r.text
    s = _slot(welt, e["id"])
    assert (s.start_date, s.end_date, s.zeit_von, s.zeit_bis) == (MONTAG, MONTAG, time(8), time(12))


def test_rueckgaengig_uhrzeit_nur_an_einem_tag(welt):
    client = welt["client"]
    e = _vermietung(welt, None, None)
    assert client.put(f"/api/planning/slots/{e['id']}", json={"end_date": _tag(DIENSTAG)}).status_code == 200
    r = client.post("/api/planning/rueckgaengig", json={"schritte": [{"art": "uhrzeit", "slot_id": e["id"], "zeit_von": "08:00", "zeit_bis": "12:00"}]})
    assert r.status_code == 422 and r.json()["detail"] == UHRZEIT_EIN_TAG, r.text
    assert _slot(welt, e["id"]).zeit_von is None


def test_verschieben_behaelt_die_uhrzeit(welt):
    client = welt["client"]
    e = _vermietung(welt, employee_ids=[welt["tom"].id])
    r = client.post(f"/api/planning/slots/{e['id']}/verschieben", json={"auf": _tag(MITTWOCH)})
    assert r.status_code == 200 and "hinweis" not in r.json(), r.text
    s = _slot(welt, e["id"])
    assert (s.start_date, s.end_date, s.zeit_von, s.zeit_bis) == (MITTWOCH, MITTWOCH, time(8), time(12))


def test_umsetzen(welt):
    """Der Kran allein auf den Dienstag: ein Tag, die Uhrzeit bleibt. Mit Tom, der am Montag bleibt: zwei Tage, ganztägig mit Hinweis."""
    client, kran = welt["client"], welt["kran"]
    allein = _vermietung(welt)
    r = client.post(f"/api/planning/slots/{allein['id']}/umsetzen", json={"tage": [_tag(MONTAG)], "ziel_tag": _tag(DIENSTAG), "resource_id": kran,
                                                                          "ziel_slot_id": allein["id"], "genau": True})
    assert r.status_code == 200 and "hinweis" not in r.json(), r.text
    s = _slot(welt, allein["id"])
    assert (s.start_date, s.end_date, s.zeit_von) == (DIENSTAG, DIENSTAG, time(8))
    mit = _vermietung(welt, "13:00", "15:00", tag=MITTWOCH, employee_ids=[welt["tom"].id])
    r = client.post(f"/api/planning/slots/{mit['id']}/umsetzen", json={"tage": [_tag(MITTWOCH)], "ziel_tag": _tag(MITTWOCH + timedelta(days=1)),
                                                                       "resource_id": kran, "ziel_slot_id": mit["id"], "genau": True})
    assert r.status_code == 200 and r.json()["hinweis"] == UHRZEIT_ENTFALLEN.format(zeit="13:00–15:00"), r.text
    assert _slot(welt, mit["id"]).zeit_von is None


# --- Kran-Kalender (K-7, N3) -------------------------------------------------------------------------------------------------------------------

def _termine(w, slot_id):
    w.db.expire_all()
    return list(w.db.scalars(select(CalendarEvent).where(CalendarEvent.planning_slot_id == slot_id).order_by(CalendarEvent.start_at)))


def _outlook(w):
    return sorted((e["subject"], e.get("isAllDay"), e.get("showAs")) for e in w.ms.postfach(KRAN).events.values())


def test_kalender_mit_uhrzeit_und_status(postfach_welt):  # noqa: F811
    w = postfach_welt
    r = _pw_vermietung(w, MONTAG, "08:00", "12:00")
    assert r.status_code == 200, r.text
    e = r.json()
    [t] = _termine(w, e["id"])
    assert (t.all_day, t.start_at, t.end_at, t.show_as) == (False, datetime(2026, 11, 2, 8), datetime(2026, 11, 2, 12), "tentative")
    [o] = w.ms.postfach(KRAN).events.values()
    assert (o.get("isAllDay"), o.get("showAs")) == (False, "tentative")
    assert w.client.put(f"/api/planning/slots/{e['id']}", json={"status": "fest"}).status_code == 200
    [t] = _termine(w, e["id"])
    assert t.show_as == "busy" and _outlook(w)[0][1:] == (False, "busy")
    # wieder ganztägig: der Termin auch
    assert w.client.put(f"/api/planning/slots/{e['id']}", json={"zeit_von": None, "zeit_bis": None}).status_code == 200
    [t] = _termine(w, e["id"])
    assert (t.all_day, t.start_at, t.end_at) == (True, datetime(2026, 11, 2), datetime(2026, 11, 2))
    assert _outlook(w)[0][1:] == (True, "busy")


def test_baustelle_auch_mit_status_in_outlook(postfach_welt):  # noqa: F811
    w = postfach_welt
    order = setup_order(w.db, uuid.uuid4().hex[:6])
    tom = _person(w.db, f"M-{uuid.uuid4().hex[:4]}", "Tom")
    r = w.client.post("/api/planning/slots", json={"order_id": order.id, "team_id": None, "besetzung": [{"employee_id": tom.id}], "status": "fest",
                                                    "start_date": _tag(MONTAG), "end_date": _tag(DIENSTAG), "geraete": [{"resource_id": w.kran.id}]})
    assert r.status_code == 200, r.text
    [t] = _termine(w, r.json()["id"])
    assert (t.all_day, t.show_as) == (True, "busy") and _outlook(w)[0][1:] == (True, "busy")


def test_uebernehmen_mit_uhrzeit(postfach_welt):  # noqa: F811
    """N3: ein Termin mit Uhrzeit an einem Tag wird eine Kranvermietung mit dieser Uhrzeit; bis Mitternacht bis 23:59; über zwei Tage ganztägig."""
    w = postfach_welt
    t1 = _termin(w, "Kran für Meier", datetime(2026, 11, 4, 7), datetime(2026, 11, 4, 11, 30))
    t2 = _termin(w, "Abends", datetime(2026, 11, 5, 18), datetime(2026, 11, 6))
    t3 = _termin(w, "Nacht", datetime(2026, 11, 9, 18), datetime(2026, 11, 10, 6))
    uhrzeit = {t["id"]: t["uhrzeit"] for t in geraete_termine(w.db, {w.kran.id}, date(2026, 11, 2), date(2026, 11, 13))}
    assert (uhrzeit[t1["id"]], uhrzeit[t2["id"]], uhrzeit[t3["id"]]) == (["07:00", "11:30"], ["18:00", "23:59"], None)  # was der Dialog zeigt
    ergebnis = []
    for t in (t1, t2, t3):
        p = w.client.post(f"/api/planning/kran-termine/{t['id']}/pruefen", json={"customer_id": _kunde(w).id})
        assert p.status_code == 200, p.text
        r = w.client.post(f"/api/planning/kran-termine/{t['id']}/kranvermietung", json={"customer_id": _kunde(w).id})
        assert r.status_code == 200, r.text
        ergebnis.append((r.json()["start_date"], r.json()["end_date"], r.json()["zeit_text"]))
    assert ergebnis == [("2026-11-04", "2026-11-04", "07:00–11:30"), ("2026-11-05", "2026-11-05", "18:00–23:59"), ("2026-11-09", "2026-11-10", None)]
    termin = w.db.get(CalendarEvent, t1["id"])
    w.db.refresh(termin)
    assert (termin.all_day, termin.start_at, termin.end_at) == (False, datetime(2026, 11, 4, 7), datetime(2026, 11, 4, 11, 30))


def test_der_abgleich_haelt_die_uhrzeit(postfach_welt):  # noqa: F811
    """Plantafel führend: wird der Termin in Outlook auf ganztägig gestellt, stellt der nächste Abgleich die Uhrzeit wieder her."""
    w = postfach_welt
    e = _pw_vermietung(w, MONTAG, "08:00", "12:00").json()
    [t] = _termine(w, e["id"])
    w.ms.postfach(KRAN).aendern(t.outlook_event_id, isAllDay=True, showAs="free")
    assert _lauf(w)["plantafel"] == 1
    [t] = _termine(w, e["id"])
    assert (t.all_day, t.start_at, t.show_as) == (False, datetime(2026, 11, 2, 8), "tentative")
    assert [x[1:] for x in _outlook(w)] == [(False, "tentative")]


def test_bestand_bekommt_show_as_beim_abgleich(postfach_welt):  # noqa: F811
    """Festlegung 1.11.67 Nr. 9 (Nachtrag): ein Termin der Plantafel von vor 1.11.67 (show_as leer, in Outlook ohne showAs) bekommt es beim nächsten
    Abgleich des Kran-Postfachs -- nachziehen() vor dem Abgleich, ohne dass jemand den Einsatz speichert."""
    w = postfach_welt
    heute = berlin_today()
    montag = heute + timedelta(days=7 - heute.weekday())  # nachziehen() nimmt Einsätze, die heute oder später enden
    e = _pw_vermietung(w, montag).json()
    [t] = _termine(w, e["id"])
    w.db.execute(update(CalendarEvent).where(CalendarEvent.id == t.id).values(show_as=None))  # der Stand nach der Migration
    w.db.commit()
    w.ms.postfach(KRAN).events[t.outlook_event_id].pop("showAs")
    assert [x[1:] for x in _outlook(w)] == [(True, None)]  # so stehen die Termine bis 1.11.66 in Outlook
    zaehler = _lauf(w)  # nachziehen() ändert den Termin im ERP, der Lauf sendet ihn (Outlook selbst ist unverändert: „plantafel“ zählt das nicht)
    w.db.refresh(t)
    assert t.show_as == "tentative" and not any(v for k, v in zaehler.items() if k.endswith("failed")), zaehler
    assert [x[1:] for x in _outlook(w)] == [(True, "tentative")]


# --- Heute ---------------------------------------------------------------------------------------------------------------------------------------

def test_heute_nennt_die_uhrzeit(welt):
    db, tom = welt["db"], welt["tom"]
    e = _vermietung(welt, employee_ids=[tom.id])
    zweite = _vermietung(welt, "13:00", "15:00", order_id=None, employee_ids=[tom.id])
    assert einsatz_details(db, tom.id, [_slot(welt, e["id"])], MONTAG)["uhrzeit"] == "08:00–12:00"
    assert einsatz_details(db, tom.id, [_slot(welt, zweite["id"]), _slot(welt, e["id"])], MONTAG)["uhrzeit"] == "08:00–12:00, 13:00–15:00"
    ganz = _vermietung(welt, None, None, tag=MITTWOCH, employee_ids=[tom.id])
    assert einsatz_details(db, tom.id, [_slot(welt, ganz["id"])], MITTWOCH)["uhrzeit"] is None


# --- Seite (node) ------------------------------------------------------------------------------------------------------------------------------

FUNKTIONEN = ["einsatzWerte", "terminWerte", "einsatzFragt", "einsatzBalken", "vornamen", "imStueck", "einsatzTitel", "slotHinweis", "fmt"]
VORBEREITUNG = ("var AUFRUFE = AUFRUFE || []; var einsatz = null, geaendert = new Set(), board = {teams: []};"
                "const KONFLIKT_ART={employee:'Person doppelt: ',resource:'Gerät doppelt: '};")


def _js(ablauf):
    return im_browser("planning.html", FUNKTIONEN, VORBEREITUNG, ablauf)


@nur_mit_node
def test_dialog_sendet_die_uhrzeit_zusammen():
    [neu, unveraendert, geaendert_, termin, baustelle, fragt] = _js(
        "einsatz={id:null,art:'kranvermietung',bezug:'kunde',customer_id:5,titel:'',order_id:null,besetzung:null,geraete:[{resource_id:2,tage:null}],"
        "start_date:'2026-11-02',end_date:'2026-11-02',status:'vorlaeufig',notes:'',planned_hours:null,travel:0,zeit_von:'08:00',zeit_bis:'12:00'};"
        "AUFRUFE.push(einsatzWerte());"
        "einsatz={...einsatz,id:7};geaendert=new Set();AUFRUFE.push(einsatzWerte());"
        "geaendert.add('zeit_von');einsatz.zeit_von=null;einsatz.zeit_bis=null;AUFRUFE.push(einsatzWerte());"
        "einsatz={...einsatz,id:null,termin:{titel:'x'},kran_termin_id:3,zeit_von:'07:00',zeit_bis:'11:00'};AUFRUFE.push(terminWerte(einsatzWerte()));"
        "einsatz={...einsatz,termin:null,art:'baustelle',order_id:4,team_id:null};AUFRUFE.push(einsatzWerte());"
        "einsatz={...einsatz,id:7,art:'kranvermietung'};geaendert=new Set(['zeit_von']);AUFRUFE.push(einsatzFragt());")
    assert (neu["zeit_von"], neu["zeit_bis"]) == ("08:00", "12:00")
    assert "zeit_von" not in unveraendert and "zeit_bis" not in unveraendert  # beim Bearbeiten nur, was geändert ist
    assert (geaendert_["zeit_von"], geaendert_["zeit_bis"]) == (None, None)  # immer zusammen, geleert = ganztägig
    assert "zeit_von" not in termin and "zeit_bis" not in termin  # aus einem Termin nimmt der Server die Uhrzeit vom Termin (N3)
    assert "zeit_von" not in baustelle
    assert fragt is True  # eine andere Uhrzeit prüft die Warnungen wie ein anderer Zeitraum


@nur_mit_node
def test_balken_und_title_mit_uhrzeit():
    slot = {"id": 1, "art": "kranvermietung", "status": "vorlaeufig", "status_label": "vorläufig", "art_label": "Kranvermietung", "project_number": "P-1",
            "project_name": "Kranvermietung", "customer_name": "Mieter", "start_date": "2026-11-02", "end_date": "2026-11-02", "zeit_text": "08:00–12:00",
            "employees": [{"id": 9, "name": "Tom Test", "vorname": "Tom"}], "resources": [{"id": 2, "name": "Kran 30 m"}], "conflicts": [], "team_id": None}
    ganz = {**slot, "zeit_text": None}
    [kolonne, person, ohne, titel] = _js(
        f"var s={json.dumps(slot)}, g={json.dumps(ganz)};"
        "AUFRUFE.push(einsatzBalken(s,'kolonne',null,null,null,null).text);"
        "AUFRUFE.push(einsatzBalken(s,'person',null,9,null,null).leise);"
        "AUFRUFE.push(einsatzBalken(g,'kolonne',null,null,null,null).text);"
        "AUFRUFE.push(einsatzTitel(s).split('\\n')[1]);")
    assert (kolonne, person, ohne) == ("Vermietung 08:00–12:00", "Vermietung 08:00–12:00", "Vermietung")
    assert titel == "02.11.–02.11. · 08:00–12:00 · Kranvermietung · vorläufig"


# --- Migration a2c6e8f1d4b7 --------------------------------------------------------------------------------------------------------------------

def _probe(url, engine):
    from tests.test_v633_besetzung_je_einsatz import _bestand
    _ok(_alembic(url, "upgrade", VORHER))
    b = _bestand(engine)
    with engine.begin() as c:  # ein Termin hat genau einen Besitzer (ck_calendar_events_besitzer) -- hier ein Gerät
        geraet = c.execute(text("INSERT INTO operational_resources (resource_number, resource_type, name, active, created_at, updated_at) "
                                "VALUES ('K-9', 'Kran', 'Kran', :a, '2026-09-01', '2026-09-01') RETURNING id"), {"a": True}).scalar()
        c.execute(text("INSERT INTO calendar_events (title, start_at, end_at, all_day, resource_id, is_private, external_source, created_at, updated_at) "
                       "VALUES ('Anruf', '2026-11-03 08:00:00', '2026-11-03 10:00:00', :f, :g, :f, 'outlook', '2026-09-01', '2026-09-01')"),
                  {"f": False, "g": geraet})
    _ok(_alembic(url, "upgrade", MIGRATION))
    with engine.begin() as c:
        assert c.execute(text("SELECT zeit_von, zeit_bis FROM planning_slots ORDER BY id")).all() == [(None, None)] * len(b["slots"])
        assert c.execute(text("SELECT show_as FROM calendar_events")).scalars().all() == [None]
        c.execute(text("UPDATE planning_slots SET zeit_von = '08:00:00', zeit_bis = '12:00:00' WHERE id = :s"), {"s": b["slots"][0]})
        c.execute(text("UPDATE calendar_events SET show_as = 'busy'"))
    _ok(_alembic(url, "downgrade", VORHER))
    with engine.connect() as c:
        spalten = {r[1] for r in c.execute(text("PRAGMA table_info(planning_slots)"))} if url.startswith("sqlite") else set(
            c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'planning_slots' AND table_schema = current_schema()"))
            .scalars())
        assert not {"zeit_von", "zeit_bis"} & spalten
        assert c.execute(text("SELECT title FROM calendar_events")).scalars().all() == ["Anruf"]
    _ok(_alembic(url, "upgrade", "head"))


def test_migration_auf_einem_bestand_sqlite(tmp_path):
    url = f"sqlite:///{(tmp_path / 'uhrzeit.db').as_posix()}"
    engine = create_engine(url)
    try:
        _probe(url, engine)
    finally:
        engine.dispose()


def test_migration_auf_einem_bestand_postgresql():
    if not PG_URL:
        pytest.skip("ERP_TEST_POSTGRES_URL nicht gesetzt -- PostgreSQL-Testlauf ist bewusst opt-in.")
    schema = f"pgtest_mig_uhrzeit_{uuid.uuid4().hex[:8]}"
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
            conn.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = :s AND pid <> pg_backend_pid()"),
                         {"s": schema})
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()
