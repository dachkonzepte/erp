"""Router: field_view (seit 1.3.0) -- Monteursansicht /mobil (bis 1.3.60 /vor-ort, reine
Umbenennung, siehe CLAUDE.md "Monteursansicht: Umbenennung zu /mobil") auf dem Fahrzeug-Tablet:
heutige Einsätze (Plantafel, über list_todays_assignments_for_employee()), offene Entwurfsberichte
(über list_draft_reports_for_employee(), nur bei aktivem Modul "wartungen") und, seit 1.3.61,
eigene kommende Plantafel-Termine sowie ein eigener Stundenzettel (PDF). Kein eigener
OPTIONAL_MODULES-Eintrag (siehe CLAUDE.md) -- eine neue Oberfläche über bereits bestehenden
bzw. bereits eigenständig geschalteten Daten, kein neues fachliches Modul.

Trägt außerdem das Web-App-Manifest und die PWA-Icons (GET /manifest.json,
GET /api/mobile-icon/{size}.png) -- dieselbe Datei, da beides ausschließlich der
Monteursansicht dient.

Seit "Dateiablage je Objekt" (siehe CLAUDE.md) zusätzlich die mobile Objektansicht
(properties/{property_id}/...) -- hier gilt ausdrücklich EINE ANDERE Zugriffsregel als der Rest
dieser Datei: ein Monteur erreicht JEDES Objekt über seine ID, nicht nur die eigenen
(list_field_relevant_property_ids() aus dem Wartungsfinder wird hier bewusst NICHT geprüft).
Die Grenze sitzt stattdessen ausschließlich im INHALT -- harmlose Objektfelder
(PropertyAccessOut), nur für Monteure freigegebene, nicht gesperrte Dokumentkategorien
(field_may_see_category(), beide Schlösser aus 1.3.62) und das bereits etablierte reduzierte
Wartungshistorie-Schema (ServiceReportHistoryOut) -- nie Preise, Beträge, Kalkulationen oder
Kundennotizen. Jeder dieser Endpunkte prüft das eigenständig, nicht nur die Auflistung: ein
Datei-Abruf über eine geratene ID prüft field_may_see_category() ERNEUT am Ausliefer-Zeitpunkt.

Die Wartungshistorie (.../maintenance-history) hat seither eine Detail-Variante
(.../maintenance-history/{report_id}/pdf) -- bewusst OHNE die sonst überall geltende
Ersteller-Prüfung require_field_report_ownership() (app/routers/orders.py): ein Monteur darf
hier auch den Bericht eines längst ausgeschiedenen Kollegen lesen, solange er zu diesem Objekt
gehört und bereits unterschrieben ist. Reines Lesen -- kein PUT/DELETE/sign existiert unter
diesem Pfad, siehe resolve_property_history_report_for_field() (app/service_reports.py).

Seit 1.8.70 (Befund „Vor dem Echtbetrieb“ Punkt 2) gilt für die Wartungshistorie -- Liste und PDF --
NICHT mehr "jedes Objekt": nur Objekte der Aufträge, die der Monteur öffnen darf
(_field_may_see_history(), dieselbe Regel wie Auftrag und Bericht). Objektansicht, Dokumente und
Upload bleiben für jedes Objekt offen."""

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..berlin_time import berlin_now, berlin_today
from ..meldungen import BERICHT_STORNIERT, KEIN_MITARBEITER
from .. import sitzungen
from ..auth import COOKIE_NAME
from ..dateiauslieferung import datei_antwort
from ..archivschutz import archiv_vorab
from ..database import get_db
from ..concern_notices import OPEN_CONCERNS_TEXT, open_concerns
from ..deps import require_admin
from ..document_categories import field_may_see_category
from ..field_timesheet_pdf import build_field_timesheet_pdf
from ..heute import heute_fuer
from ..time_tracking import auftrag_geschlossen
from ..maintenance_contracts import list_relevant_contracts_for_employee
from ..meine_zeiten import meine_zeiten
from ..mobile_manifest import build_icon_png, build_manifest
from ..mobile_settings import load_mobile_settings, is_past_shift_end, mobile_settings_to_dict, update_mobile_settings
from ..models import AppUser, DocumentCategory, Order, Property
from ..modules import is_module_enabled
from ..orders import field_accessible_property_ids, field_may_access_order
from ..permissions import MOBIL_ROLLEN, NUR_MONTEURSANSICHT, ROLE_FIELD, ZEITEN_NUR_LESEN, darf_zeit_buchen, hat_monteursansicht, require_min_role, require_role
from ..planning import auftrag_zeile, list_field_bookable_orders, list_todays_assignments_for_employee, list_upcoming_assignments_for_employee
from ..property_documents import (
    MAX_UPLOAD_BYTES, can_preview_type, create_property_document, is_image_type,
    list_merged_documents_for_property, resolve_property_document_for_field,
)
from ..schemas import UrlaubHinweisGelesenIn
from ..schemas import (
    FieldDocumentCategoryOut, FieldMaintenancePropertyGroupOut, FieldOrderLineOut, FieldReportCreateDataOut, MobileSettingsOut,
    MobileSettingsUpdate,
    PropertyAccessOut, PropertyDocumentListItemOut, PropertySearchHitOut, ServiceReportHistoryOut,
)
from ..search import search_orders_for_field, search_properties_for_field
from .time_tracking import ende_nachtragen_pruefen
from ..service_report_pdf import build_service_report_pdf_for_field
from ..time_tracking import offene_zeit_info
from ..service_reports import (
    bericht_zum_auftrag_moeglich, list_draft_reports_for_employee, list_maintenance_history_for_property_field,
    list_roof_areas_for_order,
    resolve_property_history_report_for_field,
)
from ..ids import Id

# Seit 1.10.23 (Antwort F10): eine schreibende Anfrage an einen Vorgang im Archiv endet vor dem Endpunkt mit 409 -- vor jeder Datei und Mail
# (app/archivschutz.py; die Zuordnung Pfadparameter -> Tabelle prüft tests/test_v793_archivschutz.py)
router = APIRouter(dependencies=[archiv_vorab(monteurin=True, property_id="properties")])

# Seit "Rechtekonzept" (siehe CLAUDE.md): reiner Lesezugriff auf eine nicht-sensible
# Konfigurationszeile (Feierabend-Uhrzeit) -- für jede Rolle offen, Muster wie GET /api/modules.
_any_role_dep = Depends(require_min_role(ROLE_FIELD))

FEIERABEND = "Feierabend -- bitte erneut anmelden."


def _now() -> datetime:
    """Eigene, ersetzbare Bruchstelle für den aktuellen Zeitpunkt (seit 1.3.71) -- ausschließlich
    für tests/test_v224_field_view.py, das zwei bereits vor dieser Korrektur bestehende Tests
    hatte, die nach 19 Uhr (dem Standard-Feierabend, siehe unten) IMMER fehlschlugen, unabhängig
    von jeder Codeänderung: is_past_shift_end() erwartet zwar bereits ein optionales `now`,
    get_field_view_today() reichte es aber nirgends durch, sondern verließ sich stillschweigend
    auf dessen eigenen datetime.now()-Rückfall.

    BEWUSST NICHT als Query-/Body-Parameter auf der Route selbst -- das würde einem Monteur
    erlauben, die Feierabend-Abmeldung per `?now=...` zu umgehen, ein echtes Sicherheitsrisiko.
    Diese Funktion ist stattdessen eine reine Python-Ebene: die Tests rufen get_field_view_today()
    ohnehin schon direkt als Funktion auf (nicht über HTTP), monkeypatchen hier `_now` genauso,
    wie sie `db=`/`request=` bereits direkt statt über FastAPIs Depends()-Mechanismus setzen --
    kein Weg, der über eine echte HTTP-Anfrage erreichbar wäre."""
    return berlin_now()


# Seit 1.9.33 (Stufe 4, R1): Einsätze und Feierabend nur für die Rollen der Monteursansicht (app/permissions.py::MOBIL_ROLLEN), jede
# andere bekommt 403 -- vor der Prüfung der Feierabend-Uhrzeit, sodass das Büro auf /mobil nie "feierabend" sieht und nie abgemeldet wird.
_mobil_rollen_dep = Depends(require_role(*MOBIL_ROLLEN, message=NUR_MONTEURSANSICHT))


@router.get("/api/field-view/today")
def get_field_view_today(request: Request, db: Session = Depends(get_db, scope="function"), _role: AppUser = _mobil_rollen_dep):
    """Löst den Mitarbeiter ausschließlich über request.state.erp_user.employee_id auf, nie
    über einen Client-Parameter -- jeder sieht ausschließlich seine eigenen Einsätze. Prüft
    zusätzlich die Feierabend-Grenze (MobileSettings.shift_end_time) und meldet bei
    Überschreitung ab (Cookie löschen, 401) -- bewusst nur an diesem und dem GET /mobil-
    Einstiegspunkt, nicht in der globalen Middleware (siehe CLAUDE.md).

    Seit 1.8.106 (Korrektur 103-3) schreibt dieser GET nichts mehr (Regel 23 ohne Ausnahme): nach der Feierabend-Uhrzeit antwortet er
    401 mit "feierabend": true und lässt Sitzung und Cookie stehen; /mobil schickt dann POST /api/field-view/feierabend (unten), der die
    Sitzung beendet. 1.8.103–1.8.105 beendete dieser GET sie selbst."""
    user = getattr(request.state, "erp_user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Bitte zuerst anmelden.")
    if is_past_shift_end(load_mobile_settings(db), _now()):
        return JSONResponse(status_code=401, content={"detail": FEIERABEND, "feierabend": True})
    if user.employee_id is None:
        raise HTTPException(
            status_code=422,
            detail=KEIN_MITARBEITER,
        )
    draft_reports = list_draft_reports_for_employee(db, user.employee_id) if is_module_enabled(db, "wartungen") else []
    return {
        "assignments": _with_open_concerns(db, list_todays_assignments_for_employee(db, user.employee_id)),
        "draft_reports": draft_reports,
        "open_concerns_text": OPEN_CONCERNS_TEXT,
        # seit 1.9.35 (Stufe 4, R1): eine Zeit, die seit einem früheren Tag läuft (vergessener Feierabend) -- nichts schließt sie von selbst
        "offene_zeit": offene_zeit_info(db, user.employee_id),
        # seit 1.9.44 (Stufe 4, R2): alles für „Heute“ oben auf /mobil (app/heute.py) -- Arbeitszeit, Einsatz je Auftrag, Offen, Nächste Tage
        "heute": heute_fuer(db, user.employee_id, heute=_now().date(), jetzt=_now(), ist_monteur=user.role == ROLE_FIELD),
    }


def _with_open_concerns(db: Session, assignments: list[dict]) -> list[dict]:
    """Seit 1.8.43: je Einsatz die offenen Bedenken des Auftrags (app/concern_notices.py) -- /mobil zeigt dann den
    Hinweis "Offene Bedenken …". Nur Nummer, Vorlage und "Entscheidung erbeten bis", keine Inhalte. Ohne Modul
    "checklisten" leer."""
    concerns = open_concerns(db, sorted({a["order_id"] for a in assignments})) if is_module_enabled(db, "checklisten") else {}
    return [{**a, "open_concerns": concerns.get(a["order_id"], [])} for a in assignments]


@router.post("/api/field-view/feierabend")
def end_shift(request: Request, db: Session = Depends(get_db, scope="function"), _role: AppUser = _mobil_rollen_dep):
    """Seit 1.8.106 (Korrektur 103-3): der Feierabend als POST. Nach der Feierabend-Uhrzeit (MobileSettings.shift_end_time) beendet er
    die Sitzung dieses Geräts auf dem Server wie das Abmelden -- nur diese, ein zweites Gerät desselben Monteurs bleibt angemeldet
    (Festlegung 1.8.103 Nr. 4) -- und löscht das Cookie. Davor 409, nichts ändert sich. /mobil ruft ihn, sobald GET
    /api/field-view/today "feierabend" meldet (der GET selbst schreibt nicht, Regel 23)."""
    if not is_past_shift_end(load_mobile_settings(db), _now()):
        raise HTTPException(status_code=409, detail="Noch kein Feierabend -- die Anmeldung bleibt bestehen.")
    sitzungen.beenden(db, request.cookies.get(COOKIE_NAME))
    db.commit()
    response = JSONResponse({"ok": True, "detail": FEIERABEND})
    response.delete_cookie(COOKIE_NAME)
    return response


@router.get("/api/field-view/maintenance-contracts", response_model=list[FieldMaintenancePropertyGroupOut])
def get_field_view_maintenance_contracts(request: Request, db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """"Wartungen an meinen Objekten" (siehe CLAUDE.md) -- Objekte, an denen der angemeldete
    Mitarbeiter aktuell oder in Kürze zu tun hat, samt ihren Wartungsverträgen, damit ein Monteur
    ohne die volle Vertragsliste zu durchsuchen eine ungeplante Wartung starten kann. Löst den
    Mitarbeiter wie GET /api/field-view/today ausschließlich über request.state.erp_user auf --
    fehlt die Verknüpfung oder ist das Modul "wartungen" aus, bewusst eine leere Liste statt
    eines Fehlers (die Karte blendet dann leise aus, siehe mobil.html), da diese Karte anders
    als die Tagesliste kein Kernbestandteil der Seite ist."""
    if not is_module_enabled(db, "wartungen"):
        return []
    user = getattr(request.state, "erp_user", None)
    if user is None or user.employee_id is None:
        return []
    return list_relevant_contracts_for_employee(db, user.employee_id)


@router.post("/api/field-view/urlaub-hinweis-gelesen")
def post_urlaub_hinweis_gelesen(request: Request, payload: UrlaubHinweisGelesenIn, db: Session = Depends(get_db, scope="function"),
                                _role: AppUser = _any_role_dep):
    """Seit 1.9.367 (Urlaubsrunde, Punkt 3): „Gelesen“ am Hinweis auf den Resturlaub in „Meine Zeiten“ -- immer die eigene Person (Mitarbeiter nur aus
    der Anmeldung, kein Parameter), jede Rolle (app/lohnkonten.py::hinweis_gelesen()). Ohne Hinweis 409, ohne Mitarbeiter 422."""
    from ..lohnkonten import KeinHinweis, hinweis_gelesen
    user = getattr(request.state, "erp_user", None)
    if user is None or user.employee_id is None:
        raise HTTPException(status_code=422, detail=KEIN_MITARBEITER)
    try:
        return hinweis_gelesen(db, user.employee_id, payload.jahr)
    except KeinHinweis as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/api/field-view/meine-zeiten")
def get_field_view_meine_zeiten(request: Request, monat: str | None = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                                vorwahl: Id | None = Query(None, ge=1),
                                db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """Seit 1.9.57 (Stufe 4, R3): alles für „Meine Zeiten“ (app/meine_zeiten.py) -- Kacheln, Buchungen des Monats je Tag mit Summe und
    Pausenprüfung, Monat. Immer die eigenen Zeiten (Mitarbeiter nur aus der Anmeldung, kein Parameter); monat = JJJJ-MM, sonst der
    laufende Monat in Berlin. Liest nur.

    Seit 1.9.86 (Stufe 4, R5, Teil 1 Punkt 1): vorwahl = der Auftrag aus der Adresse (?order_id= von der Seite des Auftrags) -- "vorwahl"
    ist seine Zeile (auftrag_zeile(), dazu "geschlossen": abgeschlossen/storniert), damit die Auswahl ihn auch außerhalb der Liste
    beim Namen nennt (bis 1.9.85 nur „1 (nicht in der Auswahl)“). Nur bei Zugang: die Monteurin wie überall
    (field_may_access_order()), das Büro immer; ein fremder oder unbekannter Auftrag ergibt null, kein Fehler (nichts verrät, ob es ihn
    gibt)."""
    user = getattr(request.state, "erp_user", None)
    if user is None or user.employee_id is None:
        raise HTTPException(status_code=422, detail=KEIN_MITARBEITER)
    heute = _now().date()
    erster = date(int(monat[:4]), int(monat[5:]), 1) if monat else heute.replace(day=1)
    daten = meine_zeiten(db, user.employee_id, monat=erster, heute=heute)
    zeile = None
    if vorwahl is not None:
        order = db.get(Order, vorwahl)
        if order is not None and (user.role != ROLE_FIELD or field_may_access_order(db, user.employee_id, order.id)):
            zeile = {**auftrag_zeile(order), "geschlossen": auftrag_geschlossen(order.status)}
    # Seit 1.9.186 (L1a Stufe 2, Punkt 1): „Beenden“ an der angehefteten Zeit aus einem früheren Monat nach denselben Regeln wie
    # POST /api/time-entries/{id}/ende-nachtragen (ende_nachtragen_pruefen()) -- sonst steht dort der Grund (Gruppenzeit, Monat abgeschlossen, nur lesen).
    # Seit 1.9.192 (L1a Stufe 3, Punkt 1) ebenso an der Zeile einer laufenden Zeit von einem früheren Tag im Monat des Starts (bis dahin ein
    # Link nach /mobil, für das Büro eine Seite ohne Daten)
    laufend = [daten["angeheftet"]] + [z for t in daten["tage"] for z in t["zeilen"] if z["laeuft_seit_frueher"]]
    for eintrag in filter(None, laufend):
        grund = None if darf_zeit_buchen(user) else ZEITEN_NUR_LESEN
        if grund is None:
            try:
                ende_nachtragen_pruefen(request, db, eintrag["id"])
            except HTTPException as exc:
                grund = exc.detail
        eintrag["beenden"], eintrag["grund"] = grund is None, grund
    # Seit 1.9.93 (Stufe 4, R5a, Punkt 6): "buero" -- ein Konto außerhalb der Monteursansicht; die Seite zeigt ihm nicht „wende dich an das
    # Büro“. Nachtragen und Ändern nur, wer Zeiten bucht (app/permissions.py::darf_zeit_buchen -- Büro – Auftrag liest nur, seit 1.9.89).
    return {**daten, "nachtragen_erlaubt": bool(daten["nachtragen_erlaubt"]) and darf_zeit_buchen(user),
            "buero": not hat_monteursansicht(user), "vorwahl": zeile}


@router.get("/api/field-view/offene-berichte")
def get_field_view_offene_berichte(request: Request, db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """Seit 1.9.49 (Stufe 4, R2 Nachrunde, Punkt 2): „Offene Berichte“ auf „Heute / Offen“ (/mobil/offen) -- die eigenen Entwürfe
    (list_draft_reports_for_employee(); bis 1.9.48 las /mobil sie aus GET /api/field-view/today, dort stehen sie weiter). Der
    Mitarbeiter kommt nur aus der Anmeldung; ohne Verknüpfung oder ohne Modul "wartungen" eine leere Liste wie bei den Wartungen.
    Nur die Felder, die die Seite zeigt."""
    if not is_module_enabled(db, "wartungen"):
        return []
    user = getattr(request.state, "erp_user", None)
    if user is None or user.employee_id is None:
        return []
    return [{"id": r["id"], "order_id": r["order_id"], "order_number": r["order_number"], "report_type_label": r["report_type_label"]}
            for r in list_draft_reports_for_employee(db, user.employee_id)]


@router.get("/api/field-view/time-tracking/orders")
def get_field_view_time_tracking_orders(request: Request, db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """Auftragsauswahl für die reduzierte Zeiterfassung auf /mobil (seit 1.3.60, siehe
    CLAUDE.md „Zeiterfassung für Monteure"). Löst den Mitarbeiter wie GET /api/field-view/today
    ausschließlich über request.state.erp_user auf -- kein employee_id-Parameter, ein Monteur
    kann hierüber nie die Auftragsliste eines Kollegen abrufen. Reines Anzeige-Dict statt eines
    Pydantic-response_model (Muster list_relevant_contracts_for_employee() oben) -- die drei
    Felder entsprechen exakt dem, was time_tracking_context() (app/time_tracking.py) für die
    volle Seite ohnehin schon liefert, kein neues Anzeigeformat. Seit 1.8.24 in
    list_field_bookable_orders() (app/planning.py), die auch der Monteur-Zweig von
    GET /api/time-tracking/context nutzt."""
    user = getattr(request.state, "erp_user", None)
    if user is None or user.employee_id is None:
        return []
    return list_field_bookable_orders(db, user.employee_id)


@router.get("/api/field-view/upcoming")
def get_field_view_upcoming(request: Request, db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """"Eigene Plantafel-Einträge" auf /mobil (seit 1.3.61, siehe CLAUDE.md "Zeiterfassung für
    Monteure" -> "Eigene Plantafel-Einträge") -- eine reine Leseansicht der eigenen KOMMENDEN
    Termine, kein Zugriff auf die Plantafel selbst: kein Verschieben, keine fremden
    Kolonnen/Aufträge. Löst den Mitarbeiter wie GET /api/field-view/today ausschließlich über
    request.state.erp_user auf, bewusst eine leere Liste statt eines Fehlers ohne
    Mitarbeiterverknüpfung (dieselbe Kartenlogik wie die Wartungen-Karte, kein Kernbestandteil
    der Seite). GET /planning (die volle Plantafel) bleibt für `field` weiterhin gesperrt --
    dieser Endpunkt zeigt nur die eigene, bereits stark eingegrenzte Sicht, siehe
    list_upcoming_assignments_for_employee() (app/planning.py)."""
    user = getattr(request.state, "erp_user", None)
    if user is None or user.employee_id is None:
        return []
    return _with_open_concerns(db, list_upcoming_assignments_for_employee(db, user.employee_id))


@router.get("/api/field-view/timesheet.pdf")
def get_field_view_timesheet_pdf(
    request: Request, year: int | None = Query(None, ge=2000, le=2100), month: int | None = None,
    db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep,
):
    """Eigener Stundenzettel als PDF (seit 1.3.61, siehe CLAUDE.md "Zeiterfassung für Monteure"
    -> "Stundenzettel") -- ausschließlich die eigenen Buchungen, wie der Bildschirm-Stundenzettel
    ausschließlich über request.state.erp_user aufgelöst, kein employee_id-Parameter. Baut auf
    demselben gemeinsamen PDF-Rahmen wie Mahnung/Rechnung/Auftrag/Einsatzbericht/Angebot
    (render_framed_pdf(), siehe app/field_timesheet_pdf.py) -- mit Briefkopf, NICHT die alte,
    landscape-eigene Büro-Vorlage aus app/time_backoffice.py (admin-only, mehrere Mitarbeiter
    gleichzeitig, nutzt selbst bewusst NICHT den gemeinsamen Rahmen -- kein Vorbild für den
    Rahmen, nur für die Spaltenauswahl)."""
    user = getattr(request.state, "erp_user", None)
    if user is None or user.employee_id is None:
        raise HTTPException(status_code=422, detail=KEIN_MITARBEITER)
    today = berlin_today()
    year = year or today.year
    month = month or today.month
    if not (1 <= month <= 12):
        raise HTTPException(status_code=422, detail="Ungültiger Monat.")
    try:
        data = build_field_timesheet_pdf(db, user.employee_id, year, month)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    filename = f"Stundenzettel_{year:04d}-{month:02d}.pdf"
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/api/field-view/auftraege-suche", response_model=list[FieldOrderLineOut])
def get_field_view_auftraege_suche(q: str = "", db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """Seit 1.9.79 (Stufe 4, R4 Nachtrag 3, A): die Suche im Dialog „Für welchen Auftrag?“ -- alle nicht stornierten Aufträge nach Nummer,
    Titel, Objekt, Kunde, Adresse, ab 2 Zeichen, höchstens 20 Treffer (app/search.py::search_orders_for_field()); nur die Anzeigefelder
    der Liste, response_model kappt darauf. Nur für Berichte gebraucht -- deshalb nur mit dem Modul „Wartungen“ (sonst 403)."""
    if not is_module_enabled(db, "wartungen"):
        raise HTTPException(status_code=403, detail="Das Modul Wartungen & Reparaturen ist deaktiviert.")
    return search_orders_for_field(db, q)


@router.get("/api/field-view/auftraege/{order_id}/bericht-anlegen", response_model=FieldReportCreateDataOut)
def get_field_view_bericht_anlegen(order_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """Seit 1.9.79: was der Dialog zum Anlegen eines Berichts braucht -- der Auftrag als Zeile der Liste und seine Dachflächen (id, Name),
    für jeden Auftrag, zu dem ein Bericht entstehen darf (bericht_zum_auftrag_moeglich(): nicht storniert, sonst 403; unbekannt 404).
    Sonst kein Leserecht auf den Auftrag -- das entsteht erst über den eigenen Bericht."""
    if not is_module_enabled(db, "wartungen"):
        raise HTTPException(status_code=403, detail="Das Modul Wartungen & Reparaturen ist deaktiviert.")
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Auftrag nicht gefunden.")
    if not bericht_zum_auftrag_moeglich(order):
        raise HTTPException(status_code=409, detail=BERICHT_STORNIERT)  # seit 1.9.124 409 wie das Anlegen (bis 1.9.123 403)
    return {"auftrag": auftrag_zeile(order), "dachflaechen": list_roof_areas_for_order(db, order_id)}


@router.get("/api/field-view/properties/search", response_model=list[PropertySearchHitOut])
def get_field_view_property_search(q: str = "", db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """Die Monteurs-Objektsuche (Kernfunktion in app/search.py, siehe dort für die Begründung,
    warum eine künftige Büro-Suche sie erweitert statt ersetzt). MUSS vor
    GET /api/field-view/properties/{property_id} registriert sein: Starlette matcht Routen in
    Registrierungsreihenfolge, nicht nach Spezifität -- ein Aufruf von .../properties/search
    würde sonst am {property_id}:int-Platzhalter scheitern (422, "search" ist keine gültige
    Ganzzahl), das bereits mehrfach dokumentierte Literal-vs-Platzhalter-Muster (siehe CLAUDE.md).

    Liefert UNABHÄNGIG vom Aufrufer IMMER das feldsichere Ergebnis von
    search_properties_for_field() -- dieser Endpunkt IST die Monteurs-Suche, kein gemeinsamer,
    rollenabhängig antwortender Endpunkt (eine künftige, reichhaltigere Büro-Suche bekommt einen
    EIGENEN Endpunkt auf search_properties()). `q` ist der einzige Client-Parameter; ein
    zusätzlicher, erfundener Parameter (z. B. ?type=customer) wird von FastAPI ignoriert, kein
    Weg, mehr als Objekte zu bekommen. `limit` ist bewusst NICHT client-steuerbar (fest auf
    SEARCH_RESULT_LIMIT) -- ein ?limit=10000 kann nie mehr als die vorgesehenen zehn Treffer
    erzwingen. response_model=list[PropertySearchHitOut] kappt zusätzlich strukturell auf
    id/name/city/customer_name, selbst falls die Funktion künftig versehentlich mehr zurückgäbe."""
    return search_properties_for_field(db, q)


@router.get("/api/field-view/properties/{property_id}", response_model=PropertyAccessOut)
def get_field_view_property(property_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """Mobile Objektansicht (siehe Moduldocstring oben, "Dateiablage je Objekt") -- BEWUSST ohne
    jede Zugriffsbeschränkung auf property_id: ein Monteur erreicht jedes Objekt über seine ID,
    nicht nur die eigenen. Die Sperre sitzt ausschließlich im Inhalt: PropertyAccessOut ist
    dieselbe feldsichere Teilmenge wie bei GET /api/orders/{order_id}/property -- kein `notes`,
    keine `customer_id`/`is_primary_address`."""
    prop = db.get(Property, property_id)
    if prop is None:
        raise HTTPException(status_code=404, detail="Objekt nicht gefunden.")
    return prop


@router.get("/api/field-view/document-categories", response_model=list[FieldDocumentCategoryOut])
def get_field_view_document_categories(db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """Kategorie-Auswahl für den Monteur-Upload -- nur für Monteure freigegebene Kategorien
    (field_may_see_category(), beide Schlösser aus 1.3.62), damit die Oberfläche gar nicht erst
    eine gesperrte Kategorie zur Wahl anbietet. Der eigentliche Schutz sitzt trotzdem serverseitig
    im Upload-Endpunkt selbst (siehe unten) -- diese Liste ist nur die Komfort-Vorauswahl, kein
    zusätzliches Schloss."""
    categories = db.scalars(
        select(DocumentCategory).where(DocumentCategory.active == True)  # noqa: E712
        .order_by(DocumentCategory.sort_order, DocumentCategory.id)
    ).all()
    return [
        FieldDocumentCategoryOut(id=c.id, key=c.key, label=c.label)
        for c in categories if field_may_see_category(c)
    ]


@router.get("/api/field-view/properties/{property_id}/documents", response_model=list[PropertyDocumentListItemOut])
def get_field_view_property_documents(property_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """Zusammengeführte, nur für Monteure freigegebene Dokumentliste des Objekts (eigene
    Objekt-Uploads PLUS die Dokumente aller nicht archivierten Projekte des Objekts, siehe
    list_merged_documents_for_property() in app/property_documents.py) -- field_visible_only=True
    ist hier fest verdrahtet, nicht optional."""
    if db.get(Property, property_id) is None:
        raise HTTPException(status_code=404, detail="Objekt nicht gefunden.")
    return list_merged_documents_for_property(db, property_id, field_visible_only=True)


def _resolve_or_404(db: Session, property_id: int, source: str, document_id: int):
    resolved = resolve_property_document_for_field(db, property_id, source, document_id)
    if resolved is None:
        raise HTTPException(status_code=404, detail="Dokument nicht gefunden.")
    doc, path = resolved
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Dokument nicht gefunden.")
    return doc, path


@router.get("/api/field-view/properties/{property_id}/documents/{source}/{document_id}/view")
def view_field_view_property_document(
    property_id: Id, source: Literal["property", "project"], document_id: Id,
    db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep,
):
    """Der kritischste Endpunkt dieser Ansicht (zusammen mit .../download unten):
    resolve_property_document_for_field() prüft field_may_see_category() ERNEUT am
    Ausliefer-Zeitpunkt, nicht nur bei der Auflistung oben -- eine über die Liste nie gezeigte,
    aber per geratener {source}/{document_id} angefragte Datei aus einer gesperrten Kategorie
    liefert denselben 404 wie eine tatsächlich nicht existierende, damit eine Anfrage nicht
    einmal bestätigt, dass die Datei existiert."""
    doc, path = _resolve_or_404(db, property_id, source, document_id)
    return datei_antwort(path, doc.original_filename)


@router.get("/api/field-view/properties/{property_id}/documents/{source}/{document_id}/download")
def download_field_view_property_document(
    property_id: Id, source: Literal["property", "project"], document_id: Id,
    db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep,
):
    """Siehe view_field_view_property_document() oben -- identische Prüfung, nur ohne
    content_disposition_type='inline'."""
    doc, path = _resolve_or_404(db, property_id, source, document_id)
    return datei_antwort(path, doc.original_filename, herunterladen=True)


@router.post("/api/field-view/properties/{property_id}/documents", response_model=PropertyDocumentListItemOut)
# Seit 1.8.114 def statt async def: im Threadpool, die Datenbank nie auf der Event-Loop (Punkt 1a, tests/test_v419_verbindungen.py).
def upload_field_view_property_document(
    property_id: Id, request: Request, file: UploadFile = File(...), category_id: Id = Form(...),
    description: str | None = Form(None), db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep,
):
    """Eigener, objektgebundener Upload eines Monteurs (siehe CLAUDE.md "Dateiablage je Objekt"
    für die Objekt-statt-Sammelprojekt-Entscheidung -- ein spontaner Einsatz hat oft gar kein
    Projekt). category_id wird HIER serverseitig gegen field_may_see_category() geprüft,
    unabhängig davon, was GET .../document-categories der Oberfläche zur Auswahl anbietet -- ein
    direkter API-Aufruf mit einer gesperrten Kategorie schlägt ebenso fehl wie über die UI.
    Bilder werden wie Berichtsfotos verkleinert, Dokumente bleiben im Original
    (create_property_document()/_store_uploaded_file(), app/property_documents.py)."""
    if db.get(Property, property_id) is None:
        raise HTTPException(status_code=404, detail="Objekt nicht gefunden.")
    user = getattr(request.state, "erp_user", None)
    if user is None or user.employee_id is None:
        raise HTTPException(status_code=422, detail="Für den Upload wird eine Mitarbeiterverknüpfung benötigt.")
    category = db.get(DocumentCategory, category_id)
    if category is None or not field_may_see_category(category):
        raise HTTPException(status_code=422, detail="Diese Kategorie ist für Monteure nicht freigegeben.")
    if not file.filename:
        raise HTTPException(status_code=400, detail="Bitte eine Datei auswählen.")
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"Datei ist größer als {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    doc = create_property_document(
        db, property_id, category_id=category_id, file_data=data, original_filename=file.filename,
        description=description, uploaded_by_employee_id=user.employee_id,
    )
    return {
        "source": "property", "id": doc.id, "property_id": doc.property_id, "project_id": None,
        "category_key": category.key, "category_label": category.label,
        "original_filename": doc.original_filename, "content_type": doc.content_type,
        "file_size": doc.file_size, "description": doc.description, "uploaded_at": doc.uploaded_at,
        "is_image": is_image_type(doc.content_type), "can_preview": can_preview_type(doc.content_type),
    }


FIELD_HISTORY_DENIED = "Die Wartungshistorie zeigt die Monteursansicht nur für Objekte deiner Aufträge."


def _field_may_see_history(db: Session, role: AppUser, property_id: int) -> bool:
    """Seit 1.8.70 (Befund „Vor dem Echtbetrieb“ Punkt 2): die Wartungshistorie eines Objekts -- Liste und PDF -- sieht ein
    Monteur nur, wenn das Objekt zu einem seiner Aufträge gehört (field_accessible_property_ids(), dieselbe Regel wie
    Auftrag und Bericht). Vorher jedes Objekt, wie Objektansicht und Dokumente (die bleiben so, Betreiberentscheidung
    "Dateiablage je Objekt"). Büro/Admin unbeschränkt."""
    if role.role != ROLE_FIELD:
        return True
    return role.employee_id is not None and property_id in field_accessible_property_ids(db, role.employee_id)


def _require_field_history_access(db: Session, role: AppUser, property_id: int) -> None:
    if not _field_may_see_history(db, role, property_id):
        raise HTTPException(status_code=403, detail=FIELD_HISTORY_DENIED)


@router.get(
    "/api/field-view/properties/{property_id}/maintenance-history",
    response_model=list[ServiceReportHistoryOut],
)
def get_field_view_property_maintenance_history(property_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    """Alte Wartungsberichte des Objekts im bereits etablierten, reduzierten Schema
    (ServiceReportHistoryOut/_history_report_to_field_dict(), Rechtekonzept -> "Berichts-
    Eigentümerschaft") -- anders als list_property_history_for_field() (Auftrag-scoped, schließt
    den eigenen Auftrag aus) objektbezogen und ohne Ausschluss, siehe
    list_maintenance_history_for_property_field() in app/service_reports.py. Seit 1.8.70 für
    `field` nur an Objekten seiner Aufträge (_require_field_history_access())."""
    if db.get(Property, property_id) is None:
        raise HTTPException(status_code=404, detail="Objekt nicht gefunden.")
    _require_field_history_access(db, _role, property_id)
    return list_maintenance_history_for_property_field(db, property_id)


@router.get("/api/field-view/properties/{property_id}/maintenance-history/{report_id}/pdf")
def get_field_view_property_maintenance_history_report_pdf(
    property_id: Id, report_id: Id, db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep,
):
    """Detailansicht EINES früheren Berichts, ausschließlich über das Objekt erreichbar (Anlass:
    ein Monteur will vor einer erneuten Wartung nachvollziehen, was beim letzten Einsatz gemacht
    wurde, auch von einem inzwischen ausgeschiedenen Kollegen) -- die Liste oben zeigt dafür
    bereits `id` je Eintrag, dieser Endpunkt löst genau EINEN davon in ein vollständiges PDF auf.

    Anders als require_field_report_ownership() (app/routers/orders.py, für den EIGENEN Auftrag/
    Bericht gedacht) prüft resolve_property_history_report_for_field() KEINE Ersteller-Zuordnung
    -- nur, dass der Bericht tatsächlich zu DIESEM Objekt gehört und bereits unterschrieben ist.
    Eine geratene report_id oder eine, die zu einem ANDEREN Objekt gehört, liefert denselben 404
    wie ein nicht existierender Bericht (Muster resolve_property_document_for_field() oben).
    Reines Lesen: unter diesem Pfad existiert kein PUT/DELETE/sign -- die schreibenden
    Berichts-Endpunkte in app/routers/service_reports.py bleiben unverändert über
    require_field_report_ownership() auf den eigenen Bericht beschränkt.

    Das PDF entspricht dem Kundendokument bis auf einen einzigen Unterschied: keine Zeitbuchungen
    der Kollegen (build_service_report_pdf_for_field(), siehe app/service_report_pdf.py) -- kein
    Preis wird dadurch entfernt, ServiceReportMaterial/TimeEntry tragen ohnehin nirgends eine
    Preisspalte."""
    if db.get(Property, property_id) is None:
        raise HTTPException(status_code=404, detail="Objekt nicht gefunden.")
    report = resolve_property_history_report_for_field(db, property_id, report_id)
    if report is None or not _field_may_see_history(db, _role, property_id):
        raise HTTPException(status_code=404, detail="Bericht nicht gefunden.")
    pdf = build_service_report_pdf_for_field(db, report)
    filename = f"Einsatzbericht_{report.order.order_number}_{report.id}.pdf".replace("/", "-")
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{filename}"'})


@router.get("/api/mobile-settings", response_model=MobileSettingsOut)
def get_mobile_settings(db: Session = Depends(get_db, scope="function"), _role: AppUser = _any_role_dep):
    return mobile_settings_to_dict(load_mobile_settings(db))


@router.put("/api/mobile-settings", response_model=MobileSettingsOut)
def put_mobile_settings(
    payload: MobileSettingsUpdate, db: Session = Depends(get_db, scope="function"),
    _admin=Depends(require_admin("Nur Administratoren dürfen die Monteursansicht-Einstellungen ändern.")),
):
    shift_end_time = datetime.strptime(payload.shift_end_time, "%H:%M").time()
    return update_mobile_settings(db, shift_end_time)


@router.get("/manifest.json")
def get_manifest(db: Session = Depends(get_db, scope="function")):
    return JSONResponse(build_manifest(db), media_type="application/manifest+json")


# Seit 1.8.130 öffentlich wie /manifest.json (app/anmeldeschranke.py::OEFFENTLICH, nur die Größen aus ICON_SIZES), mit GET und HEAD
# (HEAD als eigene Route ohne Eintrag in der Schnittstellenbeschreibung, wie /health)
@router.get("/api/mobile-icon/{size}.png")
@router.head("/api/mobile-icon/{size}.png", include_in_schema=False)
def get_mobile_icon(size: int, db: Session = Depends(get_db, scope="function")):
    if size < 16 or size > 1024:
        raise HTTPException(status_code=404, detail="Ungültige Icon-Größe.")
    return Response(content=build_icon_png(db, size), media_type="image/png")
