"""Version 1.11.66 (Antworten des Betriebs vom 03.12.2026 zum Bericht 1.11.65): K-5 auch beim Ändern, ein neuer Dialog beginnt ohne Kunden.

    K-5          nach jeder Änderung einer Kranvermietung steht ein Kran an ihr (an mindestens einem Tag, nach dem Gerätetyp, ist_kran()) -- Dialog
                 (PUT), Prüfen beim Ändern, Tag-Aktionen (Herausnehmen, Umsetzen) und Rückgängig; sonst 422 KRAN_FEHLT, nichts geändert. Auch eine
                 Änderung, die die Geräte nicht berührt (eine Kranvermietung ohne Kran aus dem Bestand: erst mit Kran änderbar). Ein Kran, der schon am
                 Einsatz steht, zählt auch inaktiv. Wird die Kranvermietung leer, fragt die Rückfrage nur „Löschen“ (behalten ginge nicht, 422).
                 1.9.263–1.11.65: geprüft nur beim Anlegen.
    Dialog       ein neuer Dialog beginnt ohne Kunden (Nebenbefund 2 zu 1.11.65): die Kundenauswahl kommt immer aus dem Einsatz, auch als Baustelle.
Im Browser: scripts/klicktest_kran_vorauswahl.py („Ändern“, „ohne Kunden“).
"""

import json
import re
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import OperationalResource, PlanningSlot, PlanningSlotResource
from app.planning import KRAN_FEHLT, EinsatzWirdLeer, GeraeteUngueltig, update_slot
from app.tag_aktionen import herausnehmen, rueckgaengig, tag_setzen, umsetzen, verschieben
from tests.test_v399_teil_updates_geld import im_browser, nur_mit_node
from tests.test_v634_geraete_je_einsatz import _geraet, _geraete
from tests.test_v640_kranvermietung import _miete, welt  # noqa: F401  (Fixture)
from tests.test_v660_besetzung_je_tag import _tag
from tests.test_v660_besetzung_je_tag import welt as tag_welt  # noqa: F401  (Fixture)
from tests.test_v667_tag_setzen import _einsatz as _tag_einsatz

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"


def _kran_raus(db, slot_id):
    """Eine Kranvermietung aus dem Bestand ohne Kran nachstellen (vor 1.11.65 möglich, 1.9.263–1.11.65 auch durch Ändern): die Zeile des Krans weg."""
    kran_ids = {r.id for r in db.scalars(select(OperationalResource)) if "kran" in (r.resource_type or "").lower()}
    for zeile in db.scalars(select(PlanningSlotResource).where(PlanningSlotResource.slot_id == slot_id).order_by(PlanningSlotResource.id)).all():
        if zeile.resource_id in kran_ids:
            db.delete(zeile)
    db.commit()


# --- Dialog (PUT) und Prüfen ----------------------------------------------------------------------------------------------------------------

def test_der_kran_bleibt_beim_aendern(welt):
    db, client = welt["db"], welt["client"]
    pritsche = _geraet(db, "F-1", "Pritsche")
    e = client.post("/api/planning/slots", json=_miete(welt, employee_ids=[welt["tom"].id])).json()
    url = f"/api/planning/slots/{e['id']}"
    for geraete in ([], [{"resource_id": pritsche}]):  # mit Bediener: nicht leer, aber ohne Kran
        r = client.put(url, json={"geraete": geraete, "trotzdem_planen": True})
        assert (r.status_code, r.json()["detail"]) == (422, KRAN_FEHLT), r.text
        assert _geraete(db, e["id"]) == [(welt["kran"], None)]
    r = client.put(url, json={"geraete": [{"resource_id": welt["kran"]}, {"resource_id": pritsche}], "trotzdem_planen": True})
    assert r.status_code == 200, r.text
    assert _geraete(db, e["id"]) == [(welt["kran"], None), (pritsche, None)]
    r = client.put(url, json={"geraete": [{"resource_id": pritsche}], "trotzdem_planen": True})  # der Kran heraus, die Pritsche bleibt: nein
    assert (r.status_code, r.json()["detail"]) == (422, KRAN_FEHLT), r.text


def test_der_kran_an_einem_tag_reicht(welt):
    """Geprüft wird am Einsatz, nicht je Tag -- wie beim Anlegen (1.11.65): ein Kran an einem Tag, der Bediener an beiden."""
    db, client = welt["db"], welt["client"]
    e = client.post("/api/planning/slots", json=_miete(welt, employee_ids=[welt["tom"].id])).json()
    r = client.put(f"/api/planning/slots/{e['id']}", json={"geraete": [{"resource_id": welt["kran"], "tage": [e["end_date"]]}], "trotzdem_planen": True})
    assert r.status_code == 200, r.text
    assert _geraete(db, e["id"]) == [(welt["kran"], [e["end_date"]])]


def test_jede_aenderung_braucht_den_kran_auch_ohne_geraete(welt):
    """Eine Kranvermietung ohne Kran aus dem Bestand: auch eine Notiz geht erst mit Kran (Antwort 1: vorher die nur lesende Abfrage im Server-Schritt)."""
    db, client = welt["db"], welt["client"]
    e = client.post("/api/planning/slots", json=_miete(welt, employee_ids=[welt["tom"].id])).json()
    _kran_raus(db, e["id"])
    url = f"/api/planning/slots/{e['id']}"
    r = client.put(url, json={"notes": "Bestand"})
    assert (r.status_code, r.json()["detail"]) == (422, KRAN_FEHLT), r.text
    db.expire_all()
    assert db.get(PlanningSlot, e["id"]).notes is None
    r = client.put(url, json={"notes": "Bestand", "geraete": [{"resource_id": welt["kran"]}], "trotzdem_planen": True})
    assert r.status_code == 200 and r.json()["notes"] == "Bestand", r.text


def test_ein_inaktiver_kran_am_einsatz_zaehlt(welt):
    """Aktiv geprüft wird, wer gewählt wird (_geraete_pruefen()); ein Kran, der schon dort steht, zählt auch inaktiv -- die Notiz geht."""
    db, client = welt["db"], welt["client"]
    e = client.post("/api/planning/slots", json=_miete(welt)).json()
    db.get(OperationalResource, welt["kran"]).active = False
    db.commit()
    r = client.put(f"/api/planning/slots/{e['id']}", json={"notes": "Kran in der Werkstatt"})
    assert r.status_code == 200, r.text


def test_pruefen_beim_aendern(welt):
    """Der Dialog prüft vor dem Speichern -- dieselbe Antwort, nichts geändert."""
    db, client = welt["db"], welt["client"]
    e = client.post("/api/planning/slots", json=_miete(welt, employee_ids=[welt["tom"].id])).json()
    r = client.post(f"/api/planning/slots/{e['id']}/pruefen", json={"geraete": []})
    assert (r.status_code, r.json()["detail"]) == (422, KRAN_FEHLT), r.text
    r = client.post(f"/api/planning/slots/{e['id']}/pruefen", json={"notes": "x"})
    assert r.status_code == 200, r.text
    assert _geraete(db, e["id"]) == [(welt["kran"], None)]


def test_leer_nur_loeschen(welt):
    db, client = welt["db"], welt["client"]
    e = client.post("/api/planning/slots", json=_miete(welt)).json()  # nur der Kran, kein Bediener
    url = f"/api/planning/slots/{e['id']}"
    r = client.put(url, json={"geraete": []})
    assert r.status_code == 409 and r.json()["rueckfrage"] == {"art": "einsatz_leer", "text": "Der Einsatz hat dann niemanden mehr.", "optionen": ["loeschen"]}, r.text
    r = client.put(url, json={"geraete": [], "wenn_leer": "behalten"})
    assert (r.status_code, r.json()["detail"]) == (422, KRAN_FEHLT), r.text
    assert _geraete(db, e["id"]) == [(welt["kran"], None)]
    r = client.put(url, json={"geraete": [], "wenn_leer": "loeschen"})
    assert r.status_code == 200 and r.json()["deleted"] is True, r.text
    db.expire_all()
    assert db.get(PlanningSlot, e["id"]) is None


def test_baustelle_fragt_weiter_beides(welt):
    db, client = welt["db"], welt["client"]
    e = client.post("/api/planning/slots", json={"order_id": welt["a"].id, "employee_ids": [welt["tom"].id], "start_date": _miete(welt)["start_date"],
                                                 "end_date": _miete(welt)["start_date"]}).json()
    r = client.put(f"/api/planning/slots/{e['id']}", json={"employee_ids": []})
    assert r.status_code == 409 and r.json()["rueckfrage"]["optionen"] == ["loeschen", "behalten"], r.text
    with pytest.raises(EinsatzWirdLeer) as fehler:
        update_slot(db, e["id"], employee_ids=[])
    assert fehler.value.optionen == ("loeschen", "behalten")


# --- Tag-Aktionen und Rückgängig ------------------------------------------------------------------------------------------------------------

def _miete_am_auftrag(w, von=0, bis=1, geraete=None, personen=None):
    return _tag_einsatz(w, "a", von, bis, art="kranvermietung", geraete=geraete or [{"resource_id": w["kran"]}], personen=personen)


def test_herausnehmen(tag_welt):  # noqa: F811
    w, db = tag_welt, tag_welt["db"]
    slot = _miete_am_auftrag(w, personen={"tom": None})
    with pytest.raises(GeraeteUngueltig, match=re.escape(KRAN_FEHLT)):
        herausnehmen(db, slot_id=slot.id, resource_id=w["kran"], alle=True)
    assert _geraete(db, slot.id) == [(w["kran"], None)]
    herausnehmen(db, slot_id=slot.id, resource_id=w["kran"], tage=[_tag(0)])  # an einem Tag bleibt er: geht
    assert _geraete(db, slot.id) == [(w["kran"], [_tag(1).isoformat()])]
    assert herausnehmen(db, slot_id=slot.id, employee_id=w["tom"], alle=True)["aktion"] == "herausgenommen"  # der Bediener darf gehen


def test_herausnehmen_ueber_die_schnittstelle(tag_welt):  # noqa: F811
    w = tag_welt
    mit_bediener = _miete_am_auftrag(w, personen={"tom": None})
    r = w["client"].post(f"/api/planning/slots/{mit_bediener.id}/herausnehmen", json={"resource_id": w["kran"], "alle": True})
    assert (r.status_code, r.json()["detail"]) == (422, KRAN_FEHLT), r.text
    nur_kran = _tag_einsatz(w, "b", 3, 4, art="kranvermietung", geraete=[{"resource_id": w["kran"]}])
    r = w["client"].post(f"/api/planning/slots/{nur_kran.id}/herausnehmen", json={"resource_id": w["kran"], "alle": True})
    assert r.status_code == 409 and r.json()["rueckfrage"]["optionen"] == ["loeschen"], r.text
    r = w["client"].post(f"/api/planning/slots/{nur_kran.id}/herausnehmen", json={"resource_id": w["kran"], "alle": True, "wenn_leer": "behalten"})
    assert (r.status_code, r.json()["detail"]) == (422, KRAN_FEHLT), r.text
    r = w["client"].post(f"/api/planning/slots/{nur_kran.id}/herausnehmen", json={"resource_id": w["kran"], "alle": True, "wenn_leer": "loeschen"})
    assert r.status_code == 200 and r.json()["geloescht"] is True, r.text


def test_umsetzen_nimmt_der_quelle_den_kran(tag_welt):  # noqa: F811
    w, db = tag_welt, tag_welt["db"]
    slot = _miete_am_auftrag(w, personen={"tom": None})
    with pytest.raises(GeraeteUngueltig, match=re.escape(KRAN_FEHLT)):
        umsetzen(db, slot_id=slot.id, tage=[_tag(0), _tag(1)], ziel_tag=_tag(0), resource_id=w["kran"], ziel_order_id=w["b"].id)
    assert _geraete(db, slot.id) == [(w["kran"], None)]
    # im selben Einsatz auf einen anderen Tag: der Kran bleibt an der Kranvermietung
    assert umsetzen(db, slot_id=slot.id, tage=[_tag(0)], ziel_tag=_tag(2), resource_id=w["kran"], ziel_slot_id=slot.id, genau=True)["aktion"] == "umgesetzt"


def test_verschieben_behaelt_den_kran(tag_welt):  # noqa: F811
    w, db = tag_welt, tag_welt["db"]
    slot = _miete_am_auftrag(w)
    assert verschieben(db, slot_id=slot.id, auf=_tag(3), trotzdem_planen=True)["aktion"] == "verschoben"
    assert _geraete(db, slot.id) == [(w["kran"], None)]


def test_rueckgaengig_ohne_kran_abgelehnt(tag_welt):  # noqa: F811
    """Rückgängig ist eine Änderung: ein Bestand ohne Kran bekommt per „Tag setzen“ den Kran -- die Umkehrung nähme ihn wieder, 422, nichts geändert."""
    w, db = tag_welt, tag_welt["db"]
    slot = _miete_am_auftrag(w, bis=0, geraete=[{"resource_id": w["kran"]}, {"resource_id": w["pritsche"]}])
    _kran_raus(db, slot.id)
    gesetzt = tag_setzen(db, order_id=w["a"].id, tag=_tag(0), resource_id=w["kran"], slot_id=slot.id)
    assert gesetzt["aktion"] == "dazu" and gesetzt["umkehrung"], gesetzt
    with pytest.raises(GeraeteUngueltig, match=re.escape(KRAN_FEHLT)):
        rueckgaengig(db, schritte=gesetzt["umkehrung"]["body"]["schritte"])
    assert sorted(_geraete(db, slot.id)) == sorted([(w["kran"], None), (w["pritsche"], None)])


# --- Seite (node): Rückfrage nur mit „Löschen“, neuer Dialog ohne Kunden ------------------------------------------------------------------

LEER_VORBEREITUNG = "var leerWeiter=null; var leerDialog={open:false,showModal(){this.open=true},close(){this.open=false}}; var AUFRUFE = AUFRUFE || [];"


@nur_mit_node
def test_rueckfrage_nur_loeschen():
    [kran, baustelle] = im_browser("planning.html", ["leerFrage", "leerEntscheiden"], LEER_VORBEREITUNG, (
        "const weiter=w=>{AUFRUFE.push('weiter '+w)};"
        "leerFrage({status:409,rueckfrage:{art:'einsatz_leer',text:'Der Einsatz hat dann niemanden mehr.',optionen:['loeschen']}},weiter);"
        "await leerEntscheiden('behalten');"
        "AUFRUFE.push([document.getElementById('leerBehalten').hidden,document.getElementById('leerHinweis').textContent]);"
        "leerFrage({status:409,rueckfrage:{art:'einsatz_leer',text:'Der Einsatz hat dann niemanden mehr.',optionen:['loeschen','behalten']}},weiter);"
        "AUFRUFE.push([document.getElementById('leerBehalten').hidden,document.getElementById('leerHinweis').textContent]);"
        "await leerEntscheiden('behalten');"))[:2]
    assert kran == [True, "Nichts ist gespeichert. Eine Kranvermietung braucht einen Kran – ohne lässt sie sich nur löschen. „Löschen“ nimmt sie aus der Plantafel."]
    assert baustelle == [False, "Nichts ist gespeichert. „Löschen“ nimmt den Einsatz aus der Plantafel, „Behalten“ lässt ihn mit dem zuletzt geleerten Tag "
                                "stehen („niemand“)."]


@nur_mit_node
def test_rueckfrage_behalten_verborgen_sendet_nicht():
    aufrufe = im_browser("planning.html", ["leerFrage", "leerEntscheiden"], LEER_VORBEREITUNG, (
        "const weiter=async w=>{AUFRUFE.push('weiter '+w)};"
        "leerFrage({status:409,rueckfrage:{art:'einsatz_leer',text:'x',optionen:['loeschen']}},weiter);"
        "await leerEntscheiden('behalten');await leerEntscheiden('loeschen');"))
    assert aufrufe == ["weiter loeschen"]


def _auswahl_js() -> str:
    return "\n".join(re.findall(r"<script>(.*?)</script>", (TEMPLATES / "_auswahl.html").read_text(encoding="utf-8"), flags=re.S))


DIALOG_VORBEREITUNG = (
    "var kunden=null, orders=[], board={teams:[],settings:{}}, einsatz=null;"
    "function orderOptions(){return ''} function teamOptions(){return ''} function einsatzKopf(){} function zustandZeichnen(){}"
    "const esc=s=>String(s??'');"
)


@nur_mit_node
def test_neuer_dialog_beginnt_ohne_kunden():
    """Bis 1.11.65 füllte dialogFuellen() die Kundenauswahl nur bei einer Kranvermietung -- ein neuer Dialog als Baustelle behielt die Wahl des vorigen,
    der Wechsel auf Kranvermietung las sie wieder ein."""
    [baustelle, kran] = im_browser("planning.html", ["dialogFuellen", "uhrzeitFeld"], DIALOG_VORBEREITUNG + _auswahl_js(), (
        "document.getElementById('edKunde').innerHTML='<option value=\"7\" selected>Familie Sommer</option>';"  # die Wahl des vorigen Dialogs
        "einsatz={id:null,art:'baustelle',order_id:null,customer_id:null,titel:'',bezug:'kunde',start_date:'2026-11-10',end_date:'2026-11-10',"
        "status:'vorlaeufig',notes:'',planned_hours:null,travel:0,termin:null};dialogFuellen();"
        "AUFRUFE.push(document.getElementById('edKunde').innerHTML);"
        "kunden=[{id:7,name:'Familie Sommer',customer_number:'K-7'}];einsatz.art='kranvermietung';dialogFuellen();"
        "AUFRUFE.push(document.getElementById('edKunde').innerHTML);"))[:2]
    assert "Familie Sommer" not in baustelle and "Kunde wählen" in baustelle, baustelle
    assert "Familie Sommer" in kran and not re.search(r'value="7"[^>]*selected', kran), kran


def test_die_seite_traegt_die_optionen_des_servers():
    """Strukturtest: die Optionen der Rückfrage kommen vom Server (rueckfrage.optionen), die Seite verbirgt „Behalten“ danach."""
    html = (TEMPLATES / "planning.html").read_text(encoding="utf-8")
    funktion = re.search(r"function leerFrage\(e,weiter\)\{.*?\n", html).group(0)
    assert "e.rueckfrage.optionen" in funktion and "leerBehalten').hidden" in funktion
    assert json.dumps("leerHinweis")[1:-1] in html
