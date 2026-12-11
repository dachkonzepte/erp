"""Router: E-Rechnung, Stufe E1 (seit 1.12.0) -- Codes der Einheiten und Kunden mit ungeklärtem Status (Einstellungen → E-Rechnung).

Lesen jedes Büro. Codes der Einheiten ändern Admin und Büro – Finanzen (require_geld_einstellung, wie Steuerschlüssel); den Vorschlag
„umsatzsteuerlich“ übernimmt jedes Büro -- dasselbe Recht wie die Stammdaten des Kunden in der Kundenakte.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..e_rechnung import UST_STATUS_TEXT, UST_UNGEKLAERT, einheit_codes, stand, vorschlag
from ..ids import Id
from ..models import AppUser, Customer, EinheitCode, Invoice, InvoiceItem, OrderItem, SettingOption, SettingOptionGroup
from ..permissions import ROLE_OFFICE_AUFTRAG, require_geld_einstellung, require_min_role
from ..schemas import ERechnungStandOut, EinheitCodeIn, EinheitCodeOut, KundeUstOut, KundenVorschlagIn, KundenVorschlagOut
from ..telefonbuch import listen_name, nach_namen, sortierwert

router = APIRouter()
_role_dep = Depends(require_min_role(ROLE_OFFICE_AUFTRAG))
_geld_einstellung_dep = Depends(require_geld_einstellung)


def _einheiten(db: Session) -> list[dict]:
    """Jede Einheit mit Code, aus der Auswahlliste „Mengeneinheiten“ oder in einer Position eines Auftrags bzw. einer Rechnung -- mit Code oder ohne."""
    codes = einheit_codes(db)
    liste = set(db.scalars(select(SettingOption.label).join(SettingOptionGroup).where(SettingOptionGroup.group_key == "units")
                           .order_by(SettingOption.id)))
    benutzt = set(db.scalars(select(OrderItem.unit).distinct()))  # Menge: sortiert wird unten nach dem Telefonbuch
    benutzt |= set(db.scalars(select(InvoiceItem.unit).distinct()))
    alle = {e.strip() for e in (set(codes) | liste | benutzt) if e and e.strip()}
    return [{"einheit": e, "code": codes.get(e), "in_auswahlliste": e in liste, "benutzt": e in benutzt}
            for e in sorted(alle, key=lambda e: (sortierwert(e), e))]


@router.get("/api/e-rechnung/einheiten", response_model=list[EinheitCodeOut])
def get_einheiten(db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    return _einheiten(db)


@router.post("/api/e-rechnung/einheiten", response_model=list[EinheitCodeOut])
def post_einheit(payload: EinheitCodeIn, db: Session = Depends(get_db, scope="function"), _role: AppUser = _geld_einstellung_dep):
    """Code einer Einheit setzen (leer = Code entfernen; geprüft und groß geschrieben im Schema). Die Einheit ist der Text, wie er in den Positionen
    steht."""
    code = payload.code
    zeile = db.scalar(select(EinheitCode).where(EinheitCode.einheit == payload.einheit))
    if code is None and zeile is not None:
        db.delete(zeile)
    elif code is not None and zeile is None:
        db.add(EinheitCode(einheit=payload.einheit, code=code))
    elif code is not None:
        zeile.code = code
    db.commit()
    return _einheiten(db)


def _kunde_zeile(kunde: Customer) -> dict:
    v = vorschlag(kunde)
    return {"id": kunde.id, "name": kunde.name, "listen_name": listen_name(kunde.last_name, kunde.first_name),
            "customer_number": kunde.customer_number, "kategorie": kunde.category, "verbraucher": kunde.is_consumer is not False,
            "vorschlag": v, "vorschlag_text": UST_STATUS_TEXT[v]}


@router.get("/api/e-rechnung/kunden-ungeklaert", response_model=list[KundeUstOut])
def get_kunden_ungeklaert(db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    """Kunden, deren Status „umsatzsteuerlich“ ungeklärt ist -- ohne Kunden im Archiv (dort ändert sich nichts, app/archivschutz.py)."""
    kunden = db.scalars(select(Customer).options(selectinload(Customer.profile))
                        .where(Customer.ust_status == UST_UNGEKLAERT, Customer.archiviert_am.is_(None))
                        .order_by(*nach_namen(Customer.last_name, Customer.first_name), Customer.id)).all()
    return [_kunde_zeile(k) for k in kunden]


@router.post("/api/e-rechnung/kunden-vorschlag", response_model=KundenVorschlagOut)
def post_kunden_vorschlag(payload: KundenVorschlagIn, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    """Für jeden genannten Kunden den Vorschlag übernehmen -- nur, solange er ungeklärt ist (ein inzwischen von Hand gesetzter Status bleibt).
    Unbekannt 404, im Archiv 409, je für die ganze Anfrage (nichts gespeichert)."""
    ids = list(dict.fromkeys(payload.customer_ids))
    kunden = {k.id: k for k in db.scalars(select(Customer).options(selectinload(Customer.profile))
                                            .where(Customer.id.in_(ids)).with_for_update(of=Customer).order_by(Customer.id))}
    fehlt = [i for i in ids if i not in kunden]
    if fehlt:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")
    if any(k.archiviert_am is not None for k in kunden.values()):
        raise HTTPException(status_code=409, detail="Ein Kunde der Auswahl ist im Archiv – dort ändert sich nichts.")
    uebernommen = 0
    for kunde in kunden.values():
        if kunde.ust_status == UST_UNGEKLAERT:
            kunde.ust_status = vorschlag(kunde)
            uebernommen += 1
    db.commit()
    return {"uebernommen": uebernommen, "unveraendert": len(ids) - uebernommen}


@router.get("/api/invoices/{invoice_id}/e-rechnung", response_model=ERechnungStandOut)
def get_invoice_e_rechnung(invoice_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    """Karte „E-Rechnung“ der Rechnungsseite: Pflicht und Prüfliste (im Entwurf) bzw. was beim Festschreiben eingefroren wurde."""
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    return stand(db, invoice)
