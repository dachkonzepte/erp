"""Router: users

Automatisch aus app/main.py in Version 1.0.7 extrahiert (main.py-Aufteilung,
siehe README). Enthaelt 4 Endpunkt(e), unveraendert
uebernommen -- reine Verschiebung, keine Verhaltensaenderung.

Seit 1.8.98 (app/sitzungen.py): ein neues Passwort und das Deaktivieren beenden alle Sitzungen des Benutzers, das Zurücksetzen des
zweiten Faktors ebenso (app/two_factor.py::reset()). Ändert ein Administrator hier sein eigenes Passwort, bleibt sein Gerät mit einer
neuen Sitzung angemeldet.
"""

from fastapi import APIRouter
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import device_trust
from .. import sitzungen
from .. import two_factor
from ..auth import hash_password
from ..database import get_db
from ..deps import require_admin
from ..konto_loeschen import KontoVerwendet, konto_loeschen, verwendungen
from ..models import AppUser, Employee
from ..kran_kalender import konto_abgleichen, senden
from ..outlook_calendar_sync import PostfachVergeben, loeschauftraege_best_effort, postfach_gewechselt, postfach_normal, postfach_pruefen
from ..schemas import AppUserCreate, AppUserOut, AppUserUpdate
from ..telefonbuch import nach_namen
from ..ids import Id

router = APIRouter()

@router.get("/api/users", response_model=list[AppUserOut])
def list_app_users(db: Session = Depends(get_db, scope="function"), current: AppUser = Depends(require_admin("Nur Administratoren dürfen die Benutzerliste einsehen."))):
    """Seit 1.8.103 mit der Zahl der geltenden Sitzungen je Benutzer, seit 1.8.106 auch der vertrauten Geräte (nur gelesen), seit 1.9.342 mit
    den Bereichen, in denen das Konto steht (verwendet_in, leer = nie verwendet)."""
    users = db.scalars(select(AppUser).order_by(*nach_namen(AppUser.display_name), AppUser.id)).all()
    return [AppUserOut.model_validate(u, from_attributes=True).model_copy(
        update={"active_sessions": sitzungen.anzahl(db, u), "trusted_device_count": device_trust.anzahl(db, u),
                "verwendet_in": verwendungen(db, u.id)}) for u in users]


def _postfach(db: Session, adresse: str | None, *, konto_id: int | None = None) -> str | None:
    try:
        return postfach_pruefen(db, adresse, konto_id=konto_id)
    except PostfachVergeben as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


OHNE_POSTFACH = "„Einsätze im Kalender“ braucht ein Outlook-Postfach und einen verknüpften Mitarbeiter."


def _einsaetze_pruefen(db: Session, *, konto_id: int | None, schalter: bool, postfach: str | None, employee_id: int | None) -> None:
    """Seit 1.11.74 (W2, K-6): der Schalter „Einsätze im Kalender“ nur mit Postfach und Mitarbeiter (422), je Mitarbeiter an höchstens einem Konto
    (409, auch ein inaktives zählt -- würde es wieder aktiv, stünden die Einsätze sonst in zwei Kalendern). Mit den Werten nach dem Speichern, bevor
    etwas am Konto geändert ist."""
    if not schalter:
        return
    if not postfach or employee_id is None:
        raise HTTPException(status_code=422, detail=OHNE_POSTFACH)
    anderes = db.scalar(select(AppUser).where(AppUser.employee_id == employee_id, AppUser.einsaetze_im_kalender.is_(True), AppUser.id != konto_id)
                        .order_by(AppUser.id))
    if anderes is not None:
        raise HTTPException(status_code=409, detail=f"Die Einsätze dieses Mitarbeiters stehen schon im Kalender des Kontos „{anderes.username}“ – dort zuerst ausschalten.")


@router.post("/api/users", response_model=AppUserOut)
def create_app_user(payload: AppUserCreate, db: Session = Depends(get_db, scope="function"),
                    _admin: AppUser = Depends(require_admin("Nur Administratoren dürfen ERP-Benutzer anlegen."))):
    """Seit 1.8.130 ohne Ersteinrichtungs-Ausnahme: bis dahin legte ohne Konto jeder hier das erste Konto als Admin an; das erste Konto
    entsteht jetzt nur per Befehl auf dem Server (scripts/erstes_konto.py), die Schranke hält die App bis dahin geschlossen."""
    if db.scalar(select(AppUser).where(AppUser.username == payload.username.strip())):
        raise HTTPException(status_code=409, detail="Benutzername ist bereits vergeben.")
    if payload.employee_id is not None and db.get(Employee, payload.employee_id) is None:
        raise HTTPException(status_code=422, detail="Mitarbeiter wurde nicht gefunden.")
    postfach = _postfach(db, payload.outlook_mailbox)
    _einsaetze_pruefen(db, konto_id=None, schalter=payload.einsaetze_im_kalender, postfach=postfach, employee_id=payload.employee_id)
    user = AppUser(username=payload.username.strip(), password_hash=hash_password(payload.password), display_name=payload.display_name.strip(), employee_id=payload.employee_id, role=payload.role, active=payload.active, outlook_mailbox=postfach,
                   einsaetze_im_kalender=payload.einsaetze_im_kalender)
    db.add(user); db.flush()
    zu_senden = konto_abgleichen(db, user) if user.einsaetze_im_kalender else []  # seit 1.11.74 (W2)
    db.commit()
    senden(db, zu_senden)  # nach dem Commit, best effort wie beim Speichern eines Einsatzes
    db.refresh(user)
    return user


@router.put("/api/users/{user_id}", response_model=AppUserOut)
def update_app_user(user_id: Id, payload: AppUserUpdate, db: Session = Depends(get_db, scope="function"), current: AppUser = Depends(require_admin("Nur Administratoren dürfen ERP-Benutzer ändern.")),
                    request: Request = None, response: Response = None):
    user = db.get(AppUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="ERP-Benutzer nicht gefunden.")
    username = payload.username.strip()
    duplicate = db.scalar(select(AppUser).where(AppUser.username == username, AppUser.id != user_id))
    if duplicate:
        raise HTTPException(status_code=409, detail="Benutzername ist bereits vergeben.")
    if payload.employee_id is not None and db.get(Employee, payload.employee_id) is None:
        raise HTTPException(status_code=422, detail="Mitarbeiter wurde nicht gefunden.")

    active_admins = db.scalars(select(AppUser).where(AppUser.role == "admin", AppUser.active == True)).all()
    removes_active_admin = user.role == "admin" and user.active and (payload.role != "admin" or not payload.active)
    if removes_active_admin and len(active_admins) <= 1:
        raise HTTPException(status_code=409, detail="Der letzte aktive Administrator kann nicht deaktiviert oder herabgestuft werden.")
    if user.id == current.id and (payload.role != "admin" or not payload.active):
        raise HTTPException(status_code=409, detail="Das aktuell angemeldete Administratorkonto kann sich nicht selbst deaktivieren oder herabstufen.")

    deaktiviert = user.active and not payload.active
    postfach = _postfach(db, payload.outlook_mailbox, konto_id=user.id)
    schalter = user.einsaetze_im_kalender if payload.einsaetze_im_kalender is None else payload.einsaetze_im_kalender
    _einsaetze_pruefen(db, konto_id=user.id, schalter=schalter, postfach=postfach, employee_id=payload.employee_id)
    # seit 1.11.74 (W2): ändert sich, was die Einsätze im Kalender dieses Kontos bestimmt, gleicht der Speichern die Einsätze ab
    vorher = (user.active, postfach_normal(user.outlook_mailbox), user.einsaetze_im_kalender, user.employee_id)
    user.username = username
    user.display_name = payload.display_name.strip()
    user.employee_id = payload.employee_id
    user.role = payload.role
    user.active = payload.active
    postfach_gewechselt(db, konto_id=user.id, alt=user.outlook_mailbox, neu=postfach)
    user.outlook_mailbox = postfach
    user.einsaetze_im_kalender = schalter
    if payload.new_password:
        user.password_hash = hash_password(payload.new_password)
    if payload.new_password or deaktiviert:
        # Seit 1.8.98: im selben Commit enden alle Sitzungen des Benutzers -- auch nach einem späteren Reaktivieren gilt keine alte.
        sitzungen.alle_beenden(db, user, request=request, response=response)
    zu_senden = []
    if vorher != (user.active, postfach_normal(user.outlook_mailbox), user.einsaetze_im_kalender, user.employee_id):
        zu_senden = konto_abgleichen(db, user)
    db.commit()
    senden(db, zu_senden)  # nach dem Commit, best effort wie beim Speichern eines Einsatzes
    if payload.new_password:
        # Erst das Passwort committen, dann alle vertrauten Geräte des BEARBEITETEN Kontos
        # (user, nicht current) widerrufen -- ohne diesen Fund bliebe die Lücke, dass ein
        # Admin-Passwortwechsel für einen anderen Nutzer dessen vertraute Geräte stehen lässt,
        # siehe CLAUDE.md.
        device_trust.revoke_all(db, user)
    db.refresh(user)
    return user


@router.post("/api/users/{user_id}/reset-two-factor")
def reset_user_two_factor(user_id: Id, db: Session = Depends(get_db, scope="function"), current: AppUser = Depends(require_admin("Nur Administratoren dürfen den zweiten Faktor zurücksetzen."))):
    """Setzt den zweiten Faktor eines ANDEREN Administrators zurück (verlorenes/neues Telefon) --
    bewusst nicht für das eigene Konto (siehe CLAUDE.md "Zwei-Faktor-Authentifizierung für
    Administratoren"): sonst ließe sich die Pflicht zum zweiten Faktor über die eigene
    Benutzerverwaltung wieder abschalten. Existiert nur ein einziger aktiver Administrator, gibt
    es keinen ANDEREN, der das hier tun könnte -- dann bleiben nur die eigenen
    Wiederherstellungscodes oder scripts/reset_admin_2fa.py auf dem Server."""
    user = db.get(AppUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="ERP-Benutzer nicht gefunden.")
    if user.id == current.id:
        raise HTTPException(status_code=409, detail="Der eigene zweite Faktor kann hier nicht zurückgesetzt werden -- dafür sind die eigenen Wiederherstellungscodes oder das Notfallskript auf dem Server nötig.")
    two_factor.reset(db, user)
    return {"ok": True}


@router.post("/api/users/{user_id}/end-sessions")
def end_user_sessions(user_id: Id, db: Session = Depends(get_db, scope="function"),
                      current: AppUser = Depends(require_admin("Nur Administratoren dürfen Sitzungen beenden.")),
                      request: Request = None, response: Response = None):
    """Seit 1.8.103 (Korrektur 98-11): ein Administrator beendet alle Sitzungen eines Benutzers -- jede Anmeldung auf jedem Gerät endet,
    die nächste Anfrage dort braucht eine neue Anmeldung. Beendet er seine eigenen, bleibt dieses Gerät mit einer neuen Sitzung
    angemeldet (wie beim eigenen Passwort, Festlegung 1.8.98 Nr. 6). Seit 1.8.106 (Korrektur 103-2) sind im selben Commit auch alle
    vertrauten Geräte des Benutzers abgemeldet -- die nächste Anmeldung braucht wieder den zweiten Faktor, auch auf diesem Gerät."""
    user = db.get(AppUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="ERP-Benutzer nicht gefunden.")
    vorher = sitzungen.anzahl(db, user)
    geraete = device_trust.anzahl(db, user)
    sitzungen.alle_beenden(db, user, request=request, response=response)
    device_trust.revoke_all(db, user)  # committet -- die beendeten Sitzungen gehen mit
    if user.id == current.id:
        response.delete_cookie(device_trust.TRUST_COOKIE_NAME)
    return {"ok": True, "sitzungen_beendet": vorher, "geraete_abgemeldet": geraete}


@router.post("/api/users/{user_id}/deaktivieren", response_model=AppUserOut)
def deactivate_app_user(user_id: Id, db: Session = Depends(get_db, scope="function"),
                        current: AppUser = Depends(require_admin("Nur Administratoren dürfen ERP-Benutzer deaktivieren."))):
    """Seit 1.9.342: ein Konto deaktivieren, ohne den Rest anzufassen -- der Knopf „Deaktivieren“ der Seite (statt „Löschen“ bei einem verwendeten
    Konto). PUT /api/users/{id} ist ein volles Update (Regel 22): schickte die Seite nur active=false, fielen Rolle und Mitarbeiter auf die Vorgabe.
    Dieselben Prüfungen wie dort (nicht das eigene Konto, nicht der letzte aktive Administrator); wie dort enden im selben Commit alle Sitzungen
    (Regel 30). Ein schon inaktives Konto bleibt, wie es ist."""
    user = db.get(AppUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="ERP-Benutzer nicht gefunden.")
    if user.id == current.id:
        raise HTTPException(status_code=409, detail="Das aktuell angemeldete Administratorkonto kann sich nicht selbst deaktivieren oder herabstufen.")
    if user.active:
        if user.role == "admin":
            aktive_admins = db.scalars(select(AppUser).where(AppUser.role == "admin", AppUser.active == True)).all()  # noqa: E712
            if len(aktive_admins) <= 1:
                raise HTTPException(status_code=409, detail="Der letzte aktive Administrator kann nicht deaktiviert oder herabgestuft werden.")
        user.active = False
        sitzungen.alle_beenden(db, user)
        zu_senden = konto_abgleichen(db, user)  # seit 1.11.74 (W2): ein inaktives Konto hat keine Einsätze im Kalender
        db.commit()
        senden(db, zu_senden)  # nach dem Commit, best effort wie beim Speichern eines Einsatzes
        db.refresh(user)
    return AppUserOut.model_validate(user, from_attributes=True).model_copy(update={"verwendet_in": verwendungen(db, user.id)})


@router.delete("/api/users/{user_id}")
def delete_app_user(user_id: Id, db: Session = Depends(get_db, scope="function"), current: AppUser = Depends(require_admin("Nur Administratoren dürfen ERP-Benutzer löschen."))):
    user = db.get(AppUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="ERP-Benutzer nicht gefunden.")
    if user.id == current.id:
        raise HTTPException(status_code=409, detail="Das aktuell angemeldete Benutzerkonto kann nicht gelöscht werden.")
    if user.role == "admin" and user.active:
        active_admins = db.scalars(select(AppUser).where(AppUser.role == "admin", AppUser.active == True)).all()
        if len(active_admins) <= 1:
            raise HTTPException(status_code=409, detail="Der letzte aktive Administrator kann nicht gelöscht werden.")
    # Seit 1.9.340: steht das Konto anderswo (Aufgabe angelegt, Antrag entschieden, Zeit gebucht …), 409 mit den Bereichen und dem Rat zu
    # deaktivieren -- bis dahin 500 unter PostgreSQL (Fremdschlüssel, bekannt seit 1.8.13). app/konto_loeschen.py
    try:
        konto_loeschen(db, user)
    except KontoVerwendet as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    loeschauftraege_best_effort(db)  # seit 1.11.74: seine Termine der Plantafel auch aus Outlook
    return {"ok": True}
