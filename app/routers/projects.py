"""Router: projects

Automatisch aus app/main.py in Version 1.0.7 extrahiert (main.py-Aufteilung,
siehe README). Enthaelt 9 Endpunkt(e) und 1 interne Hilfsfunktion(en), unveraendert
uebernommen -- reine Verschiebung, keine Verhaltensaenderung.
"""

from datetime import datetime

from fastapi import APIRouter
from pathlib import Path
from fastapi import Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session, selectinload

from ..akte import PROJEKTSTATUS_NAMEN, akte_kontext, hauptaktion, projekt_status, projekt_status_alle, soll_stunden
from .. import akte_verlauf
from ..dateiauslieferung import gespeicherter_typ
from ..archivschutz import archiv_vorab
from ..database import get_db
from ..document_categories import resolve_category_id
from ..invoices import invoice_overview_rows, invoice_summary_for_order, list_invoices_for_project
from ..models import AppUser, Customer, Order, Project, ProjectDocument, ProjectPipelineColumn, ProjectProfile, Property, Quote
from ..option_settings import default_option_value
from ..orders import change_orders_customer, load_order, order_to_dict
from ..permissions import GELD_DOKUMENTE, ROLE_OFFICE_AUFTRAG, darf_geld, require_min_role
from ..project_documents import MAX_UPLOAD_BYTES, make_stored_filename, project_directory
from ..project_participants import ClientChangeConflict, check_client_change
from ..project_pipeline_columns import default_pipeline_column_id
from ..projects import ProjektVerwendet, delete_project, duplicate_project, ensure_quote_structure, load_project, load_quote, next_project_number, next_quote_number, quote_to_dict, set_project_archived
from ..service_reports import count_reports_for_order
from ..schemas import InvoiceOverviewOut, OrderListOut, ProjectCreate, ProjectDetailOut, ProjectDocumentOut, ProjectDuplicateRequest, ProjectListOut, ProjectPipelineColumnMove, ProjectUpdate, QuoteCreate, QuoteListOut, QuoteOut
from ..settings import load_general_settings
from ..ids import Id

from .project_documents import _project_document_out

# Seit 1.10.23 (Antwort F10): eine schreibende Anfrage an einen Vorgang im Archiv endet vor dem Endpunkt mit 409 -- vor jeder Datei und Mail
# (app/archivschutz.py; die Zuordnung Pfadparameter -> Tabelle prüft tests/test_v793_archivschutz.py)
router = APIRouter(dependencies=[archiv_vorab(project_id="projects")])

# Seit "Rechtekonzept" (siehe CLAUDE.md): Projekte/Mustervorgänge sind Büro-/Admin-Bereich --
# geprüft, kein Endpunkt dieser Datei wird von einer Monteur-Vorlage aufgerufen.
_role_dep = Depends(require_min_role(ROLE_OFFICE_AUFTRAG))

def _ensure_project_profile(db: Session, project_id: int, category: str | None = None) -> ProjectProfile:
    profile = db.scalar(select(ProjectProfile).where(ProjectProfile.project_id == project_id))
    if profile is None:
        profile = ProjectProfile(project_id=project_id, category=category or default_option_value(db, "project_categories"))
        db.add(profile)
        db.flush()
    elif category is not None:
        profile.category = category or None
    return profile


def _project_to_list_out(p: Project, status: str | None = None) -> "ProjectListOut":
    """Gemeinsamer Baustein für archive/unarchive/duplicate -- dieselbe
    Feldbefüllung wie _list_projects(), aber für ein einzelnes, bereits
    geladenes Projekt statt eine ganze Liste. Seit 1.9.125 der Status abgeleitet (app/akte.py): die Liste gibt ihn gesammelt mit, sonst
    wird er hier für das eine Projekt bestimmt."""
    if status is None:
        status = projekt_status(object_session(p), p)
    return ProjectListOut(
        id=p.id, project_number=p.project_number, name=p.name, status=status, status_label=PROJEKTSTATUS_NAMEN.get(status, status),
        customer_id=p.customer_id, customer_name=p.customer.name, property_id=p.property_id,
        property_name=p.property.name if p.property else None,
        category=p.profile.category if p.profile else None,
        pipeline_column_id=p.pipeline_column_id,
        quote_count=len(p.quotes), order_count=len(p.orders), document_count=len(p.documents),
        archived=p.archived,
    )


def _list_projects(db: Session, *, is_template: bool, include_archived: bool = False) -> list[ProjectListOut]:
    query = select(Project).options(
        selectinload(Project.customer),
        selectinload(Project.property),
        selectinload(Project.quotes),
        selectinload(Project.orders),
        selectinload(Project.documents),
        selectinload(Project.profile),
    ).where(Project.is_template == is_template)
    if not include_archived:
        query = query.where(Project.archived == False)  # noqa: E712 -- SQLAlchemy-Vergleich, kein Python-Bool-Vergleich
    projects = db.scalars(query.order_by(Project.id.desc())).all()
    status = projekt_status_alle(db, [p.id for p in projects])  # seit 1.9.125 je Art eine Abfrage für alle Projekte
    return [_project_to_list_out(p, status[p.id]) for p in projects]


@router.get("/api/projects", response_model=list[ProjectListOut])
def list_projects(include_archived: bool = False, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    """Zeigt bewusst NUR normale Projekte -- Mustervorgänge (is_template=True)
    haben eine eigene Übersicht (siehe list_project_templates unten), damit
    sie nicht aus Versehen wie ein echtes Projekt bearbeitet werden."""
    return _list_projects(db, is_template=False, include_archived=include_archived)


@router.get("/api/project-templates", response_model=list[ProjectListOut])
def list_project_templates(include_archived: bool = False, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    return _list_projects(db, is_template=True, include_archived=include_archived)


@router.post("/api/projects/{project_id}/archive", response_model=ProjectListOut)
def archive_project_endpoint(project_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    project = load_project(db, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    set_project_archived(db, project, True, user_id=_role.id)
    return _project_to_list_out(project)


@router.post("/api/projects/{project_id}/unarchive", response_model=ProjectListOut)
def unarchive_project_endpoint(project_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    project = load_project(db, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    set_project_archived(db, project, False, user_id=_role.id)
    return _project_to_list_out(project)


@router.delete("/api/projects/{project_id}")
def delete_project_endpoint(project_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    project = load_project(db, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    try:
        delete_project(db, project)
    except ProjektVerwendet as e:  # seit 1.9.346 (E8): Aufgaben am Projekt
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"deleted": True}


@router.post("/api/projects/{project_id}/duplicate", response_model=ProjectListOut)
def duplicate_project_endpoint(project_id: Id, payload: ProjectDuplicateRequest, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    """Gemeinsamer Endpunkt für 'Vorgang kopieren', 'als Mustervorgang
    speichern' und 'neuen Vorgang aus Muster erstellen' -- der Quellstatus
    (ob is_template) spielt keine Rolle, nur payload.as_template bestimmt
    das Ergebnis. Damit lässt sich z.B. auch ein Muster in ein weiteres
    Muster duplizieren, falls das je gebraucht wird."""
    source = load_project(db, project_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    new_project = duplicate_project(db, source, as_template=payload.as_template)
    return _project_to_list_out(new_project)


@router.post("/api/projects", response_model=ProjectListOut)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    customer = db.get(Customer, payload.customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")
    if customer.archiviert_am is not None:  # seit 1.10.11: ein Kunde im Archiv bekommt keinen neuen Vorgang (erst zurückholen)
        raise HTTPException(status_code=409, detail="Der Kunde ist im Archiv – erst unter „Aufbewahrung → Archiv“ zurückholen.")
    property_obj = None
    if payload.property_id is not None:
        property_obj = db.get(Property, payload.property_id)
        if property_obj is None or property_obj.customer_id != payload.customer_id:
            raise HTTPException(status_code=422, detail="Objekt gehört nicht zum ausgewählten Kunden.")
    data = payload.model_dump(exclude={"category", "status"})
    project = Project(project_number=next_project_number(db), pipeline_column_id=default_pipeline_column_id(db), **data)
    db.add(project)
    db.flush()
    _ensure_project_profile(db, project.id, payload.category)
    db.commit()
    project = db.scalar(select(Project).options(
        selectinload(Project.customer), selectinload(Project.property), selectinload(Project.quotes), selectinload(Project.orders),
        selectinload(Project.documents), selectinload(Project.profile),
    ).where(Project.id == project.id))
    return ProjectListOut(
        id=project.id, project_number=project.project_number, name=project.name, status="anfrage",
        status_label=PROJEKTSTATUS_NAMEN["anfrage"],  # seit 1.9.125: ein neues Projekt hat weder Angebot noch Auftrag
        customer_id=project.customer_id, customer_name=project.customer.name,
        property_id=project.property_id, property_name=project.property.name if project.property else None,
        category=project.profile.category if project.profile else None,
        pipeline_column_id=project.pipeline_column_id,
        quote_count=len(project.quotes), order_count=len(project.orders),
        document_count=len(project.documents),
    )


@router.put("/api/projects/{project_id}", response_model=ProjectDetailOut)
def update_project(project_id: Id, payload: ProjectUpdate, db: Session = Depends(get_db, scope="function"), user: AppUser = _role_dep):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    customer = db.get(Customer, payload.customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")
    if payload.customer_id != project.customer_id and customer.archiviert_am is not None:  # seit 1.10.11: kein Wechsel ins Archiv
        raise HTTPException(status_code=409, detail="Der Kunde ist im Archiv – erst unter „Aufbewahrung → Archiv“ zurückholen.")
    prop = None
    # Seit 1.8.70 nur für einen neu gewählten Kunden oder ein neu gewähltes Objekt: ein Vorgang aus einem Schnellauftrag oder
    # Wartungsvertrag kann bewusst bestätigt am Objekt eines anderen Kunden hängen (app/zugehoerigkeit.py) -- unverändert
    # gespeichert blockiert das nicht jedes Speichern des Projekts.
    changed = payload.customer_id != project.customer_id or payload.property_id != project.property_id
    if payload.property_id is not None and changed:
        prop = db.get(Property, payload.property_id)
        if prop is None or prop.customer_id != payload.customer_id:
            raise HTTPException(status_code=422, detail="Objekt gehört nicht zum ausgewählten Kunden.")
    try:
        # Seit 1.8.41: ist der neue Kunde hier schon Beteiligter, stünde der Auftraggeber doppelt da -- 409 mit Namen.
        # Seit 1.8.44 zuerst: ein Auftrag mit festgeschriebenem Vertrag sperrt den Wechsel -- 409.
        # Seit 1.8.79 davor: eine festgeschriebene Rechnung am Projekt sperrt ihn ebenso (unter der Sperre der Auftragszeilen).
        # Seit 1.8.80: mit Auftrag nur zusammen mit dessen Vertragspartner und mit Begründung (customer_change_reason).
        check_client_change(db, project, payload.customer_id, reason=payload.customer_change_reason)
        if payload.customer_id != project.customer_id:
            change_orders_customer(db, project.id, customer, reason=payload.customer_change_reason or "",
                                   user_id=getattr(user, "id", None), user_name=getattr(user, "display_name", None)
                                   or getattr(user, "username", None))
    except ClientChangeConflict as e:
        db.rollback()  # gibt die Sperre der Auftragszeilen frei
        raise HTTPException(status_code=409, detail=str(e))
    project.customer_id = payload.customer_id
    project.property_id = payload.property_id
    project.name = payload.name
    project.description = payload.description  # seit 1.9.125 ohne Status (abgeleitet, app/akte.py)
    _ensure_project_profile(db, project.id, payload.category)
    db.commit()
    return get_project_detail(project_id, db)


@router.get("/api/projects/{project_id}/akte")
def get_project_akte(project_id: Id, auftrag: Id | None = None, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    """Seit 1.9.128 (Stufe 5, R2, Punkt 2): was die Akte /projects/{id} beim Laden braucht -- Auftragswahl, Phasen, was ansteht, Termine, Stand der
    Ausführung, Befunde, Zähler der Reiter (app/akte.py::akte_kontext()) und die Hauptaktion je Phase und Rolle (hier: darf_geld()). Ein Auftrag
    eines anderen Projekts 404."""
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    try:
        kontext = akte_kontext(db, project, auftrag, _role.id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    haupt = kontext.pop("_haupt")
    kontext["hauptaktion"] = hauptaktion(haupt["phase"], hat_angebot=haupt["hat_angebot"], verweigert=haupt["verweigert"],
                                         geschlossen=haupt["geschlossen"], geld=darf_geld(_role), muster=haupt["muster"])
    return kontext


@router.get("/api/projects/{project_id}/verlauf")
def get_project_verlauf(project_id: Id, auftrag: Id | None = None, art: list[str] = Query(default=[]), vor: datetime | None = None,
                        db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    """Seit 1.9.127 (Stufe 5, R2, Punkt 4): der Verlauf der Akte -- ein Strom aus Änderungs- und Versandprotokoll mit Filter nach Art und Auftrag,
    eine Zeile je Aktion (app/akte_verlauf.py). Geschwärzt wie /api/audit-logs; „Zustellung nachtragen“ an Rechnung und Mahnung nach darf_geld()."""
    from ..email_dispatch import list_dispatches
    from ..models import AuditLog
    from .audit import sichtbar

    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    unbekannt = [a for a in art if a not in akte_verlauf.ARTEN]
    if unbekannt:
        raise HTTPException(status_code=422, detail=f"Unbekannte Art: {', '.join(unbekannt)}.")
    if auftrag is not None and db.scalar(select(Order.project_id).where(Order.id == auftrag)) != project_id:
        raise HTTPException(status_code=404, detail="Auftrag nicht gefunden.")
    stmt = select(AuditLog).where(AuditLog.project_id == project_id, AuditLog.entity_type.not_in(akte_verlauf.NICHT_IM_STROM))
    if vor is not None:
        stmt = stmt.where(AuditLog.occurred_at < vor)
    # seit 1.9.136 über zeilen_seite(): eine Aktion, die über die Grenze reicht, macht die Seite größer statt sie leer zu lassen
    zeilen, weitere = akte_verlauf.zeilen_seite(db, stmt.order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc()))
    versand = list_dispatches(db, project_id=project_id, limit=1000)["items"]
    versand = [e for e in versand if (vor is None or e["created_at"] < vor) and (not weitere or e["created_at"] >= zeilen[-1].occurred_at)]
    for e in versand:  # wie GET /api/email-dispatches (seit 1.9.111): Rechnung und Mahnung nur nach darf_geld()
        geld = e["document_type"] not in GELD_DOKUMENTE or darf_geld(_role)
        e["can_record_outcome"] = e["can_record_outcome"] and geld
        e["zustellung_nachtragen"] = geld and e["document_id"] is not None
    return akte_verlauf.strom(db, project_id, sichtbar(db, zeilen, _role), versand, auftrag=auftrag, arten=set(art) or None,
                              weitere=weitere)


@router.get("/api/projects/{project_id}", response_model=ProjectDetailOut)
def get_project_detail(project_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    project = db.scalar(
        select(Project).options(
            selectinload(Project.customer).selectinload(Customer.profile),
            selectinload(Project.property), selectinload(Project.quotes), selectinload(Project.orders), selectinload(Project.documents),
            selectinload(Project.profile),
        ).where(Project.id == project_id)
    )
    if project is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    prop = project.property
    status = projekt_status(db, project)  # seit 1.9.125 abgeleitet
    return ProjectDetailOut(
        id=project.id, project_number=project.project_number, name=project.name, archived=project.archived, status=status,
        status_label=PROJEKTSTATUS_NAMEN.get(status, status),
        customer_id=project.customer_id, customer_name=project.customer.name, customer_number=project.customer.customer_number,
        customer_phone=project.customer.phone, customer_email=project.customer.email,
        property_id=project.property_id, property_name=prop.name if prop else None,
        property_street=prop.street if prop else None, property_postal_code=prop.postal_code if prop else None, property_city=prop.city if prop else None,
        pipeline_column_id=project.pipeline_column_id,
        quote_count=len(project.quotes), order_count=len(project.orders), document_count=len(project.documents), description=project.description,
        category=project.profile.category if project.profile else None, is_template=project.is_template,
        archiviert_am=project.archiviert_am,  # seit 1.10.18
    )


@router.put("/api/projects/{project_id}/pipeline-column", response_model=ProjectListOut)
def move_project_pipeline_column(project_id: Id, payload: ProjectPipelineColumnMove, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    """Verschiebt ein Projekt im Kanban -- ändert ausschließlich pipeline_column_id, nie
    Project.status (der bleibt automatisch/kennzahlengesteuert, siehe CLAUDE.md 'Umbau der
    Projektliste'). Kein Bestätigungsdialog auf der Oberfläche nötig -- die Änderung betrifft
    nur die Spaltenzuordnung, ist jederzeit durch erneutes Ziehen umkehrbar und hat keine
    fachliche Folge."""
    project = load_project(db, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    column = db.get(ProjectPipelineColumn, payload.pipeline_column_id)
    if column is None:
        raise HTTPException(status_code=404, detail="Pipeline-Spalte nicht gefunden.")
    project.pipeline_column_id = column.id
    db.commit()
    return _project_to_list_out(project)


@router.get("/api/projects/{project_id}/documents", response_model=list[ProjectDocumentOut])
def list_project_documents(project_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    docs = db.scalars(select(ProjectDocument).where(ProjectDocument.project_id == project_id).order_by(ProjectDocument.uploaded_at.desc(), ProjectDocument.id.desc())).all()
    return [_project_document_out(d) for d in docs]


@router.post("/api/projects/{project_id}/documents", response_model=ProjectDocumentOut)
# Seit 1.8.114 def statt async def: im Threadpool, die Datenbank nie auf der Event-Loop (Punkt 1a, tests/test_v419_verbindungen.py).
def upload_project_document(
    project_id: Id, file: UploadFile = File(...), category: str = Form("Sonstiges", max_length=100),
    description: str | None = Form(None), document_date: str | None = Form(None), db: Session = Depends(get_db, scope="function"),
    subfolder: str | None = Form(None, max_length=150), _role: AppUser = _role_dep,
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    if not file.filename:
        raise HTTPException(status_code=400, detail="Bitte eine Datei auswählen.")
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"Datei ist größer als {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    stored = make_stored_filename(file.filename)
    target = project_directory(project_id) / stored
    target.write_bytes(data)
    from datetime import date as _date
    parsed_date = None
    if document_date:
        try:
            parsed_date = _date.fromisoformat(document_date)
        except ValueError:
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail="Ungültiges Dokumentdatum.")
    category_value = (category or "Sonstiges").strip()
    doc = ProjectDocument(
        project_id=project_id, category=category_value, category_id=resolve_category_id(db, category_value),
        subfolder=(subfolder.strip() or None) if isinstance(subfolder, str) else None,
        original_filename=Path(file.filename).name,
        stored_filename=stored, content_type=gespeicherter_typ(data), file_size=len(data), description=(description or None), document_date=parsed_date,
    )
    db.add(doc); db.commit(); db.refresh(doc)
    return _project_document_out(doc)


@router.get("/api/projects/{project_id}/orders", response_model=list[OrderListOut])
def list_project_orders(project_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    if db.get(Project, project_id) is None: raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    orders = db.scalars(select(Order).where(Order.project_id == project_id).order_by(Order.id.desc())).all()
    result=[]
    for row in orders:
        loaded=load_order(db,row.id); values=order_to_dict(loaded, db)
        invoice_count, fully_invoiced = invoice_summary_for_order(db, loaded.id)
        result.append(OrderListOut(id=loaded.id,order_number=loaded.order_number,project_id=loaded.project_id,project_number=loaded.project.project_number,project_name=loaded.project.name,customer_name=loaded.customer_name,title=loaded.title,status=loaded.status,order_date=loaded.order_date,net_total=values["net_total"],gross_total=values["gross_total"],invoice_count=invoice_count,fully_invoiced=fully_invoiced,invoiced_net=values["invoiced_net"],invoiced_gross=values["invoiced_gross"],planned_hours=soll_stunden(loaded),service_report_count=count_reports_for_order(db, loaded.id),
                                  status_label=values["status_label"],phase=values["phase"],phase_label=values["phase_label"]))
    return result


@router.get("/api/projects/{project_id}/invoices", response_model=list[InvoiceOverviewOut])
def list_project_invoices(project_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    if db.get(Project, project_id) is None: raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    invoices = list_invoices_for_project(db, project_id)
    return invoice_overview_rows(db, list(invoices))


@router.get("/api/projects/{project_id}/quotes", response_model=list[QuoteListOut])
def list_project_quotes(project_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    project = load_project(db, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    result = []
    for summary in project.quotes:
        quote = load_quote(db, summary.id)
        values = quote_to_dict(quote)
        result.append(QuoteListOut(
            id=quote.id, quote_number=quote.quote_number, project_id=quote.project_id,
            title=quote.title, status=quote.status, net_total=values["net_total"], gross_total=values["gross_total"]
        ))
    return result


@router.post("/api/projects/{project_id}/quotes", response_model=QuoteOut)
def create_quote(project_id: Id, payload: QuoteCreate, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    project = load_project(db, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    general = load_general_settings(db)
    quote = Quote(
        quote_number=next_quote_number(db),
        project_id=project.id,
        title=payload.title,
        vat_rate=payload.vat_rate,
        intro_text=payload.intro_text if payload.intro_text is not None else (default_option_value(db, "quote_intro_texts") or general.default_quote_intro),
        outro_text=payload.outro_text if payload.outro_text is not None else (default_option_value(db, "quote_outro_texts") or general.default_quote_outro),
    )
    db.add(quote)
    db.commit()
    # Seit 1.8.84: Kopfzeile beim Anlegen -- vorher legte sie erst der erste Lesezugriff an (Regel 23).
    ensure_quote_structure(db, load_quote(db, quote.id))
    quote = load_quote(db, quote.id)
    return QuoteOut.model_validate(quote_to_dict(quote))
