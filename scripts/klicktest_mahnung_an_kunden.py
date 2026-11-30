"""Klicktest: Mahnung per E-Mail nur an die Adresse des Kunden (1.11.55, Nebenbefund N2, docs/archiv/zahlungen.md).

Befüllt: ein Kunde mit E-Mail kunde@klicktest.example, eine überfällige Rechnung, ihre 1. Mahnung festgeschrieben, nie hinausgegangen;
SMTP an einen Empfänger im Skript (es verlässt keine Mail den Rechner, Handler aus scripts/klicktest_versandprotokoll.py).

    Mahnwesen       An auf eine andere Adresse -> Rückfrage „Die Adresse des Kunden (…) steht nicht unter An …“; Nein -> keine Mail,
                    kein Eintrag. Ja -> Mail an die andere Adresse; danach Status „nur an eine andere Adresse – noch nicht hinaus“, unter
                    „versendet … an …“ der Hinweis „nicht an die Adresse des Kunden – zählt nicht“, in „Weitere überfällige“ der Text
                    „ging per E-Mail nur an eine andere Adresse …“; Versandverlauf: „Nicht an die Adresse des Kunden …“.
    Rechnungsseite  an der Mahnung der Hinweis, im Status „ging per E-Mail nur an eine andere Adresse“, „Bisher keine Mahnung hinausgegangen“.
    Mahnwesen       An = die Adresse des Kunden in anderer Schreibweise mit Namen („Kunde <KUNDE@…>“) -> keine Rückfrage, Mail
                    hinaus, Status „Hinausgegangen“; Rechnungsseite „Erreicht: Stufe 1“.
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
    from app.models import AppUser, Customer, Employee, Project, Quote, QuoteItem
    from app.orders import create_order_from_quote, load_order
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
                     email="kunde@klicktest.example")
    db.add_all([buero, kunde]); db.flush()
    projekt = Project(project_number="P-N2-1", name="Dach N2", customer_id=kunde.id, status="angebot",
                      pipeline_column_id=default_pipeline_column_id(db))
    db.add(projekt); db.flush()
    quote = Quote(quote_number="A-N2-1", project_id=projekt.id, title="Dachsanierung", vat_rate=Decimal("19"))
    db.add(quote); db.flush()
    db.add(QuoteItem(quote_id=quote.id, position_number="1", short_text="Eindecken", quantity=Decimal("10"), unit="m2",
                     unit_price=Decimal("50")))
    db.commit()
    order = create_order_from_quote(db, quote.id, order_date=date(2026, 9, 1), execution_start=None, execution_end=None,
                                    caseworker_employee_id=None, project_manager_employee_id=None, payment_terms=None, remarks=None)
    invoice = create_abschlag_pauschal(db, load_order(db, order.id), lump_sum_net=Decimal("1000"))
    update_invoice_header(db, invoice, service_period_start=date(2026, 9, 1), service_period_end=date(2026, 9, 30))
    invoice = finalize_and_send_invoice(db, invoice)
    invoice.due_date = heute - timedelta(days=10)
    db.commit()
    mahnung = finalize_and_send_reminder(db, create_reminder(db, invoice))
    return {"smtp_port": smtp_port, "rechnung": invoice.id, "mahnung": mahnung.id, "mahnung_nr": mahnung.reminder_number,
            "cookies": {"buero": k.cookies(buero)}}


MAHNWESEN_READY = "document.getElementById('metrics').innerHTML.length>0&&document.getElementById('allRows').innerHTML.length>0"
INVOICE_READY = "invoice&&document.getElementById('reminderStatusInfo').textContent.length>0&&document.getElementById('reminderList').innerHTML.length>0"


async def pruefen(tab, seed, p):
    server = _smtp_starten(seed["smtp_port"])
    try:
        await _pruefen(tab, seed, p)
    finally:
        server.shutdown()


async def _senden(tab, seed, an, antwort):
    m = seed["mahnung"]
    await tab.js(f"window.__antwort={'true' if antwort else 'false'};"
                 f"document.getElementById('reminderEmailInput{m}').value={an!r};"
                 f"document.querySelector('button[onclick^=\"sendReminderEmail({m},\"]').click(); true")


async def _zeile(tab, seed):
    """Text der Zeile der Mahnung in „Alle Mahnungen“."""
    return await tab.js(f"document.getElementById('reminderEmailInput{seed['mahnung']}')?.closest('tr')?.textContent||''") or ""


async def _pruefen(tab, seed, p):
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source=CONFIRM)
    await tab.fenster(1400, 1000)
    await tab.anmelden(seed["cookies"]["buero"])
    m = seed["mahnung"]

    # --- andere Adresse: Rückfrage, Nein -> nichts
    await tab.oeffnen("/mahnwesen", MAHNWESEN_READY + f"&&document.getElementById('reminderEmailInput{m}')")
    p.pruefe("An vorbelegt mit der Adresse des Kunden", await tab.js(f"document.getElementById('reminderEmailInput{m}').value"),
             "kunde@klicktest.example")
    await _senden(tab, seed, "buchhaltung@andere.example", antwort=False)
    await tab.warten("window.__confirms.length===1")
    p.pruefe("Rückfrage: nennt die Adresse des Kunden", await tab.js("window.__confirms[0]"),
             "Die Adresse des Kunden (kunde@klicktest.example) steht nicht unter An. Dann gilt die Mahnung nicht als hinausgegangen – "
             "die Mahnstufe ist nicht erreicht. Trotzdem senden?")
    await tab.warte_auf_ruhe()
    p.pruefe("Nein: keine Mail", len(POSTFACH), 0)
    p.pruefe("Nein: kein Eintrag im Versandprotokoll", await tab.js(
        f"fetch('/api/email-dispatches?document_type=mahnung&document_id={m}').then(r=>r.json()).then(d=>d.items.length)"), 0)

    # --- Ja -> Mail an die andere Adresse, zählt nicht
    await tab.warte_auf_neu_geladene_liste(
        f"window.__antwort=true;document.getElementById('reminderEmailInput{m}').value='buchhaltung@andere.example';"
        f"document.querySelector('button[onclick^=\"sendReminderEmail({m},\"]').click()", "#allRows")
    await tab.warten(f"allReminders.some(r=>r.id==={m}&&r.email_sent_at)")
    p.pruefe("Ja: eine Mail an die andere Adresse", [x["rcpts"] for x in POSTFACH], [["buchhaltung@andere.example"]])
    p.pruefe("API: nicht hinausgegangen, an andere Adresse", await tab.js(
        f"(()=>{{const r=allReminders.find(r=>r.id==={m});return [r.reached_on,r.an_andere_adresse]}})()"), [None, True])
    zeile = await _zeile(tab, seed)
    p.pruefe("Status: nur an eine andere Adresse", "nur an eine andere Adresse – noch nicht hinaus" in zeile, True)
    p.pruefe("E-Mail-Spalte: zählt nicht", "nicht an die Adresse des Kunden – zählt nicht" in zeile, True)
    weitere = await tab.js("document.getElementById('attentionRows').textContent") or ""
    p.pruefe("Weitere überfällige: Grund", f"{seed['mahnung_nr']} ging per E-Mail nur an eine andere Adresse als die des Kunden – das zählt "
             "nicht als hinausgegangen. Bitte an die Adresse des Kunden senden oder die Zustellung nachtragen." in weitere, True)
    await tab.js(f"toggleReminderHistory({m})")
    await tab.warten(f"document.querySelector('#dh{m} [data-nicht-an-kunden]')")
    p.pruefe("Versandverlauf: Hinweis", await tab.js(f"document.querySelector('#dh{m} [data-nicht-an-kunden]').textContent"),
             "Nicht an die Adresse des Kunden aus dem Kundenstamm – zählt nicht als Zugang.")
    await tab.js(f"document.getElementById('dh{m}').scrollIntoView({{block:'center'}})")
    await tab.bild("andere_adresse_mahnwesen")
    p.pruefe("Mahnwesen: JS-Fehler", tab.fehler, [])

    # --- Rechnungsseite
    await tab.oeffnen(f"/invoices/{seed['rechnung']}", INVOICE_READY)
    p.pruefe("Rechnung: Hinweis an der Mahnung", await tab.js(f"document.querySelector('[data-mahnung=\"{m}\"] [data-andere-adresse]')?.textContent"),
             "Per E-Mail nur an eine andere Adresse als die des Kunden versendet – das zählt nicht. Die Stufe gilt erst als erreicht, wenn die "
             "Mahnung an die Adresse des Kunden geht oder die Zustellung nachgetragen ist.")
    info = await tab.js("document.getElementById('reminderStatusInfo').textContent") or ""
    p.pruefe("Rechnung: Status nennt den Grund", [info.startswith("Bisher keine Mahnung hinausgegangen."),
             "ging per E-Mail nur an eine andere Adresse als die des Kunden – das zählt nicht als hinausgegangen." in info], [True, True])
    await tab.js("document.getElementById('reminderList').scrollIntoView({block:'center'})")
    await tab.bild("andere_adresse_rechnung")
    p.pruefe("Rechnung: JS-Fehler", tab.fehler, [])

    # --- Adresse des Kunden (andere Schreibweise, mit Namen): keine Rückfrage, zählt
    await tab.oeffnen("/mahnwesen", MAHNWESEN_READY + f"&&document.getElementById('reminderEmailInput{m}')")
    fragen = await tab.js("window.__confirms.length")
    await tab.warte_auf_neu_geladene_liste(
        f"window.__antwort=false;document.getElementById('reminderEmailInput{m}').value='Klicktest Kunde <KUNDE@klicktest.example>';"
        f"document.querySelector('button[onclick^=\"sendReminderEmail({m},\"]').click()", "#allRows")
    await tab.warten(f"allReminders.some(r=>r.id==={m}&&r.reached_on)")
    p.pruefe("Adresse des Kunden: keine Rückfrage", [fragen, await tab.js("window.__confirms.length")], [0, 0])
    p.pruefe("Adresse des Kunden: Mail hinaus", [x["rcpts"] for x in POSTFACH][-1:], [["KUNDE@klicktest.example"]])
    zeile = await _zeile(tab, seed)
    p.pruefe("Status: hinausgegangen, ohne Hinweis", ["Hinausgegangen" in zeile, "zählt nicht" in zeile], [True, False])
    await tab.oeffnen(f"/invoices/{seed['rechnung']}", INVOICE_READY)
    p.pruefe("Rechnung: Stufe 1 erreicht", (await tab.js("document.getElementById('reminderStatusInfo').textContent") or "").startswith(
        "Erreicht: Stufe 1"), True)
    p.pruefe("Rechnung: kein Hinweis mehr", await tab.js("document.querySelectorAll('[data-andere-adresse]').length"), 0)

    # --- 412 px dunkel
    await tab.fenster(412, 900, mobil=True)
    await tab.oeffnen("/mahnwesen", MAHNWESEN_READY)
    await tab.js("document.documentElement.setAttribute('data-theme','dark'); true")
    p.pruefe("412 px: nichts ragt über den Bildschirm", await tab.ueberlauf(), [])
    await tab.bild("mahnwesen_412_dunkel")
    p.pruefe("JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    sys.exit(klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr="10:00"))
