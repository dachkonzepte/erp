"""Klicktest: „Kran vorauswählen“ und N1 im Einsatz-Dialog der Plantafel (1.11.65, Befund Kran-Kalender, K-4, K-5, K-9); seit 1.11.66 K-5 auch beim
Ändern, ein neuer Dialog ohne Kunden, ein Punkt am Ende der Meldung der Schemaprüfung.

Testdaten wie klicktest_plantafel_dialog (Zeichnung KW 45–46; Kolonne Süd mit Pritsche HS-DK 204 und dem Kran, Nord mit Pritsche HS-DK 202), dazu ein
zweiter Kran „Autokran LTM 1030“ (Gerätetyp „Autokran“), zuerst inaktiv. Stehende Uhr Di 03.11.2026 10:00.

    Ein Kran     Menü „Kranvermietung anlegen“: der einzige aktive Kran ist vorgewählt, „+ Gerät“ bietet nur noch die Pritschen an; mit Kunde gespeichert
                 (Gerät des Einsatzes: der Kran)
    N1           „+ Einsatz“, Kolonne Nord (Pritsche 202) -> Kranvermietung: die Pritsche fällt weg, der Kran ist gewählt -- und kein Kunde gewählt (seit
                 1.11.66: der vorige Dialog hatte „Familie Sommer“; bis 1.11.65 kam er mit); zurück auf Baustelle: die erste
                 Kolonne schlägt ihre Geräte vor (kein Kran); Kolonne Süd (Pritsche 204 und Kran) -> Kranvermietung: nur der Kran bleibt
    Zwei Krane   der Autokran aktiv: Menü -> kein Gerät vorgewählt, „+ Gerät“ mit den beiden Kranen oben; mit Kunde ohne Gerät und nur mit der Pritsche die
                 Meldung „Eine Kranvermietung braucht einen Kran …“ (Server, K-5; ohne Gerät die des Schemas, seit 1.11.66 mit einem Punkt); mit dem
                 Autokran gespeichert
    Gerätezeile  freie Zelle des Autokrans (Baustelle mit ihm) -> Kranvermietung: der Autokran bleibt
    Ändern       seit 1.11.66 (K-5 auch beim Ändern): im Dialog den Autokran abgewählt -> die Meldung, Speichern speichert nicht; den Autokran aus der Zelle
                 herausgenommen -> dieselbe Meldung; aus der ersten Kranvermietung (nur der Kran) den Kran herausgenommen -> die Rückfrage „niemand mehr“
                 nur mit „Löschen“, gelöscht
    Bilder       hell und dunkel; keine JS-Fehler

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_kran_vorauswahl.py [--app-port N] [--cdp-port N] [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import klicktest_main  # noqa: E402
from klicktest_plantafel_dialog import GERAETE_GEWAEHLT  # noqa: E402
from klicktest_plantafel_dialog import befuellen as dialog_befuellen  # noqa: E402
from klicktest_plantafel_tafel import BEREIT, HEUTE, UHR_MS  # noqa: E402

GELADEN = "typeof board!=='undefined'&&board&&board.slots&&!!document.querySelector('#planner .planner-row')"
WAHL = "[...document.getElementById('edGeraetWahl').options].slice(1).map(o=>o.textContent)"
MELDUNG = "document.getElementById('edMeldung').textContent"
KRAN_FEHLT = "Eine Kranvermietung braucht einen Kran: bitte einen Kran wählen (ein Gerät mit „Kran“ im Gerätetyp)."


def befuellen(db, k):
    from app.models import OperationalResource
    seed = dialog_befuellen(db, k)
    zweiter = OperationalResource(resource_number="K-2", resource_type="Autokran", name="Autokran LTM 1030", identifier="LTM 1030", active=False)
    db.add(zweiter)
    db.commit()
    return {**seed, "autokran": zweiter.id}


async def _menue_kran(tab):
    await tab.js("document.getElementById('menueKran').click()")
    await tab.warten("document.getElementById('einsatzDialog').open&&einsatz&&einsatz.art==='kranvermietung'")
    await tab.warte_auf_ruhe()


async def _kunde(tab, von, bis):
    # eine Auswertung: die Meldung von vorher („Bitte einen Kunden wählen.“) weg, Kunde und Zeitraum zugleich -- _gepruft() wartet dann auf das neue Ergebnis
    await tab.js("{document.getElementById('edMeldung').textContent='';const k=document.getElementById('edKunde');"
                 "k.value=[...k.options].find(o=>o.textContent.startsWith('Familie Sommer')).value;k.dispatchEvent(new Event('change'));"
                 f"document.getElementById('edVon').value='{von}';document.getElementById('edBis').value='{bis}';document.getElementById('edVon').dispatchEvent(new Event('change'))}}")
    await _gepruft(tab)


async def _gepruft(tab):
    """Bis die Prüfung zum Stand des Dialogs zurück ist -- oder ohne Prüfung eine Meldung dasteht (abgelehnt: „Fehler: …“, oder es fehlt ein Kunde).
    Wer eine Änderung auslöst, leert die Meldung in derselben Auswertung (dialogFuellen() tut das selbst) -- sonst zählte die Meldung von vorher."""
    await tab.warte_auf_ruhe()
    await tab.warten("(!!pruefung&&pruefStand()===pruefungFuer)||(!pruefung&&document.getElementById('edMeldung').textContent!=='')", 10)
    await tab.warte_auf_ruhe()


async def _geraet_dazu(tab, name):
    await tab.js("document.getElementById('edMeldung').textContent='';document.getElementById('edGeraetPlus').click();"
                 "{const w=document.getElementById('edGeraetWahl');w.value=[...w.options].find(o=>o.textContent===" + repr(name) + ").value;w.dispatchEvent(new Event('change'))}")
    await _gepruft(tab)


async def _art(tab, art):
    """Wechsel der Art; gibt die gewählten Geräte gleich nach dem Zeichnen zurück (vor der neuen Prüfung, die 200 ms später läuft), wartet dann auf die Prüfung."""
    sofort = await tab.js("(async()=>{document.querySelector('#edArt [data-art=" + art + "]').click();await new Promise(r=>setTimeout(r,0));"
                          "return [document.querySelector('#edArt [aria-pressed=true]').dataset.art," + GERAETE_GEWAEHLT + "]})()")
    assert sofort[0] == art, sofort
    await _gepruft(tab)
    return sorted(sofort[1])


async def _speichern(tab):
    await tab.warte_auf_neu_geladene_liste("void einsatzSpeichern()", "#planner")
    await tab.warten("!document.getElementById('einsatzDialog').open", 10)


async def pruefen(tab, seed, p):
    await tab.fenster(1440, 1000)
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source="try{localStorage.setItem('erp_theme','light')}catch(e){}")
    await tab.browser_uhr_fest(UHR_MS)
    await tab.anmelden(seed["anna"])
    await tab.oeffnen("/planning", BEREIT)
    await tab.warte_auf_ruhe()

    # --- ein Kran: vorgewählt ---
    await _menue_kran(tab)
    p.pruefe("Menü „Kranvermietung anlegen“: der einzige Kran ist vorgewählt", await tab.js(GERAETE_GEWAEHLT), ["Kran Böcker AHK 36"])
    p.pruefe("„+ Gerät“: nur noch die Pritschen", await tab.js(WAHL), ["Pritsche HS-DK 202", "Pritsche HS-DK 204"])
    await _kunde(tab, "2026-11-12", "2026-11-13")
    p.pruefe("mit Kunde geprüft: der Kran gewählt, keine Meldung", [await tab.js(GERAETE_GEWAEHLT), await tab.js(MELDUNG)], [["Kran Böcker AHK 36"], ""])
    await tab.bild("kran_vorgewaehlt_1440_hell")
    await _speichern(tab)
    p.pruefe("gespeichert: die Kranvermietung mit dem Kran", await tab.js(
        "(()=>{const s=board.slots.find(x=>x.art==='kranvermietung'&&x.start_date==='2026-11-12');return s?s.resources.map(r=>r.name):null})()"),
        ["Kran Böcker AHK 36"])

    # --- N1: Wechsel der Art (die erste Kolonne der Tafel ist Nord -- Namen wie im Telefonbuch) ---
    await tab.js("document.getElementById('neuerEinsatz').click()")
    await tab.warten("document.getElementById('einsatzDialog').open")
    await _gepruft(tab)
    p.pruefe("die erste Kolonne der Tafel ist Nord mit Pritsche 202", await tab.js("[board.teams[0].name,(board.teams[0].resources||[]).map(r=>r.name)]"),
             ["Kolonne Nord", ["Pritsche HS-DK 202"]])
    sued = await tab.js("board.teams.find(t=>t.name==='Kolonne Süd').id")
    await tab.js("{const k=document.getElementById('edKolonne');k.value='" + str(sued) + "';k.dispatchEvent(new Event('change'))}")
    await tab.warten(f"einsatz.team_id==={sued}&&!!pruefung&&pruefStand()===pruefungFuer", 10)
    await tab.warte_auf_ruhe()
    p.pruefe("Baustelle, Kolonne Süd: Pritsche 204 und Kran", sorted(await tab.js(GERAETE_GEWAEHLT)), ["Kran Böcker AHK 36", "Pritsche HS-DK 204"])
    sofort = await _art(tab, "kranvermietung")
    p.pruefe("-> Kranvermietung, gleich nach dem Wechsel (vor der neuen Prüfung): nur der Kran -- nicht die Geräte der Prüfung von eben", sofort, ["Kran Böcker AHK 36"])
    p.pruefe("-> Kranvermietung: nur der Kran der Kolonne bleibt, die Pritsche fällt weg (N1)", await tab.js(GERAETE_GEWAEHLT), ["Kran Böcker AHK 36"])
    p.pruefe("-> Kranvermietung: kein Kunde -- nicht „Familie Sommer“ aus dem vorigen Dialog (seit 1.11.66)",
             await tab.js("[document.getElementById('edKunde').value,einsatz.customer_id,document.getElementById('edTitel2').value," + MELDUNG + "]"),
             ["", None, "", "Bitte einen Kunden wählen."])
    await tab.bild("n1_kranvermietung_1440_hell")
    sofort = await _art(tab, "baustelle")
    await tab.warten("!!pruefung&&pruefStand()===pruefungFuer", 10)
    await tab.warte_auf_ruhe()
    p.pruefe("-> zurück auf Baustelle, gleich nach dem Wechsel: kein Gerät gewählt (die Kolonne schlägt vor, nicht der Kran von eben)", sofort, [])
    p202 = await tab.js("board.resources.find(r=>r.name==='Pritsche HS-DK 202').id")
    p.pruefe("-> zurück auf Baustelle: Kolonne Nord schlägt ihre Pritsche vor -- nicht der Kran von eben (N1)",
             [await tab.js("einsatz.team_id===board.teams[0].id"), await tab.js("JSON.stringify(einsatz.geraete)"), await tab.js(GERAETE_GEWAEHLT)],
             [True, '[{"resource_id":' + str(p202) + ',"tage":null}]', ["Pritsche HS-DK 202"]])
    await _art(tab, "kranvermietung")
    kran = await tab.js("board.resources.find(r=>r.kran).id")
    p.pruefe("-> wieder Kranvermietung: die Pritsche der Kolonne fällt weg, der Kran ist vorgewählt",
             [await tab.js(GERAETE_GEWAEHLT), await tab.js("JSON.stringify(einsatz.geraete)")],
             [["Kran Böcker AHK 36"], '[{"resource_id":' + str(kran) + ',"tage":null}]'])
    await tab.js("einsatzDialog.close()")

    # --- zwei Krane: keiner vorgewählt, beide oben in „+ Gerät“ ---
    status = await tab.js("fetch('/api/resources/" + str(seed["autokran"]) + "',{method:'PUT',headers:{'Content-Type':'application/json'},"
                          "body:JSON.stringify({active:true})}).then(async r=>{await r.text();return r.status})")
    p.pruefe("der Autokran aktiv (PUT /api/resources)", status, 200)
    await tab.oeffnen("/planning", GELADEN)
    await tab.warte_auf_ruhe()
    await _menue_kran(tab)
    p.pruefe("zwei Krane: keiner vorgewählt", await tab.js(GERAETE_GEWAEHLT), [])
    p.pruefe("„+ Gerät“: die beiden Krane oben", await tab.js(WAHL), ["Autokran LTM 1030", "Kran Böcker AHK 36", "Pritsche HS-DK 202", "Pritsche HS-DK 204"])
    await _kunde(tab, "2026-11-12", "2026-11-13")
    # ohne Gerät lehnt schon das Schema ab: die Meldung als Liste der Prüfung („Bitte die Eingabe prüfen – …“, so seit 1.9.240)
    # seit 1.11.66 genau ein Punkt am Ende (bis 1.11.65 „…Gerätetyp)..“, hier nur der Anfang und der Satz ohne Punkt geprüft)
    p.pruefe("ohne Gerät: die Meldung des Schemas, ein Punkt am Ende", await tab.js(MELDUNG), "Fehler: Bitte die Eingabe prüfen – " + KRAN_FEHLT)
    await _geraet_dazu(tab, "Pritsche HS-DK 202")
    p.pruefe("nur die Pritsche: die Meldung des Servers (K-5)", [await tab.js(GERAETE_GEWAEHLT), await tab.js(MELDUNG)], [["Pritsche HS-DK 202"], "Fehler: " + KRAN_FEHLT])
    await tab.bild("ohne_kran_meldung_1440_hell")
    await _geraet_dazu(tab, "Autokran LTM 1030")
    p.pruefe("mit dem Autokran: keine Meldung", [sorted(await tab.js(GERAETE_GEWAEHLT)), await tab.js(MELDUNG)], [["Autokran LTM 1030", "Pritsche HS-DK 202"], ""])
    await _speichern(tab)
    p.pruefe("gespeichert: Autokran und Pritsche", await tab.js(
        "(()=>{const s=board.slots.find(x=>x.art==='kranvermietung'&&x.resources.some(r=>r.name==='Autokran LTM 1030'));return s?s.resources.map(r=>r.name).sort():null})()"),
        ["Autokran LTM 1030", "Pritsche HS-DK 202"])

    # --- aus der Zeile eines Krans geplant: er bleibt ---
    await tab.js("void planenAn('geraet'," + str(seed["autokran"]) + ",'2026-11-10')")
    await tab.warten("document.getElementById('einsatzDialog').open&&!!einsatz&&einsatz.art==='baustelle'")
    await _gepruft(tab)
    await _art(tab, "kranvermietung")
    p.pruefe("freie Zelle des Autokrans -> Kranvermietung: der Autokran bleibt", await tab.js(GERAETE_GEWAEHLT), ["Autokran LTM 1030"])
    await tab.js("einsatzDialog.close()")

    # --- seit 1.11.66: K-5 auch beim Ändern ---
    autokran_einsatz = await tab.js("board.slots.find(x=>x.art==='kranvermietung'&&x.resources.some(r=>r.name==='Autokran LTM 1030')).id")
    await tab.js(f"openEdit({autokran_einsatz})")
    await tab.warten("document.getElementById('einsatzDialog').open&&!!einsatz&&einsatz.id===" + str(autokran_einsatz))
    await _gepruft(tab)
    await tab.js("document.getElementById('edMeldung').textContent='';{const i=[...document.querySelectorAll('#edGeraete .wahl')].find(l=>"
                 "l.querySelector('.wahl-name').textContent==='Autokran LTM 1030').querySelector('input');i.checked=false;"
                 "i.dispatchEvent(new Event('change',{bubbles:true}))}")
    await _gepruft(tab)
    p.pruefe("Dialog: den Autokran abgewählt -> die Meldung des Servers", [await tab.js(GERAETE_GEWAEHLT), await tab.js(MELDUNG)],
             [["Pritsche HS-DK 202"], "Fehler: " + KRAN_FEHLT])
    await tab.bild("aendern_ohne_kran_1440_hell")
    await tab.js("document.getElementById('edMeldung').textContent=''")
    await tab.js("void einsatzSpeichern()")
    await tab.warten("document.getElementById('edMeldung').textContent!==''", 10)
    await tab.warte_auf_ruhe()
    p.pruefe("Speichern: nichts gespeichert, der Dialog bleibt mit der Meldung", [await tab.js("document.getElementById('einsatzDialog').open"),
             await tab.js(MELDUNG)], [True, "Fehler: " + KRAN_FEHLT])
    await tab.js("einsatzDialog.close()")
    await tab.oeffnen("/planning", GELADEN)
    await tab.warte_auf_ruhe()
    p.pruefe("auf dem Server unverändert: Autokran und Pritsche", await tab.js(
        f"board.slots.find(x=>x.id==={autokran_einsatz}).resources.map(r=>r.name).sort()"), ["Autokran LTM 1030", "Pritsche HS-DK 202"])
    await tab.js("document.getElementById('status').textContent='';void zugSenden('/api/planning/slots/" + str(autokran_einsatz) + "/herausnehmen',"
                 "{resource_id:" + str(seed["autokran"]) + ",alle:true},()=>{})")
    await tab.warten("document.getElementById('status').textContent!==''", 10)
    await tab.warte_auf_ruhe()
    p.pruefe("den Autokran aus der Zelle herausgenommen: dieselbe Meldung, keine Rückfrage", [await tab.js("document.getElementById('status').textContent"),
             await tab.js("leerDialog.open")], ["Fehler: " + KRAN_FEHLT, False])
    # die erste Kranvermietung von oben (12.–13.11., nur der Kran, kein Bediener) -- nicht die der Testdaten (04.–05.11., mit Bediener)
    nur_kran = await tab.js("board.slots.find(x=>x.art==='kranvermietung'&&x.start_date==='2026-11-12'&&!x.employees.length&&x.resources.length===1"
                            "&&x.resources[0].name==='Kran Böcker AHK 36').id")
    await tab.js("void zugSenden('/api/planning/slots/" + str(nur_kran) + "/herausnehmen',{resource_id:" + str(kran) + ",alle:true},()=>{})")
    await tab.warten("leerDialog.open", 10)
    await tab.warte_auf_ruhe()
    p.pruefe("nur der Kran, herausgenommen: die Rückfrage nur mit „Löschen“", await tab.js(
        "[document.getElementById('ldTitel').textContent,getComputedStyle(document.getElementById('leerBehalten')).display,"
        "getComputedStyle(document.getElementById('leerLoeschen')).display!=='none',document.getElementById('leerHinweis').textContent]"),
        ["Der Einsatz hat dann niemanden mehr.", "none", True,
         "Nichts ist gespeichert. Eine Kranvermietung braucht einen Kran – ohne lässt sie sich nur löschen. „Löschen“ nimmt sie aus der Plantafel."])
    await tab.bild("leer_nur_loeschen_1440_hell")
    await tab.warte_auf_neu_geladene_liste("document.getElementById('leerLoeschen').click()", "#planner")
    await tab.warten("!leerDialog.open", 10)
    p.pruefe("„Löschen“: die Kranvermietung ist weg", await tab.js(f"board.slots.some(x=>x.id==={nur_kran})"), False)

    # --- dunkel ---
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source="try{localStorage.setItem('erp_theme','dark')}catch(e){}")
    await tab.oeffnen("/planning", GELADEN)
    await tab.warte_auf_ruhe()
    await _menue_kran(tab)
    await tab.js("document.getElementById('edGeraetPlus').click()")
    await tab.bild("zwei_krane_1440_dunkel")
    p.pruefe("dunkel", await tab.js("document.documentElement.dataset.theme"), "dark")
    p.pruefe("keine JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    sys.exit(klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr=f"{HEUTE} 10:00"))
