"""Klicktest: die Bereiche des Kundenportals im echten Browser (1.11.46, Stufe P2e; Entwürfe bildgrundlage/Entwürfe/P2/, Seiten 1–5).

Wie klicktest_portal_dateien.py: der echte Portal-Dienst in einem eigenen Prozess gegen ein Wegwerf-Schema pgklick_<…> (Testrolle dkportal_test), davor
die Attrappe von nginx, der Postbote des ERP in diesem Prozess (Codes, Kopien mit Vorschau, Schaufenster). Alle Daten erfunden: Herr Dr. Muster mit einem
Auftrag „Steildachsanierung mit Aufsparrendämmung“ (A-2026-0118, Musterweg 12), drei festgeschriebenen Rechnungen (eine teilweise bezahlt, eine bezahlt,
eine offen), festen Baustellentagen ab heute und vergangenen, einem PDF der Kundenakte und zwei Fotos -- je mit Freigabe.

    Übersicht    Gruß, vier Kacheln mit den Zahlen vom Server, Stand „heute, …“; eine Kachel führt in ihren Bereich
                 seit 1.11.47: am Handy (390 px) in jeder Kachel Zahl und Satz untereinander
    Rechnungen   Gruppe „Auftrag A-2026-0118 · Steildachsanierung mit Aufsparrendämmung“, darunter die Adresse; Kennzeichen je Rechnung; offen insgesamt
    Termine      kommende Tage mit „heute“, vergangene darunter; Hinweis zu Regen und Sturm
    Unterlagen   „Allgemeine Unterlagen“; „Ansehen“ (echter Mausklick) öffnet das PDF seit 1.11.68 in einem neuen Tab, das Portal bleibt im Bereich (bis
                 1.11.67 im selben Tab, „Zurück“ führte zurück); zurückgenommen: der leere Tab geht wieder zu, die Liste lädt neu (die Zeile ist weg),
                 „Nicht mehr verfügbar.“; breit (1280 px) Art und Datum nur in ihren Spalten, schmal unter dem Titel
    Übersicht    seit 1.11.68 „Zuletzt: …“ mit dem Datum nur einmal
    Rechnungen   seit 1.11.68 die Warnfarbe nur an „fällig seit“; seit 1.11.71 auch das Kennzeichen („teilweise bezahlt“, fällig am … neutral)
    Übersicht    seit 1.11.71 der Zähler „2 offen“ in der Signalfarbe (eine ist fällig seit), die Webseite der Kontaktkarte im neuen Tab
    Unterlagen   seit 1.11.71 der Satz „„Ansehen“ öffnet die Unterlage in einem neuen Tab.“
    Fotos        Vorschauen laden (400 px), ein Foto groß (800 px), weiter und zurück; seit 1.11.68 am Handy (390 px) die Knöpfe unten im Bild und der
                 Fokus auf dem Titel, nicht auf „Schließen“
    Fehlerseite  seit 1.11.68 „Zur Startseite des Portals“ führt angemeldet in die Übersicht
    Storno       seit 1.11.99 (Arbeitsliste Nr. 9): zuletzt eine Projektdatei unter dem Auftrag freigegeben, der Auftrag storniert (Historie 03.12.2026
                 23:30 UTC) -- die Unterlage bleibt sichtbar, an ihrer Gruppe „Auftrag storniert am 04.12.2026“ unter der Adresse
    Fuß          seit 1.11.47 in jedem Bereich (1280 und 390 px hell) Impressum und Datenschutz als sichtbare Links auf die Webseite (Pflicht)
    Bilder       jeder Bereich in 1280 px hell und dunkel und 390 px hell; 390 px ohne Überlauf, unten die Leiste der Bereiche; keine Verletzung der CSP

AUFRUF (aus dem Projektordner; braucht ERP_TEST_POSTGRES_URL und die Testrolle dkportal_test):

    .venv\\Scripts\\python.exe scripts\\klicktest_portal_bereiche.py [--arbeitsordner PFAD] [--chrome PFAD] [--zeitlimit SEK] [--offen-lassen]

Rückgabecode wie scripts/cdp_klicktest.py (0 wie erwartet, 1 Abweichung, 2 nicht gestartet, 3 Zeitlimit).
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import (  # noqa: E402
    GEGENPROBE_MARKER, MARKER, ROOT, ZEITLIMIT_GEGENPROBE, Tab, Wachhund, _chrome_pfad, _chrome_port, _freier_port, _lauf, beenden, gegenprobe_im_code,
    klicktest_ordner,
)
import klicktest_portal_dateien as dateien  # noqa: E402
import klicktest_portal_seiten as seiten  # noqa: E402
import nginx_attrappe  # noqa: E402

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LINK = secrets.token_urlsafe(32)
BETREFF = "Steildachsanierung mit Aufsparrendämmung"
WEBSEITE = "www.muster-bedachung.example"  # seit 1.11.47 Pflicht: Impressum und Datenschutz im Fuß jeder Seite


def _foto(breite=800, hoehe=600, farbe=(120, 90, 60)) -> bytes:
    from PIL import Image
    aus = io.BytesIO()
    Image.new("RGB", (breite, hoehe), farbe).save(aus, "JPEG", quality=90)
    return aus.getvalue()


def befuellen(erp, daten: Path) -> dict:
    from datetime import date, timedelta
    from decimal import Decimal

    from sqlalchemy import select, text
    from sqlalchemy.orm import Session

    import app.models  # noqa: F401
    from app import grunddaten
    from app.berlin_time import berlin_today, utc_jetzt
    from app.database import Base
    from app.email_sending import load_smtp_settings, update_graph_settings
    from app.invoices import create_abschlag_pauschal, finalize_and_send_invoice, update_invoice_header
    from app.models import (Customer, CustomerDocument, DocumentCategory, Employee, EnabledModule, Order, OrderItem, PlanningSlot, PlanningSlotEmployee,
                            PortalFreigabe, PortalZugang, Project, ProjectDocument, Property, WorkPreparation)
    from app.payments import Line, book_payment
    from app.portal import pruefwerte, rechte
    from app.portal.main import kopf_der_migrationen
    from app.project_pipeline_columns import default_pipeline_column_id
    from app.settings import load_general_settings
    from tests.quellangebot import quell_angebot

    Base.metadata.create_all(erp)
    with erp.begin() as c:
        aktuell = c.execute(text("SELECT current_schema()")).scalar()
        c.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        c.execute(text("INSERT INTO alembic_version VALUES (:k)"), {"k": kopf_der_migrationen()})
        rechte.setzen(c, rolle=seiten.TESTROLLE, schema=aktuell)
    heute = berlin_today()
    with Session(erp) as db:
        grunddaten.anlegen(db)
        db.commit()
        s = load_general_settings(db)
        s.company_name, s.street, s.postal_code, s.city = "Muster Bedachung GmbH", "Dachweg 1", "12345", "Musterstadt"
        s.phone, s.email, s.website = "0123 456789", "info@example.invalid", WEBSEITE  # Webseite seit 1.11.47 Pflicht (Impressum, Datenschutz)
        db.add(EnabledModule(module_key="kundenportal", enabled=True))
        m = load_smtp_settings(db)
        m.send_method = "graph_oauth2"
        update_graph_settings(db, tenant_id="mandant-attrappe", client_id="anwendung-attrappe", sender_mailbox="buero@example.invalid",
                              client_secret="geheim-attrappe")
        jetzt = utc_jetzt()
        k = Customer(portal_aktiv=True, name="Herr Dr. Max Muster", salutation="Herr", title="Dr.", first_name="Max", last_name="Muster",
                     email="max@example.invalid")
        db.add(k)
        db.flush()
        db.add(PortalZugang(customer_id=k.id, email="max@example.invalid", email_anzeige="m***@example.invalid", link_sha256=pruefwerte.link(LINK),
                            link_erzeugt_am=jetzt, gueltig_bis=jetzt + timedelta(days=200), angelegt_am=jetzt, angelegt_von_name="Klicktest"))
        o = Property(customer_id=k.id, name="Wohnhaus", street="Musterweg 12", postal_code="52531", city="Übach-Palenberg")
        db.add(o)
        db.flush()
        p = Project(project_number="P-2026-0118", name="Interner Projekttitel", customer_id=k.id, property_id=o.id,
                    pipeline_column_id=default_pipeline_column_id(db))
        db.add(p)
        db.flush()
        auftrag = Order(order_number="A-2026-0118", project_id=p.id, source_quote_id=quell_angebot(db, p.id, "A-2026-0118"),
                        quote_number_snapshot="ANG-2026-0118", title=BETREFF,
                        vat_rate=Decimal("19.00"), customer_name=k.name, customer_id=k.id)
        db.add(auftrag)
        db.flush()
        db.add(OrderItem(order_id=auftrag.id, sort_order=10, position_number="1", short_text="Dacheindeckung", quantity=Decimal("100"), unit="m²",
                         unit_price=Decimal("50")))
        db.commit()
        rechnungen = []
        for netto, faellig in (("2000", heute + timedelta(days=7)), ("1000", heute + timedelta(days=7)), ("500", heute - timedelta(days=3))):
            r = create_abschlag_pauschal(db, db.get(Order, auftrag.id), lump_sum_net=Decimal(netto), due_date=faellig)
            update_invoice_header(db, r, service_period_start=heute - timedelta(days=30), service_period_end=heute - timedelta(days=1))
            rechnungen.append(finalize_and_send_invoice(db, r))
        teil, bezahlt, offen = rechnungen
        for r, betrag in ((teil, "1000"), (bezahlt, "1190")):
            book_payment(db, customer_id=k.id, received_on=heute, amount=Decimal(betrag), note=None, lines=[Line(r.id, zahlung=Decimal(betrag))],
                         user_name="Klicktest")
        av = WorkPreparation(order_id=auftrag.id)
        db.add(av)
        db.flush()
        mensch = Employee(first_name="Erfunden", last_name="Monteur")
        db.add(mensch)
        db.flush()
        for von, bis in ((heute, heute + timedelta(days=2)), (heute - timedelta(days=21), heute - timedelta(days=17))):
            slot = PlanningSlot(preparation_id=av.id, start_date=von, end_date=bis, status="fest", art="baustelle")
            db.add(slot)
            db.flush()
            db.add(PlanningSlotEmployee(slot_id=slot.id, employee_id=mensch.id))
        kategorie = db.scalar(select(DocumentCategory.id).order_by(DocumentCategory.id).limit(1))
        ordner = daten / "customer_files" / str(k.id)
        ordner.mkdir(parents=True, exist_ok=True)
        ids = {}
        for schluessel, titel, inhalt, art in (("pdf", "Förderunterlagen vom 20.11.2026", dateien._pdf(), "dokument"), ("foto1", "Foto Dach Süd", _foto(), "foto"),
                                               ("foto2", "Foto Dach Nord", _foto(farbe=(60, 90, 120)), "foto")):
            gespeichert = uuid.uuid4().hex
            (ordner / gespeichert).write_bytes(inhalt)
            d = CustomerDocument(customer_id=k.id, category_id=kategorie, original_filename="intern.bin", stored_filename=gespeichert, file_size=len(inhalt))
            db.add(d)
            db.flush()
            f = PortalFreigabe(customer_id=k.id, art=art, quelle="customer_documents", quelle_id=d.id, titel=titel, datum=date(2026, 11, 20),
                               freigegeben_am=jetzt, freigegeben_von_name="Klicktest")
            db.add(f)
            db.flush()
            ids[schluessel] = f.id
        for r in rechnungen:
            f = PortalFreigabe(customer_id=k.id, art="rechnung", quelle="invoices", quelle_id=r.id, titel=f"Abschlagsrechnung {r.invoice_number}",
                               datum=r.invoice_date, freigegeben_am=jetzt, freigegeben_von_name="Klicktest")
            db.add(f)
            db.flush()
            ids[f"r{r.id}"] = f.id
        # seit 1.11.99: eine Projektdatei (noch ohne Freigabe -- die gibt pruefen() zuletzt frei, die Bereiche davor bleiben wie bisher)
        pordner = daten / "project_files" / str(p.id)
        pordner.mkdir(parents=True, exist_ok=True)
        inhalt = dateien._pdf()
        pd = ProjectDocument(project_id=p.id, category_id=kategorie, category="Sonstiges", original_filename="plan.pdf", stored_filename=uuid.uuid4().hex,
                             content_type="application/pdf", file_size=len(inhalt))
        (pordner / pd.stored_filename).write_bytes(inhalt)
        db.add(pd)
        db.commit()
        nummern = [r.invoice_number for r in rechnungen]
        projektdatei, auftrag_id = pd.id, auftrag.id
    return {"link": LINK, "ids": ids, "nummern": nummern, "heute": heute, "projektdatei": projektdatei, "auftrag": auftrag_id}


class Postbote(dateien.Postbote):
    """Wie im Klicktest der Dateien, dazu das Schaufenster (app/portal_schaufenster.py)."""

    def _laufen(self):
        from sqlalchemy.orm import Session

        from app import portal_kopien, portal_postbote, portal_schaufenster
        while not self.halt.wait(0.3):
            try:
                with Session(self.erp) as db:
                    portal_postbote.alle(db)
                    portal_kopien.abgleich(db, self.kopien, voll=True)
                    portal_schaufenster.alle(db)
            except Exception as exc:  # noqa: BLE001
                self.fehler.append(type(exc).__name__)


def _t(kennung: str) -> str:
    return f"(document.getElementById('{kennung}')||{{}}).textContent||''"


GRUPPEN = "[...document.querySelectorAll('#{liste} .gruppe-kopf')].map(g=>[...g.querySelectorAll('h2,.gruppe-titel p')].map(x=>x.textContent))"


def _seiten(tab) -> list[dict]:
    """Die Tabs des Browsers (Ziele der Art page) -- seit 1.11.68: „Ansehen“ öffnet einen neuen."""
    return [z for z in json.load(urllib.request.urlopen(f"http://127.0.0.1:{tab.cdp_port}/json/list")) if z["type"] == "page"]


async def _warte_auf_seiten(tab, bedingung, sekunden: float = 20) -> list[dict] | None:
    ende = time.monotonic() + sekunden
    while time.monotonic() < ende:
        ziele = _seiten(tab)
        if bedingung(ziele):
            return ziele
        await asyncio.sleep(0.2)
    return None


async def echt_klicken(tab, selektor: str) -> None:
    """Ein echter Mausklick (Input.dispatchMouseEvent) mit Nutzeraktivierung wie bei einem Menschen -- window.open() im Klick braucht sie; ein click()
    aus dem Skript liefe in den Popup-Blocker."""
    x, y = await tab.js(f"(()=>{{const e=document.querySelector({json.dumps(selektor)});e.scrollIntoView({{block:'center'}});"
                        "const b=e.getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2]})()")
    await tab.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y, button="none")
    await tab.cmd("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
    await tab.cmd("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=1)


async def im_anderen_tab(tab, ziel: dict, bedingung: str, bild: str | None = None) -> bool:
    """Wartet im Tab ziel, bis bedingung wahr ist (optional ein Bild davon)."""
    import websockets
    async with websockets.connect(ziel["webSocketDebuggerUrl"], max_size=64_000_000) as ws:
        anderer = Tab(ws, tab.base, tab.shots, tab.cdp_port)
        await anderer.cmd("Runtime.enable")
        ok = await anderer.warten(bedingung, 20)
        if ok and bild:
            await asyncio.sleep(1.0)
            await anderer.bild(bild)
        return ok


async def reiter(tab, name: str, bereit: str) -> bool:
    await tab.js(f"document.querySelector('.reiter [data-bereich=\"{name}\"]').click()")
    return await tab.warten(bereit, 20)


async def alle_bilder(tab, p, name: str) -> None:
    for breite, hoehe, mobil, thema in ((1280, 900, False, "hell"), (1280, 900, False, "dunkel"), (390, 844, True, "hell")):
        await seiten.ansicht(tab, breite, hoehe, mobil, {"hell": "light", "dunkel": "dark"}[thema])
        p.pruefe(f"{name}: {breite} px {thema}", await tab.js("document.documentElement.getAttribute('data-theme')"), {"hell": "light", "dunkel": "dark"}[thema])
        await asyncio.sleep(0.3)
        await tab.bild(f"{name}_{breite}_{thema}")
        if thema == "hell":  # seit 1.11.47: Impressum und Datenschutz in jedem Bereich (Pflicht)
            p.pruefe(f"{name}: {breite} px Impressum und Datenschutz", await tab.js(seiten.FUSS),
                     [["Impressum", f"https://{WEBSEITE}/impressum", True, *seiten.NEUER_TAB],  # seit 1.11.68 im neuen Tab
                      ["Datenschutz", f"https://{WEBSEITE}/datenschutz", True, *seiten.NEUER_TAB]])
        if mobil:
            p.pruefe(f"{name}: 390 px ohne Überlauf", await tab.ueberlauf(), [])
            p.pruefe(f"{name}: unten die Leiste der Bereiche", await tab.js(
                "(()=>{const r=document.querySelector('.reiter').getBoundingClientRect();return Math.round(r.bottom)===window.innerHeight})()"), True)
    await seiten.ansicht(tab, 1280, 900, False, "light")


async def pruefen(tab, seed, p):
    ids, nr = seed["ids"], seed["nummern"]
    await seiten._vorab(tab, seiten.ERSATZ)
    code = await seiten.bis_c(tab, p, "Anmelden", seed["link"], "m***@example.invalid")
    p.pruefe("Code aus der Mail", bool(code), True)
    await seiten.eintippen(tab, code or "")
    await tab.js("document.getElementById('c-anmelden').click()")
    p.pruefe("angemeldet: Übersicht", await tab.warten(seiten.sichtbar("bereich-uebersicht"), 20), True)
    # der Postbote: Kopien (1 PDF, 2 Fotos mit Vorschau, 3 Rechnungen) und Schaufenster -- dann neu laden
    ende = time.monotonic() + 40
    while time.monotonic() < ende and len([x for x in seed["kopien"].iterdir() if x.suffix in (".pdf", ".jpg")]) < 8:
        await asyncio.sleep(0.3)
    await asyncio.sleep(1.0)
    p.pruefe("Übersicht nach dem Neuladen", await seiten.laden(tab, "/", "document.getElementById('k-unterlagen-wert').textContent!==''"), True)

    # Übersicht
    p.pruefe("Übersicht: Gruß", await tab.js(_t("d-gruss")), "Guten Tag Herr Dr. Muster")
    p.pruefe("Übersicht: Rechnungen", [await tab.js(_t(k)) for k in ("k-rechnungen-zahl", "k-rechnungen-wert", "k-rechnungen-satz")],
             ["2 offen", "1.975,00 € offen", f"Abschlagsrechnung {nr[2]}, fällig seit {(seed['heute'] - __import__('datetime').timedelta(days=3)).strftime('%d.%m.%Y')}"])
    # seit 1.11.71 (P2g-N3): der Zähler in der Signalfarbe nur, weil die zuerst fällige fällig seit ist
    p.pruefe("Übersicht: „2 offen“ in der Signalfarbe (seit 1.11.71)", await tab.js("document.getElementById('k-rechnungen-zahl').className"), "chip warn")
    # seit 1.11.71 (P2g-N1): die Webseite der Kontaktkarte im neuen Tab wie der Fuß
    p.pruefe("Übersicht: Webseite der Kontaktkarte im neuen Tab (seit 1.11.71)", await tab.js(
        "[...document.querySelectorAll('#seite-d .kontakt a')].filter(a=>a.href.startsWith('https:')).map(a=>[a.getAttribute('href'),a.getClientRects().length>0,a.getAttribute('target'),a.getAttribute('rel')])"),
             [[f"https://{WEBSEITE}", True, *seiten.NEUER_TAB]])
    p.pruefe("Übersicht: Unterlagen und Fotos", [await tab.js(_t(k)) for k in ("k-unterlagen-wert", "k-fotos-wert")], ["1 Unterlage", "2 Fotos"])
    p.pruefe("Übersicht: nächster Einsatz mit Betreff", (await tab.js(_t("k-einsatz-satz"))), f"{BETREFF} · Musterweg 12, 52531 Übach-Palenberg")
    p.pruefe("Übersicht: Stand heute", (await tab.js(_t("d-stand"))).startswith("Stand: heute, "), True)
    p.pruefe("Übersicht: „Zuletzt“ mit dem Datum nur einmal (seit 1.11.68)", await tab.js(_t("k-unterlagen-satz")),
             "Zuletzt: Förderunterlagen vom 20.11.2026")
    await alle_bilder(tab, p, "uebersicht")
    await seiten.ansicht(tab, 390, 844, True, "light")  # seit 1.11.47: am Handy in jeder Kachel Zahl und Satz untereinander (auch „Fotos“)
    p.pruefe("Übersicht 390 px: Zahl und Satz untereinander in jeder Kachel", await tab.js(
        "[...document.querySelectorAll('.kachel-karte')].map(k=>{const w=k.querySelector('.kachel-wert').getBoundingClientRect(),"
        "s=k.querySelector('.kachel-satz').getBoundingClientRect();return [k.dataset.bereich,s.top>=w.bottom-1]})"),
             [["rechnungen", True], ["termine", True], ["unterlagen", True], ["fotos", True]])
    await seiten.ansicht(tab, 1280, 900, False, "light")

    # Rechnungen (über die Kachel)
    await tab.js("document.querySelector('.kachel-karte[data-bereich=\"rechnungen\"]').click()")
    p.pruefe("Rechnungen: geladen", await tab.warten("document.querySelectorAll('#r-liste .zeile').length===3", 20), True)
    p.pruefe("Rechnungen: Adresse ?bereich=rechnungen", await tab.js("location.search"), "?bereich=rechnungen")
    p.pruefe("Rechnungen: Gruppe mit Betreff und Adresse", await tab.js(GRUPPEN.format(liste="r-liste")),
             [[f"Auftrag A-2026-0118 · {BETREFF}", "Musterweg 12, 52531 Übach-Palenberg"]])
    p.pruefe("Rechnungen: nie der Projekttitel", "Interner Projekttitel" in await tab.js("document.body.textContent"), False)
    # seit 1.11.68 je Hinweis: Text, in der Warnfarbe (Klasse warn) -- nur „fällig seit“
    p.pruefe("Rechnungen: Kennzeichen", await tab.js("[...document.querySelectorAll('#r-liste .zeile')].map(z=>[z.querySelector('.mono').textContent.split(' · ')[0],"
                                                     "(z.querySelector('.chip')||{}).textContent,[...z.querySelectorAll('.zustand-hinweis')]"
                                                     ".map(h=>[h.textContent,h.classList.contains('warn')])])"),
             [[nr[2], "offen", [[f"fällig seit {(seed['heute'] - __import__('datetime').timedelta(days=3)).strftime('%d.%m.%Y')}", True]]],
              [nr[1], "bezahlt", []],
              [nr[0], "teilweise bezahlt", [["noch offen 1.380,00 €", False],
                                            [f"fällig am {(seed['heute'] + __import__('datetime').timedelta(days=7)).strftime('%d.%m.%Y')}", False]]]])
    p.pruefe("Rechnungen: Warnfarbe nur an „fällig seit“", await tab.js(
        "(()=>{const f=[...document.querySelectorAll('#r-liste .zustand-hinweis')].map(h=>getComputedStyle(h).color);"
        "const s=getComputedStyle(document.querySelector('#r-liste .chip.warn')).color;return [f[0]===s,f[1]!==s,f[2]!==s,f[1]===f[2]]})()"),
             [True, True, True, True])
    # seit 1.11.71 (P2g-N3): auch das Kennzeichen erst ab „fällig seit“ in der Signalfarbe -- „teilweise bezahlt“ (fällig am …) neutral
    p.pruefe("Rechnungen: Kennzeichen in der Signalfarbe nur mit „fällig seit“ (seit 1.11.71)", await tab.js(
        "(()=>{const c=[...document.querySelectorAll('#r-liste .zeile .chip')],h=getComputedStyle(c[0]).backgroundColor;"
        "return c.map(x=>[x.textContent,x.classList.contains('warn'),getComputedStyle(x).backgroundColor===h])})()"),
             [["offen", True, True], ["bezahlt", False, False], ["teilweise bezahlt", False, False]])
    p.pruefe("Rechnungen: offen insgesamt", [await tab.js(_t("r-offen-titel")), await tab.js(_t("r-offen"))], ["Offen insgesamt", "1.975,00 €"])
    await alle_bilder(tab, p, "rechnungen")

    # Termine
    p.pruefe("Termine: geladen", await reiter(tab, "termine", "document.querySelectorAll('#t-liste .termin').length===2"), True)
    p.pruefe("Termine: heute gekennzeichnet, vergangen darunter", await tab.js(
        "[...document.querySelectorAll('#t-liste .termin')].map(t=>[t.classList.contains('heute'),t.closest('.gruppe').classList.contains('vergangen')])"),
        [[True, False], [False, True]])
    p.pruefe("Termine: Dauer", await tab.js("[...document.querySelectorAll('#t-liste .termin .leise')].map(x=>x.textContent)"), ["3 Tage", "5 Tage"])
    await alle_bilder(tab, p, "termine")

    # Unterlagen: seit 1.11.68 „Ansehen“ im neuen Tab (bis 1.11.67 im selben, „Zurück“ führte zurück)
    p.pruefe("Unterlagen: geladen", await reiter(tab, "unterlagen", "document.querySelectorAll('#u-liste .zeile').length===1"), True)
    p.pruefe("Unterlagen: der Satz nennt den neuen Tab (seit 1.11.71)", await tab.js(
        "document.querySelector('#bereich-unterlagen .bereich-satz .nur-breit').textContent"),
             "Angebote, Verträge, Protokolle und Dokumente zu Ihren Aufträgen, die neuesten zuerst. „Ansehen“ öffnet die Unterlage in einem neuen Tab.")
    p.pruefe("Unterlagen: Allgemeine Unterlagen", await tab.js(GRUPPEN.format(liste="u-liste")), [["Allgemeine Unterlagen", "ohne bestimmten Auftrag"]])
    await alle_bilder(tab, p, "unterlagen")
    sichtbar_art = ("[...document.querySelectorAll('#u-liste .zeile')].map(z=>['zeile-art','zeile-art-breit','zeile-datum']"
                    ".map(k=>{const e=z.querySelector('.'+k);return !!e&&e.getClientRects().length>0}))")
    p.pruefe("Unterlagen 1280 px: Art und Datum nur in ihren Spalten (seit 1.11.68)", await tab.js(sichtbar_art), [[False, True, True]])
    await seiten.ansicht(tab, 390, 844, True, "light")
    p.pruefe("Unterlagen 390 px: Art und Datum unter dem Titel", await tab.js(sichtbar_art), [[True, False, False]])
    await seiten.ansicht(tab, 1280, 900, False, "light")
    vorher = _seiten(tab)
    await echt_klicken(tab, "#u-liste .ansehen")
    neu = await _warte_auf_seiten(tab, lambda z: any(x["id"] not in {v["id"] for v in vorher} and x["url"].endswith(f"/datei/{ids['pdf']}") for x in z))
    p.pruefe("Unterlagen: Ansehen öffnet einen neuen Tab mit /datei/<n>", neu is not None, True)
    if neu:
        ziel = next(x for x in neu if x["id"] not in {v["id"] for v in vorher})
        p.pruefe("Unterlagen: dort das PDF (application/pdf)", await im_anderen_tab(tab, ziel, "document.contentType==='application/pdf'", "unterlagen_neuer_tab"),
                 True)
        urllib.request.urlopen(f"http://127.0.0.1:{tab.cdp_port}/json/close/{ziel['id']}").read()
    p.pruefe("Unterlagen: das Portal bleibt im Bereich, „Ansehen“ wieder frei", await tab.warten(
        "location.search==='?bereich=unterlagen'&&!document.getElementById('bereich-unterlagen').hidden"
        "&&document.querySelector('#u-liste .ansehen').textContent==='Ansehen'&&!document.querySelector('#u-liste .ansehen').disabled", 20), True)
    p.pruefe("Unterlagen: wieder nur der Tab des Portals", await _warte_auf_seiten(tab, lambda z: len(z) == len(vorher)) is not None, True)
    with seiten._engine(os.environ["ERP_TEST_POSTGRES_URL"], seed["schema"]).begin() as c:
        from sqlalchemy import text
        c.execute(text("UPDATE portal_freigaben SET zurueckgenommen_am = now(), zurueckgenommen_von_name = 'Klicktest' WHERE id = :i"), {"i": ids["pdf"]})
    await echt_klicken(tab, "#u-liste .ansehen")
    p.pruefe("Unterlagen: zurückgenommen -> nicht mehr verfügbar", await tab.warten(
        "(document.querySelector('#bereich-unterlagen .bereich-hinweis')||{}).textContent?.startsWith('Nicht mehr verfügbar. Diese Unterlage ist nicht mehr verfügbar.')", 20), True)
    p.pruefe("Unterlagen: Telefon im Hinweis", "0123 456789" in await tab.js("(document.querySelector('#bereich-unterlagen .bereich-hinweis')||{}).textContent||''"), True)
    p.pruefe("Unterlagen: die Liste neu geladen, die Zeile weg (seit 1.11.68)", await tab.js(
        "[document.querySelectorAll('#u-liste .zeile').length,(document.querySelector('#u-liste .karte.leer h2')||{}).textContent]"), [0, "Noch keine Unterlagen"])
    p.pruefe("Unterlagen: der leere Tab ist wieder zu", await _warte_auf_seiten(tab, lambda z: len(z) == len(vorher)) is not None, True)
    await tab.bild("unterlagen_nicht_mehr_verfuegbar")

    # Fotos: Vorschau 400 px, groß 800 px, weiter
    p.pruefe("Fotos: geladen", await reiter(tab, "fotos", "document.querySelectorAll('#f-liste .foto').length===2"), True)
    p.pruefe("Fotos: Vorschauen geladen (400 px)", await tab.warten(
        "[...document.querySelectorAll('#f-liste .foto img')].every(i=>i.complete&&i.naturalWidth===400)", 20), True)
    await alle_bilder(tab, p, "fotos")
    await tab.js("document.querySelector('#f-liste .foto').click()")
    p.pruefe("Fotos: groß (800 px)", await tab.warten("document.getElementById('foto-gross').open&&document.getElementById('foto-gross-bild').naturalWidth===800", 20), True)
    p.pruefe("Fotos: Titel „Foto 1 von 2“", await tab.js(_t("foto-gross-titel")), "Foto 1 von 2")
    await tab.bild("foto_gross_1280")
    await tab.js("document.getElementById('foto-gross-vor').click()")
    p.pruefe("Fotos: weiter", await tab.warten("document.getElementById('foto-gross-titel').textContent==='Foto 2 von 2'"
                                               "&&document.getElementById('foto-gross-bild').naturalWidth===800", 20), True)
    await tab.js("document.getElementById('foto-gross-zu').click()")
    p.pruefe("Fotos: zu", await tab.js("document.getElementById('foto-gross').open"), False)
    # seit 1.11.68 (P2g-11): am Handy die Knöpfe unten im Bild, der Fokus auf dem Titel (nicht auf „Schließen“) -- getippt wie ein Mensch
    await seiten.ansicht(tab, 390, 844, True, "light")
    await tab.cmd("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
    x, y = await tab.js("(()=>{const b=document.querySelector('#f-liste .foto').getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2]})()")
    await tab.cmd("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
    await tab.cmd("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
    p.pruefe("Fotos 390 px: groß", await tab.warten("document.getElementById('foto-gross').open&&document.getElementById('foto-gross-bild').naturalWidth===800", 20),
             True)
    p.pruefe("Fotos 390 px: Knöpfe unten im Bild", await tab.js(
        "['foto-gross-zurueck','foto-gross-laden','foto-gross-vor','foto-gross-zu'].map(k=>{const b=document.getElementById(k).getBoundingClientRect();"
        "return b.top>=0&&b.bottom<=window.innerHeight})"), [True, True, True, True])
    p.pruefe("Fotos 390 px: Fokus auf dem Titel, kein Rahmen an „Schließen“", await tab.js(
        "[document.activeElement&&document.activeElement.id,document.getElementById('foto-gross-zu').matches(':focus-visible'),"
        "getComputedStyle(document.getElementById('foto-gross-titel')).outlineStyle]"), ["foto-gross-titel", False, "none"])
    await tab.bild("foto_gross_390")
    await tab.js("document.getElementById('foto-gross-zu').click()")
    await tab.cmd("Emulation.setTouchEmulationEnabled", enabled=False)
    await seiten.ansicht(tab, 1280, 900, False, "light")

    # seit 1.11.68 (P2g-9): „Diese Seite gibt es nicht“ -> „Zur Startseite des Portals“ -> angemeldet die Übersicht
    p.pruefe("Fehlerseite: Weg zur Startseite", await seiten.laden(tab, "/gibt-es-nicht", seiten.sichtbar("e-start")), True)
    await tab.js("document.getElementById('e-start').click()")
    p.pruefe("Fehlerseite: angemeldet in die Übersicht", await tab.warten(
        "location.pathname==='/'&&" + seiten.sichtbar("bereich-uebersicht") + "&&document.getElementById('d-gruss').textContent==='Guten Tag Herr Dr. Muster'", 20),
        True)

    # seit 1.11.99 (Arbeitsliste Nr. 9): ein stornierter Auftrag -- die Unterlage bleibt, an der Gruppe „Auftrag storniert am …“
    from sqlalchemy import text
    engine = seiten._engine(os.environ["ERP_TEST_POSTGRES_URL"], seed["schema"])
    try:
        with engine.begin() as c:
            c.execute(text("INSERT INTO portal_freigaben (customer_id, art, quelle, quelle_id, titel, datum, freigegeben_am, freigegeben_von_name, auftrag_id) "
                           "SELECT customer_id, 'dokument', 'project_documents', :d, 'Dachplan', DATE '2026-11-25', now(), 'Klicktest', id FROM orders WHERE id = :o"),
                      {"d": seed["projektdatei"], "o": seed["auftrag"]})
            c.execute(text("UPDATE orders SET status = 'storniert' WHERE id = :o"), {"o": seed["auftrag"]})
            c.execute(text("INSERT INTO order_status_changes (order_id, old_status, new_status, without_invoice, changed_at, changed_by_name) "
                           "VALUES (:o, 'laeuft', 'storniert', false, TIMESTAMP '2026-12-03 23:30', 'Klicktest')"), {"o": seed["auftrag"]})
        bereit = False
        for _ in range(100):  # die Kopie legt der Postbote an (alle 0,3 s)
            with engine.connect() as c:
                bereit = bool(c.execute(text("SELECT kopie_bereit_am IS NOT NULL FROM portal_freigaben WHERE quelle = 'project_documents'")).scalar())
            if bereit:
                break
            await asyncio.sleep(0.2)
    finally:
        engine.dispose()
    p.pruefe("Storno: Kopie der Projektdatei bereit", bereit, True)
    p.pruefe("Storno: Unterlagen geladen, die Datei sichtbar", await reiter(tab, "unterlagen", "document.querySelectorAll('#u-liste .zeile').length===1"), True)
    p.pruefe("Storno: an der Gruppe „Auftrag storniert am 04.12.2026“ unter der Adresse", await tab.js(GRUPPEN.format(liste="u-liste")),
             [[f"Auftrag A-2026-0118 · {BETREFF}", "Musterweg 12, 52531 Übach-Palenberg", "Auftrag storniert am 04.12.2026"]])
    p.pruefe("Storno: der Hinweis leise wie die Adresse", await tab.js(
        "(()=>{const h=document.querySelector('#u-liste .gruppe-hinweis'),a=h.previousElementSibling;"
        "return [h.className,getComputedStyle(h).color===getComputedStyle(a).color]})()"), ["leise gruppe-hinweis", True])
    await tab.bild("unterlagen_auftrag_storniert_1280_hell")
    await seiten.ansicht(tab, 390, 844, True, "light")
    p.pruefe("Storno 390 px: nichts läuft über", await tab.ueberlauf(), [])
    await tab.bild("unterlagen_auftrag_storniert_390_hell")
    p.pruefe("keine Verletzung der CSP", await tab.js("window.__dkErsatz?window.__dkErsatz.csp:0"), 0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Klicktest: Bereiche des Kundenportals")
    parser.add_argument("--arbeitsordner", type=Path)
    parser.add_argument("--chrome")
    parser.add_argument("--zeitlimit", type=float)
    parser.add_argument("--offen-lassen", action="store_true")
    args = parser.parse_args()

    pg_url = os.environ.get("ERP_TEST_POSTGRES_URL")
    if not pg_url:
        print("ERP_TEST_POSTGRES_URL fehlt -- das Portal läuft nur gegen PostgreSQL.")
        return 2
    gegenprobe = gegenprobe_im_code()
    grenzen = [(args.zeitlimit, "--zeitlimit")] if args.zeitlimit else []
    if gegenprobe:
        grenzen.append((ZEITLIMIT_GEGENPROBE, f"Gegenprobe läuft, Marker {GEGENPROBE_MARKER} in {gegenprobe}"))
    wachhund = Wachhund(*min(grenzen)) if grenzen else None
    if wachhund:
        wachhund.starten()

    ordner = klicktest_ordner(args.arbeitsordner, "erp-klicktest-")
    if ordner.exists() and any(ordner.iterdir()):
        raise SystemExit(f"Arbeitsordner ist nicht leer: {ordner}")
    for sub in ("data", "shots", "chrome-profile", "kopien", "downloads"):
        (ordner / sub).mkdir(parents=True, exist_ok=True)
    (ordner / MARKER).write_text("Wegwerf-Instanz eines Klicktests, darf gelöscht werden.\n", encoding="utf-8")

    graph_port = seiten._graph_starten()
    os.environ.update({"ERP_ENV": "test", "ERP_DATA_DIR": str(ordner / "data"), "ERP_SECRET_KEY": secrets.token_urlsafe(32),
                       "DATABASE_URL": "sqlite:///" + (ordner / "erp.db").as_posix(),
                       "ERP_TEST_GRAPH": f"http://127.0.0.1:{graph_port}", "PYTHONIOENCODING": "utf-8"})
    from sqlalchemy import create_engine, text

    schema = f"pgklick_{uuid.uuid4().hex[:8]}"
    verwaltung = create_engine(pg_url)
    with verwaltung.begin() as c:
        c.execute(text(f"CREATE SCHEMA {schema}"))
        c.execute(text(f"COMMENT ON SCHEMA {schema} IS 'Klicktest Bereiche des Kundenportals, pid {os.getpid()}'"))
    erp = seiten._engine(pg_url, schema)
    server = chrome = postbote = attrappe = None
    try:
        seed = befuellen(erp, ordner / "data")
        seed["kopien"], seed["schema"] = ordner / "kopien", schema
        postbote = Postbote(erp, ordner / "kopien")
        postbote.faden.start()
        port = _freier_port()
        attrappe = nginx_attrappe.Attrappe(port, ordner / "kopien")
        aussen = attrappe.port
        env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
        env.update({"PORTAL_KLICK_SCHEMA": schema, "PORTAL_HERKUNFT": f"http://localhost:{aussen}", "PORTAL_BREMSE_SCHLUESSEL": secrets.token_hex(32),
                    "DATABASE_URL": pg_url})
        with open(ordner / "portal.out.log", "ab") as out:
            server = subprocess.Popen([sys.executable, str(Path(seiten.__file__).resolve()), "--portal-server", str(port)], env=env, cwd=ROOT,
                                      stdout=out, stderr=subprocess.STDOUT)
        if wachhund:
            wachhund.kinder.append(server)
        if not dateien._bereit(port, f"localhost:{aussen}"):
            print(f"Portal-Dienst antwortet nicht, siehe {ordner / 'portal.out.log'}")
            return 2
        attrappe.starten()
        print(f"Arbeitsordner {ordner}\nPortal über nginx (Attrappe) http://localhost:{aussen}  Schema {schema}", flush=True)
        chrome = subprocess.Popen([_chrome_pfad(args.chrome), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={ordner / 'chrome-profile'}",
                                   "--no-first-run", "--no-default-browser-check", "--disable-extensions", "about:blank"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if wachhund:
            wachhund.kinder.append(chrome)
        cdp_port = _chrome_port(chrome, ordner / "chrome-profile", 30)
        if cdp_port is None:
            print("Chrome antwortet nicht auf dem CDP-Port.")
            return 2
        (ordner / "pids.txt").write_text(f"server={server.pid} chrome={chrome.pid}\n", encoding="utf-8")
        ok = asyncio.run(_lauf(pruefen, seed, cdp_port, f"http://localhost:{aussen}", ordner / "shots", None, wachhund))
        if postbote.fehler:
            print(f"XX  Postbote: {sorted(set(postbote.fehler))}")
            ok = False
        return 0 if ok else 1
    finally:
        if wachhund:
            wachhund.anhalten()
        if postbote is not None:
            postbote.halt.set()
            postbote.faden.join(5)
        if attrappe is not None:
            try:
                attrappe.beenden()
            except Exception:  # noqa: BLE001
                pass
        if not args.offen_lassen:
            for proc in (chrome, server):
                if proc is not None:
                    beenden(proc.pid)
        erp.dispose()
        with verwaltung.begin() as c:
            c.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = :n AND pid <> pg_backend_pid()"), {"n": schema})
            c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        verwaltung.dispose()


if __name__ == "__main__":
    sys.exit(main())
