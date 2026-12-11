import logging
import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from starlette.concurrency import run_in_threadpool

# Die Entscheidungsregeln der Anmeldeschranke bleiben über app.main erreichbar (ältere Tests importieren sie hier).
from .anmeldeschranke import (  # noqa: F401
    _PUBLIC_PAGE_PATHS, _TWO_FACTOR_SETUP_PATHS, _blocked_pending_two_factor, _page_requires_login, _request_requires_login,
    einbinden as _schranke_einbinden,
)
from .auth import warn_if_secret_key_mismatches_file
from .design_dateien import einbinden as _design_dateien_einbinden
from .permissions import ROLLE_NICHT_VERFUEGBAR, default_home_page_for_role
from .catalogs import backfill_existing_services, ensure_import_catalog
from .database import DATABASE_URL, Base, SessionLocal, engine
from . import grunddaten
from .logging_config import configure_logging
from .material_groups import backfill_existing_materials, ensure_import_material_group
from .materials import backfill_existing_service_materials
from .orders import ensure_existing_order_revisions
from .routers import (
    absence_requests, acceptances, account, accounts, address_import, ai_settings, audit, auth, calendar_events, catalogs, changelog, checklist_templates, checklists, contacts, contract_basis, contract_templates, customer_documents, customers, defects, dunning_charges, email_dispatches,
    dashboard, document_categories, document_email_templates, document_layout, email_settings, employees, field_defects, field_view, findings, imports, incoming_invoices, inquiries, inspection_templates, invoices, labor_rate, maintenance_contracts, materials, modules, notice_letters, operational_assets, orders,
    outlook_sync_settings, pages, payment_terms, payments, planning, project_documents, project_participants, project_pipeline_columns, projects, properties, property_documents, quick_service_orders, quotes, recurring_costs, reminders,
    resource_planning, roof_areas, schlechtwetter, search, service_reports, services, settings, task_columns, tasks, tax_keys, time_backoffice, time_tracking, users,
    aufbewahrung, betrieb, e_rechnung, kontaktvermerke, kundenportal, portal_freigaben, webanfragen, work_preparation, zeiten,
)
from .version import APP_VERSION

configure_logging()
logger = logging.getLogger(__name__)
warn_if_secret_key_mismatches_file()

# Sicherheitsnetz nur fuer die lokale Entwicklung (siehe CLAUDE.md "Produktivbetrieb" --
# genau dieser Aufruf hat die Migration e057d15af828 einst zu einer leeren Huelle gemacht,
# weil er beim Start bereits alle Tabellen aus den ORM-Modellen anlegte, bevor Autogenerate
# lief). Auf dem Produktivserver (ERP_ENV=production) ist die Migrationskette
# (alembic upgrade head, siehe "Der Weg einer Aenderung auf den Server") die EINZIGE Quelle
# fuer das Schema -- eine fehlende Migration soll dort sofort sichtbar auffallen, nicht
# durch dieses Sicherheitsnetz kommentarlos verdeckt werden.
if os.getenv("ERP_ENV", "development") != "production":
    Base.metadata.create_all(bind=engine)
else:
    logger.info(
        "ERP_ENV=production -- Base.metadata.create_all() wird nicht ausgefuehrt, "
        "alembic upgrade head ist hier die alleinige Quelle fuer das Datenbankschema."
    )
# Grunddaten (Einstellungen, Standardsätze) beim Start, nicht beim ersten Lesen (seit 1.8.42, siehe
# app/grunddaten.py) -- in jeder Umgebung, auch mit ERP_ENV=production. Zwei gleichzeitig startende
# Arbeitsprozesse warten aufeinander; scheitert das Anlegen, startet die App nicht (wie die übrigen
# Schritte hier).
with SessionLocal() as _upgrade_db:
    ensure_existing_order_revisions(_upgrade_db)
    grunddaten.anlegen(_upgrade_db)
    _import_catalog = ensure_import_catalog(_upgrade_db)
    _backfilled = backfill_existing_services(_upgrade_db, _import_catalog)
    if _backfilled == -1:
        logger.warning(
            "Katalog-Migration noch nicht angewendet (services.catalog_id fehlt in der Datenbank) -- "
            "bitte 'alembic revision --autogenerate' + 'alembic upgrade head' ausführen. Bestehende "
            "Leistungen werden erst danach automatisch dem Fertigkatalog zugeordnet; bis dahin bleiben "
            "katalogbezogene Funktionen eingeschränkt, der übrige Betrieb ist nicht betroffen."
        )
    elif _backfilled:
        logger.info("Katalog-Migration: %s bestehende Leistung(en) dem Fertigkatalog zugeordnet.", _backfilled)
    _material_group = ensure_import_material_group(_upgrade_db)
    _materials_backfilled = backfill_existing_service_materials(_upgrade_db, _material_group.id)
    if _materials_backfilled:
        logger.info(
            "Materialkatalog-Migration: %s Material-Positionen dem Materialkatalog zugeordnet.",
            _materials_backfilled,
        )
    _material_groups_backfilled = backfill_existing_materials(_upgrade_db, _material_group)
    if _material_groups_backfilled == -1:
        logger.warning(
            "Materialkataloge-Migration noch nicht angewendet (materials.catalog_id fehlt in der Datenbank) -- "
            "bitte 'alembic revision --autogenerate' + 'alembic upgrade head' ausführen. Bestehende Materialien "
            "werden erst danach automatisch dem Fertigkatalog zugeordnet."
        )
    elif _material_groups_backfilled:
        logger.info(
            "Materialkataloge-Migration: %s bestehende(s) Material(ien) dem Fertigkatalog zugeordnet.",
            _material_groups_backfilled,
        )

def api_doku_aktiv(umgebung=os.environ) -> bool:
    """Seit 1.8.129 (Runde 1c): die Schnittstellen-Doku von FastAPI (/docs, /redoc, /docs/oauth2-redirect, /openapi.json) gibt es nur
    lokal und nur auf ausdrücklichen Wunsch -- ERP_API_DOKU=1 zusammen mit ERP_ENV=development oder test. Im Betrieb (ERP_ENV=production,
    fehlend oder anders) sind die Routen gar nicht angelegt: 404, auch mit Anmeldung. Bis 1.8.128 gab es sie überall; ohne Anmeldung
    beantworteten sie bis 1.8.127 ein HEAD mit 200, angemeldet lieferten sie jeder Rolle die ganze Schnittstellenbeschreibung."""
    return umgebung.get("ERP_API_DOKU", "").strip() == "1" and umgebung.get("ERP_ENV", "").strip().lower() in ("development", "test")


API_DOKU = api_doku_aktiv()
app = FastAPI(title="DACHKONZEPTE ERP Prototype", version=APP_VERSION, docs_url="/docs" if API_DOKU else None,
              redoc_url="/redoc" if API_DOKU else None, openapi_url="/openapi.json" if API_DOKU else None)

# Datenbank-Art fürs Log, bewusst OHNE die vollständige DATABASE_URL, da
# diese bei Postgres Zugangsdaten im Klartext enthalten kann.
_db_kind = "postgresql" if DATABASE_URL.startswith("postgres") else "sqlite" if DATABASE_URL.startswith("sqlite") else "sonstige"
logger.info("DACHKONZEPTE ERP startet, Version %s, Datenbank: %s", APP_VERSION, _db_kind)

# Seit 1.0.7 in app/routers/ aufgeteilt (siehe README, "main.py-Aufteilung").
# Jede Datei dort entspricht einer Fachdomäne und enthält ausschließlich die
# unveränderten, verschobenen Endpunkte dieser Domäne.
app.include_router(pages.router)
app.include_router(address_import.router)
app.include_router(auth.router)
app.include_router(account.router)
app.include_router(users.router)
app.include_router(customers.router)
app.include_router(projects.router)
app.include_router(project_pipeline_columns.router)
app.include_router(project_documents.router)
app.include_router(customer_documents.router)
app.include_router(document_layout.router)
app.include_router(document_categories.router)
app.include_router(quotes.router)
app.include_router(orders.router)
app.include_router(work_preparation.router)
app.include_router(inquiries.router)
app.include_router(employees.router)
app.include_router(labor_rate.router)
app.include_router(settings.router)
app.include_router(resource_planning.router)
app.include_router(services.router)
app.include_router(properties.router)
app.include_router(property_documents.router)
app.include_router(planning.router)
app.include_router(time_tracking.router)
app.include_router(time_backoffice.router)
app.include_router(absence_requests.router)
app.include_router(schlechtwetter.router)  # seit 1.9.170: Ausfalltag Schlechtwetter
app.include_router(zeiten.router)  # seit 1.9.95: Daten der Seite „Zeiten“
app.include_router(webanfragen.router)  # seit 1.10.1 (Stufe W1a): Anfragen der Webseite
app.include_router(kundenportal.router)  # seit 1.11.7 (Stufe P1c): das Kundenportal im ERP (Stand des Postboten; ab P1d die Karte)
app.include_router(portal_freigaben.router)  # seit 1.11.36 (Stufe P2c): Freigaben der Unterlagen fürs Kundenportal
app.include_router(kontaktvermerke.router)  # seit 1.10.10 (Stufe W1c): Kontakt vermerken an Anfrage, Projekt und Kunde
app.include_router(aufbewahrung.router)  # seit 1.10.11 (Stufe W1c): Archiv nach dem letzten Kontakt
app.include_router(betrieb.router)  # seit 1.11.62 (NAS-Sicherung N-2): Warnungen der Sicherung für den Admin
app.include_router(audit.router)
app.include_router(imports.router)
app.include_router(catalogs.router)
app.include_router(materials.router)
app.include_router(invoices.router)
app.include_router(payments.router)  # seit 1.8.78: Zahlungseingänge
app.include_router(dunning_charges.router)  # seit 1.8.80: Mahngebühren, Pauschale, Verzugsbeginn
app.include_router(payment_terms.router)
app.include_router(tax_keys.router)
app.include_router(e_rechnung.router)  # seit 1.12.0 (E-Rechnung E1)
app.include_router(changelog.router)
app.include_router(reminders.router)
app.include_router(email_settings.router)
app.include_router(document_email_templates.router)
app.include_router(dashboard.router)
app.include_router(modules.router)
app.include_router(tasks.router)
app.include_router(task_columns.router)
app.include_router(maintenance_contracts.router)
app.include_router(operational_assets.router)
app.include_router(recurring_costs.router)
app.include_router(incoming_invoices.router)
app.include_router(accounts.router)
app.include_router(ai_settings.router)
app.include_router(outlook_sync_settings.router)
app.include_router(calendar_events.router)
app.include_router(service_reports.router)
app.include_router(quick_service_orders.router)
app.include_router(roof_areas.router)
app.include_router(inspection_templates.router)
app.include_router(findings.router)
app.include_router(field_view.router)
app.include_router(search.router)
app.include_router(checklist_templates.router)
app.include_router(checklists.router)
app.include_router(email_dispatches.router)
app.include_router(contract_basis.router)
app.include_router(contract_templates.router)
app.include_router(contacts.router)
app.include_router(project_participants.router)
app.include_router(notice_letters.router)
app.include_router(acceptances.router)  # seit 1.8.46: Abnahme und Gewährleistung
app.include_router(defects.router)  # seit 1.8.49: Mängel aus der Abnahme
app.include_router(field_defects.router)  # seit 1.8.52: Mängel zur Beseitigung in /mobil
# Seit 1.8.127 (Stufe 1 des Redesigns): app/static/ unter /static/ -- Design-System und Schriften, ohne Anmeldung (app/design_dateien.py)
_design_dateien_einbinden(app)


@app.exception_handler(HTTPException)
async def _role_check_403_shows_access_denied_page(request: Request, exc: HTTPException):
    """Seit "Rechtekonzept" (Seiten-Klassifizierung, siehe CLAUDE.md): ein 403 aus
    Depends(require_role(...))/require_admin() auf einer SEITEN-Route (nicht /api/) zeigt
    access_denied.html statt der für API-Clients gedachten JSON-Antwort -- dieselbe
    Standardverweigerung wie bei den API-Endpunkten, nur in einer für einen Browser lesbaren
    Antwort statt eines rohen {"detail": ...}. Jeder andere Statuscode und jeder /api/-Pfad
    verhält sich unverändert wie FastAPIs eigener Standard-Handler, an den hier bewusst
    delegiert wird (keine Kopie, kein zweiter Ort mit eigener Fehlerbehandlung).

    user is None erreicht diesen Zweig nicht mehr: ohne Anmeldung leitet die Schranke vorher auf /login, ohne Konto
    antwortet sie 503 (seit 1.8.130; bis dahin zeigte "Zur Startseite" in der offenen Ersteinrichtung auf /users).

    Seit 1.8.114 im Threadpool gezeichnet: fehlen die Seitendaten der Schranke, lesen die Jinja-Globals sie selbst
    (app/seitendaten.py) -- das darf nie auf der Event-Loop geschehen (Punkt 1a)."""
    if exc.status_code == 403 and not request.url.path.startswith("/api/"):
        user = getattr(request.state, "erp_user", None)
        home_url = "/" if user is None else default_home_page_for_role(user.role)
        return await run_in_threadpool(
            pages.templates.TemplateResponse, request=request, name="access_denied.html",
            # seit 1.9.27: die allgemeine Meldung sagt nur, was der Titel der Sperrseite schon sagt -- dann ohne Meldung, nur der
            # Hinweis, was zu tun ist; eine genauere (z. B. „nur für Administratoren“) bleibt
            context={"message": exc.detail if isinstance(exc.detail, str) and exc.detail != ROLLE_NICHT_VERFUEGBAR else None,
                     "home_url": home_url},
            status_code=403,
        )
    return await http_exception_handler(request, exc)


# Seit 1.8.98 in app/anmeldeschranke.py (Sitzungen auf dem Server, Cache-Verbot für angemeldete Sitzungen) -- hier nur eingebunden;
# seit 1.8.107 samt Fehler-Handler (die 500 mit den Schutzkopfzeilen), über dieselbe Funktion wie in den Tests.
identity_and_audit_middleware = _schranke_einbinden(app, SessionLocal)


# Re-Exports für Rückwärtskompatibilität (u. a. von der bestehenden Testsuite
# genutzt, die diese Namen historisch direkt aus app.main importiert).
from .routers.customers import create_customer, create_customer_extra_info, delete_customer_extra_info, list_customers, update_customer, update_customer_extra_info
from .routers.employees import get_employee, update_employee
from .routers.inquiries import convert_inquiry, create_inquiry, update_inquiry
from .routers.project_documents import delete_project_document, update_project_document
from .routers.projects import create_project, create_quote, get_project_detail, list_project_documents, update_project, upload_project_document
from .routers.properties import create_property, update_property
from .routers.quotes import add_free_item_api, add_quote_item, add_quote_section_api, auto_number_quote_api, get_quote_item_calculation, update_item_layout_api, update_quote_document_meta, update_quote_item, update_quote_item_calculation
from .routers.resource_planning import create_resource, create_supplier, create_team
from .routers.users import delete_app_user, update_app_user
from .routers.work_preparation import assign_work_preparation_team, bulk_assign_work_preparation_materials, remove_work_preparation_team, unlink_material_delivery_note, update_work_preparation_material
