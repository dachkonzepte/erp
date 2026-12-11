"""Klicktest: Versandverlauf mit langer Adresse (1.11.99, Arbeitsliste Nr. 1 „N3 Versandverlauf rollt seitlich“, Nebenbefund 1.11.57).

Befüllt: eine festgeschriebene Abschlagsrechnung und im Versandprotokoll zwei gesendete Einträge -- einer an eine lange Adresse ohne Umbruchstelle
(70 Zeichen), einer mit zwei langen Adressen unter An und CC.

    1440 × 1000   Rechnungsseite: die rechte Spalte (aside.sticky, 390 px) rollt nicht seitlich, jedes Kennzeichen „Gesendet“ steht ganz in der
                  Spalte, die lange Adresse bricht um (ihre Zeile ist höher als eine Textzeile), hell und dunkel.
    412 px        nichts ragt über den Bildschirm, das Kennzeichen steht ganz in der Karte.

Bis 1.11.98 bestimmte die Adresse die Breite der Zeile: die Spalte rollte seitlich, „Gesendet“ war angeschnitten.

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_versandverlauf_breite.py [--app-port N] [--cdp-port N]
        [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]

Optionen, Ablauf, Rückgabecode und Regeln (isolierte Wegwerf-Datenbank, Prozesse nur über die eigene PID beenden): siehe
scripts/cdp_klicktest.py. Feste Uhr 10:00.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import klicktest_main  # noqa: E402

LANG = "buchhaltung.rechnungseingang.zentralverwaltung@hausverwaltung-beispielstadt.example"
LANG_2 = "kopie.an.die.objektbetreuung.und.technik@grundbesitzgesellschaft-beispiel.example"


def befuellen(db, k):
    import uuid
    from datetime import date, datetime
    from decimal import Decimal

    from app.invoices import create_abschlag_pauschal, finalize_and_send_invoice, update_invoice_header
    from app.models import AppUser, Customer, EmailDispatch, Employee, Project, Quote, QuoteItem
    from app.orders import create_order_from_quote, load_order
    from app.project_pipeline_columns import default_pipeline_column_id

    bea = Employee(employee_number="E-1", first_name="Bea", last_name="Büro", employee_group="angestellt", active=True,
                   hourly_wage=Decimal("22.00"))
    db.add(bea); db.flush()
    buero = AppUser(username="buero", display_name="Bea Büro", role="buero_finanzen", employee_id=bea.id, password_hash=k.passwort())
    kunde = Customer(name="Klicktest Kunde", last_name="Kunde", street="Dachweg 1", postal_code="52531", city="Uebach",
                     email="kunde@klicktest.example")
    db.add_all([buero, kunde]); db.flush()
    projekt = Project(project_number="P-N3-1", name="Dach N3", customer_id=kunde.id, status="angebot",
                      pipeline_column_id=default_pipeline_column_id(db))
    db.add(projekt); db.flush()
    quote = Quote(quote_number="A-N3-1", project_id=projekt.id, title="Dachsanierung", vat_rate=Decimal("19"))
    db.add(quote); db.flush()
    db.add(QuoteItem(quote_id=quote.id, position_number="1", short_text="Eindecken", quantity=Decimal("10"), unit="m2",
                     unit_price=Decimal("500")))
    db.commit()
    order = create_order_from_quote(db, quote.id, order_date=date(2026, 9, 1), execution_start=None, execution_end=None,
                                    caseworker_employee_id=None, project_manager_employee_id=None, payment_terms=None, remarks=None)
    invoice = create_abschlag_pauschal(db, load_order(db, order.id), lump_sum_net=Decimal("1000"))
    update_invoice_header(db, invoice, service_period_start=date(2026, 9, 1), service_period_end=date(2026, 9, 30))
    invoice = finalize_and_send_invoice(db, invoice)
    for an, cc, minute in ((LANG, None, 10), (LANG, LANG_2, 20)):
        db.add(EmailDispatch(dispatch_key=str(uuid.uuid4()), message_ref=str(uuid.uuid4()), status="gesendet", channel="smtp",
                             document_type="rechnung", document_id=invoice.id, document_number=invoice.invoice_number, to_recipients=an,
                             cc_recipients=cc, subject=f"Rechnung {invoice.invoice_number}", created_at=datetime(2026, 9, 30, 8, minute),
                             finished_at=datetime(2026, 9, 30, 8, minute), created_by_name="Bea Büro"))
    db.commit()
    return {"rechnung": invoice.id, "cookies": {"buero": k.cookies(buero)}}


READY = "invoice&&document.querySelectorAll('#invoiceDispatchHistory .dh-row').length===2"

# Je Zeile: steht das Kennzeichen ganz im Rahmen (Spalte bzw. Karte)? Dazu die Höhe der Zeile mit der Adresse und die Höhe einer Textzeile.
MESSEN = """((rahmen)=>{const r=document.querySelector(rahmen).getBoundingClientRect();
return [...document.querySelectorAll('#invoiceDispatchHistory .dh-row')].map(z=>{const p=z.querySelector('.dh-pill').getBoundingClientRect();
const mitte=z.children[1];const lh=parseFloat(getComputedStyle(mitte).lineHeight)||16;
return {pill_drin:p.left>=r.left-0.5&&p.right<=r.right+0.5,pill_text:z.querySelector('.dh-pill').textContent,umgebrochen:mitte.getBoundingClientRect().height>lh*4}})})"""


async def pruefen(tab, seed, p):
    await tab.fenster(1440, 1000)
    await tab.anmelden(seed["cookies"]["buero"])
    rid = seed["rechnung"]
    for thema in ("light", "dark"):
        await tab.oeffnen(f"/invoices/{rid}", READY)
        await tab.js(f"document.documentElement.setAttribute('data-theme','{thema}'); true")
        await tab.warte_auf_ruhe()
        p.pruefe(f"1440 {thema}: die rechte Spalte rollt nicht seitlich",
                 await tab.js("(()=>{const s=document.querySelector('aside.sticky');return s.scrollWidth<=s.clientWidth})()"), True)
        zeilen = await tab.js(f"({MESSEN})('aside.sticky')")
        p.pruefe(f"1440 {thema}: „Gesendet“ ganz in der Spalte", [(z["pill_text"], z["pill_drin"]) for z in zeilen],
                 [("Gesendet", True), ("Gesendet", True)])
        p.pruefe(f"1440 {thema}: die lange Adresse bricht um", [z["umgebrochen"] for z in zeilen], [True, True])
        p.pruefe(f"1440 {thema}: die Adresse steht vollständig da", await tab.js(
            f"document.getElementById('invoiceDispatchHistory').textContent.includes({LANG!r})"), True)
        await tab.js("document.getElementById('invoiceDispatchHistory').scrollIntoView({block:'center'})")
        await tab.bild(f"versandverlauf_1440_{thema}")
    p.pruefe("1440: JS-Fehler", tab.fehler, [])

    await tab.fenster(412, 900, mobil=True)
    await tab.oeffnen(f"/invoices/{rid}", READY)
    await tab.warte_auf_ruhe()
    p.pruefe("412: nichts ragt über den Bildschirm", await tab.ueberlauf(), [])
    zeilen = await tab.js(f"({MESSEN})('#invoiceDispatchHistory')")
    p.pruefe("412: „Gesendet“ ganz in der Karte", [z["pill_drin"] for z in zeilen], [True, True])
    await tab.js("document.getElementById('invoiceDispatchHistory').scrollIntoView({block:'center'})")
    await tab.bild("versandverlauf_412")
    p.pruefe("412: JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    sys.exit(klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr="10:00"))
