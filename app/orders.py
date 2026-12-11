from datetime import date, datetime
from decimal import Decimal
import hashlib
import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .models import (
    ContractBasisClause, Employee, Invoice, InvoiceItem, Order, OrderCustomerChange, OrderItem, OrderSection, OrderRevision,
    OrderItemCalculationSnapshot, OrderItemMaterialSnapshot,
    Project, Quote, QuoteEmployeeAssignment, ServiceReport, TaxKey, TimeEntry, TimeEntryGroup,
    WorkPreparation, WorkPreparationEmployee, WorkPreparationMaterial, WorkPreparationTeamAssignment,
    WorkPreparationTeamEmployee,
)
from .acceptances import ensure_no_active_acceptance, has_active_acceptance, lock_order
from .auftragsstatus import LAEUFT, STORNIERT, name as status_name, status_info, storniert, wert as status_wert
from .contract_basis import clause_is_reviewed, contract_basis_label, ensure_contract_not_signed
from .invoices import (
    closing_invoices, compute_order_billing_progress, create_block_reason, list_invoices_for_order, lock_order_invoices,
)
from .order_locks import OrderLocked, final_lock_reason, item_change_reason, lock_info, tax_lock_reason, valid_invoices
from .placeholders import apply_placeholders
from .projects import ensure_quote_structure, load_quote, quote_structure
from .rounding import round_money
from .settings import issue_number
from .warranty import order_warranty_info, warranty_contract_lock


def money_q(value) -> Decimal:
    return round_money(value)


def employee_name(employee: Employee | None) -> str | None:
    if employee is None:
        return None
    return f"{employee.first_name} {employee.last_name}".strip()


def _address(*parts) -> str | None:
    values = [str(x).strip() for x in parts if x and str(x).strip()]
    return ", ".join(values) if values else None


def _json_default(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def execution_period_text(order: Order) -> str | None:
    """Ausführungszeitraum für Auftrags-PDF und Vertragsentwurf (seit 1.8.32): Beginn/Ende aus dem
    Beauftragen-Dialog und der Freitext aus dem Angebot, beides wenn vorhanden."""
    span = " bis ".join(d.strftime("%d.%m.%Y") for d in (order.execution_start, order.execution_end) if d)
    parts = [x for x in (span, (order.execution_period or "").strip()) if x]
    return " – ".join(parts) or None


def load_order(db: Session, order_id: int, *, frisch: bool = False) -> Order | None:
    """frisch (seit 1.8.110): Werte und Listen aus der Datenbank neu, auch wenn der Auftrag schon in der Sitzung geladen ist --
    für den Stand nach einer noch nicht committeten Änderung (create_order_revision())."""
    stmt = (
        select(Order)
        .options(
            selectinload(Order.project).selectinload(Project.customer),
            selectinload(Order.project).selectinload(Project.property),
            selectinload(Order.sections),
            selectinload(Order.items).selectinload(OrderItem.calculation_snapshot).selectinload(OrderItemCalculationSnapshot.materials),
            selectinload(Order.caseworker),
            selectinload(Order.project_manager),
            selectinload(Order.revisions),
        )
        .where(Order.id == order_id)
    )
    if frisch:
        stmt = stmt.execution_options(populate_existing=True)
    return db.scalar(stmt)


# Seit 1.8.21 vergleicht der Abgleich auch tax_key_id, outro_text_2 und die Vertragsgrundlage --
# vorher kopierte ihn weder die Beauftragung noch der Abgleich, und ein Angebot, das sich NUR darin
# änderte, galt als unverändert. Welche Felder kopiert werden und welche bewusst nicht, hält
# tests/test_v325_quote_order_copy_fields.py fest (ein neues Feld ohne Eintrag dort ist rot).
def _quote_scope_payload(db: Session, quote_id: int) -> dict | None:
    quote = load_quote(db, quote_id)
    if quote is None:
        return None
    meta, sections, layouts = quote_structure(db, quote)  # seit 1.8.84 nur lesen (Abgleich-Status auf GET-Wegen)
    sec_rows = sorted(sections, key=lambda s: (s.sort_order, s.id))
    item_rows = sorted(
        quote.items,
        key=lambda i: ((layouts.get(i.id).sort_order if layouts.get(i.id) else i.sort_order), i.id),
    )
    return {
        "title": quote.title,
        "vat_rate": format(Decimal(quote.vat_rate or 0), "f"),
        "tax_key_id": quote.tax_key_id,
        "intro_text": quote.intro_text or "",
        "outro_text": quote.outro_text or "",
        "outro_text_2": quote.outro_text_2 or "",
        "contract_basis": meta.contract_basis,
        "sections": [
            {
                "source_id": s.id,
                "parent_source_id": s.parent_id,
                "title": s.title,
                "description": s.description or "",
                "sort_order": s.sort_order,
                "section_number": s.section_number or "",
            }
            for s in sec_rows
        ],
        "items": [
            {
                "source_id": i.id,
                "section_source_id": (layouts.get(i.id).section_id if layouts.get(i.id) else None),
                "sort_order": (layouts.get(i.id).sort_order if layouts.get(i.id) else i.sort_order),
                "position_number": i.position_number,
                "gaeb_oz": i.gaeb_oz or "",
                "position_type": i.position_type,
                "source_external_id": i.source_external_id or "",
                "short_text": i.short_text,
                "long_text": i.long_text or "",
                "quantity": format(Decimal(i.quantity or 0), "f"),
                "unit": i.unit,
                "unit_price": format(Decimal(i.unit_price or 0), "f"),
                "include_in_total": (layouts.get(i.id).include_in_total if layouts.get(i.id) else True),
            }
            for i in item_rows
        ],
    }


def _order_scope_payload(order: Order) -> dict:
    sections = sorted(order.sections, key=lambda s: (s.sort_order, s.id))
    items = sorted(order.items, key=lambda i: (i.sort_order, i.id))
    # Map snapshot section IDs back to source quote section IDs for a stable comparison.
    source_by_snapshot = {s.id: s.source_quote_section_id for s in sections}
    return {
        "title": order.title,
        "vat_rate": format(Decimal(order.vat_rate or 0), "f"),
        "tax_key_id": order.tax_key_id,
        "intro_text": order.intro_text or "",
        "outro_text": order.outro_text or "",
        "outro_text_2": order.outro_text_2 or "",
        "contract_basis": order.contract_basis,
        "sections": [
            {
                "source_id": s.source_quote_section_id,
                "parent_source_id": source_by_snapshot.get(s.parent_id) if s.parent_id else None,
                "title": s.title,
                "description": s.description or "",
                "sort_order": s.sort_order,
                "section_number": s.section_number or "",
            }
            for s in sections
        ],
        "items": [
            {
                "source_id": i.source_quote_item_id,
                "section_source_id": source_by_snapshot.get(i.section_id) if i.section_id else None,
                "sort_order": i.sort_order,
                "position_number": i.position_number,
                "gaeb_oz": i.gaeb_oz or "",
                "position_type": i.position_type,
                "source_external_id": i.source_external_id or "",
                "short_text": i.short_text,
                "long_text": i.long_text or "",
                "quantity": format(Decimal(i.quantity or 0), "f"),
                "unit": i.unit,
                "unit_price": format(Decimal(i.unit_price or 0), "f"),
                "include_in_total": bool(i.include_in_total),
            }
            for i in items
        ],
    }


def _signature(payload: dict | None) -> str | None:
    if payload is None:
        return None
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def order_matches_source_quote(db: Session, order: Order) -> bool:
    quote_payload = _quote_scope_payload(db, order.source_quote_id)
    order_payload = _order_scope_payload(order)
    if order.contract_basis_manual:
        # Am Auftrag mit Begründung geändert -- der Abgleich überschreibt sie nicht, also zählt sie
        # auch nicht als Abweichung.
        order_payload.pop("contract_basis", None)
        if quote_payload is not None:
            quote_payload.pop("contract_basis", None)
    return _signature(quote_payload) == _signature(order_payload)


def _order_snapshot_payload(order: Order) -> dict:
    data = order_to_dict(order, db=None, include_sync_state=False)
    # Revision snapshot also carries the calculation/material basis.
    item_by_id = {x.id: x for x in order.items}
    for row in data["items"]:
        item = item_by_id[row["id"]]
        calc = item.calculation_snapshot
        row["calculation"] = None
        if calc is not None:
            row["calculation"] = {
                "site_time_minutes": calc.site_time_minutes,
                "workshop_time_minutes": calc.workshop_time_minutes,
                "labor_rate": calc.labor_rate,
                "material_markup_pct": calc.material_markup_pct,
                "equipment_cost": calc.equipment_cost,
                "subcontractor_cost": calc.subcontractor_cost,
                "other_cost": calc.other_cost,
                "overhead_pct": calc.overhead_pct,
                "risk_profit_pct": calc.risk_profit_pct,
                "effective_sale_price": calc.effective_sale_price,
                "materials": [
                    {
                        "article_number": m.article_number,
                        "name": m.name,
                        "unit": m.unit,
                        "quantity": m.quantity,
                        "waste_pct": m.waste_pct,
                        "purchase_price": m.purchase_price,
                        "price_basis": m.price_basis,
                    }
                    for m in calc.materials
                ],
            }
    return data


def create_order_revision(db: Session, order: Order, *, reason: str, source: str = "manual", actor_name: str = "System") -> OrderRevision:
    """Sichert den Stand des Auftrags als nächste Revision -- in der Transaktion des Aufrufers, ohne Commit: der Aufrufer
    committet die Änderung und ihre Revision zusammen.

    Seit 1.8.110 (Vorgabe "Vor dem Abnahmetest" Punkt 5) unter der Sperre der Auftragszeile (lock_order(), dieselbe wie Abnahme,
    Abgleich und Rechnungen) und vor dem Commit der Änderung. Bis 1.8.109 las sie max(revision_number) ohne Sperre und erst nach dem
    Commit der Änderung: zwei gleichzeitige Nachträge -- der zweite scheiterte an uq_order_revision_number (API 500), sein Nachtrag
    war aber schon gespeichert. Unter SQLite (nur Entwicklung) wirkt FOR UPDATE nicht; dort wartet ein zweiter Schreiber an der
    Schreibsperre der Datenbank, sobald die Transaktion geschrieben hat."""
    lock_order(db, order.id)
    db.flush()
    order = load_order(db, order.id, frisch=True)  # der Stand samt der noch nicht committeten Änderung
    current = db.scalar(select(func.max(OrderRevision.revision_number)).where(OrderRevision.order_id == order.id)) or 0
    rev = OrderRevision(
        order_id=order.id,
        revision_number=int(current) + 1,
        reason=(reason or "Auftragsstand gesichert").strip(),
        source=source,
        snapshot_json=json.dumps(_order_snapshot_payload(order), ensure_ascii=False, default=_json_default),
        created_by_name=actor_name or "System",
    )
    db.add(rev)
    db.flush()
    return rev


def _assigned_order_id_queries(employee_id: int):
    """Die beiden Zuordnungs-Abfragen Mitarbeiter -> Auftrag, EINMAL definiert (Rechtekonzept,
    Etappe 3, siehe CLAUDE.md): Einzelzuweisung an der Arbeitsvorbereitung
    (WorkPreparationEmployee) und Team-Besetzung an der Arbeitsvorbereitung
    (WorkPreparationTeamAssignment -> Besetzungs-Schnappschuss WorkPreparationTeamEmployee).
    Beide hängen an der AV selbst, nicht am PlanningSlot -- die Plantafel (planning.py::
    list_todays_assignments_for_employee()) ist nur die datumsgefilterte Sicht auf dieselben
    zwei Tabellen (ein Slot trägt team_assignment_id bzw. preparation_id), keine dritte Quelle.
    Genutzt von employee_assigned_order_ids() (Auftragsauswahl der Zeiterfassung) UND
    field_may_access_order() (Objekt-Filterung für `field`) -- damit ein Monteur nie Zeit auf
    einen Auftrag buchen kann, dessen Bericht er nicht öffnen darf, oder umgekehrt."""
    individual = (
        select(WorkPreparation.order_id)
        .join(WorkPreparationEmployee, WorkPreparationEmployee.preparation_id == WorkPreparation.id)
        .where(WorkPreparationEmployee.employee_id == employee_id)
    )
    team = (
        select(WorkPreparation.order_id)
        .join(WorkPreparationTeamAssignment, WorkPreparationTeamAssignment.preparation_id == WorkPreparation.id)
        .join(WorkPreparationTeamEmployee, WorkPreparationTeamEmployee.assignment_id == WorkPreparationTeamAssignment.id)
        .where(WorkPreparationTeamEmployee.employee_id == employee_id)
    )
    # Seit 1.9.233 (Stufe 6, R3a, Punkt 2): dazu die Besetzung eines Einsatzes des Auftrags -- wer an einem Einsatz steht (auch einzeln, „ohne
    # Kolonne“), kommt an den Auftrag. Als Teil der Team-Abfrage (UNION), damit beide Aufrufer unverändert zwei Wege aus der Planung sehen.
    from .models import PlanningSlot, PlanningSlotEmployee
    besetzung = (
        select(WorkPreparation.order_id)
        .join(PlanningSlot, PlanningSlot.preparation_id == WorkPreparation.id)
        .join(PlanningSlotEmployee, PlanningSlotEmployee.slot_id == PlanningSlot.id)
        .where(PlanningSlotEmployee.employee_id == employee_id)
    )
    return individual, team.union(besetzung).subquery().select()


def employee_assigned_order_ids(db: Session, employee_id: int) -> set[int]:
    """Alle Aufträge, denen ein Mitarbeiter über die AV zugeordnet ist (Einzel- oder
    Team-Zuweisung) -- historisch in app/time_tracking.py beheimatet, seit Rechtekonzept
    Teil B hier, damit Zeiterfassung und Objekt-Filterung dieselbe Definition teilen
    (app/time_tracking.py importiert sie von hier zurück)."""
    individual, team = _assigned_order_id_queries(employee_id)
    ids = set(db.scalars(individual).all())
    ids.update(db.scalars(team).all())
    return ids


def field_may_access_order(db: Session, employee_id: int, order_id: int) -> bool:
    """Rechtekonzept, Etappe 3 (siehe CLAUDE.md): DIE eine Definition, wann ein Monteur (Rolle
    `field`) einen Auftrag sehen darf -- von den Routern orders.py/service_reports.py/findings.py
    über require_field_order_access() gemeinsam genutzt, nirgends nachgebaut, damit ein Monteur
    nie den Auftrag in der Tagesliste sieht, aber nicht den Bericht dazu (oder umgekehrt).
    Zwei Wege, es reicht einer -- Planungsbezug (in zwei Formen) ODER ein eigener Bericht, kein
    dritter (Betreibervorgabe: keine Vertrauensbasis, Auftragsnummern sind fortlaufend):

    1a. Team-Besetzung an der Arbeitsvorbereitung (der Weg der Plantafel: jeder PlanningSlot
       hängt an genau so einer WorkPreparationTeamAssignment) -- aber OHNE den Datumsfilter der
       Tagesliste: ein vor Tagen begonnener Entwurfsbericht muss weiter bearbeitbar bleiben,
       ein für nächste Woche geplanter schon vorbereitet werden können.
    1b. Direkte Einzelzuweisung an der Arbeitsvorbereitung (WorkPreparationEmployee) -- bewusst
       OHNE einen PlanningSlot vorauszusetzen: die Tagesliste braucht den Slot nur für das
       Datum, die Zuordnung selbst hängt an der AV.
       (1a. und 1b. sind exakt employee_assigned_order_ids(), das die Zeiterfassung seit jeher
       für die Auftragsauswahl eines Nicht-Admins nutzt -- geprüft, keine zweite Definition.)
    2. Ein Bericht, den er selbst angelegt hat (ServiceReport.created_by_employee_id) -- exakt
       der Weg, über den /mobil (bis 1.3.60 /vor-ort) seine "offenen Entwurfsberichte" schon
       immer findet (service_reports.py::list_draft_reports_for_employee()). Ohne diesen dritten
       Weg verlöre ein Monteur den Zugriff auf einen begonnenen Bericht, sobald das Büro ihn
       umplant oder aus dem Team nimmt -- /mobil zeigte den Entwurf dann noch, die Berichtsseite nicht
       mehr. Bootstrappt nur über einen selbst angelegten Bericht: den ersten Bericht zu einem
       geplanten Auftrag legt an, wer über 1a./1b. zugeordnet ist; eine UNGEPLANTE Wartung
       startet ein Monteur vor Ort über "Wartung durchführen" (maintenance_contracts.py::
       create_maintenance_visit(), seit 1.3.56 mit created_by_employee_id) -- der so erzeugte
       Bericht trägt ihn als Ersteller, das ist dann sein Zugriffsweg auf den neuen Auftrag.

    Kein dritter Weg (geprüft): Monteure legen selbst keine Aufträge an
    (quick_service_orders.py ist Büro/Admin; der Schnellauftrag hinter "Wartung durchführen"
    läuft in-process), Zeitbuchungen setzen 1a./1b. bereits voraus, und jede andere Verbindung
    Mitarbeiter <-> Auftrag läuft über eine der drei Tabellen oben.

    Seit 1.8.52 über _field_order_id_queries() -- dieselben drei Abfragen liefern auch die Menge
    (field_accessible_order_ids(), Mängel in /mobil), keine zweite Definition."""
    for stmt in _field_order_id_queries(employee_id):
        if db.scalar(stmt.where(stmt.selected_columns[0] == order_id).limit(1)) is not None:
            return True
    return False


def _field_order_id_queries(employee_id: int):
    """Die drei Wege aus field_may_access_order(), je eine Abfrage mit der Auftrags-ID als einziger Spalte:
    Einzelzuweisung, Team-Besetzung (beide an der AV, ohne Datumsfilter), eigener Bericht."""
    individual, team = _assigned_order_id_queries(employee_id)
    own_report = select(ServiceReport.order_id).where(ServiceReport.created_by_employee_id == employee_id)
    return individual, team, own_report


def field_accessible_order_ids(db: Session, employee_id: int) -> set[int]:
    """Alle Aufträge, die ein Monteur öffnen darf -- dieselbe Regel wie field_may_access_order(), als Menge (seit
    1.8.52 für die Mängel in /mobil). Ohne Datums- und Statusfilter: ein Mangel kommt oft lange nach dem Einsatz."""
    ids: set[int] = set()
    for stmt in _field_order_id_queries(employee_id):
        ids.update(db.scalars(stmt).all())
    return ids


def field_accessible_property_ids(db: Session, employee_id: int) -> set[int]:
    """Die Objekte der Aufträge, die ein Monteur öffnen darf (field_accessible_order_ids(), dieselbe Regel wie Auftrag und
    Bericht) -- seit 1.8.70 die Grenze der Wartungshistorie in /mobil (Befund „Vor dem Echtbetrieb“ Punkt 2). Ein Auftrag
    ohne Objekt am Projekt (Hauptadresse) trägt nichts bei; die Historie läuft ohnehin über Project.property_id."""
    order_ids = field_accessible_order_ids(db, employee_id)
    if not order_ids:
        return set()
    rows = db.scalars(
        select(Project.property_id).join(Order, Order.project_id == Project.id)
        .where(Order.id.in_(order_ids), Project.property_id.is_not(None))
    ).all()
    return set(rows)


def _e_rechnung(order: Order) -> dict:
    from .e_rechnung import E_RECHNUNG_TEXT, pflicht  # lokal: app/e_rechnung.py liest Modelle, die dieses Modul kennt
    stand = pflicht(order, order.customer)
    return {"wert": stand.wert, "text": E_RECHNUNG_TEXT[stand.wert], "grund": stand.grund}


def order_to_dict(order: Order, db: Session | None = None, include_sync_state: bool = True) -> dict:
    tax_key = db.get(TaxKey, order.tax_key_id) if (db is not None and order.tax_key_id) else None
    sections = sorted(order.sections, key=lambda x: (x.sort_order, x.id))
    items = sorted(order.items, key=lambda x: (x.sort_order, x.id))
    item_rows = []
    net = Decimal("0")
    optional = Decimal("0")
    for item in items:
        line = money_q(Decimal(item.quantity or 0) * Decimal(item.unit_price or 0))
        if item.include_in_total:
            net += line
        else:
            optional += line
        item_rows.append({
            "id": item.id,
            "section_id": item.section_id,
            "source_quote_item_id": item.source_quote_item_id,
            "sort_order": item.sort_order,
            "position_number": item.position_number,
            "gaeb_oz": item.gaeb_oz,
            "position_type": item.position_type,
            "source_external_id": item.source_external_id,
            "short_text": item.short_text,
            "long_text": item.long_text,
            "quantity": item.quantity,
            "unit": item.unit,
            "unit_price": item.unit_price,
            "include_in_total": item.include_in_total,
            "price_lock": None,  # seit 1.8.82, unten gesetzt (app/order_locks.py)
            "is_addendum": bool(item.is_addendum),  # seit 1.8.83: Nachtrag am Auftrag
            "addendum_lock": None,  # seit 1.8.83, unten gesetzt: warum der Nachtrag nicht entfernt werden kann
            "line_total": line,
            "has_calculation_snapshot": item.calculation_snapshot is not None,
            "planned_hours_per_unit": ((Decimal(item.calculation_snapshot.site_time_minutes or 0) + Decimal(item.calculation_snapshot.workshop_time_minutes or 0)) / Decimal("60")) if item.calculation_snapshot else Decimal("0"),
            "planned_total_hours": (((Decimal(item.calculation_snapshot.site_time_minutes or 0) + Decimal(item.calculation_snapshot.workshop_time_minutes or 0)) / Decimal("60")) * Decimal(item.quantity or 0)) if item.calculation_snapshot else Decimal("0"),
        })
    net = money_q(net)
    optional = money_q(optional)
    # Seit 1.9.128: Summe je LV-Titel (Positionen „in Summe“, ein Titel samt seiner Untertitel) und der Nachträge -- die Akte zeichnet sie, rechnet nicht
    direkt: dict[str, Decimal] = {}
    for row in item_rows:
        if row["include_in_total"]:
            key = "nachtraege" if row["is_addendum"] else (str(row["section_id"]) if row["section_id"] is not None else None)
            if key is not None:
                direkt[key] = direkt.get(key, Decimal("0")) + row["line_total"]
    section_totals = {"nachtraege": direkt["nachtraege"]} if "nachtraege" in direkt else {}
    for s in sections:
        summe = direkt.get(str(s.id), Decimal("0")) + sum((direkt.get(str(c.id), Decimal("0")) for c in sections if c.parent_id == s.id), Decimal("0"))
        section_totals[str(s.id)] = money_q(summe)
    vat = money_q(net * Decimal(order.vat_rate or 0) / Decimal("100"))
    gross = money_q(net + vat)
    revisions = sorted(getattr(order, "revisions", []) or [], key=lambda r: r.revision_number)
    result = {
        "id": order.id,
        "order_number": order.order_number,
        "project_id": order.project_id,
        "project_number": order.project.project_number,
        "project_name": order.project.name,
        "source_quote_id": order.source_quote_id,
        "quote_number_snapshot": order.quote_number_snapshot,
        "title": order.title,
        "status": order.status,
        "vat_rate": order.vat_rate,
        "intro_text": order.intro_text,
        "outro_text": order.outro_text,
        "outro_text_2": order.outro_text_2,
        "tax_key_id": order.tax_key_id,
        "tax_notice_text": tax_key.notice_text if tax_key else None,
        "contract_basis": order.contract_basis,
        "contract_basis_label": contract_basis_label(order.contract_basis),
        "contract_basis_manual": bool(order.contract_basis_manual),
        "contract_basis_clause_reviewed": (
            clause_is_reviewed(db.scalar(select(ContractBasisClause).where(ContractBasisClause.basis_key == order.contract_basis)))
            if db is not None else None
        ),
        "customer_id": order.customer_id,  # seit 1.8.80 der Vertragspartner des Auftrags (vorher der Kunde des Projekts)
        "customer_name": order.customer_name,
        "customer_number": order.customer_number,
        "customer_address": order.customer_address,
        "property_name": order.property_name,
        "property_address": order.property_address,
        # Seit 1.12.0 (E-Rechnung E1): „Leistung für das Unternehmen des Kunden“ (leer = wie der Kunde) und was daraus für die E-Rechnung folgt
        "fuer_unternehmen": order.fuer_unternehmen,
        "kunde_ust_status": order.customer.ust_status if order.customer is not None else None,
        "e_rechnung": _e_rechnung(order),
        "order_date": order.order_date,
        "execution_start": order.execution_start,
        "execution_end": order.execution_end,
        "execution_period": order.execution_period,
        "payment_terms": order.payment_terms,
        "remarks": order.remarks,
        "caseworker_employee_id": order.caseworker_employee_id,
        "caseworker_name": employee_name(order.caseworker),
        "project_manager_employee_id": order.project_manager_employee_id,
        "project_manager_name": employee_name(order.project_manager),
        "sections": [{
            "id": s.id, "parent_id": s.parent_id, "title": s.title,
            "description": s.description, "sort_order": s.sort_order,
            "section_number": s.section_number,
        } for s in sections],
        "items": item_rows,
        "section_totals": section_totals,  # seit 1.9.128
        "net_total": net,
        "optional_total": optional,
        "vat_total": vat,
        "gross_total": gross,
        "created_at": order.created_at,
        "revision_count": len(revisions),
        "current_revision_number": (revisions[-1].revision_number if revisions else 0),
        "email_sent_at": order.email_sent_at,
        "email_sent_to": order.email_sent_to,
        "recipient_email": get_order_recipient_email(order),
        # Leistungsart und Gewährleistungsdauer (seit 1.8.46) -- nur Büro (OrderFieldAccessOut hat sie nicht).
        **order_warranty_info(order),
    }
    if include_sync_state:
        if db is None:
            # Best effort for callers that only need the snapshot representation.
            result["source_quote_in_sync"] = None
            result["source_quote_sync_blocked"] = None
            result["has_active_acceptance"] = None
            result["warranty_lock_text"] = None
            result["invoiced_net"] = None
            result["invoiced_gross"] = None
            result["open_net"] = None
            result["open_gross"] = None
            result["invoice_create_blocks"] = None
            result["order_lock"] = None
            result["tax_lock"] = None
            result["addendum_create_block"] = None
        else:
            result["source_quote_in_sync"] = order_matches_source_quote(db, order)
            # Seit 1.8.71: warum der Abgleich gesperrt ist (Status, an den Positionen Hängendes) -- nur, wenn er abweicht.
            result["source_quote_sync_blocked"] = (None if result["source_quote_in_sync"] is not False
                                                   else sync_block_text(db, order))
            # Seit 1.8.46: eine nicht verworfene Abnahme sperrt den Abgleich mit dem Angebot.
            result["has_active_acceptance"] = has_active_acceptance(db, order.id)
            # Seit 1.8.50: ein festgeschriebener Vertrag mit {gewaehrleistung} sperrt Leistungsart und Dauer.
            result["warranty_lock_text"] = warranty_contract_lock(db, order)
            progress = compute_order_billing_progress(db, order.id)
            result["invoiced_net"] = progress["invoiced_net"]
            result["invoiced_gross"] = progress["invoiced_gross"]
            result["open_net"] = net - progress["invoiced_net"]
            result["open_gross"] = gross - progress["invoiced_gross"]
            # Seit 1.8.72: warum eine neue Rechnung dieser Art gesperrt ist -- die Auftragsseite zeigt den Grund.
            invoices = list_invoices_for_order(db, order.id)
            result["invoice_create_blocks"] = {
                kind: create_block_reason(invoices, kind, order)
                for kind in ("abschlag_pauschal", "abschlag_leistungsstand", "schluss", "aufwand")  # "aufwand" seit 1.8.85
            }
            # Seit 1.8.82 (R4a Punkt 2): was am Auftrag gesperrt ist -- die Auftragsseite zeigt den Grund statt der Eingabe.
            locks = lock_info(db, order.id, invoices)
            result["order_lock"] = locks["order_lock"]
            result["tax_lock"] = locks["tax_lock"]
            by_id = {item.id: item for item in items}
            for row in item_rows:
                row["price_lock"] = locks["item_locks"].get(row["id"])
                if row["is_addendum"]:
                    row["addendum_lock"] = addendum_lock_reason(db, by_id[row["id"]], invoices)
            # Seit 1.8.83 (R4a Punkt 3): warum kein Nachtrag mehr angelegt werden kann (Schlussrechnung, storniert).
            result["addendum_create_block"] = addendum_create_reason(order, invoices)
            # Seit 1.9.124 (Stufe 5, R2, Punkt 1): Übergänge des Status, was Abschließen verlangt, der letzte Wechsel.
            result["status_info"] = status_info(db, order)
            # Seit 1.9.125: die Phase aus den Daten (app/akte.py) -- lokal importiert, app/akte.py liest Rechnungen.
            from .akte import phasen, signale
            result["phasen"] = phasen(order, signale(db, [order.id])[order.id])
            result["phase"], result["phase_label"] = result["phasen"]["phase"], result["phasen"]["phase_label"]
    result["status_label"] = status_name(order.status)
    return result


DEFAULT_ORDER_EMAIL_SUBJECT = "Auftragsbestätigung {auftragsnummer}"
DEFAULT_ORDER_EMAIL_BODY = (
    "Sehr geehrte Damen und Herren,\n\n"
    "anbei erhalten Sie unsere Auftragsbestätigung {auftragsnummer} über {gesamtbetrag}. "
    "Alle Einzelheiten entnehmen Sie bitte dem beigefügten PDF.\n\n"
    "Mit freundlichen Grüßen"
)


def get_order_recipient_email(order: Order) -> str | None:
    """Aktuelle, live nachgeschlagene Kunden-E-Mail -- analog zu
    get_quote_recipient_email()/get_invoice_recipient_email(). Bewusst NICHT order.customer_name
    verwendet, das ist ein reiner Anzeige-Snapshot vom Beauftragungszeitpunkt,
    keine E-Mail-Adresse -- für den tatsächlichen Versand zählt immer der
    aktuelle Kundenstammdatensatz, falls sich die Adresse seither geändert hat. Seit 1.8.80 der Kunde des Auftrags
    (Order.customer_id), nicht mehr der des Projekts."""
    customer = order.customer
    return (customer.email or None) if customer else None


def customer_snapshot(customer) -> dict:
    """Name, Kundennummer und Anschrift des Kunden als Schnappschuss für Auftrag und Rechnung ("Straße, PLZ Ort"), seit 1.12.0 (E-Rechnung E1) die
    Anschrift zusätzlich einzeln -- beide aus denselben Feldern, im selben Augenblick."""
    customer_city = " ".join(x for x in [customer.postal_code, customer.city] if x)
    return {"customer_name": customer.name, "customer_number": customer.customer_number,
            "customer_address": _address(customer.street, customer_city),
            "customer_street": customer.street, "customer_postal_code": customer.postal_code, "customer_city": customer.city,
            "customer_country": customer.country}


def change_orders_customer(db: Session, project_id: int, customer, *, reason: str, user_id: int | None = None,
                           user_name: str | None = None) -> list[OrderCustomerChange]:
    """Kundenwechsel an den Aufträgen eines Projekts (seit 1.8.80, Vorgabe Z2b "Vorweg" 1): je Auftrag der neue Kunde samt
    Schnappschuss (Name, Kundennummer, Anschrift), eine Zeile in OrderCustomerChange mit der Begründung, dazu der Schnappschuss
    der Rechnungsentwürfe. Ohne Commit, unter der Sperre des Aufrufers (app/project_participants.py::check_client_change() hat
    geprüft, dass weder eine Rechnung noch ein Vertrag festgeschrieben ist)."""
    orders = [o for o in db.scalars(select(Order).where(Order.project_id == project_id).order_by(Order.id))
              if o.customer_id != customer.id]
    if not orders:
        return []
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("Bitte eine Begründung für den Kundenwechsel am Auftrag angeben.")
    snapshot = customer_snapshot(customer)
    rows = []
    for order in orders:
        old = order.customer
        rows.append(OrderCustomerChange(
            order_id=order.id, old_customer_id=order.customer_id, new_customer_id=customer.id,
            old_customer_name=(old.name if old is not None else order.customer_name)[:255], new_customer_name=customer.name[:255],
            reason=reason, changed_by_user_id=user_id, changed_by_name=(user_name or "System")[:160]))
        order.customer_id = customer.id
        for key, value in snapshot.items():
            setattr(order, key, value)
        for invoice in db.scalars(select(Invoice).where(Invoice.order_id == order.id, Invoice.status == "entwurf").order_by(Invoice.id)):
            for key, value in snapshot.items():
                setattr(invoice, key, value)
    for row in rows:
        db.add(row)
    db.flush()
    return rows


def send_order_email(
    db: Session, order: Order, *, to_email: str | None = None, cc_email: str | None = None,
    dispatch_key: str | None = None, user=None,
) -> Order:
    """Versendet eine Auftragsbestätigung tatsächlich per E-Mail (seit
    1.0.90) -- analog zu send_quote_email()/send_invoice_email(). Ein
    Auftrag hat (anders als Angebot/Rechnung/Mahnung) von Anfang an keinen
    'entwurf'-Status -- er entsteht erst durch die Beauftragung eines
    Angebots und ist dann bereits ein vollständiges Dokument. Einzige
    Ausnahme: ein stornierter Auftrag wird nicht mehr per E-Mail versendet.

    Kann auch mehrfach aufgerufen werden, aktualisiert email_sent_at/
    email_sent_to bei jedem Aufruf neu. to_email überschreibt die
    automatisch ermittelte Kunden-E-Mail nur für DIESEN Versand.

    PDF-Erzeugung lokal importiert -- siehe Begründung bei
    send_quote_email()/send_invoice_email() zu Zirkel-Importen
    (order_pdf.py importiert ebenfalls aus diesem Modul).

    Seit 1.8.17 über app/email_dispatch.py (Protokoll, Ablage, Doppelversand-Sperre, CC), siehe
    send_invoice_email()."""
    from .document_email_templates import get_email_template
    from .email_dispatch import actor_of, dispatch_email, mark_document_sent, new_dispatch_key
    from .order_pdf import build_order_pdf

    if storniert(order):
        raise ValueError("Ein stornierter Auftrag kann nicht per E-Mail versendet werden.")

    recipient = (to_email or "").strip() or get_order_recipient_email(order)
    if not recipient:
        raise ValueError("Keine E-Mail-Adresse hinterlegt und keine wurde manuell angegeben.")

    data = order_to_dict(order, db, include_sync_state=False)
    money = lambda x: f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"  # noqa: E731
    placeholders = {
        "{auftragsnummer}": order.order_number,
        "{gesamtbetrag}": money(data["gross_total"]),
        "{kundenname}": order.customer_name,
    }

    template = get_email_template(db, "order")
    subject_template = (template.subject_template if template else None) or DEFAULT_ORDER_EMAIL_SUBJECT
    body_template = (template.body_template if template else None) or DEFAULT_ORDER_EMAIL_BODY
    subject = apply_placeholders(subject_template, placeholders)
    body = apply_placeholders(body_template, placeholders)

    pdf_bytes = build_order_pdf(db, order)
    user_id, user_name = actor_of(user)
    result = dispatch_email(
        db, dispatch_key=dispatch_key or new_dispatch_key("auftrag"), document_type="auftrag",
        document_id=order.id, document_number=order.order_number, to=recipient, cc=cc_email,
        subject=subject, body_text=body, attachment_bytes=pdf_bytes,
        attachment_filename=f"{order.order_number}.pdf", user_id=user_id, user_name=user_name,
    )
    mark_document_sent(db, order, result)
    return order


def update_order_tax_key(db: Session, order: Order, tax_key_id: int) -> Order:
    """Setzt tax_key_id UND vat_rate zusammen aus dem gewählten
    Steuerschlüssel -- die eigentliche Summenberechnung (order_to_dict) liest
    weiterhin nur vat_rate und merkt vom Steuerschlüssel selbst nichts.

    Seit 1.8.82 (R4a Punkt 2) unter der Sperre der Auftragszeile: ab der ersten gültigen Rechnung ist der Steuerschlüssel
    gesperrt (OrderLocked, 409; app/order_locks.py::tax_lock_reason()) -- derselbe Schlüssel noch einmal geht durch."""
    invoices = lock_order_invoices(db, order.id)
    key = db.get(TaxKey, tax_key_id)
    if key is None:
        db.rollback()  # gibt die Sperre frei
        raise ValueError("Steuerschlüssel nicht gefunden.")
    reason = tax_lock_reason(invoices) if tax_key_id != order.tax_key_id else None
    if reason:
        db.rollback()
        raise OrderLocked(reason)
    order.tax_key_id = tax_key_id
    order.vat_rate = key.vat_rate
    db.commit()
    db.refresh(order)
    return order


def _validate_employees(db: Session, caseworker_employee_id: int | None, project_manager_employee_id: int | None,
                        *, bisher: Order | None = None):
    """Neu gewählte Mitarbeiter müssen aktiv sein. Seit 1.8.30 wird ein unverändert gespeicherter nicht
    erneut geprüft (bisher = der Auftrag vor dem Speichern): sonst ließ sich ein Auftrag, dessen
    Sachbearbeiter inzwischen inaktiv ist, nicht mehr speichern, ohne ihn zu ändern."""
    for employee_id, label, feld in ((caseworker_employee_id, "Sachbearbeiter", "caseworker_employee_id"),
                                     (project_manager_employee_id, "Projektleiter / Vorarbeiter", "project_manager_employee_id")):
        if employee_id is not None and (bisher is None or getattr(bisher, feld) != employee_id):
            employee = db.get(Employee, employee_id)
            if employee is None or not employee.active:
                raise ValueError(f"{label} wurde nicht gefunden oder ist inaktiv.")


def _copy_quote_scope_to_order(db: Session, order: Order, quote) -> None:
    meta, sections, layouts = ensure_quote_structure(db, quote)
    project = quote.project
    # Seit 1.8.80: der Kunde des Auftrags (Vertragspartner, beim Beauftragen festgehalten) -- der Abgleich zieht nur dessen
    # Stammdaten nach, er wechselt ihn nicht.
    customer = order.customer if order.customer_id is not None else project.customer
    prop = project.property

    customer_city = " ".join(x for x in [customer.postal_code, customer.city] if x)

    order.title = quote.title
    order.vat_rate = quote.vat_rate
    order.tax_key_id = quote.tax_key_id
    order.intro_text = quote.intro_text
    order.outro_text = quote.outro_text
    order.outro_text_2 = quote.outro_text_2
    if not order.contract_basis_manual:
        order.contract_basis = meta.contract_basis
    for key, value in customer_snapshot(customer).items():  # seit 1.12.0 eine Stelle, mit der Anschrift einzeln
        setattr(order, key, value)
    if prop:
        prop_city = " ".join(x for x in [prop.postal_code, prop.city] if x)
        order.property_name = prop.name
        order.property_address = _address(prop.street, prop_city)
    else:
        # Kein Objekt gewählt -- die Hauptadresse des Kunden gilt als Einsatzort, exakt wie
        # contract_to_dict() (app/maintenance_contracts.py) es für den Wartungsvertrag selbst
        # bereits synthetisiert. Vorher wurde hier None geschrieben: ein per Schnellauftrag
        # ohne Objekt erzeugter Auftrag zeigte dadurch gar kein Objekt, obwohl der zugehörige
        # Wartungsvertrag "Hauptadresse" anzeigt -- dieselbe Sache, zweimal unterschiedlich
        # dargestellt (siehe CLAUDE.md "Objekte: Hauptadressen kennzeichnen und ausblenden").
        order.property_name = "Hauptadresse"
        order.property_address = _address(customer.street, customer_city)
    order.quote_number_snapshot = quote.quote_number

    # Existing scope is replaced as one controlled synchronization transaction.
    for item in list(order.items):
        db.delete(item)
    db.flush()
    # Seit 1.8.71: Untertitel zeigen über parent_id auf ihren Titel -- erst die Verweise lösen, dann löschen. Vorher brach der
    # Abgleich unter PostgreSQL am Fremdschlüssel order_sections_parent_id_fkey ab (Befund Punkt 3e), SQLite merkte es nicht.
    old_sections = list(order.sections)
    for section in old_sections:
        section.parent_id = None
    db.flush()
    for section in old_sections:
        db.delete(section)
    db.flush()

    section_map: dict[int, int] = {}
    top = sorted([s for s in sections if s.parent_id is None], key=lambda x: (x.sort_order, x.id))
    children = sorted([s for s in sections if s.parent_id is not None], key=lambda x: (x.sort_order, x.id))
    for source in top + children:
        parent_snapshot_id = section_map.get(source.parent_id) if source.parent_id else None
        snap = OrderSection(
            order_id=order.id,
            parent_id=parent_snapshot_id,
            source_quote_section_id=source.id,
            title=source.title,
            description=source.description,
            sort_order=source.sort_order,
            section_number=source.section_number,
        )
        db.add(snap)
        db.flush()
        section_map[source.id] = snap.id

    # Keep quote ordering from the layout table, not the raw relationship order.
    quote_items = sorted(quote.items, key=lambda i: ((layouts.get(i.id).sort_order if layouts.get(i.id) else i.sort_order), i.id))
    for item in quote_items:
        layout = layouts.get(item.id)
        order_item = OrderItem(
            order_id=order.id,
            section_id=section_map.get(layout.section_id) if layout and layout.section_id else None,
            source_quote_item_id=item.id,
            sort_order=(layout.sort_order if layout else item.sort_order or 10),
            position_number=item.position_number,
            gaeb_oz=item.gaeb_oz,
            position_type=item.position_type,
            source_external_id=item.source_external_id,
            short_text=item.short_text,
            long_text=item.long_text,
            quantity=item.quantity,
            unit=item.unit,
            unit_price=item.unit_price,
            include_in_total=(layout.include_in_total if layout else True),
        )
        db.add(order_item)
        db.flush()
        source_calc = item.project_calculation
        if source_calc is not None:
            snap_calc = OrderItemCalculationSnapshot(
                order_item_id=order_item.id,
                site_time_minutes=source_calc.site_time_minutes,
                workshop_time_minutes=source_calc.workshop_time_minutes,
                labor_rate=source_calc.labor_rate,
                material_markup_pct=source_calc.material_markup_pct,
                equipment_cost=source_calc.equipment_cost,
                subcontractor_cost=source_calc.subcontractor_cost,
                other_cost=source_calc.other_cost,
                overhead_pct=source_calc.overhead_pct,
                risk_profit_pct=source_calc.risk_profit_pct,
                effective_sale_price=item.unit_price,
            )
            db.add(snap_calc)
            db.flush()
            for material in source_calc.materials:
                db.add(OrderItemMaterialSnapshot(
                    calculation_id=snap_calc.id,
                    article_number=material.article_number,
                    name=material.name,
                    unit=material.unit,
                    quantity=material.quantity,
                    waste_pct=material.waste_pct,
                    purchase_price=material.purchase_price,
                    price_basis=material.price_basis,
                ))


MUSTERVORGANG_TEXT = ("Ein Angebot eines Mustervorgangs wird nicht beauftragt – in der Projektliste unter „Nur Mustervorgänge“ über "
                      "„⋮ → Neuen Vorgang erstellen“ ein Projekt daraus anlegen und dort beauftragen.")


class MustervorgangNichtBeauftragbar(ValueError):
    """Seit 1.9.117 (Stufe 5, R1, Punkt 7, F6): das Angebot gehört zu einem Mustervorgang (Project.is_template) -- 409."""


def create_order_from_quote(
    db: Session, quote_id: int, *, order_date: date, execution_start: date | None,
    execution_end: date | None, caseworker_employee_id: int | None,
    project_manager_employee_id: int | None, payment_terms: str | None,
    remarks: str | None, actor_name: str = "System",
    contract_draft: bool = True, commit: bool = True,
) -> Order:
    """contract_draft (seit 1.8.33): False beim Schnellauftrag (app/quick_service_orders.py) -- dort
    entsteht kein automatischer Vertragsentwurf; von Hand bleibt er auf der Auftragsseite möglich. Seit 1.9.124 beginnt jeder Auftrag mit
    „läuft“ (bis 1.9.123 konnte der Aufrufer einen Startwert schicken, der Dialog des Angebots bot „Arbeitsvorbereitung“ an).
    commit=False (seit 1.9.240, Kranvermietung): nur flush -- der Aufrufer committet Auftrag, Revision und was er dazu anlegt zusammen."""
    existing = db.scalar(select(Order).where(Order.source_quote_id == quote_id))
    if existing is not None:
        raise ValueError(f"Aus diesem Angebot existiert bereits Auftrag {existing.order_number}. Änderungen können in diesen Auftrag übernommen werden.")
    quote = load_quote(db, quote_id)
    if quote is None:
        raise ValueError("Angebot nicht gefunden.")
    if not quote.items:
        raise ValueError("Das Angebot enthält keine Positionen und kann nicht beauftragt werden.")
    # Seit 1.9.117 (F6): ein Mustervorgang ist eine Vorlage -- sein Angebot wird nicht beauftragt (bis 1.9.116 ging das; delete_project() und
    # duplicate_project() nehmen an, ein Mustervorgang habe nie einen Auftrag). Vor dem ersten Schreiben.
    if quote.project.is_template:
        raise MustervorgangNichtBeauftragbar(MUSTERVORGANG_TEXT)
    meta, _, _ = ensure_quote_structure(db, quote, commit=commit)
    project = quote.project
    # Seit 1.8.80: Sperre der Projektzeile -- ein gleichzeitiger Kundenwechsel am Projekt (check_client_change()) nimmt sie
    # zuerst; der Auftrag hält danach den Kunden, der dann am Projekt steht (frisch gelesen).
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    db.refresh(project)

    if caseworker_employee_id is None:
        assignment = db.scalar(select(QuoteEmployeeAssignment).where(QuoteEmployeeAssignment.quote_id == quote.id))
        if assignment is not None:
            caseworker_employee_id = assignment.caseworker_employee_id
    _validate_employees(db, caseworker_employee_id, project_manager_employee_id)

    order = Order(
        order_number=issue_number(db, "order"),
        project_id=project.id,
        source_quote_id=quote.id,
        quote_number_snapshot=quote.quote_number,
        title=quote.title,
        status=LAEUFT,
        vat_rate=quote.vat_rate,
        tax_key_id=quote.tax_key_id,
        intro_text=quote.intro_text,
        outro_text=quote.outro_text,
        outro_text_2=quote.outro_text_2,
        contract_basis=meta.contract_basis,
        contract_basis_manual=False,
        customer_id=project.customer_id,  # seit 1.8.80: der Vertragspartner, festgehalten
        customer_name=project.customer.name,
        customer_number=project.customer.customer_number,
        customer_address=None,
        property_name=project.property.name if project.property else None,
        property_address=None,
        order_date=order_date,
        execution_start=execution_start,
        execution_end=execution_end,
        # Seit 1.8.32 übernommen -- vorher ging der Freitext des Angebots hier verloren.
        execution_period=meta.execution_period,
        payment_terms=payment_terms if payment_terms is not None else meta.payment_terms,
        remarks=remarks,
        caseworker_employee_id=caseworker_employee_id,
        project_manager_employee_id=project_manager_employee_id,
    )
    db.add(order)
    db.flush()
    _copy_quote_scope_to_order(db, order, quote)
    # Seit 1.8.32: Vertragsentwurf, wenn es für die Vertragsgrundlage eine Vorlage gibt -- in derselben
    # Transaktion. Lokal importiert: app/contract_templates.py importiert aus diesem Modul.
    if contract_draft:
        from .contract_templates import create_contract_draft_if_template
        create_contract_draft_if_template(db, order, actor_name=actor_name)

    quote.status = "beauftragt"
    # Seit 1.9.125 ergibt sich der Projektstatus aus den Daten (app/akte.py) -- bis 1.9.124 setzte jede Beauftragung ihn auf „beauftragt“.
    create_order_revision(db, order, reason="Erstbeauftragung aus Angebot", source="quote", actor_name=actor_name)
    if commit:
        db.commit()  # seit 1.8.110 Auftrag und Revision 1 in einem Commit
    else:
        db.flush()
    return load_order(db, order.id)


class SyncBlockedError(ValueError):
    """Abgleich mit dem Angebot gesperrt (seit 1.8.71): Auftrag storniert oder abgeschlossen, oder an den Positionen hängt
    etwas -- Router 409 mit dem Grund."""


SYNC_BLOCKED_STATUSES = {"storniert": "Der Auftrag ist storniert", "abgeschlossen": "Der Auftrag ist abgeschlossen"}


def sync_block_reasons(db: Session, order: Order) -> list[str]:
    """Warum der Abgleich mit dem Angebot gesperrt ist (seit 1.8.71, Befund „Vor dem Echtbetrieb“ Punkt 3,
    docs/archiv/befund-vor-echtbetrieb.md) -- leer: erlaubt. Der Abgleich ersetzt alle Positionen (neue IDs); was an einer
    hängt, verlöre sie: Rechnungspositionen (jeder Status und jede Art, auch Entwurf, Storno und stornierte -- ein pauschaler
    Abschlag ohne Positionsbezug nicht), Zeitbuchungen und Gruppenbuchungen, Material der Arbeitsvorbereitung (entsteht aus
    der Kalkulation der Positionen, mit Disposition). Vertrag und Abnahme sperren getrennt (ContractSignedError,
    AcceptanceExistsError)."""
    reasons = []
    if status_wert(order.status) in SYNC_BLOCKED_STATUSES:  # seit 1.9.124 wie jede Statusregel ohne Groß-/Kleinschreibung (F20)
        reasons.append(SYNC_BLOCKED_STATUSES[status_wert(order.status)])
    item_ids = select(OrderItem.id).where(OrderItem.order_id == order.id)
    reasons += [f"an den Positionen {verb} {what}" for verb, what in _attached(db, item_ids)]
    # Seit 1.8.83 (R4a Punkt 3): Nachträge stehen nicht im Angebot -- der Abgleich ersetzte alle Positionen und löschte sie.
    addenda = list(db.scalars(select(OrderItem.position_number).where(OrderItem.order_id == order.id,
                                                                      OrderItem.is_addendum.is_(True))
                              .order_by(OrderItem.sort_order, OrderItem.id)))
    if addenda:
        reasons.append(f"am Auftrag steht der Nachtrag {addenda[0]}, den der Abgleich löschen würde" if len(addenda) == 1
                       else f"am Auftrag stehen die Nachträge {', '.join(addenda)}, die der Abgleich löschen würde")
    # Seit 1.8.82 (R4a Punkt 2, app/order_locks.py): nach der Schlussrechnung ist alles gesperrt, ab der ersten gültigen Rechnung
    # der Steuersatz -- auch eine, die an keiner Position hängt (pauschaler Abschlag, Aufwand), oder eine Schlussrechnung ohne
    # Positionen.
    invoices = list(db.scalars(select(Invoice).where(Invoice.order_id == order.id).order_by(Invoice.id)))
    final = closing_invoices(invoices)  # seit 1.8.86 auch eine abschließende Rechnung aus Aufwand
    if final:
        what = "die Schlussrechnung" if final[0].invoice_type == "schluss" else "die abschließende Rechnung aus Aufwand"
        reasons.append(f"{what} {', '.join(i.invoice_number for i in final)} ist festgeschrieben")
    elif valid_invoices(invoices):
        quote = db.get(Quote, order.source_quote_id) if order.source_quote_id is not None else None
        if quote is not None and (quote.tax_key_id != order.tax_key_id or Decimal(quote.vat_rate) != Decimal(order.vat_rate)):
            numbers = ", ".join(i.invoice_number for i in valid_invoices(invoices))
            reasons.append(f"der Steuersatz ist gesperrt, am Auftrag besteht eine festgeschriebene Rechnung ({numbers}) -- "
                           "das Angebot hat einen anderen Steuerschlüssel")
    return reasons


def _attached(db: Session, item_ids) -> list[tuple[str, str]]:
    """Was an den Positionen (item_ids: Abfrage oder Liste) hängt, je (Verb, Text) -- Rechnungspositionen jedes Status und jeder
    Art, Zeit- und Gruppenbuchungen, Material der Arbeitsvorbereitung (auch über die Kalkulation). Bis 1.8.82 Teil von
    sync_block_reasons(), seit 1.8.83 auch für das Entfernen eines Nachtrags (addendum_lock_reason())."""
    found = []
    invoices = db.execute(
        select(Invoice.id, Invoice.invoice_number).join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
        .where(InvoiceItem.source_order_item_id.in_(item_ids)).distinct().order_by(Invoice.id)
    ).all()
    if invoices:
        entwuerfe = sum(1 for _, number in invoices if not number)
        labels = [number for _, number in invoices if number] + (
            [f"{entwuerfe} Entwurf" if entwuerfe == 1 else f"{entwuerfe} Entwürfe"] if entwuerfe else [])
        found.append(("hängen", f"Rechnungen ({', '.join(labels)})"))
    entries = db.scalar(select(func.count()).select_from(TimeEntry).where(TimeEntry.order_item_id.in_(item_ids)))
    groups = db.scalar(select(func.count()).select_from(TimeEntryGroup).where(TimeEntryGroup.order_item_id.in_(item_ids)))
    if entries or groups:
        teile = [f"{entries} Zeitbuchung{'' if entries == 1 else 'en'}"] if entries else []
        teile += [f"{groups} Gruppenbuchung{'' if groups == 1 else 'en'}"] if groups else []
        found.append(("hängen", " und ".join(teile)))
    snapshot_ids = (select(OrderItemMaterialSnapshot.id)
                    .join(OrderItemCalculationSnapshot, OrderItemCalculationSnapshot.id == OrderItemMaterialSnapshot.calculation_id)
                    .where(OrderItemCalculationSnapshot.order_item_id.in_(item_ids)))
    materials = db.scalar(select(func.count()).select_from(WorkPreparationMaterial).where(
        WorkPreparationMaterial.source_order_item_id.in_(item_ids)
        | WorkPreparationMaterial.source_material_snapshot_id.in_(snapshot_ids)))
    if materials:
        found.append(("hängt", f"Material der Arbeitsvorbereitung ({materials} Zeile{'' if materials == 1 else 'n'})"))
    return found


def sync_block_text(db: Session, order: Order) -> str | None:
    """Die Begründung für Router (409) und Oberfläche -- None: der Abgleich ist (von hier aus) erlaubt."""
    reasons = sync_block_reasons(db, order)
    if not reasons:
        return None
    return ("Der Abgleich mit dem Angebot ist gesperrt: " + "; ".join(reasons)
            + ". Änderungen (z. B. Nachträge) direkt am Auftrag erfassen.")


def sync_order_from_source_quote(db: Session, order: Order, *, actor_name: str = "System", reason: str | None = None) -> Order:
    # Seit 1.8.34: nach der Unterschrift unter dem Vertrag gesperrt (ContractSignedError, Router 409).
    ensure_contract_not_signed(db, order.id, "der Abgleich mit dem Angebot")
    # Seit 1.8.46: ebenso, solange eine nicht verworfene Abnahme besteht (AcceptanceExistsError, Router 409). Sperrt
    # die Zeile des Auftrags -- eine gleichzeitig erfasste Abnahme wartet, bis der Abgleich durch ist, und umgekehrt.
    ensure_no_active_acceptance(db, order.id, "der Abgleich mit dem Angebot")
    # Seit 1.8.71: ebenso bei storniertem oder abgeschlossenem Auftrag und sobald an den Positionen etwas hängt (Router 409).
    # Vorher zeigten Rechnung und Zeitbuchung danach ins Leere (SQLite) bzw. brach der Abgleich ab (PostgreSQL).
    blocked = sync_block_text(db, order)
    if blocked:
        raise SyncBlockedError(blocked)
    quote = load_quote(db, order.source_quote_id)
    if quote is None:
        raise ValueError("Quellangebot nicht gefunden.")
    if not quote.items:
        raise ValueError("Das Quellangebot enthält keine Positionen.")
    if order_matches_source_quote(db, order):
        return order

    # Material der Arbeitsvorbereitung hängt an den Positionen und sperrt oben -- eine Arbeitsvorbereitung ohne Material
    # bekommt nach dem Abgleich das Material der neuen Positionen (refresh_preparation_materials() unten).
    from .work_preparation import refresh_preparation_materials

    _copy_quote_scope_to_order(db, order, quote)
    quote.status = "beauftragt"
    # Seit 1.8.71 bleibt der Projektstatus, wie er ist (vorher ohne Bedingung "beauftragt", Befund 3d).
    create_order_revision(
        db,
        order,
        reason=(reason or f"Auftragsstand aus {quote.quote_number} aktualisiert"),
        source="quote_sync",
        actor_name=actor_name,
    )
    db.commit()  # seit 1.8.110 Abgleich und Revision in einem Commit
    refresh_preparation_materials(db, order.id)
    return load_order(db, order.id)


# Seit 1.9.128 (Befund F2): nach der Schlussrechnung bleibt an den Auftragsdaten nur frei, was nicht aufs Dokument geht.
FREI_NACH_SCHLUSS = frozenset({"caseworker_employee_id", "remarks"})


def update_order_header(db: Session, order: Order, **values) -> Order:
    """Teil-Update der Auftragsdaten. Seit 1.9.128 (F2) unter der Sperre der Auftragszeile: nach der Schlussrechnung (bzw. der abschließenden
    Rechnung aus Aufwand) ist gesperrt, was auf ein Dokument geht (OrderLocked, 409) -- Sachbearbeiter und Bemerkungen bleiben frei."""
    if "status" in values:  # seit 1.9.124 nur über app/auftragsstatus.py::status_aendern() (das Schema lehnt ihn schon ab, 422)
        raise ValueError("Der Status eines Auftrags ändert sich nur über Pausieren, Fortsetzen, Abschließen und Stornieren.")
    if set(values) - FREI_NACH_SCHLUSS:
        reason = final_lock_reason(lock_order_invoices(db, order.id))
        if reason:
            raise OrderLocked(reason + " Sachbearbeiter und Bemerkungen bleiben änderbar.")
    _validate_employees(db, values.get("caseworker_employee_id"), values.get("project_manager_employee_id"), bisher=order)
    for key, value in values.items():
        setattr(order, key, value)
    db.commit()
    return load_order(db, order.id)


def update_order_item(db: Session, order_id: int, item_id: int, **values) -> Order:
    """Seit 1.8.82 (R4a Punkt 2) unter der Sperre der Auftragszeile, mit den Sperren aus app/order_locks.py: Einheitspreis,
    Einheit und "in Summe" einer abgerechneten Position, nach der Schlussrechnung alles (OrderLocked, 409). Die Position wird nach
    der Sperre frisch geladen -- verglichen wird mit dem Stand nach einer gleichzeitigen Änderung."""
    invoices = lock_order_invoices(db, order_id)
    item = db.scalar(select(OrderItem).where(OrderItem.id == item_id).execution_options(populate_existing=True))
    if item is None or item.order_id != order_id:
        db.rollback()  # gibt die Sperre frei
        raise ValueError("Auftragsposition nicht gefunden.")
    reason = item_change_reason(db, invoices, item, values)
    if reason:
        db.rollback()
        raise OrderLocked(reason)
    for key, value in values.items():
        setattr(item, key, value)
    # Keep the effective snapshot sales price aligned with direct EP edits.
    if item.calculation_snapshot is not None and "unit_price" in values:
        item.calculation_snapshot.effective_sale_price = values["unit_price"]
    # Seit 1.8.99 kein Commit davor: der Materialbedarf (Menge je Einheit x Menge der Position) entsteht noch unter der Sperre der
    # Auftragszeile -- bis 1.8.98 nach dem Commit, eine gleichzeitige Änderung einer anderen Position konnte ihn veralten lassen.
    db.flush()
    from .work_preparation import refresh_preparation_materials
    refresh_preparation_materials(db, order_id)
    db.commit()  # ohne Arbeitsvorbereitung committet refresh_preparation_materials() nicht
    return load_order(db, order_id)


ADDENDUM_PREFIX = "N"


def addendum_create_reason(order: Order, invoices: list[Invoice]) -> str | None:
    """Warum kein Nachtrag mehr angelegt werden kann (seit 1.8.83) -- nach der Schlussrechnung, am stornierten Auftrag."""
    if storniert(order):
        return "Der Auftrag ist storniert – ein Nachtrag ist nicht mehr möglich."
    return final_lock_reason(invoices)


def addendum_lock_reason(db: Session, item: OrderItem, invoices: list[Invoice]) -> str | None:
    """Warum dieser Nachtrag nicht (mehr) entfernt werden kann -- nach der Schlussrechnung, oder etwas hängt an ihm."""
    final = final_lock_reason(invoices)
    if final:
        return final
    attached = _attached(db, [item.id])
    if attached:
        return (f"Der Nachtrag {item.position_number} lässt sich nicht entfernen: an ihm "
                + "; ".join(f"{verb} {what}" for verb, what in attached) + ".")
    return None


def add_order_addendum(db: Session, order_id: int, *, short_text: str, long_text: str, quantity, unit: str, unit_price,
                       include_in_total: bool = True, actor_name: str = "System") -> Order:
    """Nachtrag am Auftrag (seit 1.8.83, R4a Punkt 3): eine gekennzeichnete Position (OrderItem.is_addendum, Nummer "N1", "N2" …,
    hinter allen anderen), die jede folgende Rechnung und die Schlussrechnung wie jede andere Position übernehmen -- vorher gab es
    Nachträge nur als freie Position in einer einzelnen Rechnung (keine spätere übernahm oder zog sie ab). Unter der Sperre der
    Auftragszeile, nicht nach einer gültigen Schlussrechnung und nicht am stornierten Auftrag (OrderLocked, 409). Mit Revision."""
    invoices = lock_order_invoices(db, order_id)
    order = db.get(Order, order_id)
    if order is None:
        db.rollback()  # gibt die Sperre frei
        raise ValueError("Auftrag nicht gefunden.")
    reason = addendum_create_reason(order, invoices)
    if reason:
        db.rollback()
        raise OrderLocked(reason)
    items = list(db.scalars(select(OrderItem).where(OrderItem.order_id == order_id)))
    numbers = [int(i.position_number[len(ADDENDUM_PREFIX):]) for i in items if i.is_addendum
               and i.position_number.startswith(ADDENDUM_PREFIX) and i.position_number[len(ADDENDUM_PREFIX):].isdigit()]
    number = f"{ADDENDUM_PREFIX}{max(numbers, default=0) + 1}"
    db.add(OrderItem(
        order_id=order_id, section_id=None, source_quote_item_id=None,
        sort_order=max((i.sort_order for i in items), default=0) + 10, position_number=number, gaeb_oz=None,
        position_type="normal", short_text=short_text.strip(), long_text=long_text or "", quantity=quantity, unit=unit,
        unit_price=unit_price, include_in_total=include_in_total, is_addendum=True,
    ))
    create_order_revision(db, order, reason=f"Nachtrag {number} angelegt", actor_name=actor_name)
    db.commit()  # seit 1.8.110 Nachtrag und Revision in einem Commit, unter der Sperre der Auftragszeile
    return load_order(db, order_id)


def remove_order_addendum(db: Session, order_id: int, item_id: int, *, actor_name: str = "System") -> Order:
    """Einen Nachtrag wieder entfernen (seit 1.8.83) -- nur einen Nachtrag, an dem nichts hängt (Rechnung jeder Art und jedes
    Status, Zeit- oder Gruppenbuchung, Material der Arbeitsvorbereitung) und nicht nach der Schlussrechnung (OrderLocked, 409).
    Positionen aus dem Angebot bleiben dem Abgleich vorbehalten. Unter der Sperre der Auftragszeile, mit Revision."""
    invoices = lock_order_invoices(db, order_id)
    item = db.scalar(select(OrderItem).where(OrderItem.id == item_id).execution_options(populate_existing=True))
    if item is None or item.order_id != order_id:
        db.rollback()  # gibt die Sperre frei
        raise ValueError("Auftragsposition nicht gefunden.")
    if not item.is_addendum:
        db.rollback()
        raise OrderLocked("Entfernen lässt sich nur ein Nachtrag – die Positionen aus dem Angebot ändert der Abgleich.")
    reason = addendum_lock_reason(db, item, invoices)
    if reason:
        db.rollback()
        raise OrderLocked(reason)
    number = item.position_number
    db.delete(item)
    create_order_revision(db, db.get(Order, order_id), reason=f"Nachtrag {number} entfernt", actor_name=actor_name)
    db.commit()  # seit 1.8.110 in einem Commit
    return load_order(db, order_id)


def update_order_section(db: Session, order_id: int, section_id: int, *, title: str, description: str | None) -> Order:
    """Seit 1.8.82 (R4a Punkt 2): nach einer gültigen Schlussrechnung gesperrt (OrderLocked, 409), unter der Sperre der
    Auftragszeile."""
    invoices = lock_order_invoices(db, order_id)
    section = db.scalar(select(OrderSection).where(OrderSection.id == section_id).execution_options(populate_existing=True))
    if section is None or section.order_id != order_id:
        db.rollback()  # gibt die Sperre frei
        raise ValueError("Auftragstitel nicht gefunden.")
    reason = final_lock_reason(invoices)
    if reason and (section.title, section.description) != (title.strip(), description):
        db.rollback()
        raise OrderLocked(reason)
    section.title = title.strip()
    section.description = description
    db.commit()
    return load_order(db, order_id)


def list_order_revisions(db: Session, order_id: int) -> list[OrderRevision]:
    return list(db.scalars(select(OrderRevision).where(OrderRevision.order_id == order_id).order_by(OrderRevision.revision_number.desc(), OrderRevision.id.desc())).all())


def ensure_existing_order_revisions(db: Session) -> int:
    """Legt für Bestandsaufträge aus <=0.8 einmalig Revision 1 an."""
    created = 0
    order_ids = list(db.scalars(select(Order.id).order_by(Order.id)).all())
    for order_id in order_ids:
        exists = db.scalar(select(OrderRevision.id).where(OrderRevision.order_id == order_id).limit(1))
        if exists is not None:
            continue
        order = load_order(db, order_id)
        if order is None:
            continue
        create_order_revision(
            db, order,
            reason="Bestandsauftrag beim Update auf 0.8.1 übernommen",
            source="migration",
            actor_name="System",
        )
        db.commit()  # seit 1.8.110 committet create_order_revision() nicht mehr selbst
        created += 1
    return created
