"""Klicktest: „Einsätze im Kalender“ am Konto (1.11.74, W2, K-6) -- jeder Einsatz des verknüpften Mitarbeiters steht als Termin im Kalender seines
Kontos, nur mit dem Schalter in der Benutzerverwaltung.

Testdaten wie klicktest_plantafel_tafel (Zeichnung KW 45–46, stehende Uhr Di 03.11.2026 10:00), dazu die Konten „tom“ (Monteur, Mitarbeiter Tom, Postfach
tom@dachkonzepte.example) und „ole“ (Monteur, Mitarbeiter Ole, ohne Postfach). Tom steht am Einsatz „Am Wasserturm 4“ der KW 46 (09.–13.11., fest, über die
Kolonne Nord); in KW 45 hat er Urlaub und steht an keinem Einsatz. Outlook ist nicht eingerichtet -- die Termine gibt es nur im ERP.

    Formular     „Einsätze im Kalender“ als Haken neben seinem Text (eine Zeile, Häkchen in seiner Größe), ab Werk aus; bei 412 px läuft nichts über
    ohne         Konto „ole“ ohne Postfach: Haken setzen und speichern -> die Meldung des Servers in der Zeile unter dem Formular, nichts gespeichert
    an           Konto „tom“: Haken setzen und speichern -> die Liste nennt „Einsätze im Kalender“ unter dem Mitarbeiter; im Kalender des Kontos genau ein
                 Termin, ganztägig 09.–13.11., „<Auftrag> · Am Wasserturm 4“ aus der Plantafel
    Plantafel    „Personen“: Toms Zeile zeigt den Einsatz als Balken, nicht noch einmal als Termin aus dem Kalender
    Kalender     der Termin geöffnet und gespeichert -> „Dieser Termin kommt aus der Plantafel (Einsatz) – bitte dort ändern oder löschen.“
    aus          Haken entfernen und speichern -> der Termin ist weg, die Liste nennt nichts mehr
    Bilder       Formular mit Haken, hell und dunkel bei 1440 px, hell bei 412 px; der Termin im Kalender mit der Meldung
    keine JS-Fehler auf jeder Seite

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_einsatz_im_kalender.py [--app-port N] [--cdp-port N] [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]

Optionen, Ablauf, Rückgabecode und Regeln (isolierte Wegwerf-Datenbank, Prozesse nur über die eigene PID beenden): siehe scripts/cdp_klicktest.py.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import klicktest_main  # noqa: E402
from klicktest_plantafel_personen import BALKEN_JE_ZEILE, ansicht  # noqa: E402
from klicktest_plantafel_tafel import BEREIT as TAFEL_BEREIT, HEUTE, UHR_MS  # noqa: E402
from klicktest_plantafel_tafel import befuellen as tafel_befuellen  # noqa: E402

OHNE_POSTFACH = "„Einsätze im Kalender“ braucht ein Outlook-Postfach und einen verknüpften Mitarbeiter."
PLANTAFEL_TERMIN = "Dieser Termin kommt aus der Plantafel (Einsatz) – bitte dort ändern oder löschen."

BEREIT = ("document.querySelectorAll('#rows tr').length>=3&&!document.getElementById('rows').textContent.includes('Noch keine')"
          "&&document.getElementById('employee').options.length>1")
# [Häkchen: Breite ≤ 24 px, Höhe ≤ 24 px; Häkchen und Text auf einer Zeile (Mitte gleich auf 4 px); Text]
HAKEN = ("(()=>{const i=document.getElementById('einsaetzeImKalender'),l=i.closest('label'),b=i.getBoundingClientRect(),"
         "r=document.createRange();r.selectNodeContents(l);const t=[...r.getClientRects()].pop();"
         "return [b.width<=24&&b.height<=24,Math.abs((b.top+b.bottom)/2-(t.top+t.bottom)/2)<=4,l.textContent.trim()]})()")
# je Konto [Benutzername, „Einsätze im Kalender“ sichtbar in der Liste]
LISTE = ("[...document.querySelectorAll('#rows tr')].map(tr=>{const e=tr.querySelector('[data-einsaetze]');"
         "return [tr.cells[0].textContent.trim(),!!e&&e.offsetParent!==null&&e.textContent.trim()==='Einsätze im Kalender']})")
SERVER_KONTEN = "fetch('/api/users').then(r=>r.json()).then(l=>l.map(u=>[u.username,u.einsaetze_im_kalender]))"


def befuellen(db, k):
    from sqlalchemy import select

    from app.models import AppUser, CalendarEvent, Employee

    seed = tafel_befuellen(db, k)
    tom = db.scalar(select(Employee).where(Employee.first_name == "Tom"))
    ole = db.scalar(select(Employee).where(Employee.first_name == "Ole"))
    tom_konto = AppUser(username="tom", display_name="Tom Monteur", role="field", employee_id=tom.id, outlook_mailbox="tom@dachkonzepte.example",
                        password_hash=k.passwort())
    ole_konto = AppUser(username="ole", display_name="Ole Offen", role="field", employee_id=ole.id, password_hash=k.passwort())
    db.add_all([tom_konto, ole_konto])
    db.commit()
    assert not db.scalars(select(CalendarEvent).where(CalendarEvent.owner_user_id == tom_konto.id)).all()
    return {**seed, "tom": tom_konto.id, "ole": ole_konto.id}


def termine_von(konto_id: int) -> str:
    """Die Termine des Kontos auf dem Server: [Titel, erster Tag, letzter Tag, ganztägig, Herkunft]."""
    return (f"fetch('/api/calendar-events').then(r=>r.json()).then(l=>l.filter(e=>e.owner_user_id==={konto_id})"
            ".map(e=>[e.title,e.start_at.slice(0,10),e.end_at.slice(0,10),e.all_day,e.external_source,e.id]))")


async def bearbeiten(tab, konto_id):
    await tab.js(f"document.querySelector('button[onclick=\"editUser({konto_id})\"]').click()")
    await tab.warten("document.getElementById('editorTitle').textContent==='Benutzer bearbeiten'", 5)


async def pruefen(tab, seed, p):
    fehler = []
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source=(
        "try{localStorage.setItem('erp_theme','light')}catch(e){};window.alert=m=>console.error('alert(): '+m);window.confirm=()=>true;"))
    await tab.browser_uhr_fest(UHR_MS)
    await tab.anmelden(seed["anna"])
    await tab.fenster(1440, 1000)
    p.pruefe("Benutzer geladen", await tab.oeffnen("/users", BEREIT), True)
    await tab.warte_auf_ruhe()
    p.pruefe("Formular: Haken neben seinem Text, ab Werk aus", [await tab.js(HAKEN), await tab.js("document.getElementById('einsaetzeImKalender').checked")],
             [[True, True, "Einsätze der Plantafel in dieses Postfach"], False])
    p.pruefe("vorher: niemand mit „Einsätze im Kalender“", await tab.js(SERVER_KONTEN), [["anna", False], ["ole", False], ["tom", False]])

    # ohne Postfach: abgelehnt mit der Meldung des Servers
    await bearbeiten(tab, seed["ole"])
    await tab.js("document.getElementById('einsaetzeImKalender').checked=true")
    await tab.js("document.getElementById('saveBtn').click()")
    await tab.warten("document.getElementById('msg').textContent.length>0", 10)
    await tab.warte_auf_ruhe()
    p.pruefe("ohne Postfach: Meldung des Servers, nichts gespeichert", [await tab.js("document.getElementById('msg').textContent"),
                                                                       await tab.js(SERVER_KONTEN)],
             ["Fehler: " + OHNE_POSTFACH, [["anna", False], ["ole", False], ["tom", False]]])
    await tab.js("cancelEdit()")

    # an: Tom
    await bearbeiten(tab, seed["tom"])
    p.pruefe("Tom bearbeiten: Haken aus", await tab.js("document.getElementById('einsaetzeImKalender').checked"), False)
    await tab.js("document.getElementById('einsaetzeImKalender').checked=true")
    await tab.js("document.getElementById('editorCard').scrollIntoView({block:'start'})")
    await tab.bild("einsatz_im_kalender_formular_1440_hell")
    await tab.warte_auf_neu_geladene_liste("document.getElementById('saveBtn').click()", "#rows")
    p.pruefe("an: Liste nennt „Einsätze im Kalender“ bei Tom", await tab.js(LISTE), [["anna", False], ["ole", False], ["tom", True]])
    p.pruefe("an: auf dem Server gespeichert", await tab.js(SERVER_KONTEN), [["anna", False], ["ole", False], ["tom", True]])
    termine = await tab.js(termine_von(seed["tom"]))
    print("Termine von Tom:", json.dumps(termine, ensure_ascii=False))
    p.pruefe("an: genau ein Termin, ganztägig 09.–13.11., aus der Plantafel",
             [[t[0].endswith(" · Am Wasserturm 4") and not t[0].startswith("vorläufig"), t[1], t[2], t[3], t[4]] for t in termine],
             [[True, "2026-11-09", "2026-11-13", True, "erp"]])
    termin_id = termine[0][5] if termine else 0
    fehler += tab.fehler

    # Plantafel „Personen“: der Einsatz als Balken, nicht noch einmal als Termin
    p.pruefe("Plantafel geladen", await tab.oeffnen("/planning", TAFEL_BEREIT), True)
    await tab.warte_auf_ruhe()
    await ansicht(tab, "employees")
    balken = await tab.js(BALKEN_JE_ZEILE + "('Tom Monteur')")
    print("Balken von Tom:", json.dumps(balken, ensure_ascii=False))
    p.pruefe("Plantafel „Personen“: Tom ohne Termin aus dem Kalender, der Einsatz als Balken",
             [[b for b in balken if b[1].startswith("termin")], any(b[0].startswith("Am Wasserturm 4") and b[1].startswith("fest") for b in balken)],
             [[], True])
    fehler += tab.fehler

    # Kalender: der Termin ändert sich nur in der Plantafel
    p.pruefe("Kalender: Termin geöffnet", await tab.oeffnen(
        f"/kalender?tag=2026-11-09&termin={termin_id}",
        f"document.getElementById('eventModal').classList.contains('open')&&document.getElementById('eId').value==='{termin_id}'"), True)
    await tab.warte_auf_ruhe()
    await tab.js("document.querySelector('#eventModal button.primary[onclick=\"saveEvent()\"]').click()")
    await tab.warten("document.getElementById('modalStatus').textContent.length>0", 10)
    await tab.warte_auf_ruhe()
    p.pruefe("Kalender: Speichern abgelehnt mit dem Hinweis auf die Plantafel", await tab.js("document.getElementById('modalStatus').textContent"),
             "Fehler: " + PLANTAFEL_TERMIN)
    await tab.bild("einsatz_im_kalender_kalender_1440_hell")
    fehler += tab.fehler

    # Bilder: dunkel 1440, hell 412
    await tab.js("localStorage.setItem('erp_theme','dark')")
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source="try{localStorage.setItem('erp_theme','dark')}catch(e){}")
    p.pruefe("dunkel: Benutzer geladen", await tab.oeffnen("/users?n=dunkel", BEREIT), True)
    await tab.warte_auf_ruhe()
    await bearbeiten(tab, seed["tom"])
    p.pruefe("dunkel: Haken bei Tom gesetzt, neben seinem Text", [await tab.js("document.getElementById('einsaetzeImKalender').checked"), await tab.js(HAKEN)],
             [True, [True, True, "Einsätze der Plantafel in dieses Postfach"]])
    await tab.js("document.getElementById('editorCard').scrollIntoView({block:'start'})")
    await tab.bild("einsatz_im_kalender_formular_1440_dunkel")
    fehler += tab.fehler
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source="try{localStorage.setItem('erp_theme','light')}catch(e){}")
    await tab.fenster(412, 1000, mobil=True)
    p.pruefe("412 px: Benutzer geladen", await tab.oeffnen("/users?n=schmal", BEREIT), True)
    await tab.warte_auf_ruhe()
    await bearbeiten(tab, seed["tom"])
    await tab.js("document.getElementById('editorCard').scrollIntoView({block:'start'})")
    p.pruefe("412 px: nichts läuft über, Haken neben seinem Text", [await tab.ueberlauf(), await tab.js(HAKEN)],
             [[], [True, True, "Einsätze der Plantafel in dieses Postfach"]])
    await tab.bild("einsatz_im_kalender_formular_412_hell")

    # aus: der Termin ist weg
    await tab.js("document.getElementById('einsaetzeImKalender').checked=false")
    await tab.warte_auf_neu_geladene_liste("document.getElementById('saveBtn').click()", "#rows")
    p.pruefe("aus: Liste nennt nichts, gespeichert, Termin weg", [await tab.js(LISTE), await tab.js(SERVER_KONTEN), await tab.js(termine_von(seed["tom"]))],
             [[["anna", False], ["ole", False], ["tom", False]], [["anna", False], ["ole", False], ["tom", False]], []])
    fehler += tab.fehler
    p.pruefe("keine JS-Fehler", fehler, [])


if __name__ == "__main__":
    sys.exit(klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr=f"{HEUTE} 10:00"))
