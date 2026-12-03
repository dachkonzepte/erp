"""Version 1.11.65 (Befund Kran-Kalender, Entscheidungen K-4, K-5, K-9 vom 30.11.2026): „Kran vorauswählen“ und N1.

    Kran         ein Gerät mit „kran“ im Gerätetyp (K-4, ist_kran() -- wie das Zeichen auf der Tafel); der Name zählt nicht
    Server       eine Kranvermietung braucht beim Anlegen einen Kran, nicht nur irgendein Gerät (K-5): Anlegen, Prüfen im Dialog, Tag setzen (neu) und die
                 Übernahme eines Termins -- sonst 422 mit KRAN_FEHLT; ein Termin am Gerät ohne Kran lässt sich nicht übernehmen (409) und ist auf der
                 Tafel nicht „übernehmbar“. Ändern blieb bis 1.11.65 ohne diese Prüfung (wie seit 1.9.263 „Gerät nur beim Anlegen“); seit 1.11.66 auch
                 beim Ändern (tests/test_v854_kran_beim_aendern.py).
    Dialog       Kranvermietung (Menü oder Wechsel der Art): von den gewählten Geräten bleiben nur die Krane (N1: bis 1.11.64 blieben die Geräte der
                 Kolonne); ist keiner gewählt und gibt es genau einen aktiven, ist er vorgewählt, bei mehreren keiner -- in „+ Gerät“ stehen die Krane
                 oben. Zurück auf Baustelle: die Kolonne schlägt ihre Geräte vor (wie beim Öffnen).
Im Browser: scripts/klicktest_kran_vorauswahl.py (und klicktest_plantafel_dialog, „Kran“).
"""

import re
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.main import create_customer
from app.models import CalendarEvent, OperationalResource, Order, PlanningSlot, Project
from app.planning import KRAN_FEHLT, KRAN_TERMIN_KEIN_KRAN, GeraeteUngueltig, create_slot, planning_board, update_slot
from app.schemas import CustomerCreate
from app.tag_aktionen import tag_setzen
from tests.test_v399_teil_updates_geld import im_browser, nur_mit_node
from tests.test_v563_konflikte_beim_speichern import MONTAG
from tests.test_v579_geraete_postfach import welt as postfach_welt  # noqa: F401  (Fixture)
from tests.test_v634_geraete_je_einsatz import _geraet, _geraete
from tests.test_v640_kranvermietung import _miete, welt  # noqa: F401  (Fixture)
from tests.test_v667_tag_setzen import _einsatz as _tag_einsatz
from tests.test_v660_besetzung_je_tag import _tag
from tests.test_v660_besetzung_je_tag import welt as tag_welt  # noqa: F401  (Fixture)


def _zaehlen(db):
    db.expire_all()
    return tuple(db.scalar(select(func.count()).select_from(m)) for m in (Project, Order, PlanningSlot))


# --- Server: K-4, K-5 ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("typ, kran", [("Kran", True), ("Autokran", True), ("LKW mit Ladekran", True), ("Maschine", False), ("Fahrzeug", False)])
def test_kran_am_geraetetyp(welt, typ, kran):
    """K-4: ein Kran ist ein Gerät mit „kran“ im Gerätetyp; ein Gerät namens „Kran 2“ vom Typ „Maschine“ ist keiner (K-5)."""
    db, client = welt["db"], welt["client"]
    geraet = _geraet(db, "X-1", "Kran 2", typ=typ)
    vorher = _zaehlen(db)
    r = client.post("/api/planning/slots", json=_miete(welt, geraete=[{"resource_id": geraet}]))
    if kran:
        assert r.status_code == 200, r.text
    else:
        assert (r.status_code, r.json()["detail"]) == (422, KRAN_FEHLT), r.text
        assert _zaehlen(db) == vorher  # weder Projekt noch Auftrag noch Einsatz (eine Transaktion)


def test_mit_kran_und_weiterem_geraet(welt):
    db, client = welt["db"], welt["client"]
    pritsche = _geraet(db, "F-1", "Pritsche")
    r = client.post("/api/planning/slots", json=_miete(welt, geraete=[{"resource_id": pritsche}, {"resource_id": welt["kran"]}]))
    assert r.status_code == 200, r.text
    assert sorted(g["id"] for g in r.json()["resources"]) == sorted([pritsche, welt["kran"]])


def test_pruefen_lehnt_ebenso_ab(welt):
    db, client = welt["db"], welt["client"]
    pritsche = _geraet(db, "F-1", "Pritsche")
    r = client.post("/api/planning/slots/pruefen", json=_miete(welt, geraete=[{"resource_id": pritsche}]))
    assert (r.status_code, r.json()["detail"]) == (422, KRAN_FEHLT), r.text
    assert client.post("/api/planning/slots/pruefen", json=_miete(welt)).status_code == 200  # mit dem Kran


def test_ohne_geraet_derselbe_satz_im_schema_und_im_server(welt):
    db, client = welt["db"], welt["client"]
    r = client.post("/api/planning/slots", json=_miete(welt, geraete=[]))
    assert r.status_code == 422 and any(KRAN_FEHLT in f["msg"] for f in r.json()["detail"]), r.text  # das Schema (vor der Datenbank)
    with pytest.raises(GeraeteUngueltig, match=re.escape(KRAN_FEHLT)):
        create_slot(db, order_id=None, customer_id=welt["kunde"].id, team_id=None, art="kranvermietung", geraete=None,
                    start_date=MONTAG, end_date=MONTAG)


def test_ein_inaktiver_kran_zaehlt_nicht(welt):
    db, client = welt["db"], welt["client"]
    alt = _geraet(db, "K-9", "Alter Kran", aktiv=False, typ="Kran")
    r = client.post("/api/planning/slots", json=_miete(welt, geraete=[{"resource_id": alt}]))
    assert r.status_code == 422 and "nicht aktiv" in r.json()["detail"], r.text  # wie jedes inaktive Gerät


def test_aendern_ohne_kran_abgelehnt(welt):
    """Festlegung 1.11.65 Nr. 3 galt bis 1.11.65 (geprüft nur beim Anlegen); seit 1.11.66 (K-5 auch beim Ändern, Antwort 1 vom 03.12.2026) lehnt auch
    das Ändern ab, wenn danach kein Kran mehr an der Kranvermietung steht -- nichts geändert. Bis 1.11.65 hier: 200, die Pritsche statt des Krans."""
    db, client = welt["db"], welt["client"]
    pritsche = _geraet(db, "F-1", "Pritsche")
    slot = client.post("/api/planning/slots", json=_miete(welt)).json()
    r = client.put(f"/api/planning/slots/{slot['id']}", json={"geraete": [{"resource_id": pritsche}], "trotzdem_planen": True})
    assert r.status_code == 422 and r.json()["detail"] == KRAN_FEHLT, r.text
    assert _geraete(db, slot["id"]) == [(welt["kran"], None)]
    assert update_slot(db, slot["id"], geraete=[{"resource_id": welt["kran"]}, {"resource_id": pritsche}], trotzdem_planen=True) is not None


def test_tag_setzen_neue_kranvermietung_nur_mit_kran(tag_welt):  # noqa: F811
    """Tag setzen legt an einem Auftrag einer Kranvermietung mit einem Gerät eine neue an (Antwort 8) -- seit 1.11.65 nur mit einem Kran."""
    w, db = tag_welt, tag_welt["db"]
    _tag_einsatz(w, "a", 2, 2, art="kranvermietung", geraete=[{"resource_id": w["kran"]}])
    with pytest.raises(ValueError, match=re.escape(KRAN_FEHLT)):
        tag_setzen(db, order_id=w["a"].id, tag=_tag(4), resource_id=w["pritsche"])
    weiter = tag_setzen(db, order_id=w["a"].id, tag=_tag(4), resource_id=w["kran"])
    assert weiter["aktion"] == "neu" and db.get(PlanningSlot, weiter["slot_id"]).art == "kranvermietung"
    assert tag_setzen(db, order_id=w["a"].id, tag=_tag(4), resource_id=w["pritsche"])["aktion"] == "dazu"  # dazu an der neuen: erlaubt


# --- Server: Termin am Gerät ohne Kran ----------------------------------------------------------------------------------------------------------

def _buehne_mit_termin(w):
    """Ein Gerät mit Postfach, das kein Kran ist, und ein Termin direkt in seinem Kalender."""
    w.ms.postfach("buehne@x.de")
    buehne = w.client.post("/api/resources", json={"resource_number": "B-1", "resource_type": "Hebebühne", "name": "Hubbühne 20 m", "identifier": "B1"}).json()
    assert w.client.put(f"/api/outlook-sync-settings/geraete/{buehne['id']}", json={"outlook_mailbox": "buehne@x.de"}).status_code == 200
    r = w.client.post("/api/calendar-events", json={"title": "Anfrage Bühne", "start_at": "2026-11-10T08:00:00", "end_at": "2026-11-10T16:00:00",
                                                    "resource_id": buehne["id"]})
    assert r.status_code == 200, r.text
    return buehne["id"], r.json()["id"]


def test_termin_am_geraet_ohne_kran_nicht_uebernehmbar(postfach_welt):  # noqa: F811
    w = postfach_welt
    kunde = create_customer(CustomerCreate(last_name="Meier"), w.db)
    buehne, termin = _buehne_mit_termin(w)
    kran_termin = w.client.post("/api/calendar-events", json={"title": "Anfrage Kran", "start_at": "2026-11-11T08:00:00", "end_at": "2026-11-11T16:00:00",
                                                              "resource_id": w.kran.id}).json()["id"]
    vorher = _zaehlen(w.db)
    for weg in ("pruefen", "kranvermietung"):
        r = w.client.post(f"/api/planning/kran-termine/{termin}/{weg}", json={"customer_id": kunde.id})
        assert (r.status_code, r.json()["detail"]) == (409, KRAN_TERMIN_KEIN_KRAN), (weg, r.text)
    assert _zaehlen(w.db) == vorher and w.db.get(CalendarEvent, termin).planning_slot_id is None
    tafel = planning_board(w.db, MONTAG, MONTAG + timedelta(days=13))
    termine = {t["id"]: (t["uebernehmbar"], t["serie"]) for t in tafel["geraete_termine"]}
    assert termine == {termin: (False, False), kran_termin: (True, False)}
    assert w.db.get(OperationalResource, buehne).outlook_mailbox == "buehne@x.de"


# --- Dialog (node): kranVorauswahl(), artGeraete(), geraeteZumDazunehmen() --------------------------------------------------------------------

FUNKTIONEN = ["geraeteSortiert", "kranVorauswahl", "artGeraete", "geraeteZumDazunehmen"]
PRITSCHE = {"id": 1, "name": "Pritsche HS-DK 202", "kran": False}
KRAN = {"id": 2, "name": "Kran Böcker AHK 36", "kran": True}
AUTOKRAN = {"id": 3, "name": "Autokran LTM", "kran": True}
BUEHNE = {"id": 4, "name": "Hubbühne", "kran": False}


def _js(resources: list[dict], ablauf: str) -> list:
    import json
    return im_browser("planning.html", FUNKTIONEN, f"var board = {json.dumps({'resources': resources})}; var AUFRUFE = AUFRUFE || [];", ablauf)


@nur_mit_node
def test_ein_kran_vorgewaehlt_die_geraete_der_kolonne_fallen_weg():
    [ohne, mit_pritsche, mit_tagen, keiner] = _js([PRITSCHE, KRAN, BUEHNE], (
        "AUFRUFE.push(kranVorauswahl(null));"
        "AUFRUFE.push(kranVorauswahl([{resource_id:1,tage:null},{resource_id:4,tage:null}]));"  # N1: die Geräte der Kolonne
        "AUFRUFE.push(kranVorauswahl([{resource_id:1,tage:null},{resource_id:2,tage:['2026-11-10']}]));"
        "AUFRUFE.push(kranVorauswahl([]));"))
    assert ohne == mit_pritsche == keiner == [{"resource_id": 2, "tage": None}]
    assert mit_tagen == [{"resource_id": 2, "tage": ["2026-11-10"]}]  # ein schon gewählter Kran bleibt mit seinen Tagen


@nur_mit_node
def test_mehrere_krane_keiner_vorgewaehlt_ein_gewaehlter_bleibt():
    [ohne, gewaehlt, nur_pritsche] = _js([PRITSCHE, KRAN, AUTOKRAN], (
        "AUFRUFE.push(kranVorauswahl(null));"
        "AUFRUFE.push(kranVorauswahl([{resource_id:3,tage:null},{resource_id:1,tage:null}]));"
        "AUFRUFE.push(kranVorauswahl([{resource_id:1,tage:null}]));"))
    assert ohne == nur_pritsche == []
    assert gewaehlt == [{"resource_id": 3, "tage": None}]


@nur_mit_node
def test_ohne_kran_nichts_vorgewaehlt():
    assert _js([PRITSCHE, BUEHNE], "AUFRUFE.push(kranVorauswahl([{resource_id:1,tage:null}]));") == [[]]


@nur_mit_node
def test_wechsel_der_art():
    [kran, baustelle, baustelle_leer] = _js([PRITSCHE, KRAN], (
        "AUFRUFE.push(artGeraete('kranvermietung',[{resource_id:1,tage:null}]));"
        "AUFRUFE.push(artGeraete('baustelle',[{resource_id:2,tage:null}]));"
        "AUFRUFE.push(artGeraete('baustelle',null));"))
    assert kran == [{"resource_id": 2, "tage": None}]
    assert baustelle is None and baustelle_leer is None  # die Kolonne schlägt ihre Geräte vor (der Server, wie beim Öffnen)


@nur_mit_node
def test_plus_geraet_krane_zuerst():
    [kran, baustelle, ohne_gewaehlte] = _js([PRITSCHE, KRAN, AUTOKRAN, BUEHNE], (
        "AUFRUFE.push(geraeteZumDazunehmen([],true).map(r=>r.name));"
        "AUFRUFE.push(geraeteZumDazunehmen([],false).map(r=>r.name));"
        "AUFRUFE.push(geraeteZumDazunehmen([{id:3},{id:1}],true).map(r=>r.name));"))
    assert kran == ["Autokran LTM", "Kran Böcker AHK 36", "Hubbühne", "Pritsche HS-DK 202"]  # die Krane zuerst, je nach Namen
    assert baustelle == ["Autokran LTM", "Hubbühne", "Kran Böcker AHK 36", "Pritsche HS-DK 202"]  # nach Namen wie bisher
    assert ohne_gewaehlte == ["Kran Böcker AHK 36", "Hubbühne"]  # was gewählt ist, steht nicht darin
