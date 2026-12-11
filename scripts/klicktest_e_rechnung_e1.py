"""Klicktest: E-Rechnung, Stufe E1 (1.12.0) -- Stammdaten, Pflicht und Prüfliste.

Befüllt: Firmendaten vollständig, ein Gewerbekunde (kein Verbraucher, umsatzsteuerlich ungeklärt) mit Projekt, Auftrag aus einem Angebot mit einer
Position in „lfm“ (ohne Code) und einem Entwurf der Schlussrechnung; dazu eine Privatkundin, ebenfalls ungeklärt. Konten Büro – Finanzen und
Büro – Auftrag.

    Rechnungsseite   Karte „E-Rechnung“: ungeklärt, Prüfliste nennt den Kunden und die Einheit -- nur als Text.
    Kundenakte       Dialog „Stammdaten“: Unternehmer, USt-IdNr klein mit Leerzeichen, Leitweg-ID mit falscher Prüfziffer -> Meldung, nichts gespeichert;
                     richtig -> gespeichert und normalisiert, gesendet nur die drei Felder.
    Akte             Auftragsdaten: „Leistung für das Unternehmen“ nein -> „keine Pflicht“, zurück auf „wie der Kunde“ -> „Pflicht“.
    Einstellungen    E-Rechnung: „lfm“ ohne Code, Code „mtr“ -> MTR; Kunden ungeklärt mit Vorschlag, übernommen -> leer; Steuerschlüssel mit Kategorie,
                     S mit 0 % abgelehnt. Büro – Auftrag liest die Codes nur.
    Rechnungsseite   danach „Pflicht“, „Alle Angaben … sind da“; hell und dunkel, 412 px ohne Überlauf.

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_e_rechnung_e1.py [--app-port N] [--cdp-port N]
        [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]

Optionen, Ablauf, Rückgabecode und Regeln (isolierte Wegwerf-Datenbank, Prozesse nur über die eigene PID beenden): siehe
scripts/cdp_klicktest.py. Feste Uhr 10:00.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import klicktest_main  # noqa: E402


def befuellen(db, k):
    from datetime import date
    from decimal import Decimal

    from app.invoices import create_schlussrechnung
    from app.models import AppUser, Customer, CustomerProfile, Employee, GeneralSettings, Project, Quote, QuoteItem
    from app.orders import create_order_from_quote, load_order
    from app.project_pipeline_columns import default_pipeline_column_id

    firma = db.get(GeneralSettings, 1)
    firma.company_name, firma.street, firma.postal_code, firma.city, firma.country = "Klicktest Dach GmbH", "Hauptstr. 1", "52531", "Uebach", "Deutschland"
    firma.email, firma.phone, firma.iban, firma.vat_id = "info@klicktest.example", "02451 0", "DE00 0000 0000 0000 0000 00", "DE999999999"
    fin = Employee(employee_number="E-1", first_name="Fin", last_name="Finanzen", employee_group="angestellt", active=True, hourly_wage=Decimal("22"))
    bea = Employee(employee_number="E-2", first_name="Bea", last_name="Auftrag", employee_group="angestellt", active=True, hourly_wage=Decimal("22"))
    db.add_all([fin, bea]); db.flush()
    u_fin = AppUser(username="fin", display_name="Fin Finanzen", role="buero_finanzen", employee_id=fin.id, password_hash=k.passwort())
    u_bea = AppUser(username="bea", display_name="Bea Auftrag", role="buero_auftrag", employee_id=bea.id, password_hash=k.passwort())
    firmenkunde = Customer(name="Beispiel Bau GmbH", last_name="Beispiel Bau GmbH", is_consumer=False, street="Dachweg 1", postal_code="52531",
                           city="Uebach", country="Deutschland", email="bau@klicktest.example")
    privat = Customer(name="Paula Muster", first_name="Paula", last_name="Muster", street="Gartenweg 2", postal_code="52531", city="Uebach")
    db.add_all([u_fin, u_bea, firmenkunde, privat]); db.flush()
    db.add_all([CustomerProfile(customer_id=firmenkunde.id, customer_number="K-1", category="Gewerbekunde"),
                CustomerProfile(customer_id=privat.id, customer_number="K-2", category="Privatkunde")])
    projekt = Project(project_number="P-E1-1", name="Hallendach", customer_id=firmenkunde.id, status="angebot",
                      pipeline_column_id=default_pipeline_column_id(db))
    db.add(projekt); db.flush()
    quote = Quote(quote_number="A-E1-1", project_id=projekt.id, title="Hallendach", vat_rate=Decimal("19"))
    db.add(quote); db.flush()
    db.add(QuoteItem(quote_id=quote.id, position_number="1", short_text="Attika abdecken", quantity=Decimal("40"), unit="lfm",
                     unit_price=Decimal("85")))
    db.commit()
    order = create_order_from_quote(db, quote.id, order_date=date(2026, 9, 1), execution_start=None, execution_end=None,
                                    caseworker_employee_id=None, project_manager_employee_id=None, payment_terms=None, remarks=None)
    entwurf = create_schlussrechnung(db, load_order(db, order.id))
    return {"kunde": firmenkunde.id, "projekt": projekt.id, "auftrag": order.id, "rechnung": entwurf.id,
            "cookies": {"fin": k.cookies(u_fin), "bea": k.cookies(u_bea)}}


# Jeder schreibende Aufruf der Seite (Methode und Körper) -- für „gesendet nur …“
MITSCHNITT = """(()=>{if(window.__schreiben)return true;window.__schreiben=[];const f=window.fetch;window.fetch=function(u,o){o=o||{};
if(o.method&&o.method!=='GET'){let b=null;try{b=JSON.parse(o.body)}catch(e){}window.__schreiben.push({u:String(u),m:o.method,b})}return f.apply(this,arguments)};return true})()"""

RECHNUNG_BEREIT = "typeof invoice!=='undefined'&&!!invoice&&document.getElementById('eRechnungBody').textContent!==''"
KARTE = "document.getElementById('eRechnungBody')"
PRUEFLISTE = "[...document.querySelectorAll('#eRechnungPruefliste li')].map(l=>l.textContent)"


async def _rechnung(tab, rid):
    await tab.oeffnen(f"/invoices/{rid}", RECHNUNG_BEREIT)
    await tab.warte_auf_ruhe()
    return await tab.js(f"{KARTE}.textContent")


async def pruefen(tab, seed, p):
    await tab.fenster(1440, 1000)
    await tab.anmelden(seed["cookies"]["fin"])
    rid, kid = seed["rechnung"], seed["kunde"]

    # --- Rechnungsseite: vorher ---
    text = await _rechnung(tab, rid)
    p.pruefe("Rechnung: Stand ungeklärt", text.startswith("Stand jetzt: ungeklärt – Kunde: umsatzsteuerlich ungeklärt."), True)
    p.pruefe("Rechnung: Prüfliste", await tab.js(PRUEFLISTE),
             ["Kunde: umsatzsteuerlich ungeklärt – in der Kundenakte festlegen.", "Einheit „lfm“ ohne Code (Einstellungen → E-Rechnung)."])
    p.pruefe("Rechnung: Prüfliste nur als Text (kein Element in einer Zeile)",
             await tab.js("[...document.querySelectorAll('#eRechnungPruefliste li')].every(l=>l.children.length===0)"), True)
    await tab.js(f"{KARTE}.scrollIntoView({{block:'center'}})")
    await tab.bild("rechnung_vorher")

    # --- Kundenakte: Stammdaten ---
    await tab.oeffnen(f"/customers/{kid}", "typeof customer!=='undefined'&&!!customer&&document.querySelectorAll('#stammdatenListe dt').length>0")
    await tab.warte_auf_ruhe()
    await tab.js(MITSCHNITT)
    zeilen = await tab.js("[...document.querySelectorAll('#stammdatenListe dt')].map(d=>[d.textContent,d.nextElementSibling.textContent])")
    p.pruefe("Kundenakte: „Umsatzsteuerlich“ ungeklärt", ["Umsatzsteuerlich", "ungeklärt – vor der nächsten Rechnung festlegen"] in zeilen, True)
    await tab.js("document.querySelector('#uStammdaten [data-klick=\"stammdaten-bearbeiten\"]').click()")
    await tab.warten("document.getElementById('stammdatenDialog').open")
    p.pruefe("Dialog: vorgewählt ungeklärt, Felder leer",
             await tab.js("[document.getElementById('ustStatus').value,document.getElementById('ustId').value,document.getElementById('leitwegId').value]"),
             ["ungeklaert", "", ""])
    await tab.js("const s=document.getElementById('ustStatus');s.value='unternehmer';s.dispatchEvent(new Event('change',{bubbles:true}));true")
    await tab.js("document.getElementById('ustId').focus()")
    await tab.cmd("Input.insertText", text="de 123 456 789")
    await tab.js("document.getElementById('leitwegId').focus()")
    await tab.cmd("Input.insertText", text="991-33333TEST-34")
    await tab.bild("dialog_stammdaten")
    await tab.js("document.querySelector('[data-klick=\"stammdaten-speichern\"]').click()")
    await tab.warten("document.getElementById('customerStatus').textContent.startsWith('Fehler')")
    p.pruefe("Dialog: falsche Prüfziffer gemeldet, bleibt offen", await tab.js(
        "[document.getElementById('customerStatus').textContent.includes('Prüfziffer'),document.getElementById('stammdatenDialog').open]"), [True, True])
    p.pruefe("Dialog: abgelehnt, Kunde unverändert", await tab.js("customer.ust_status"), "ungeklaert")
    await tab.js("document.getElementById('leitwegId').value='';document.getElementById('leitwegId').focus()")
    await tab.cmd("Input.insertText", text="991-33333test-33")
    vorher = await tab.js("window.__schreiben.length")
    await tab.warte_auf_neu_geladene_liste("document.querySelector('[data-klick=\"stammdaten-speichern\"]').click()", "#stammdatenListe")
    await tab.warten("!document.getElementById('stammdatenDialog').open")
    p.pruefe("Dialog: gesendet nur die drei Felder", await tab.js(f"window.__schreiben.slice({vorher}).map(s=>[s.m,s.b])"),
             [["PUT", {"ust_status": "unternehmer", "ust_id": "de 123 456 789","leitweg_id": "991-33333test-33"}]])
    zeilen = dict(await tab.js("[...document.querySelectorAll('#stammdatenListe dt')].map(d=>[d.textContent,d.nextElementSibling.textContent])"))
    p.pruefe("Kundenakte: gespeichert und normalisiert", [zeilen.get("Umsatzsteuerlich"), zeilen.get("USt-IdNr"), zeilen.get("Leitweg-ID")],
             ["Unternehmer – E-Rechnung", "DE123456789", "991-33333TEST-33"])
    await tab.bild("kundenakte_stammdaten")
    p.pruefe("Kundenakte: JS-Fehler", tab.fehler, [])

    # --- Akte: Leistung für das Unternehmen ---
    await tab.oeffnen(f"/orders/{seed['auftrag']}", "typeof order!=='undefined'&&!!order&&document.querySelectorAll('#auftragsdatenListe dt').length>0")
    await tab.warte_auf_ruhe()
    erechnung = "(()=>{const d=[...document.querySelectorAll('#auftragsdatenListe dt')].find(x=>x.textContent==='E-Rechnung');return d?d.nextElementSibling.textContent:null})()"
    p.pruefe("Akte: E-Rechnung Pflicht nach dem Kunden", await tab.js(erechnung), "Pflicht – Kunde: Unternehmer.")

    async def auftrag_setzen(wert):
        await tab.js("document.querySelector('[data-klick=\"auftragsdaten-bearbeiten\"]').click()")
        await tab.warten("document.getElementById('auftragsdatenDialog').open")
        await tab.js(f"const s=document.getElementById('fuerUnternehmen');s.value='{wert}';s.dispatchEvent(new Event('change',{{bubbles:true}}));true")
        await tab.js("saveOrder()")
        await tab.warten("!document.getElementById('auftragsdatenDialog').open")
        await tab.warte_auf_ruhe()

    await tab.js("document.querySelector('[data-klick=\"auftragsdaten-bearbeiten\"]').click()")
    await tab.warten("document.getElementById('auftragsdatenDialog').open")
    p.pruefe("Akte: Dialog „wie der Kunde“ mit Hinweis", await tab.js(
        "[document.getElementById('fuerUnternehmen').value,document.getElementById('fuerUnternehmenHinweis').textContent]"), ["", "Kunde: Unternehmer."])
    await tab.bild("akte_dialog")
    await tab.js("document.getElementById('auftragsdatenDialog').close()")
    await auftrag_setzen("nein")
    p.pruefe("Akte: nein -> keine Pflicht", await tab.js(erechnung), "keine Pflicht – Auftrag: Leistung nicht für das Unternehmen des Kunden.")
    text = await _rechnung(tab, rid)
    p.pruefe("Rechnung: keine Pflicht nach dem Auftrag", text.startswith("Stand jetzt: keine Pflicht – Auftrag:"), True)
    await tab.oeffnen(f"/orders/{seed['auftrag']}", "typeof order!=='undefined'&&!!order&&document.querySelectorAll('#auftragsdatenListe dt').length>0")
    await auftrag_setzen("")
    p.pruefe("Akte: zurück auf „wie der Kunde“", await tab.js("[order.fuer_unternehmen,order.e_rechnung.wert]"), [None, "pflicht"])

    # --- Einstellungen → E-Rechnung ---
    bereit = "typeof einheiten!=='undefined'&&document.querySelectorAll('#einheitRows .einheit-code').length>0&&typeof ustKunden!=='undefined'"
    await tab.oeffnen("/settings#e-rechnung", bereit)
    await tab.warte_auf_ruhe()
    lfm = "[...document.querySelectorAll('#einheitRows tr')].find(z=>z.querySelector('td b')&&z.querySelector('td b').textContent==='lfm')"
    p.pruefe("Einstellungen: Abschnitt sichtbar", await tab.js("!document.getElementById('settings-e-rechnung').hidden&&"
                                                                "getComputedStyle(document.getElementById('settings-e-rechnung')).display!=='none'"), True)
    p.pruefe("Einstellungen: lfm ohne Code, aus Positionen", await tab.js(
        f"(()=>{{const z={lfm};return [z.querySelector('.einheit-code').value,!!z.querySelector('.badge'),z.children[2].textContent]}})()"),
        ["", True, "Positionen"])
    p.pruefe("Einstellungen: Stück mit H87", await tab.js(
        "[...document.querySelectorAll('.einheit-code')].find(f=>f.dataset.einheit==='Stück').value"), "H87")
    await tab.js(f"{lfm}.querySelector('.einheit-code').focus()")
    await tab.cmd("Input.insertText", text="mtr")
    await tab.js(f"{lfm}.querySelector('[data-klick=\"einheit-speichern\"]').click()")
    await tab.warten("document.getElementById('einheitStatus').textContent.startsWith('Gespeichert')")
    p.pruefe("Einstellungen: Code gespeichert", await tab.js(
        f"[document.getElementById('einheitStatus').textContent,{lfm}.querySelector('.einheit-code').value,!!{lfm}.querySelector('.badge')]"),
        ["Gespeichert: lfm = MTR.", "MTR", False])
    p.pruefe("Einstellungen: Kunden ungeklärt", await tab.js(
        "[...document.querySelectorAll('#ustRows tr')].map(z=>[...z.children].slice(1).map(c=>c.textContent))"),
        [["Muster, Paula K-2", "Privatkunde", "ja", "kein Unternehmer"]])
    await tab.js("document.getElementById('settings-e-rechnung').scrollIntoView()")
    await tab.bild("einstellungen_e_rechnung")
    await tab.js("document.querySelector('[data-klick=\"ust-alle\"]').click()")
    await tab.warte_auf_neu_geladene_liste("document.querySelector('[data-klick=\"ust-uebernehmen\"]').click()", "#ustRows")
    p.pruefe("Einstellungen: Vorschlag übernommen", await tab.js(
        "[document.getElementById('ustStatus').textContent,document.getElementById('ustRows').textContent]"), ["Übernommen: 1.", "Kein Kunde ungeklärt."])

    # Steuerschlüssel mit Kategorie
    await tab.oeffnen("/settings#tax-keys", "typeof taxKeys!=='undefined'&&taxKeys.length>0&&document.querySelectorAll('#taxKeyRows tr').length>0")
    await tab.warte_auf_ruhe()
    p.pruefe("Steuerschlüssel: Kategorie je Zeile", await tab.js(
        "[...document.querySelectorAll('#taxKeyRows tr')].map(z=>z.children[2].textContent)"), ["S", "S", "AE", "Z"])
    aid = await tab.js("taxKeys.find(t=>t.ust_kategorie==='AE').id")
    await tab.js(f"editTaxKey({aid})")
    p.pruefe("Steuerschlüssel: Editor mit AE", await tab.js("document.getElementById('tkKategorie').value"), "AE")
    await tab.js("const s=document.getElementById('tkKategorie');s.value='S';true")
    await tab.js("saveTaxKey()")
    await tab.warten("document.getElementById('taxKeyStatus').textContent.startsWith('Fehler')")
    p.pruefe("Steuerschlüssel: S mit 0 % abgelehnt", await tab.js("document.getElementById('taxKeyStatus').textContent.includes('über 0')"), True)
    p.pruefe("Einstellungen: JS-Fehler", tab.fehler, [])

    # --- Rechnungsseite: danach ---
    for thema in ("light", "dark"):
        text = await _rechnung(tab, rid)
        await tab.js(f"document.documentElement.setAttribute('data-theme','{thema}'); true")
        p.pruefe(f"Rechnung {thema}: Pflicht, alles da", [text.startswith("Stand jetzt: Pflicht – Kunde: Unternehmer."),
                 "USt-IdNr des Kunden DE123456789 · Leitweg-ID 991-33333TEST-33" in text, "Alle Angaben für die E-Rechnung sind da." in text],
                 [True, True, True])
        await tab.js(f"{KARTE}.scrollIntoView({{block:'center'}})")
        await tab.bild(f"rechnung_nachher_{thema}")
    p.pruefe("Rechnung: JS-Fehler", tab.fehler, [])

    # --- Büro – Auftrag: Codes nur lesen ---
    await tab.anmelden(seed["cookies"]["bea"])
    await tab.oeffnen("/settings#e-rechnung", bereit)
    await tab.warte_auf_ruhe()
    p.pruefe("Büro – Auftrag: Codes gesperrt, kein Speichern, Hinweis", await tab.js(
        "[[...document.querySelectorAll('.einheit-code')].every(f=>f.disabled),"
        "[...document.querySelectorAll('#einheitRows [data-geld-knopf]')].every(k=>k.hidden),"
        "!!document.querySelector('#settings-e-rechnung [data-geld-nur-lesen]')]"), [True, True, True])
    await tab.bild("einstellungen_buero_auftrag")

    # --- 412 px ---
    await tab.anmelden(seed["cookies"]["fin"])
    await tab.fenster(412, 900, mobil=True)
    await tab.oeffnen("/settings#e-rechnung", bereit)
    await tab.warte_auf_ruhe()
    p.pruefe("412 Einstellungen: nichts ragt über den Bildschirm", await tab.ueberlauf(), [])
    await tab.bild("einstellungen_412")
    await _rechnung(tab, rid)
    p.pruefe("412 Rechnung: nichts ragt über den Bildschirm", await tab.ueberlauf(), [])
    await tab.js(f"{KARTE}.scrollIntoView({{block:'center'}})")
    await tab.bild("rechnung_412")
    p.pruefe("412: JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    sys.exit(klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr="10:00"))
