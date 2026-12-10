"""Router: property_documents ("Dateiablage je Objekt", siehe CLAUDE.md) -- Büro-/Admin-Sicht.

Liste + Upload + Einzeldokument-CRUD bewusst in EINER Datei (anders als beim
Kunden-/Projektmappen-Muster, das Liste+Upload im jeweiligen Eltern-Router hält, siehe
customers.py/customer_documents.py) -- properties.py bleibt dadurch unangetastet, dessen
Docstring beschreibt ausdrücklich nur die vier ursprünglichen, unveränderten Endpunkte.

Zeigt die zusammengeführte Liste aus PropertyDocument (eigene Objekt-Uploads, u. a. die eines
Monteurs über die mobile Ansicht) UND ProjectDocument (alle nicht archivierten Projekte dieses
Objekts) -- damit Monteur-Uploads hier tatsächlich "auffindbar" sind, wie gefordert. Ein
ProjectDocument-Eintrag in dieser Liste wird über den bereits bestehenden, unveränderten
/api/project-documents/{id}/...-Weg angesehen/heruntergeladen (kein zweiter Weg dafür nötig)."""

from fastapi import APIRouter
from fastapi import Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..dateiauslieferung import datei_antwort
from ..archivschutz import archiv_vorab
from ..database import get_db
from ..models import AppUser, DocumentCategory, Property, PropertyDocument
from ..permissions import ROLE_OFFICE_AUFTRAG, require_min_role
from ..property_documents import (
    MAX_UPLOAD_BYTES, can_preview_type, create_property_document, delete_property_document,
    document_path, is_image_type, list_merged_documents_for_property,
)
from ..schemas import PropertyDocumentListItemOut, PropertyDocumentOut
from ..ids import Id

# Seit 1.10.23 (Antwort F10): eine schreibende Anfrage an einen Vorgang im Archiv endet vor dem Endpunkt mit 409 -- vor jeder Datei und Mail
# (app/archivschutz.py; die Zuordnung Pfadparameter -> Tabelle prüft tests/test_v793_archivschutz.py)
router = APIRouter(dependencies=[archiv_vorab(property_id="properties", document_id="property_documents")])

# Seit "Rechtekonzept" (siehe CLAUDE.md): die Objekt-Dokumentverwaltung selbst ist Büro-/
# Admin-Bereich -- der feldsichere, stark eingeschränkte Lesezugriff eines Monteurs läuft über
# eigene, unabhängige Endpunkte (app/routers/field_view.py).
_role_dep = Depends(require_min_role(ROLE_OFFICE_AUFTRAG))


def _property_document_out(doc: PropertyDocument) -> PropertyDocumentOut:
    return PropertyDocumentOut(
        id=doc.id, property_id=doc.property_id, category_id=doc.category_id,
        category_key=doc.document_category.key, category_label=doc.document_category.label,
        original_filename=doc.original_filename, content_type=doc.content_type, file_size=doc.file_size,
        description=doc.description, uploaded_at=doc.uploaded_at,
        uploaded_by_employee_id=doc.uploaded_by_employee_id,
        is_image=is_image_type(doc.content_type), can_preview=can_preview_type(doc.content_type),
    )


@router.get("/api/properties/{property_id}/documents", response_model=list[PropertyDocumentListItemOut])
def list_property_documents(property_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    if db.get(Property, property_id) is None:
        raise HTTPException(status_code=404, detail="Objekt nicht gefunden.")
    return list_merged_documents_for_property(db, property_id)


@router.post("/api/properties/{property_id}/documents", response_model=PropertyDocumentOut)
# Seit 1.8.114 def statt async def: im Threadpool, die Datenbank nie auf der Event-Loop (Punkt 1a, tests/test_v419_verbindungen.py).
def upload_property_document(
    property_id: Id, file: UploadFile = File(...), category_id: Id = Form(...),
    description: str | None = Form(None), db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep,
):
    if db.get(Property, property_id) is None:
        raise HTTPException(status_code=404, detail="Objekt nicht gefunden.")
    category = db.get(DocumentCategory, category_id)
    if category is None:
        raise HTTPException(status_code=422, detail="Kategorie nicht gefunden.")
    if not file.filename:
        raise HTTPException(status_code=400, detail="Bitte eine Datei auswählen.")
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"Datei ist größer als {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    doc = create_property_document(
        db, property_id, category_id=category_id, file_data=data, original_filename=file.filename, description=description,
    )
    db.refresh(doc, attribute_names=["document_category"])
    return _property_document_out(doc)


@router.get("/api/property-documents/{document_id}/view")
def view_property_document(document_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    doc = db.get(PropertyDocument, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Dokument nicht gefunden.")
    path = document_path(doc)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Datei nicht im Objektspeicher gefunden.")
    return datei_antwort(path, doc.original_filename)


@router.get("/api/property-documents/{document_id}/download")
def download_property_document(document_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    doc = db.get(PropertyDocument, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Dokument nicht gefunden.")
    path = document_path(doc)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Datei nicht im Objektspeicher gefunden.")
    return datei_antwort(path, doc.original_filename, herunterladen=True)


@router.delete("/api/property-documents/{document_id}")
def delete_property_document_endpoint(document_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _role_dep):
    doc = db.get(PropertyDocument, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Dokument nicht gefunden.")
    delete_property_document(db, doc)
    return {"deleted": True}
