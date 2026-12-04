"""Plantafel -> Kran-Kalender (seit 1.9.241, Stufe 6, R3b, Punkt 3).

Ein Einsatz mit einem Gerät, das ein eigenes Outlook-Postfach hat (der Kran, OperationalResource.outlook_mailbox, seit 1.9.161), steht an den Tagen dieses
Geräts im Kalender des Geräts -- Baustelle wie Kranvermietung. Je Gerät und zusammenhängender Folge seiner Tage ein ganztägiger Termin (CalendarEvent mit
resource_id und planning_slot_id), Besitzer das Gerät, Herkunft „erp“. Für diese Termine ist die Plantafel führend:

    Speichern  Anlegen, Ändern, Löschen eines Einsatzes und ein Wechsel des Auftragsstatus gleichen die Termine im selben Commit ab (abgleichen(),
               entfernen()); danach gehen sie wie jeder Termin des ERP sofort hinaus (senden(): push_event_best_effort(), Löschaufträge).
    Outlook    Was jemand in Outlook an einem solchen Termin ändert oder löscht, überschreibt bzw. legt der nächste Abgleich neu an
               (app/outlook_calendar_sync.py, „Plantafel führend“).
    Cron       Vor dem Abgleich eines Geräte-Postfachs zieht nachziehen() die Termine aller laufenden und künftigen Einsätze des Geräts nach (ein Postfach,
               das erst nach der Planung eingetragen wurde).

Was keine Termine bekommt: Einsätze eines abgeschlossenen oder stornierten Auftrags (sie zählen auch sonst nicht), Geräte ohne Postfach oder inaktive.
Termine, die direkt in Outlook entstehen, bleiben Termine am Kran (1.9.161); app/planning.py::kran_termin_uebernehmen() macht einen davon zur
Kranvermietung -- er wird dann der Termin des neuen Einsatzes.

Termininhalt: Titel (Auftrag · Projekt bzw. „Kranvermietung · Kunde“, „vorläufig:“ davor), Ort (Adresse), Text (Herkunft, Besetzung bzw. Bediener,
Notiz). Ins Protokoll geht davon nichts (Regel 18).

Seit 1.11.67 (W1 Variante A, K-1, K-7): eine Kranvermietung mit Uhrzeit (nur an einem Tag, app/kran_uhrzeit.py) steht als Termin mit dieser Uhrzeit im
Kalender, nicht ganztägig; jeder Termin der Plantafel zeigt in Outlook „Mit Vorbehalt“ (vorläufig) bzw. „Gebucht“ (fest) -- ANZEIGEN_ALS, gesendet als showAs.

Seit 1.11.74 (W2, K-6, K-8): dasselbe im Kalender einer Person. Steht an ihrem Konto der Schalter „Einsätze im Kalender“ (AppUser.einsaetze_im_kalender,
nur mit Postfach und Mitarbeiter, je Mitarbeiter an höchstens einem Konto), bekommt jeder Einsatz -- Baustelle wie Kranvermietung -- je Folge ihrer Tage
am Einsatz einen Termin in ihrem Kalender (Besitzer das Konto), Inhalt wie im Kalender des Geräts. Ein Termin gehört damit einem Gerät oder einem Konto:
der Schlüssel im Abgleich ist (Besitzer, erster Tag, letzter Tag), Besitzer (GERAET, id) oder (KONTO, id). Ändert sich am Konto Schalter, Postfach, Status
oder Mitarbeiter, gleicht konto_abgleichen() die Einsätze ab; konto_entfernen() vor dem Löschen eines Kontos. Im Büro-Kalender steht eine Kranvermietung
mit eingetragenem Bediener dann zweimal, am Kran und bei der Person (K-8: hingenommen).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from .auftragsstatus import geschlossen
from .berlin_time import berlin_today
from .models import AppUser, CalendarEvent, OperationalResource, PlanningSlot, PlanningSlotEmployee, PlanningSlotResource, WorkPreparation

HINWEIS = "Aus der Plantafel – bitte dort ändern; was hier geändert wird, überschreibt der nächste Abgleich."
# seit 1.11.67 (K-7): Status des Einsatzes -> showAs in Outlook („Mit Vorbehalt“, „Gebucht“); ein anderer Status sendet nichts (Outlook nimmt „Gebucht“)
ANZEIGEN_ALS = {"vorlaeufig": "tentative", "fest": "busy"}
# seit 1.11.74 (W2): wem ein Termin der Plantafel gehört -- der Name ist die Spalte am Termin (CalendarEvent.resource_id bzw. owner_user_id)
GERAET, KONTO = "resource_id", "owner_user_id"


def _postfach(resource: OperationalResource | None) -> str | None:
    from .outlook_calendar_sync import postfach_normal
    return postfach_normal(resource.outlook_mailbox) if resource is not None and resource.active else None


def konten_der_personen(db: Session, employee_ids: set[int]) -> dict[int, AppUser]:
    """Seit 1.11.74 (W2, K-6): je Mitarbeiter das Konto, in dessen Kalender seine Einsätze stehen -- aktiv, mit Postfach, Schalter an. Je Mitarbeiter
    höchstens eins (app/routers/users.py lässt den Schalter nur an einem zu); stünden doch zwei, keins -- ein Einsatz steht nie in zwei Kalendern
    derselben Person."""
    from .outlook_calendar_sync import postfach_normal
    ids = {e for e in employee_ids if e is not None}
    if not ids:
        return {}
    je: dict[int, list[AppUser]] = {}
    for konto in db.scalars(select(AppUser).where(AppUser.employee_id.in_(ids), AppUser.active.is_(True), AppUser.einsaetze_im_kalender.is_(True),
                                                  AppUser.outlook_mailbox.is_not(None)).order_by(AppUser.id)):
        if postfach_normal(konto.outlook_mailbox):
            je.setdefault(konto.employee_id, []).append(konto)
    return {e: konten[0] for e, konten in je.items() if len(konten) == 1}


def _besitzer(termin: CalendarEvent) -> tuple[str, int]:
    return (GERAET, termin.resource_id) if termin.resource_id is not None else (KONTO, termin.owner_user_id)


def _laeufe(tage: list[date]) -> list[tuple[date, date]]:
    """Zusammenhängende Folgen aufeinanderfolgender Kalendertage."""
    out: list[tuple[date, date]] = []
    for tag in sorted(set(tage)):
        if out and tag == out[-1][1] + timedelta(days=1):
            out[-1] = (out[-1][0], tag)
        else:
            out.append((tag, tag))
    return out


def _adresse(order) -> str:
    project = order.project
    prop = project.property if project is not None else None
    if prop is not None:
        return ", ".join(x for x in [prop.street, f"{prop.postal_code or ''} {prop.city or ''}".strip()] if x)
    return (order.property_address or "").replace("\n", ", ")


def _inhalt(slot: PlanningSlot, von: date, bis: date) -> dict:
    """Seit 1.9.262 (Stufe 6, R5a, Punkt 3) je Termin (von..bis, eine Folge von Tagen des Geräts): Besetzung bzw. Bediener nur, wer an einem dieser Tage am
    Einsatz steht -- bis 1.9.261 die ganze Besetzung in jedem Termin."""
    from .planning import EINSATZ_STATUS, _employee_name, _tage_der_zeile
    order = slot.preparation.order
    kran = slot.art == "kranvermietung"
    titel = f"Kranvermietung · {order.customer_name}" if kran else f"{order.order_number} · {order.project.name}"
    if slot.status == "vorlaeufig":
        titel = f"{EINSATZ_STATUS['vorlaeufig']}: {titel}"
    namen = ", ".join(_employee_name(x.employee) for x in slot.besetzung if any(von <= t <= bis for t in _tage_der_zeile(slot, x)))
    zeilen = [f"{HINWEIS} Auftrag {order.order_number}."]
    zeilen.append(("Bediener: " + namen if namen else "Ohne Bediener.") if kran else ("Besetzung: " + namen if namen else "Besetzung: niemand."))
    if slot.notes:
        zeilen.append("Notiz: " + slot.notes)
    # seit 1.11.67: Beginn und Ende im Termin (bis 1.11.66 aus dem Schlüssel im Abgleich) -- mit Uhrzeit nur, wenn der Einsatz genau diesen einen Tag hat
    mit_uhrzeit = slot.zeit_von is not None and slot.zeit_bis is not None and von == bis == slot.start_date == slot.end_date
    beginn = datetime.combine(von, slot.zeit_von if mit_uhrzeit else datetime.min.time())
    ende = datetime.combine(bis, slot.zeit_bis if mit_uhrzeit else datetime.min.time())
    return {"title": titel[:255], "location": _adresse(order)[:255] or None, "notes": "\n".join(zeilen), "all_day": not mit_uhrzeit, "is_private": False,
            "start_at": beginn, "end_at": ende, "show_as": ANZEIGEN_ALS.get(slot.status)}


def soll(slot: PlanningSlot) -> dict[tuple[tuple[str, int], date, date], dict]:
    """Je (Besitzer, erster Tag, letzter Tag) der Inhalt -- was im Kalender der Geräte und (seit 1.11.74) der Personen stehen soll. Besitzer ist
    (GERAET, resource_id) oder (KONTO, app_user_id); bis 1.11.73 nur die resource_id."""
    from .planning import _tage_der_zeile
    if geschlossen(slot.preparation.order):
        return {}
    out = {}
    for row in slot.geraete:
        if _postfach(row.resource) is None:
            continue
        for von, bis in _laeufe(list(_tage_der_zeile(slot, row))):
            out[((GERAET, row.resource_id), von, bis)] = _inhalt(slot, von, bis)
    konten = konten_der_personen(object_session(slot), {row.employee_id for row in slot.besetzung})
    for row in slot.besetzung:
        konto = konten.get(row.employee_id)
        if konto is None:
            continue
        for von, bis in _laeufe(list(_tage_der_zeile(slot, row))):
            out[((KONTO, konto.id), von, bis)] = _inhalt(slot, von, bis)
    return out


def _weg(db: Session, termin: CalendarEvent) -> None:
    from .outlook_calendar_sync import _loeschauftrag, wo_er_liegt
    if termin.outlook_event_id:
        ort = wo_er_liegt(termin)
        if ort is not None:
            _loeschauftrag(db, ort, termin.outlook_event_id)
    db.delete(termin)


def abgleichen(db: Session, slot: PlanningSlot) -> list[int]:
    """Gleicht die Termine eines Einsatzes ab (ohne Commit): was stimmt, bleibt unberührt; ein Termin desselben Besitzers (Gerät oder, seit 1.11.74,
    Konto) wandert auf eine neue Folge von Tagen, statt gelöscht und neu angelegt zu werden; was übrig ist, fällt weg (Löschauftrag, wenn es in Outlook
    liegt). Gibt die Termine zurück, die hinausgehen müssen."""
    vorhanden = list(db.scalars(select(CalendarEvent).where(CalendarEvent.planning_slot_id == slot.id).order_by(CalendarEvent.id)))
    ziel = soll(slot)
    offen = dict(ziel)
    rest = []
    for termin in vorhanden:
        schluessel = (_besitzer(termin), termin.start_at.date(), termin.end_at.date())
        if schluessel in offen:
            rest.append((termin, schluessel))
            del offen[schluessel]
        else:
            rest.append((termin, None))
    geaendert = []
    for termin, schluessel in rest:
        if schluessel is None:
            frei = next((k for k in offen if k[0] == _besitzer(termin)), None)
            if frei is None:
                _weg(db, termin)
                continue
            schluessel = frei
            del offen[frei]
        werte = {**ziel[schluessel], "external_source": "erp", GERAET: None, KONTO: None}  # Beginn und Ende seit 1.11.67 aus dem Inhalt (Uhrzeit)
        werte[schluessel[0][0]] = schluessel[0][1]  # derselbe Besitzer
        if any(getattr(termin, k) != v for k, v in werte.items()):
            for k, v in werte.items():
                setattr(termin, k, v)
            geaendert.append(termin)
    for ((spalte, besitzer_id), _von, _bis), inhalt in offen.items():
        termin = CalendarEvent(**{spalte: besitzer_id}, planning_slot_id=slot.id, external_source="erp", **inhalt)
        db.add(termin)
        geaendert.append(termin)
    db.flush()
    return [t.id for t in geaendert]


def entfernen(db: Session, slot_id: int) -> None:
    """Vor dem Löschen eines Einsatzes (ohne Commit): seine Termine fallen weg, in Outlook über Löschaufträge."""
    for termin in db.scalars(select(CalendarEvent).where(CalendarEvent.planning_slot_id == slot_id).order_by(CalendarEvent.id)).all():
        _weg(db, termin)
    db.flush()


def auftrag_abgleichen(db: Session, order_id: int) -> list[int]:
    """Nach einem Wechsel des Auftragsstatus (ohne Commit): abgeschlossen oder storniert -> keine Termine, wieder offen -> wieder da."""
    from .planning import _load_slot
    ids = db.scalars(select(PlanningSlot.id).join(WorkPreparation, PlanningSlot.preparation_id == WorkPreparation.id)
                     .where(WorkPreparation.order_id == order_id).order_by(PlanningSlot.id)).all()
    return [t for sid in ids for t in abgleichen(db, _load_slot(db, sid))]


def _einsaetze_mit_terminen_des_kontos(db: Session, konto_id: int, ab: date | None = None) -> set[int]:
    abfrage = select(CalendarEvent.planning_slot_id).where(CalendarEvent.owner_user_id == konto_id, CalendarEvent.planning_slot_id.is_not(None))
    if ab is not None:
        abfrage = abfrage.join(PlanningSlot, PlanningSlot.id == CalendarEvent.planning_slot_id).where(PlanningSlot.end_date >= ab)
    return set(db.scalars(abfrage))


def _einsaetze_der_person(db: Session, employee_id: int | None, ab: date) -> set[int]:
    if employee_id is None:
        return set()
    return set(db.scalars(select(PlanningSlot.id).join(PlanningSlotEmployee, PlanningSlotEmployee.slot_id == PlanningSlot.id)
                          .where(PlanningSlotEmployee.employee_id == employee_id, PlanningSlot.end_date >= ab)))


def _abgleichen_alle(db: Session, ids: set[int]) -> list[int]:
    """Seit 1.11.74 (W2) unter derselben Sperre wie das Speichern eines Einsatzes: zuerst die Arbeitsvorbereitungen der Einsätze in aufsteigender
    Reihenfolge (wie app/tag_aktionen.py::_sperren()), dann die Einsätze frisch geladen. Ein Nachziehen, das gleichzeitig mit einem Speichern läuft,
    wartet so auf dessen Commit und sieht danach seine Termine -- sonst legten beide denselben Termin an. Die Sperre hält bis zum Commit des Aufrufers."""
    from .planning import _load_slot
    if not ids:
        return []
    for prep_id in sorted(set(db.scalars(select(PlanningSlot.preparation_id).where(PlanningSlot.id.in_(ids))))):
        db.execute(select(WorkPreparation.id).where(WorkPreparation.id == prep_id).with_for_update())
    einsaetze = [_load_slot(db, sid, frisch=True) for sid in sorted(ids)]
    return [t for slot in einsaetze if slot is not None for t in abgleichen(db, slot)]  # None: inzwischen gelöscht


def nachziehen(db: Session, postfach, *, heute: date | None = None) -> list[int]:
    """Vor dem Abgleich eines Postfachs (ohne Commit, postfach: app/outlook_calendar_sync.py::Postfach): die Termine jedes Einsatzes, der heute oder
    später endet -- beim Gerät jedes Einsatzes mit diesem Gerät, beim Konto (seit 1.11.74) jedes Einsatzes seiner Person (nur mit Schalter) und jedes
    Einsatzes, der schon einen Termin in diesem Kalender hat."""
    heute = heute or berlin_today()
    if postfach.geraet is not None:
        ids = set(db.scalars(select(PlanningSlot.id).join(PlanningSlotResource, PlanningSlotResource.slot_id == PlanningSlot.id)
                             .where(PlanningSlotResource.resource_id == postfach.geraet.id, PlanningSlot.end_date >= heute)))
        return _abgleichen_alle(db, ids)
    konto = postfach.konto
    ids = _einsaetze_mit_terminen_des_kontos(db, konto.id, heute)
    if konto.einsaetze_im_kalender and konto.active:
        ids |= _einsaetze_der_person(db, konto.employee_id, heute)
    return _abgleichen_alle(db, ids)


def konto_abgleichen(db: Session, konto: AppUser, *, heute: date | None = None) -> list[int]:
    """Seit 1.11.74 (W2): nach einer Änderung am Konto -- Schalter, Postfach, aktiv, Mitarbeiter -- im selben Commit (ohne Commit): jeder Einsatz, der
    schon einen Termin in seinem Kalender hat (auch vergangene: Schalter aus heißt kein Einsatz mehr in diesem Kalender -- darunter die Einsätze einer
    früheren Person des Kontos), dazu die Einsätze seiner Person, die heute oder später enden. Ein vergangener Einsatz bekommt keinen neuen Termin
    (wie beim Gerät)."""
    heute = heute or berlin_today()
    db.flush()
    ids = _einsaetze_mit_terminen_des_kontos(db, konto.id)
    ids |= _einsaetze_der_person(db, konto.employee_id, heute)
    return _abgleichen_alle(db, ids)


def konto_entfernen(db: Session, konto_id: int) -> None:
    """Seit 1.11.74 (W2): vor dem Löschen eines Kontos (ohne Commit) -- seine Termine der Plantafel fallen weg, in Outlook über Löschaufträge. Sie
    gehören der Plantafel und sperren das Löschen nicht (app/konto_loeschen.py)."""
    for termin in db.scalars(select(CalendarEvent).where(CalendarEvent.owner_user_id == konto_id, CalendarEvent.planning_slot_id.is_not(None))
                             .order_by(CalendarEvent.id)).all():
        _weg(db, termin)
    db.flush()


def senden(db: Session, termin_ids: list[int]) -> None:
    """Nach dem Commit: die Termine gehen sofort hinaus, Löschaufträge werden abgearbeitet -- best effort wie jeder Termin des ERP; was scheitert,
    holt der nächste Abgleich nach."""
    from .outlook_calendar_sync import loeschauftraege_best_effort, push_event_best_effort
    for termin_id in termin_ids:
        push_event_best_effort(db, termin_id)
    loeschauftraege_best_effort(db)
