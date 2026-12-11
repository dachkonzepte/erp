"""E-Rechnung, Stufe E1 (seit 1.12.0): Stammdaten, Pflicht und Prüfliste -- noch ohne XML (E2) und ohne Hybrid-PDF (E3).

Befund vom 11.12.2026 (Archiv „E-Rechnung“), Antworten des Betriebs B1–B12: Pflicht ab 01.01.2027 (B1), Hybrid-PDF für jede Rechnung (B3), auch
Kleinbeträge (B4), alle Positionen strukturiert (B12), WEG und Hausverwaltung wie Gewerbekunden. Was hier steht, liest die Rechnung beim
Festschreiben (app/invoices.py::finalize_and_send_invoice()) und zeigt die Rechnungsseite als Hinweis -- die Prüfliste sperrt in E1 nichts.

- Kunde: „umsatzsteuerlich“ (Customer.ust_status), USt-IdNr (ust_id), Leitweg-ID (leitweg_id). Ein Vorschlag aus „Verbraucher“ und Kategorie
  (vorschlag()) gilt erst nach einem Klick (vorschlag_uebernehmen()).
- Auftrag: „Leistung für das Unternehmen des Kunden“ (Order.fuer_unternehmen; leer = wie der Kunde).
- Pflicht (pflicht()): Unternehmer mit Sitz in Deutschland -> Pflicht; kein Unternehmer oder Ausland -> keine; sonst ungeklärt.
- Steuerschlüssel: Kategorie nach UNTDID 5305 (TaxKey.ust_kategorie), Einheiten: Code nach UN/ECE Rec 20/21 (EinheitCode).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Customer, EinheitCode, GeneralSettings, Invoice, Order, TaxKey

# --- Kunde -----------------------------------------------------------------------------------------------------------------------------------
UST_UNTERNEHMER = "unternehmer"
UST_KEIN_UNTERNEHMER = "kein_unternehmer"
UST_UNGEKLAERT = "ungeklaert"
UST_STATUS = (UST_UNTERNEHMER, UST_KEIN_UNTERNEHMER, UST_UNGEKLAERT)
UST_STATUS_TEXT = {UST_UNTERNEHMER: "Unternehmer", UST_KEIN_UNTERNEHMER: "kein Unternehmer", UST_UNGEKLAERT: "ungeklärt"}

# Kategorien, deren Kunden der Vorschlag als Unternehmer sieht (Antwort vom 11.12.2026: WEG und Hausverwaltung wie Gewerbekunden). Eine
# Kategorie ist eine frei umbenennbare Auswahlliste -- deshalb nur ein Vorschlag, nie ein Wert.
KATEGORIEN_UNTERNEHMER = frozenset({"Gewerbekunde", "Hausverwaltung", "WEG", "Architekt / Planer", "Öffentlicher Auftraggeber", "Versicherung"})


def vorschlag(customer: Customer) -> str:
    """Vorschlag für „umsatzsteuerlich“: kein Verbraucher (§ 13 BGB) oder eine Kategorie aus KATEGORIEN_UNTERNEHMER -> Unternehmer, sonst kein
    Unternehmer. Nur Anzeige und Grundlage von vorschlag_uebernehmen() -- ein privater Vermieter ist umsatzsteuerlich Unternehmer, darum prüft das Büro."""
    kategorie = (customer.profile.category if customer.profile is not None else "") or ""
    if customer.is_consumer is False or kategorie.strip() in KATEGORIEN_UNTERNEHMER:
        return UST_UNTERNEHMER
    return UST_KEIN_UNTERNEHMER


# --- Pflicht ---------------------------------------------------------------------------------------------------------------------------------
PFLICHT = "pflicht"
KEINE_PFLICHT = "keine_pflicht"
PFLICHT_UNGEKLAERT = "ungeklaert"
E_RECHNUNG = (PFLICHT, KEINE_PFLICHT, PFLICHT_UNGEKLAERT)
E_RECHNUNG_TEXT = {PFLICHT: "Pflicht", KEINE_PFLICHT: "keine Pflicht", PFLICHT_UNGEKLAERT: "ungeklärt"}


@dataclass(frozen=True)
class Pflicht:
    wert: str      # PFLICHT | KEINE_PFLICHT | PFLICHT_UNGEKLAERT
    grund: str     # ein Satz, warum


def pflicht(order: Order | None, customer: Customer | None) -> Pflicht:
    """Ist für eine Rechnung zu diesem Auftrag eine E-Rechnung Pflicht? (§ 14 Abs. 2 UStG: Leistung an einen Unternehmer für sein Unternehmen, beide
    im Inland; Kleinbeträge nicht ausgenommen, Antwort B4.) Der Auftrag entscheidet, wenn „Leistung für das Unternehmen“ gesetzt ist, sonst der Kunde.
    Ein Unternehmer im Ausland (Ländercode nicht DE) hat keine Pflicht, ein unbekanntes Land lässt die Frage offen."""
    fuer = order.fuer_unternehmen if order is not None else None
    if fuer is False:
        return Pflicht(KEINE_PFLICHT, "Auftrag: Leistung nicht für das Unternehmen des Kunden.")
    status = customer.ust_status if customer is not None else UST_UNGEKLAERT
    if fuer is None and status == UST_KEIN_UNTERNEHMER:
        return Pflicht(KEINE_PFLICHT, "Kunde: kein Unternehmer.")
    if fuer is None and status != UST_UNTERNEHMER:
        return Pflicht(PFLICHT_UNGEKLAERT, "Kunde: umsatzsteuerlich ungeklärt.")
    quelle = "Auftrag: Leistung für das Unternehmen des Kunden." if fuer else "Kunde: Unternehmer."
    land = customer.country if customer is not None else None
    code = laendercode(land)
    if code is None:
        return Pflicht(PFLICHT_UNGEKLAERT, f"{quelle} Land des Kunden „{land or ''}“ ohne Ländercode.")
    if code != "DE":
        return Pflicht(KEINE_PFLICHT, f"{quelle} Sitz im Ausland ({code}).")
    return Pflicht(PFLICHT, quelle)


# --- Land ------------------------------------------------------------------------------------------------------------------------------------
# Ländercode nach ISO 3166-1 (BT-40, BT-55) aus dem Text der Stammdaten (Antwort B9: Land als Text „Deutschland“). Nur die Länder, mit denen der
# Betrieb rechnen kann; ein anderes Land meldet die Prüfliste. Ein zweistelliger Code wird angenommen, wenn er hier vorkommt.
_LAENDER = {
    "Deutschland": "DE", "Germany": "DE", "Bundesrepublik Deutschland": "DE", "BRD": "DE",
    "Österreich": "AT", "Schweiz": "CH", "Liechtenstein": "LI", "Niederlande": "NL", "Holland": "NL", "Belgien": "BE",
    "Luxemburg": "LU", "Frankreich": "FR", "Dänemark": "DK", "Polen": "PL", "Tschechien": "CZ", "Tschechische Republik": "CZ",
    "Italien": "IT", "Spanien": "ES", "Portugal": "PT", "Schweden": "SE", "Norwegen": "NO", "Finnland": "FI", "Irland": "IE",
    "Vereinigtes Königreich": "GB", "Großbritannien": "GB", "Ungarn": "HU", "Slowakei": "SK", "Slowenien": "SI", "Kroatien": "HR",
}
LAENDER = {name.casefold(): code for name, code in _LAENDER.items()}
LAENDERCODES = frozenset(LAENDER.values())


def laendercode(text: str | None) -> str | None:
    """Ländercode zum Text der Stammdaten („Deutschland“ -> „DE“), ohne Groß- und Kleinschreibung; ein bekannter Code („de“) bleibt. Sonst None."""
    wert = (text or "").strip()
    if len(wert) == 2 and wert.upper() in LAENDERCODES:
        return wert.upper()
    return LAENDER.get(wert.casefold())


# --- USt-IdNr und Leitweg-ID -----------------------------------------------------------------------------------------------------------------
UST_ID_MUSTER = re.compile(r"[A-Z]{2}[0-9A-Z+*]{2,12}")
UST_ID_DE = re.compile(r"DE[0-9]{9}")
LEITWEG_MUSTER = re.compile(r"([0-9]{2,12})(?:-([0-9A-Z]{1,30}))?-([0-9]{2})")
UST_ID_MELDUNG = "USt-IdNr: zwei Buchstaben für das Land, dann die Nummer – in Deutschland DE und 9 Ziffern (z. B. DE123456789)."
LEITWEG_MELDUNG = ("Leitweg-ID: Grobadressierung (2–12 Ziffern), wahlweise Feinadressierung, dann die zweistellige Prüfziffer, "
                   "getrennt durch Bindestriche (z. B. 04011000-1234512345-06).")


def ust_id_normal(wert: str | None) -> str | None:
    """USt-IdNr ohne Leerzeichen und Punkte, groß geschrieben; leer -> None. ValueError, wenn sie nicht nach einer USt-IdNr aussieht."""
    text = re.sub(r"[\s.]", "", wert or "").upper()
    if not text:
        return None
    if not UST_ID_MUSTER.fullmatch(text) or (text.startswith("DE") and not UST_ID_DE.fullmatch(text)):
        raise ValueError(UST_ID_MELDUNG)
    return text


def leitweg_pruefziffer(grob_und_fein: str) -> int:
    """Prüfziffer der Leitweg-ID nach ISO/IEC 7064 Mod 97-10 (Formatspezifikation Leitweg-ID): Grob- und Feinadressierung ohne Bindestriche,
    Buchstaben als Zahl (A = 10 … Z = 35), „00“ angehängt, 98 minus Rest durch 97. Nachgerechnet an 04011000-1234512345-06 und 991-33333TEST-33."""
    ziffern = "".join(str(int(z, 36)) for z in grob_und_fein.replace("-", "").upper()) + "00"
    return 98 - int(ziffern) % 97


def leitweg_normal(wert: str | None) -> str | None:
    """Leitweg-ID ohne Leerzeichen, groß geschrieben; leer -> None. ValueError bei falschem Aufbau oder falscher Prüfziffer."""
    text = re.sub(r"\s", "", wert or "").upper()
    if not text:
        return None
    treffer = LEITWEG_MUSTER.fullmatch(text)
    if treffer is None or len(text) > 46:
        raise ValueError(LEITWEG_MELDUNG)
    grob, fein, pz = treffer.groups()
    if leitweg_pruefziffer(grob + (fein or "")) != int(pz):
        raise ValueError("Leitweg-ID: die Prüfziffer passt nicht – bitte die Angabe des Auftraggebers prüfen.")
    return text


# --- Steuerschlüssel -------------------------------------------------------------------------------------------------------------------------
# Kategorie der Umsatzsteuer nach UNTDID 5305 (BT-118, BT-151). S nur mit einem Satz über 0 %, jede andere nur mit 0 % (EN 16931, BR-S-05, BR-Z-05,
# BR-E-05, BR-AE-05 …). Welche für § 13b und Photovoltaik gilt, bestätigt das Steuerbüro (Fragen S5, S6); bis dahin AE und Z.
UST_KATEGORIEN = {
    "S": "Normalsatz oder ermäßigter Satz",
    "Z": "Nullsatz",
    "E": "steuerbefreit",
    "AE": "Steuerschuldnerschaft des Leistungsempfängers (§ 13b UStG)",
    "K": "innergemeinschaftliche Lieferung",
    "G": "Ausfuhr",
    "O": "nicht steuerbar",
}


def kategorie_grund(kategorie: str | None, satz) -> str | None:
    """Warum diese Kategorie nicht zu diesem Satz passt (None = passt oder keine Kategorie)."""
    if kategorie is None:
        return None
    if kategorie not in UST_KATEGORIEN:
        return f"Unbekannte Kategorie „{kategorie}“."
    if kategorie == "S" and not satz > 0:
        return "Kategorie S verlangt einen Satz über 0 %."
    if kategorie != "S" and satz != 0:
        return f"Kategorie {kategorie} verlangt den Satz 0 %."
    return None


# --- Einheiten -------------------------------------------------------------------------------------------------------------------------------
EINHEIT_CODE_MUSTER = re.compile(r"[A-Z0-9]{2,3}")
# Vorgabe für die Einheiten der Auswahlliste „Mengeneinheiten“ (app/option_settings.py), Codes nach UN/ECE Rec 20 bzw. Rec 21 mit „X“ davor
VORGABE_EINHEITEN = {
    "Stück": "H87", "Stck": "H87", "m": "MTR", "m²": "MTK", "m³": "MTQ", "kg": "KGM", "g": "GRM", "t": "TNE", "l": "LTR", "h": "HUR",
    "Tag": "DAY", "Psch": "LS", "Rolle": "XRO", "Paket": "XPK", "Set": "SET",
}


def einheit_code_normal(code: str | None) -> str | None:
    text = (code or "").strip().upper()
    if not text:
        return None
    if not EINHEIT_CODE_MUSTER.fullmatch(text):
        raise ValueError("Code der Einheit: 2 oder 3 Zeichen aus Großbuchstaben und Ziffern (UN/ECE Rec 20, z. B. H87, MTK, HUR).")
    return text


def einheit_codes(db: Session) -> dict[str, str]:
    """Einheit (Text, wie gespeichert) -> Code."""
    return {e.einheit: e.code for e in db.scalars(select(EinheitCode).order_by(EinheitCode.einheit, EinheitCode.id))}


def ensure_default_einheit_codes(db: Session) -> None:
    """Anlegeschritt von app.grunddaten.anlegen(): die Codes der Vorgabe-Einheiten, nur wo die Einheit noch keinen hat. Flush, kein Commit (Regel 23)."""
    vorhanden = set(db.scalars(select(EinheitCode.einheit).order_by(EinheitCode.id)))
    for einheit, code in VORGABE_EINHEITEN.items():
        if einheit not in vorhanden:
            db.add(EinheitCode(einheit=einheit, code=code))
    db.flush()


# --- Prüfliste -------------------------------------------------------------------------------------------------------------------------------
def anschrift(invoice: Invoice) -> tuple[str | None, str | None, str | None, str | None, str | None]:
    """(Straße, PLZ, Ort, Land, Text) der Rechnung: im Entwurf -- außer einem Storno -- die des Auftrags (das Festschreiben übernimmt sie von dort),
    sonst die an der Rechnung eingefrorene."""
    quelle = invoice
    if invoice.status == "entwurf" and invoice.invoice_type != "storno" and invoice.order is not None:
        quelle = invoice.order
    return quelle.customer_street, quelle.customer_postal_code, quelle.customer_city, quelle.customer_country, quelle.customer_address


def kunde(db: Session, invoice: Invoice) -> Customer | None:
    """Der Kunde, den die Rechnung festhält bzw. beim Festschreiben festhalten wird (app/invoices.py::_customer_at_finalize(): beim Storno der der
    stornierten Rechnung, sonst der des Auftrags)."""
    if invoice.customer_id is not None:
        return db.get(Customer, invoice.customer_id)
    from .invoices import _customer_at_finalize  # lokal: app/invoices.py importiert dieses Modul beim Festschreiben
    kunde_id = _customer_at_finalize(db, invoice)
    return db.get(Customer, kunde_id) if kunde_id is not None else None


def fuer_rechnung(db: Session, invoice: Invoice) -> tuple[Pflicht, str | None, str | None]:
    """(Pflicht, USt-IdNr, Leitweg-ID), wie das Festschreiben sie einfriert (app/invoices.py::_e_rechnung_einfrieren()) und der Entwurf sie zeigt: ein
    Storno wie die stornierte Rechnung -- er korrigiert genau sie, an denselben Empfänger --, sonst nach Auftrag und Kunde von jetzt. Eine stornierte
    Rechnung ohne Angabe (vor 1.12.0 festgeschrieben): nach ihrem Kunden von jetzt."""
    if invoice.invoice_type == "storno" and invoice.storno_of_invoice_id is not None:
        original = db.get(Invoice, invoice.storno_of_invoice_id)
        if original is not None and original.e_rechnung is not None:
            grund = f"Wie die stornierte Rechnung ({original.e_rechnung_grund or E_RECHNUNG_TEXT.get(original.e_rechnung, '')})"
            return Pflicht(original.e_rechnung, grund), original.kunde_ust_id, original.kunde_leitweg_id
    customer = kunde(db, invoice)
    return (pflicht(invoice.order, customer), customer.ust_id if customer is not None else None,
            customer.leitweg_id if customer is not None else None)


def stand(db: Session, invoice: Invoice) -> dict:
    """Stand der E-Rechnung an einer Rechnung (GET /api/invoices/{id}/e-rechnung): festgeschrieben, was eingefroren ist (leer = vor 1.12.0), im Entwurf
    die Pflicht von jetzt und die Prüfliste."""
    if invoice.status != "entwurf":
        wert = invoice.e_rechnung
        return {"festgeschrieben": True, "wert": wert, "text": E_RECHNUNG_TEXT.get(wert, "vor 1.12.0 festgeschrieben – ohne Angabe"),
                "grund": invoice.e_rechnung_grund, "kunde_ust_id": invoice.kunde_ust_id, "kunde_leitweg_id": invoice.kunde_leitweg_id, "pruefliste": []}
    jetzt, ust_id, leitweg_id = fuer_rechnung(db, invoice)
    return {"festgeschrieben": False, "wert": jetzt.wert, "text": E_RECHNUNG_TEXT[jetzt.wert], "grund": jetzt.grund,
            "kunde_ust_id": ust_id, "kunde_leitweg_id": leitweg_id, "pruefliste": pruefliste(db, invoice)}


def pruefliste(db: Session, invoice: Invoice) -> list[str]:
    """Was für eine E-Rechnung zu dieser Rechnung fehlt -- ein Satz je Punkt, in der Reihenfolge Firma, Kunde, Auftrag, Steuer, Einheiten. Liest nur.
    In E1 ein Hinweis auf der Rechnungsseite; sperren soll sie erst mit dem Hybrid-PDF (E3), und nur bei Pflicht."""
    punkte: list[str] = []
    firma = db.get(GeneralSettings, 1)
    if firma is not None:
        for wert, name in ((firma.company_name, "Name"), (firma.street, "Straße"), (firma.postal_code, "PLZ"), (firma.city, "Ort"),
                           (firma.email, "E-Mail"), (firma.phone, "Telefon"), (firma.iban, "IBAN")):
            if not (wert or "").strip():
                punkte.append(f"Unternehmensdaten: {name} fehlt (Einstellungen → Unternehmensdaten).")
        if laendercode(firma.country) is None:
            punkte.append(f"Unternehmensdaten: Land „{firma.country or ''}“ ohne Ländercode.")
        if not (firma.vat_id or "").strip() and not (firma.tax_number or "").strip():
            punkte.append("Unternehmensdaten: USt-IdNr oder Steuernummer fehlt.")
    order = invoice.order
    customer = kunde(db, invoice)
    if customer is not None and customer.ust_status == UST_UNGEKLAERT and (order is None or order.fuer_unternehmen is None):
        punkte.append("Kunde: umsatzsteuerlich ungeklärt – in der Kundenakte festlegen.")
    strasse, plz, ort, land, text = anschrift(invoice)
    if not any((strasse, plz, ort)) and text:
        punkte.append("Anschrift des Kunden nur als Text (Auftrag vor 1.12.0) – Straße, PLZ und Ort fehlen einzeln.")
    else:
        for wert, name in ((strasse, "Straße"), (plz, "PLZ"), (ort, "Ort")):
            if not (wert or "").strip():
                punkte.append(f"Anschrift des Kunden: {name} fehlt.")
        if laendercode(land) is None:
            punkte.append(f"Anschrift des Kunden: Land „{land or ''}“ ohne Ländercode.")
    schluessel = db.get(TaxKey, invoice.tax_key_id) if invoice.tax_key_id is not None else None
    kategorie = schluessel.ust_kategorie if schluessel is not None else ("S" if invoice.vat_rate and invoice.vat_rate > 0 else None)
    if kategorie is None:
        name = f"„{schluessel.label}“" if schluessel is not None else "der Rechnung"
        punkte.append(f"Steuerschlüssel {name} ohne Kategorie für die E-Rechnung (Einstellungen → Steuerschlüssel).")
    else:
        grund = kategorie_grund(kategorie, invoice.vat_rate)
        if grund:
            punkte.append(f"Steuerschlüssel: {grund}")
    ust_id = invoice.kunde_ust_id if invoice.status != "entwurf" else fuer_rechnung(db, invoice)[1]
    if kategorie == "AE" and not ust_id:
        punkte.append("§ 13b: USt-IdNr des Kunden fehlt (Kundenakte).")
    codes = einheit_codes(db)
    fehlend = sorted({(item.unit or "").strip() for item in invoice.items if (item.unit or "").strip() not in codes})
    for einheit in fehlend:
        punkte.append(f"Einheit „{einheit}“ ohne Code (Einstellungen → E-Rechnung)." if einheit else "Position ohne Einheit.")
    return punkte
