"""Klicktest: Zugang einer Rechnung per E-Mail (1.11.57, Entscheidung 30.11.2026 -- dieselbe Regel wie die Mahnung seit 1.11.56,
docs/archiv/zahlungen.md, „Umsetzung 1.11.57“).

Befüllt: ein Kunde mit E-Mail kunde@klicktest.example und E-Mail 2 zweite@klicktest.example, am Projekt die Hausverwaltung Klicktest
(empfangsbevollmächtigt, hv@klicktest.example, ohne hinterlegte Vollmacht); drei festgeschriebene Abschlagsrechnungen A, B, C, noch nie versendet; SMTP an
einen Empfänger im Skript (es verlässt keine Mail den Rechner, Handler aus scripts/klicktest_versandprotokoll.py).

    Rechnung A      An auf eine andere Adresse -> Rückfrage nennt die drei Adressen, die zählen; Nein -> keine Mail, kein Eintrag. Ja -> Mail an die andere
                    Adresse; Hinweis „Per E-Mail nur an eine andere Adresse versendet …“, Versandverlauf „… zählt erst mit „Empfang bestätigt“ als Zugang.“
                    „Empfang bestätigt“ im Versandverlauf -> die Seite lädt neu: kein Hinweis mehr, „Zugang ab dem bestätigten Empfang (Datum)“.
    Rechnung B      An = „Zwei <ZWEITE@…>“ (E-Mail 2 in anderer Schreibweise mit Namen) -> keine Rückfrage, zugegangen, kein Hinweis.
    Rechnung C      An = die Hausverwaltung -> keine Rückfrage, zugegangen; Versandverlauf nennt sie als empfangsbevollmächtigt.
    412 px dunkel   Rechnungsseite ohne waagrechten Überlauf.

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_rechnung_an_kunden.py [--app-port N] [--cdp-port N]
        [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]

Optionen, Ablauf, Rückgabecode und Regeln (isolierte Wegwerf-Datenbank, Prozesse nur über die eigene PID beenden): siehe
scripts/cdp_klicktest.py. Feste Uhr 10:00.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import _freier_port, klicktest_main  # noqa: E402
from klicktest_versandprotokoll import POSTFACH, _smtp_starten  # noqa: E402

CONFIRM = ("window.__confirms=[];window.confirm=m=>{window.__confirms.push(String(m));return window.__antwort!==false};"
           "window.alert=m=>console.error('alert(): '+m)")


def befuellen(db, k):
    from datetime import date
    from decimal import Decimal

    from app.berlin_time import berlin_today
    from app.email_sending import update_smtp_settings
    from app.invoices import create_abschlag_pauschal, finalize_and_send_invoice, update_invoice_header
    from app.models import AppUser, Contact, Customer, Employee, Project, Quote, QuoteItem
    from app.orders import create_order_from_quote, load_order
    from app.project_participants import add_participant
    from app.project_pipeline_columns import default_pipeline_column_id

    smtp_port = _freier_port()
    update_smtp_settings(db, host="127.0.0.1", port=smtp_port, username="buero", encryption="none",
                         sender_email="buero@klicktest.example", sender_name="Klicktest GmbH", password="pw")
    bea = Employee(employee_number="E-1", first_name="Bea", last_name="Büro", employee_group="angestellt", active=True,
                   hourly_wage=Decimal("22.00"))
    db.add(bea); db.flush()
    buero = AppUser(username="buero", display_name="Bea Büro", role="buero_finanzen", employee_id=bea.id, password_hash=k.passwort())
    kunde = Customer(name="Klicktest Kunde", last_name="Kunde", street="Dachweg 1", postal_code="52531", city="Uebach",
                     email="kunde@klicktest.example", email_2="zweite@klicktest.example")
    db.add_all([buero, kunde]); db.flush()
    projekt = Project(project_number="P-N4-1", name="Dach N4", customer_id=kunde.id, status="angebot",
                      pipeline_column_id=default_pipeline_column_id(db))
    db.add(projekt); db.flush()
    quote = Quote(quote_number="A-N4-1", project_id=projekt.id, title="Dachsanierung", vat_rate=Decimal("19"))
    db.add(quote); db.flush()
    db.add(QuoteItem(quote_id=quote.id, position_number="1", short_text="Eindecken", quantity=Decimal("10"), unit="m2",
                     unit_price=Decimal("500")))
    hv = Contact(kind="firma", company_name="Hausverwaltung Klicktest", email="hv@klicktest.example")
    db.add(hv)
    db.commit()
    add_participant(db, projekt, hv, role="hausverwaltung", authorized_recipient=True)
    order = create_order_from_quote(db, quote.id, order_date=date(2026, 9, 1), execution_start=None, execution_end=None,
                                    caseworker_employee_id=None, project_manager_employee_id=None, payment_terms=None, remarks=None)
    rechnungen = {}
    for name in ("a", "b", "c"):
        invoice = create_abschlag_pauschal(db, load_order(db, order.id), lump_sum_net=Decimal("1000"))
        update_invoice_header(db, invoice, service_period_start=date(2026, 9, 1), service_period_end=date(2026, 9, 30))
        rechnungen[name] = finalize_and_send_invoice(db, invoice).id
    return {"smtp_port": smtp_port, "r": rechnungen, "heute_de": berlin_today().strftime("%d.%m.%Y"), "cookies": {"buero": k.cookies(buero)}}


READY = ("invoice&&document.getElementById('invoiceEmailInput')&&document.getElementById('reminderStatusInfo').textContent.length>0"
         "&&document.querySelector('#invoiceDispatchHistory .dh-head')")
RUECKFRAGE = ("Unter An steht keine Adresse, die als Zugang zählt (E-Mail des Kunden: kunde@klicktest.example; E-Mail 2 des Kunden: "
              "zweite@klicktest.example; Hausverwaltung Klicktest (Hausverwaltung), empfangsbevollmächtigt: hv@klicktest.example). Dann gilt die "
              "Rechnung erst als zugegangen, wenn der Empfang bestätigt ist – bis dahin zählt sie nicht für den Verzugsbeginn und das Kundenportal. "
              "Trotzdem senden?")
HINWEIS = ("Per E-Mail nur an eine andere Adresse versendet – das zählt erst ab „Empfang bestätigt“ als Zugang beim Kunden (Verzugsbeginn, "
           "Kundenportal). Bitte an eine Adresse des Kunden (E-Mail, E-Mail 2) oder eines Empfangsbevollmächtigten senden, die Zustellung nachtragen "
           "oder im Versandverlauf den Empfang bestätigen.")


async def pruefen(tab, seed, p):
    server = _smtp_starten(seed["smtp_port"])
    try:
        await _pruefen(tab, seed, p)
    finally:
        server.shutdown()


def _klick(an, antwort):
    return (f"window.__antwort={'true' if antwort else 'false'};document.getElementById('invoiceEmailInput').value={an!r};"
            "document.querySelector('button[onclick^=\"sendInvoiceEmail\"]').click()")


async def _ohne_rueckfrage(tab, p, rid, an, was, empfaenger):
    await tab.oeffnen(f"/invoices/{rid}", READY)
    await tab.js(_klick(an, False) + "; true")
    await tab.warten("document.getElementById('statusActionMsg')?.textContent==='Per E-Mail versendet.'&&invoice.reached_on")
    p.pruefe(f"{was}: keine Rückfrage", await tab.js("window.__confirms.length"), 0)
    p.pruefe(f"{was}: Mail hinaus", [x["rcpts"] for x in POSTFACH][-1:], [[empfaenger]])
    p.pruefe(f"{was}: zugegangen, kein Hinweis", await tab.js(
        "[invoice.an_andere_adresse, document.querySelectorAll('[data-andere-adresse-rechnung]').length]"), [False, 0])


async def _pruefen(tab, seed, p):
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source=CONFIRM)
    await tab.fenster(1400, 1000)
    await tab.anmelden(seed["cookies"]["buero"])
    a, b, c = seed["r"]["a"], seed["r"]["b"], seed["r"]["c"]

    # --- A: andere Adresse -- Rückfrage, Nein -> nichts
    await tab.oeffnen(f"/invoices/{a}", READY)
    p.pruefe("An vorbelegt mit der Adresse des Kunden", await tab.js("document.getElementById('invoiceEmailInput').value"), "kunde@klicktest.example")
    await tab.js(_klick("buchhaltung@andere.example", False) + "; true")
    await tab.warten("window.__confirms.length===1")
    p.pruefe("Rückfrage: nennt E-Mail, E-Mail 2 und die Hausverwaltung", await tab.js("window.__confirms[0]"), RUECKFRAGE)
    await tab.warte_auf_ruhe()
    p.pruefe("Nein: keine Mail", len(POSTFACH), 0)
    p.pruefe("Nein: kein Eintrag im Versandprotokoll", await tab.js(
        f"fetch('/api/email-dispatches?document_type=rechnung&document_id={a}').then(r=>r.json()).then(d=>d.items.length)"), 0)

    # --- Ja -> Mail an die andere Adresse, zählt erst mit „Empfang bestätigt“
    await tab.js(_klick("buchhaltung@andere.example", True) + "; true")
    await tab.warten("document.getElementById('statusActionMsg')?.textContent==='Per E-Mail versendet.'&&invoice.an_andere_adresse"
                     "&&document.querySelector('#invoiceDispatchHistory [data-nicht-an-kunden]')")
    p.pruefe("Ja: eine Mail an die andere Adresse", [x["rcpts"] for x in POSTFACH], [["buchhaltung@andere.example"]])
    p.pruefe("API: nicht zugegangen, an andere Adresse", await tab.js("[invoice.reached_on, invoice.an_andere_adresse]"), [None, True])
    p.pruefe("Hinweis auf der Rechnungsseite", await tab.js("document.querySelector('[data-andere-adresse-rechnung]')?.textContent"), HINWEIS)
    p.pruefe("Versandverlauf: Hinweis", await tab.js("document.querySelector('#invoiceDispatchHistory [data-nicht-an-kunden]').textContent"),
             "Nicht an eine Adresse des Kunden (E-Mail, E-Mail 2) oder eines Empfangsbevollmächtigten – zählt erst mit „Empfang bestätigt“ "
             "als Zugang.")
    await tab.js("document.getElementById('invoiceDispatchHistory').scrollIntoView({block:'center'})")
    await tab.bild("andere_adresse_rechnung")
    p.pruefe("Andere Adresse: JS-Fehler", tab.fehler, [])

    # --- A: „Empfang bestätigt“ -> die Seite lädt neu, Hinweis weg
    knopf = "#invoiceDispatchHistory [data-klick=\"versandergebnis\"][data-art=\"empfangen\"]"
    speichern = "#invoiceDispatchHistory [data-klick=\"versandergebnis-speichern\"]"
    await tab.js(f"document.querySelector('{knopf}').click(); true")
    await tab.warten(f"document.querySelector('{speichern}')?.offsetParent!==null")
    await tab.js(f"document.querySelector('{speichern}').click(); true")
    await tab.warten("invoice.reached_on&&document.querySelector('#invoiceDispatchHistory [data-zugang-bestaetigt]')")
    p.pruefe("Empfang bestätigt: zugegangen, kein Hinweis", await tab.js(
        "[invoice.an_andere_adresse, document.querySelectorAll('[data-andere-adresse-rechnung]').length]"), [False, 0])
    p.pruefe("Empfang bestätigt: Versandverlauf", await tab.js("document.querySelector('#invoiceDispatchHistory [data-zugang-bestaetigt]').textContent"),
             f"Nicht an eine Adresse des Kunden oder eines Empfangsbevollmächtigten – Zugang ab dem bestätigten Empfang ({seed['heute_de']}).")
    await tab.js("document.getElementById('invoiceDispatchHistory').scrollIntoView({block:'center'})")
    await tab.bild("empfang_bestaetigt_rechnung")

    # --- B: E-Mail 2, C: Hausverwaltung
    await _ohne_rueckfrage(tab, p, b, "Zwei <ZWEITE@klicktest.example>", "E-Mail 2", "ZWEITE@klicktest.example")
    await _ohne_rueckfrage(tab, p, c, "hv@klicktest.example", "Empfangsbevollmächtigte", "hv@klicktest.example")
    await tab.warten("document.querySelector('#invoiceDispatchHistory .dh-row')")
    verlauf = await tab.js("document.getElementById('invoiceDispatchHistory').textContent") or ""
    p.pruefe("Hausverwaltung: Versandverlauf nennt die Empfangsvollmacht, kein Hinweis",
             ["Empfangsbevollmächtigt: Hausverwaltung Klicktest (Hausverwaltung) – Keine Vollmacht hinterlegt." in verlauf,
              await tab.js("document.querySelectorAll('#invoiceDispatchHistory [data-nicht-an-kunden]').length")], [True, 0])
    await tab.js("document.getElementById('invoiceDispatchHistory').scrollIntoView({block:'center'})")
    await tab.bild("hausverwaltung_rechnung")
    p.pruefe("JS-Fehler nach dem Senden", tab.fehler, [])

    # --- 412 px dunkel
    await tab.fenster(412, 900, mobil=True)
    await tab.oeffnen(f"/invoices/{a}", READY)
    await tab.js("document.documentElement.setAttribute('data-theme','dark'); true")
    p.pruefe("412 px: nichts ragt über den Bildschirm", await tab.ueberlauf(), [])
    await tab.bild("rechnung_412_dunkel")
    p.pruefe("JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    sys.exit(klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr="10:00"))
