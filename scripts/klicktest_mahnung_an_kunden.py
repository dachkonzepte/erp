"""Klicktest: Zugang einer Mahnung per E-Mail (1.11.55, Nebenbefund N2; seit 1.11.56 mit E-Mail 2, Empfangsbevollmächtigten und „Empfang
bestätigt“, docs/archiv/zahlungen.md).

Befüllt: ein Kunde mit E-Mail kunde@klicktest.example und E-Mail 2 zweite@klicktest.example, am Projekt die Hausverwaltung Klicktest
(empfangsbevollmächtigt, hv@klicktest.example, ohne hinterlegte Vollmacht) und seit 1.11.58 die archivierte Hausverwaltung Alt (empfangsbevollmächtigt,
alt@klicktest.example -- zählt nicht); drei überfällige Abschlagsrechnungen A, B, C, je ihre 1. Mahnung festgeschrieben,
nie hinausgegangen; SMTP an einen Empfänger im Skript (es verlässt keine Mail den Rechner, Handler aus scripts/klicktest_versandprotokoll.py).

    Mahnwesen A     An auf eine andere Adresse -> Rückfrage nennt die drei Adressen, die zählen; Nein -> keine Mail, kein Eintrag. Ja -> Mail an die andere
                    Adresse; Status „nur an eine andere Adresse – noch nicht hinaus“, E-Mail-Spalte „nicht an eine Adresse des Kunden – zählt erst mit
                    „Empfang bestätigt““, „Weitere überfällige“ mit Grund und Weg; Versandverlauf „… zählt erst mit „Empfang bestätigt“ als Zugang.“
    Rechnung A      Hinweis an der Mahnung, Status „ging per E-Mail nur an eine andere Adresse – das zählt erst ab „Empfang bestätigt“ …“.
    Mahnwesen A     Im Versandverlauf „Empfang bestätigt“ speichern -> die Liste lädt neu: „Hinausgegangen“, der Verlauf bleibt offen und sagt „Zugang ab
                    dem bestätigten Empfang (Datum)“.
    Mahnwesen B     An = „Zwei <ZWEITE@…>“ (E-Mail 2 in anderer Schreibweise mit Namen) -> keine Rückfrage, hinausgegangen.
    Mahnwesen C     An = die Hausverwaltung -> keine Rückfrage, hinausgegangen; Versandverlauf nennt sie als empfangsbevollmächtigt, kein Hinweis
                    „nicht an …“; „Zustellung nachtragen“ nennt die archivierte Hausverwaltung Alt „archiviert – zählt nicht als empfangsbevollmächtigt“
                    (seit 1.11.58; die Rückfrage bei A nennt sie nicht). Rechnung C: „Erreicht: Stufe 1“.
    412 px dunkel   Mahnwesen ohne waagrechten Überlauf.

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_mahnung_an_kunden.py [--app-port N] [--cdp-port N]
        [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]

Optionen, Ablauf, Rückgabecode und Regeln (isolierte Wegwerf-Datenbank, Prozesse nur über die eigene PID beenden): siehe
scripts/cdp_klicktest.py. Feste Uhr 10:00.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import _freier_port, klicktest_main  # noqa: E402
from klicktest_versandprotokoll import POSTFACH, _smtp_starten  # noqa: E402

# Antwort auf confirm() je Schritt (window.__antwort), jede Frage gemerkt (window.__confirms).
CONFIRM = ("window.__confirms=[];window.confirm=m=>{window.__confirms.push(String(m));return window.__antwort!==false};"
           "window.alert=m=>console.error('alert(): '+m)")


def befuellen(db, k):
    from datetime import date, timedelta
    from decimal import Decimal

    from app.berlin_time import berlin_today
    from app.email_sending import update_smtp_settings
    from app.invoices import create_abschlag_pauschal, finalize_and_send_invoice, update_invoice_header
    from app.models import AppUser, Contact, Customer, Employee, Project, Quote, QuoteItem
    from app.orders import create_order_from_quote, load_order
    from app.project_participants import add_participant
    from app.project_pipeline_columns import default_pipeline_column_id
    from app.reminders import create_reminder, finalize_and_send_reminder

    smtp_port = _freier_port()
    update_smtp_settings(db, host="127.0.0.1", port=smtp_port, username="buero", encryption="none",
                         sender_email="buero@klicktest.example", sender_name="Klicktest GmbH", password="pw")
    heute = berlin_today()
    bea = Employee(employee_number="E-1", first_name="Bea", last_name="Büro", employee_group="angestellt", active=True,
                   hourly_wage=Decimal("22.00"))
    db.add(bea); db.flush()
    buero = AppUser(username="buero", display_name="Bea Büro", role="buero_finanzen", employee_id=bea.id, password_hash=k.passwort())
    kunde = Customer(name="Klicktest Kunde", last_name="Kunde", street="Dachweg 1", postal_code="52531", city="Uebach",
                     email="kunde@klicktest.example", email_2="zweite@klicktest.example")
    db.add_all([buero, kunde]); db.flush()
    projekt = Project(project_number="P-N2-1", name="Dach N2", customer_id=kunde.id, status="angebot",
                      pipeline_column_id=default_pipeline_column_id(db))
    db.add(projekt); db.flush()
    quote = Quote(quote_number="A-N2-1", project_id=projekt.id, title="Dachsanierung", vat_rate=Decimal("19"))
    db.add(quote); db.flush()
    db.add(QuoteItem(quote_id=quote.id, position_number="1", short_text="Eindecken", quantity=Decimal("10"), unit="m2",
                     unit_price=Decimal("500")))
    hv = Contact(kind="firma", company_name="Hausverwaltung Klicktest", email="hv@klicktest.example")
    alt = Contact(kind="firma", company_name="Hausverwaltung Alt", email="alt@klicktest.example")
    db.add_all([hv, alt])
    db.commit()
    add_participant(db, projekt, hv, role="hausverwaltung", authorized_recipient=True)
    add_participant(db, projekt, alt, role="hausverwaltung", authorized_recipient=True)
    alt.archived = True  # seit 1.11.58: archiviert -- zählt nicht als empfangsbevollmächtigt
    db.commit()
    order = create_order_from_quote(db, quote.id, order_date=date(2026, 9, 1), execution_start=None, execution_end=None,
                                    caseworker_employee_id=None, project_manager_employee_id=None, payment_terms=None, remarks=None)
    mahnungen = {}
    for name in ("a", "b", "c"):
        invoice = create_abschlag_pauschal(db, load_order(db, order.id), lump_sum_net=Decimal("1000"))
        update_invoice_header(db, invoice, service_period_start=date(2026, 9, 1), service_period_end=date(2026, 9, 30))
        invoice = finalize_and_send_invoice(db, invoice)
        invoice.due_date = heute - timedelta(days=10)
        db.commit()
        mahnung = finalize_and_send_reminder(db, create_reminder(db, invoice))
        mahnungen[name] = {"rechnung": invoice.id, "mahnung": mahnung.id, "nr": mahnung.reminder_number}
    return {"smtp_port": smtp_port, "m": mahnungen, "heute_de": heute.strftime("%d.%m.%Y"), "cookies": {"buero": k.cookies(buero)}}


MAHNWESEN_READY = "document.getElementById('metrics').innerHTML.length>0&&document.getElementById('allRows').innerHTML.length>0"
INVOICE_READY = "invoice&&document.getElementById('reminderStatusInfo').textContent.length>0&&document.getElementById('reminderList').innerHTML.length>0"
RUECKFRAGE = ("Unter An steht keine Adresse, die als Zugang zählt (E-Mail des Kunden: kunde@klicktest.example; E-Mail 2 des Kunden: "
              "zweite@klicktest.example; Hausverwaltung Klicktest (Hausverwaltung), empfangsbevollmächtigt: hv@klicktest.example). Dann gilt die "
              "Mahnung erst als hinausgegangen, wenn der Empfang bestätigt ist – bis dahin ist die Mahnstufe nicht erreicht. Trotzdem senden?")


async def pruefen(tab, seed, p):
    server = _smtp_starten(seed["smtp_port"])
    try:
        await _pruefen(tab, seed, p)
    finally:
        server.shutdown()


def _klick(m, an, antwort):
    return (f"window.__antwort={'true' if antwort else 'false'};document.getElementById('reminderEmailInput{m}').value={an!r};"
            f"document.querySelector('button[onclick^=\"sendReminderEmail({m},\"]').click()")


async def _zeile(tab, m):
    """Text der Zeile der Mahnung in „Alle Mahnungen“."""
    return await tab.js(f"document.getElementById('reminderEmailInput{m}')?.closest('tr')?.textContent||''") or ""


async def _ohne_rueckfrage_hinaus(tab, p, m, an, was, empfaenger):
    await tab.oeffnen("/mahnwesen", MAHNWESEN_READY + f"&&document.getElementById('reminderEmailInput{m}')")
    await tab.warte_auf_neu_geladene_liste(_klick(m, an, False), "#allRows")
    await tab.warten(f"allReminders.some(r=>r.id==={m}&&r.reached_on)")
    p.pruefe(f"{was}: keine Rückfrage", await tab.js("window.__confirms.length"), 0)
    p.pruefe(f"{was}: Mail hinaus", [x["rcpts"] for x in POSTFACH][-1:], [[empfaenger]])
    zeile = await _zeile(tab, m)
    p.pruefe(f"{was}: hinausgegangen, ohne Hinweis", ["Hinausgegangen" in zeile, "zählt erst" in zeile], [True, False])


async def _pruefen(tab, seed, p):
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source=CONFIRM)
    await tab.fenster(1400, 1000)
    await tab.anmelden(seed["cookies"]["buero"])
    a, b, c = seed["m"]["a"], seed["m"]["b"], seed["m"]["c"]
    m = a["mahnung"]

    # --- A: andere Adresse -- Rückfrage mit den Adressen, die zählen; Nein -> nichts
    await tab.oeffnen("/mahnwesen", MAHNWESEN_READY + f"&&document.getElementById('reminderEmailInput{m}')")
    p.pruefe("An vorbelegt mit der Adresse des Kunden", await tab.js(f"document.getElementById('reminderEmailInput{m}').value"),
             "kunde@klicktest.example")
    await tab.js(_klick(m, "buchhaltung@andere.example", False) + "; true")
    await tab.warten("window.__confirms.length===1")
    p.pruefe("Rückfrage: nennt E-Mail, E-Mail 2 und die Hausverwaltung", await tab.js("window.__confirms[0]"), RUECKFRAGE)
    await tab.warte_auf_ruhe()
    p.pruefe("Nein: keine Mail", len(POSTFACH), 0)
    p.pruefe("Nein: kein Eintrag im Versandprotokoll", await tab.js(
        f"fetch('/api/email-dispatches?document_type=mahnung&document_id={m}').then(r=>r.json()).then(d=>d.items.length)"), 0)

    # --- Ja -> Mail an die andere Adresse, zählt erst mit „Empfang bestätigt“
    await tab.warte_auf_neu_geladene_liste(_klick(m, "buchhaltung@andere.example", True), "#allRows")
    await tab.warten(f"allReminders.some(r=>r.id==={m}&&r.email_sent_at)")
    p.pruefe("Ja: eine Mail an die andere Adresse", [x["rcpts"] for x in POSTFACH], [["buchhaltung@andere.example"]])
    p.pruefe("API: nicht hinausgegangen, an andere Adresse", await tab.js(
        f"(()=>{{const r=allReminders.find(r=>r.id==={m});return [r.reached_on,r.an_andere_adresse]}})()"), [None, True])
    zeile = await _zeile(tab, m)
    p.pruefe("Status: nur an eine andere Adresse", "nur an eine andere Adresse – noch nicht hinaus" in zeile, True)
    p.pruefe("E-Mail-Spalte: zählt erst mit „Empfang bestätigt“",
             "nicht an eine Adresse des Kunden – zählt erst mit „Empfang bestätigt“" in zeile, True)
    weitere = await tab.js("document.getElementById('attentionRows').textContent") or ""
    p.pruefe("Weitere überfällige: Grund und Weg", f"{a['nr']} ging per E-Mail nur an eine andere Adresse – das zählt erst mit „Empfang "
             "bestätigt“ als hinausgegangen. Bitte an eine Adresse des Kunden oder eines Empfangsbevollmächtigten senden, die Zustellung "
             "nachtragen oder im Verlauf den Empfang bestätigen." in weitere, True)
    await tab.js(f"toggleReminderHistory({m})")
    await tab.warten(f"document.querySelector('#dh{m} [data-nicht-an-kunden]')")
    p.pruefe("Versandverlauf: Hinweis", await tab.js(f"document.querySelector('#dh{m} [data-nicht-an-kunden]').textContent"),
             "Nicht an eine Adresse des Kunden (E-Mail, E-Mail 2) oder eines Empfangsbevollmächtigten – zählt erst mit „Empfang bestätigt“ "
             "als Zugang.")
    await tab.js(f"document.getElementById('dh{m}').scrollIntoView({{block:'center'}})")
    await tab.bild("andere_adresse_mahnwesen")
    p.pruefe("Mahnwesen: JS-Fehler", tab.fehler, [])

    # --- Rechnung A
    await tab.oeffnen(f"/invoices/{a['rechnung']}", INVOICE_READY)
    p.pruefe("Rechnung: Hinweis an der Mahnung", await tab.js(f"document.querySelector('[data-mahnung=\"{m}\"] [data-andere-adresse]')?.textContent"),
             "Per E-Mail nur an eine andere Adresse versendet – das zählt erst ab „Empfang bestätigt“. Die Stufe gilt als erreicht, wenn die Mahnung "
             "an eine Adresse des Kunden (E-Mail, E-Mail 2) oder eines Empfangsbevollmächtigten geht, die Zustellung nachgetragen oder der "
             "Empfang bestätigt ist.")
    info = await tab.js("document.getElementById('reminderStatusInfo').textContent") or ""
    p.pruefe("Rechnung: Status nennt den Grund", [info.startswith("Bisher keine Mahnung hinausgegangen."),
             "ging per E-Mail nur an eine andere Adresse – das zählt erst ab „Empfang bestätigt“ als hinausgegangen." in info], [True, True])
    await tab.js("document.getElementById('reminderList').scrollIntoView({block:'center'})")
    await tab.bild("andere_adresse_rechnung")
    p.pruefe("Rechnung: JS-Fehler", tab.fehler, [])

    # --- A: „Empfang bestätigt“ im Versandverlauf -> hinausgegangen, Verlauf bleibt offen
    await tab.oeffnen("/mahnwesen", MAHNWESEN_READY + f"&&document.getElementById('reminderEmailInput{m}')")
    await tab.js(f"toggleReminderHistory({m})")
    await tab.warten(f"document.querySelector('#dh{m} [data-klick=\"versandergebnis\"][data-art=\"empfangen\"]')")
    await tab.js(f"document.querySelector('#dh{m} [data-klick=\"versandergebnis\"][data-art=\"empfangen\"]').click(); true")
    await tab.warten(f"document.querySelector('#dh{m} [data-klick=\"versandergebnis-speichern\"]')?.offsetParent!==null")
    await tab.warte_auf_neu_geladene_liste(f"document.querySelector('#dh{m} [data-klick=\"versandergebnis-speichern\"]').click()", "#allRows")
    await tab.warten(f"allReminders.some(r=>r.id==={m}&&r.reached_on)&&document.querySelector('#dh{m} [data-zugang-bestaetigt]')")
    p.pruefe("Empfang bestätigt: hinausgegangen am Tag der Bestätigung", await tab.js(
        f"(()=>{{const r=allReminders.find(r=>r.id==={m});return [r.reached_on!==null,r.an_andere_adresse]}})()"), [True, False])
    zeile = await _zeile(tab, m)
    p.pruefe("Empfang bestätigt: Status hinausgegangen", ["Hinausgegangen" in zeile, "nur an eine andere Adresse" in zeile], [True, False])
    p.pruefe("Empfang bestätigt: Verlauf bleibt offen", await tab.js(f"document.getElementById('dhRow{m}').style.display"), "")
    p.pruefe("Empfang bestätigt: Versandverlauf", await tab.js(f"document.querySelector('#dh{m} [data-zugang-bestaetigt]').textContent"),
             f"Nicht an eine Adresse des Kunden oder eines Empfangsbevollmächtigten – Zugang ab dem bestätigten Empfang ({seed['heute_de']}).")
    await tab.js(f"document.getElementById('dh{m}').scrollIntoView({{block:'center'}})")
    await tab.bild("empfang_bestaetigt_mahnwesen")

    # --- B: E-Mail 2 (andere Schreibweise, mit Namen) -- keine Rückfrage, zählt
    await _ohne_rueckfrage_hinaus(tab, p, b["mahnung"], "Zwei <ZWEITE@klicktest.example>", "E-Mail 2", "ZWEITE@klicktest.example")

    # --- C: die Hausverwaltung (empfangsbevollmächtigt) -- keine Rückfrage, zählt, Vollmacht im Verlauf
    mc = c["mahnung"]
    await _ohne_rueckfrage_hinaus(tab, p, mc, "hv@klicktest.example", "Empfangsbevollmächtigte", "hv@klicktest.example")
    await tab.js(f"toggleReminderHistory({mc})")
    await tab.warten(f"document.querySelector('#dh{mc} .dh-row')")
    verlauf = await tab.js(f"document.getElementById('dh{mc}').textContent") or ""
    p.pruefe("Hausverwaltung: Versandverlauf nennt die Empfangsvollmacht, kein Hinweis",
             ["Empfangsbevollmächtigt: Hausverwaltung Klicktest (Hausverwaltung) – Keine Vollmacht hinterlegt." in verlauf,
              await tab.js(f"document.querySelectorAll('#dh{mc} [data-nicht-an-kunden]').length")], [True, 0])
    await tab.js(f"document.getElementById('dh{mc}-toggle').click(); true")
    await tab.warten(f"document.querySelectorAll('#dh{mc}-form .dh-check').length===3")
    empfaenger = await tab.js(f"[...document.querySelectorAll('#dh{mc}-form .dh-check')].map(l=>l.textContent)") or []
    p.pruefe("Zustellung nachtragen: die archivierte Hausverwaltung zählt nicht (seit 1.11.58)",
             [any("Hausverwaltung Alt" in z and "archiviert – zählt nicht als empfangsbevollmächtigt" in z for z in empfaenger),
              any("Hausverwaltung Klicktest" in z and "empfangsbevollmächtigt – keine Vollmacht hinterlegt" in z for z in empfaenger)], [True, True])
    await tab.js(f"document.getElementById('dh{mc}').scrollIntoView({{block:'center'}})")
    await tab.bild("hausverwaltung_mahnwesen")
    await tab.oeffnen(f"/invoices/{c['rechnung']}", INVOICE_READY)
    p.pruefe("Rechnung C: Stufe 1 erreicht", (await tab.js("document.getElementById('reminderStatusInfo').textContent") or "").startswith(
        "Erreicht: Stufe 1"), True)
    p.pruefe("Rechnung C: kein Hinweis", await tab.js("document.querySelectorAll('[data-andere-adresse]').length"), 0)
    p.pruefe("JS-Fehler nach dem Senden", tab.fehler, [])

    # --- 412 px dunkel
    await tab.fenster(412, 900, mobil=True)
    await tab.oeffnen("/mahnwesen", MAHNWESEN_READY)
    await tab.js("document.documentElement.setAttribute('data-theme','dark'); true")
    p.pruefe("412 px: nichts ragt über den Bildschirm", await tab.ueberlauf(), [])
    await tab.bild("mahnwesen_412_dunkel")
    p.pruefe("JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    sys.exit(klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr="10:00"))
