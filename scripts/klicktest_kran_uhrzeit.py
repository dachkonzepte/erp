"""Klicktest: Kranvermietung mit Uhrzeit (1.11.67, W1 Variante A; Entscheidungen K-1 bis K-3 und K-7 vom 30.11.2026, N3 aus dem Befund Kran-Kalender).

Testdaten wie klicktest_kran_vorauswahl (Plantafel KW 45–46, der Kran Böcker AHK 36 mit Postfach), dazu Mia Monteurin mit Konto, eine Kranvermietung heute
(Di 03.11.) 07:30–11:00 mit Mia als Bedienerin und ein Termin am Kran direkt aus Outlook am 10.11. 14:00–16:00. Stehende Uhr Di 03.11.2026 10:00.

    Dialog       Menü „Kranvermietung anlegen“, Kunde, Von = Bis 12.11.: die Uhrzeit ist frei, „Leer = ganztägig.“; 08:00–12:00 gespeichert. Bis auf den
                 13.11.: die Uhrzeit gesperrt und leer, mit dem Hinweis -- nicht gespeichert. Nur „von“: die Meldung des Schemas
    K-2          eine zweite Kranvermietung am selben Kran und Tag 13:00–16:00: der Kran „belegt“ mit „vermietet 12.11. 08:00–12:00“, keine Warnung,
                 gespeichert ohne Rückfrage
    K-3          (vor K-2) den Kran der ersten auf den 13.11. gesetzt (Rückfrage „Gerät doppelt“ -- dort steht er in „Am Wasserturm 4“ --, „Trotzdem
                 planen“): die Leiste nennt „gilt jetzt ganztägig“, „Rückgängig“ stellt die Uhrzeit wieder her
    Tafel        der Balken „Vermietung 08:00–12:00“ (title), in „Aufträge“ (KW 45) die Uhrzeit in der Karte von heute
    N3           „Als Kranvermietung übernehmen …“ am Termin 10.11. 14:00–16:00: Von, Bis und die Uhrzeit vom Termin, gesperrt; gespeichert 14:00–16:00
    Heute        Mia auf /mobil: die Karte nennt „07:30–11:00“
    Bilder       hell und dunkel; keine JS-Fehler

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_kran_uhrzeit.py [--app-port N] [--cdp-port N] [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]
"""

import sys
from datetime import date, datetime, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import klicktest_main  # noqa: E402
from klicktest_kran_vorauswahl import GELADEN, MELDUNG, _gepruft, _menue_kran, _speichern  # noqa: E402
from klicktest_plantafel_dialog import GERAETE_GEWAEHLT  # noqa: E402
from klicktest_plantafel_dialog import befuellen as dialog_befuellen  # noqa: E402
from klicktest_plantafel_tafel import HEUTE, UHR_MS  # noqa: E402

FELDER = ("[!document.getElementById('edUhrzeitFeld').hidden,document.getElementById('edZeitVon').disabled,document.getElementById('edZeitVon').value,"
          "document.getElementById('edZeitBis').value,document.getElementById('edUhrzeitHinweis').textContent]")
HEUTE_BEREIT = "document.getElementById('arbeitszeit').innerHTML!==''&&!document.getElementById('naechsteKarte').hidden"


def befuellen(db, k):
    from app.models import AppUser, CalendarEvent, Customer, Employee, OperationalResource
    from app.planning import create_slot
    seed = dialog_befuellen(db, k)
    mia = db.query(Employee).filter(Employee.first_name == "Mia").one()
    konto = AppUser(username="mia", display_name="Mia Monteurin", role="field", employee_id=mia.id, password_hash=k.passwort())
    db.add(konto)
    kran = db.query(OperationalResource).filter(OperationalResource.name == "Kran Böcker AHK 36").one()
    kunde = db.query(Customer).filter(Customer.name == "Familie Sommer").one()
    db.commit()
    heute = date.fromisoformat(HEUTE)
    vermietung = create_slot(db, order_id=None, team_id=None, art="kranvermietung", customer_id=kunde.id, start_date=heute, end_date=heute,
                             geraete=[{"resource_id": kran.id}], besetzung=[{"employee_id": mia.id}], zeit_von=time(7, 30), zeit_bis=time(11),
                             trotzdem_planen=True)
    termin = CalendarEvent(title="Kran für Bau Meier", start_at=datetime(2026, 11, 10, 14), end_at=datetime(2026, 11, 10, 16), all_day=False,
                           resource_id=kran.id, external_source="outlook", is_private=False)
    db.add(termin)
    db.commit()
    return {**seed, "mia": k.cookies(konto), "kran": kran.id, "heute_einsatz": vermietung.preparation.order_id, "termin": termin.id}


async def _aendern(tab, js):
    """Ein Feld ändern und die Prüfung abwarten: die Seite prüft 200 ms nach „change“ -- bis dahin gilt noch der alte Stand, _gepruft() allein
    kehrte sofort zurück. Gewartet wird auf die neue Anfrage der Seite, dann auf ihre Antwort."""
    vorher = await tab.js("window.__dkAnfragen.gestartet")
    await tab.js("document.getElementById('edMeldung').textContent='';" + js)
    await tab.warten(f"window.__dkAnfragen.gestartet>{vorher}", 10)
    await _gepruft(tab)


async def _zeit(tab, von, bis):
    await _aendern(tab, f"document.getElementById('edZeitVon').value='{von}';document.getElementById('edZeitBis').value='{bis}';"
                        "document.getElementById('edZeitBis').dispatchEvent(new Event('change'))")


async def _kunde_tag(tab, von, bis):
    await tab.js("{document.getElementById('edMeldung').textContent='';const k=document.getElementById('edKunde');"
                 "k.value=[...k.options].find(o=>o.textContent.startsWith('Familie Sommer')).value;k.dispatchEvent(new Event('change'));"
                 f"document.getElementById('edVon').value='{von}';document.getElementById('edBis').value='{bis}';document.getElementById('edVon').dispatchEvent(new Event('change'))}}")
    await _gepruft(tab)


async def pruefen(tab, seed, p):
    await tab.fenster(1440, 1000)
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source="try{localStorage.setItem('erp_theme','light')}catch(e){}")
    await tab.browser_uhr_fest(UHR_MS)
    await tab.anmelden(seed["anna"])
    await tab.oeffnen("/planning", GELADEN)
    await tab.warte_auf_ruhe()

    # --- Dialog: Uhrzeit an einem Tag ---
    await _menue_kran(tab)
    await _kunde_tag(tab, "2026-11-12", "2026-11-12")
    p.pruefe("ein Tag: die Uhrzeit frei, leer = ganztägig", await tab.js(FELDER), [True, False, "", "", "Leer = ganztägig."])
    await _aendern(tab, "document.getElementById('edZeitVon').value='08:00';document.getElementById('edZeitVon').dispatchEvent(new Event('change'))")
    p.pruefe("nur „von“: die Meldung des Schemas", await tab.js(MELDUNG),
             "Fehler: Bitte die Eingabe prüfen – Die Uhrzeit braucht „von“ und „bis“ – oder beides leer (ganztägig).")
    await _zeit(tab, "08:00", "12:00")
    p.pruefe("08:00–12:00: geprüft, keine Meldung", [await tab.js(MELDUNG), await tab.js("JSON.parse(pruefStand()).zeit_von")], ["", "08:00"])
    await tab.bild("dialog_uhrzeit_1440_hell")
    await _aendern(tab, "document.getElementById('edBis').value='2026-11-13';document.getElementById('edBis').dispatchEvent(new Event('change'))")
    p.pruefe("zwei Tage: die Uhrzeit gesperrt und leer, mit Hinweis", await tab.js(FELDER),
             [True, True, "", "", "Eine Uhrzeit nur an einem Tag – über mehrere Tage gilt die Kranvermietung ganztägig."])
    await tab.bild("dialog_zwei_tage_1440_hell")
    await _aendern(tab, "document.getElementById('edBis').value='2026-11-12';document.getElementById('edBis').dispatchEvent(new Event('change'))")
    await _zeit(tab, "08:00", "12:00")
    await _speichern(tab)
    erste = await tab.js("(()=>{const s=board.slots.find(x=>x.art==='kranvermietung'&&x.start_date==='2026-11-12');return s?[s.id,s.zeit_text]:null})()")
    p.pruefe("gespeichert: 12.11. 08:00–12:00", erste and erste[1], "08:00–12:00")

    # --- K-3: ein zweiter Tag macht ganztägig, Rückgängig stellt her (vor K-2: ganztägig überschnitte sie die zweite am 12.11.) ---
    # am 13.11. steht der Kran schon in „Am Wasserturm 4“ (Testdaten): Rückfrage „Gerät doppelt“, „Trotzdem planen“ -- auch der Weg über die Rückfrage
    # trägt den Hinweis
    order = await tab.js(f"board.slots.find(x=>x.id==={erste[0]}).order_id")
    await tab.js(f"void zugSenden('/api/planning/tag-setzen',{{order_id:{order},tag:'2026-11-13',resource_id:{seed['kran']}}},"
                 "a=>bandZeigen('Kran 13.11.',a.umkehrung,a.hinweis))")
    await tab.warten("konfliktDialog.open", 10)
    p.pruefe("13.11.: Rückfrage Gerät doppelt", await tab.js("document.querySelector('#konfliktDialog').textContent.includes('Gerät doppelt: Kran Böcker AHK 36')"),
             True)
    await tab.warte_auf_neu_geladene_liste("document.getElementById('konfliktTrotzdem').click()", "#planner")
    await tab.warten("!konfliktDialog.open&&!document.getElementById('zugBand').hidden", 10)
    p.pruefe("Leiste: gilt jetzt ganztägig", await tab.js("document.querySelector('#zugBand [data-hinweis]')?.textContent"),
             "Die Kranvermietung gilt jetzt ganztägig – die Uhrzeit 08:00–12:00 ist entfallen.")
    p.pruefe("der Einsatz: 12.–13.11., ganztägig", await tab.js(f"(s=>[s.start_date,s.end_date,s.zeit_text])(board.slots.find(x=>x.id==={erste[0]}))"),
             ["2026-11-12", "2026-11-13", None])
    await tab.bild("k3_leiste_1440_hell")
    await tab.warte_auf_neu_geladene_liste("document.querySelector('#zugBand [data-klick=bandZurueck]').click()", "#planner")
    p.pruefe("Rückgängig: 12.11. mit 08:00–12:00", await tab.js(f"(s=>[s.start_date,s.end_date,s.zeit_text])(board.slots.find(x=>x.id==={erste[0]}))"),
             ["2026-11-12", "2026-11-12", "08:00–12:00"])

    # --- K-2: zweite am selben Kran, ohne Überschneidung ---
    await _menue_kran(tab)
    await _kunde_tag(tab, "2026-11-12", "2026-11-12")
    await _zeit(tab, "13:00", "16:00")
    zustand = await tab.js("(()=>{const g=pruefung.geraete.find(x=>x.name==='Kran Böcker AHK 36');return [g.zustand,g.text,pruefung.warnungen.length]})()")
    p.pruefe("13:00–16:00: der Kran belegt, nicht doppelt -- keine Warnung (K-2)", zustand, ["belegt", "vermietet 12.11. 08:00–12:00", 0])
    p.pruefe("der Kran gewählt", await tab.js(GERAETE_GEWAEHLT), ["Kran Böcker AHK 36"])
    await tab.bild("dialog_belegt_1440_hell")
    await _speichern(tab)
    p.pruefe("gespeichert ohne Rückfrage", [await tab.js("konfliktDialog.open"),
             await tab.js("board.slots.filter(x=>x.art==='kranvermietung'&&x.start_date==='2026-11-12').map(x=>x.zeit_text).sort()")],
             [False, ["08:00–12:00", "13:00–16:00"]])

    # --- Tafel: Balken und Karte ---
    titel = await tab.js(f"document.querySelector('#planner .slot[data-klick=einsatz][data-id=\"{erste[0]}\"]').title.split('\\n')")
    p.pruefe("Balken in „Kolonnen“: Vermietung 08:00–12:00, im title die Uhrzeit", [titel[0].split(" · ")[0], titel[2]],
             ["Vermietung 08:00–12:00", "12.11.–12.11. · 08:00–12:00 · Kranvermietung · vorläufig"])
    await tab.bild("tafel_balken_1440_hell")
    await tab.js("setView('auftraege')")
    await tab.warten("view==='auftraege'&&!!document.querySelector('#planner .a-einsatz')", 10)
    await tab.warte_auf_ruhe()
    # die Woche der Ansicht ist KW 45 -- dort die Kranvermietung von heute (07:30–11:00)
    p.pruefe("„Aufträge“: die Uhrzeit in der Karte", await tab.js(
        f"(s=>s&&document.querySelector(`#planner .a-einsatz[data-id=\"${{s.id}}\"] [data-uhrzeit]`)?.textContent)"
        f"(board.slots.find(x=>x.art==='kranvermietung'&&x.start_date==='{HEUTE}'))"), "07:30–11:00")
    await tab.bild("auftraege_karte_1440_hell")
    await tab.js("setView('teams')")
    await tab.warten("view==='teams'&&!!document.querySelector('#planner .planner-row')", 10)
    await tab.warte_auf_ruhe()

    # --- N3: Übernahme eines Termins mit Uhrzeit ---
    await tab.js(f"terminZeigen({seed['termin']})")
    await tab.warten("terminDialog.open", 10)
    await tab.js("void terminUebernehmen()")
    await tab.warten("document.getElementById('einsatzDialog').open&&!!einsatz&&!!einsatz.termin", 10)
    await _gepruft(tab)
    p.pruefe("aus dem Termin: Uhrzeit vom Termin, gesperrt", await tab.js(FELDER), [True, True, "14:00", "16:00", "Uhrzeit vom Termin."])
    await tab.js("{const k=document.getElementById('edKunde');k.value=[...k.options].find(o=>o.textContent.startsWith('Familie Sommer')).value;"
                 "k.dispatchEvent(new Event('change'))}")
    await _gepruft(tab)
    await tab.bild("n3_termin_1440_hell")
    await _speichern(tab)
    p.pruefe("übernommen: 10.11. 14:00–16:00", await tab.js(
        "(s=>s?[s.start_date,s.end_date,s.zeit_text]:null)(board.slots.find(x=>x.art==='kranvermietung'&&x.start_date==='2026-11-10'))"),
        ["2026-11-10", "2026-11-10", "14:00–16:00"])

    # --- dunkel ---
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source="try{localStorage.setItem('erp_theme','dark')}catch(e){}")
    await tab.oeffnen("/planning", GELADEN)
    await tab.warte_auf_ruhe()
    await tab.js(f"openEdit({erste[0]})")
    await tab.warten(f"document.getElementById('einsatzDialog').open&&!!einsatz&&einsatz.id==={erste[0]}", 10)
    await _gepruft(tab)
    p.pruefe("dunkel: Bearbeiten zeigt 08:00–12:00", await tab.js(FELDER), [True, False, "08:00", "12:00", "Leer = ganztägig."])
    # seit 1.11.99 (Arbeitsliste Nr. 7): Datums- und Uhrfelder dunkel -- das Kalender- und Uhrsymbol hell
    p.pruefe("dunkel: Datums- und Uhrfelder mit dunklem Farbschema", await tab.js(
        "['edVon','edBis','edZeitVon','edZeitBis'].map(i=>getComputedStyle(document.getElementById(i)).colorScheme)"), ["dark"] * 4)
    await tab.bild("dialog_bearbeiten_1440_dunkel")
    await tab.js("einsatzDialog.close()")
    p.pruefe("keine JS-Fehler (Plantafel)", tab.fehler, [])

    # --- Heute: Mia ---
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source="try{localStorage.setItem('erp_theme','light')}catch(e){}")
    await tab.fenster(1280, 620)
    await tab.anmelden(seed["mia"])
    await tab.oeffnen("/mobil", HEUTE_BEREIT)
    await tab.warte_auf_ruhe()
    p.pruefe("Heute: die Karte nennt die Uhrzeit", await tab.js(
        f"document.querySelector('[data-einsatz=\"{seed['heute_einsatz']}\"] [data-uhrzeit]')?.textContent"), "07:30–11:00")
    await tab.js(f"document.querySelector('[data-einsatz=\"{seed['heute_einsatz']}\"]').scrollIntoView({{block:'center'}})")  # die Karte ins Bild
    await tab.bild("heute_uhrzeit_1280_hell")
    p.pruefe("keine JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    sys.exit(klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr="2026-11-03 10:00"))  # = HEUTE; wörtlich für test_v339
