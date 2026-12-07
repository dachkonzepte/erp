"""Wöchentlicher Hinweis „Meldungen des NAS ansehen“ auf „Start“ (seit 1.11.81, NAS-Sicherung N-3c; NAS-7, Entscheidung des Betriebs vom 04.12.2026).

Was nur das NAS sieht -- Laufwerke, Speicher, freier Platz, die Aufgabe „Imagesicherung“, die Schnappschüsse --, meldet UGOS nur in UGOS selbst (keine Mail,
keine App). Darum erinnert „Start“ die Admins einmal je Woche: ab Montag (Europe/Berlin) steht der Hinweis, bis ein Admin „Erledigt“ klickt -- einmal für
alle Admins, dann erst wieder am nächsten Montag. Nur, wo die Überwachung der Sicherung eingerichtet ist (app/sicherung.py::ordner(): im Betrieb immer, in
Entwicklung und Test nur mit DK_SICHERUNG_STATUS). Gespeichert wird nur die Woche und wann (Tabelle nas_meldungen_erledigt), wer -- in der
Änderungshistorie (Regel 18: kein Inhalt aus UGOS, nur dass nachgesehen wurde).
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .audit import record_audit_entry
from .berlin_time import berlin_today, utc_jetzt
from .models import NasMeldungenErledigt
from .sicherung import ordner

ART = "NAS-Meldungen"          # Art in der Änderungshistorie; die Aktion steht wörtlich im Aufruf (test_v732 prüft ihre Länge)
TEXT = ("Einmal je Woche in UGOS nachsehen: die Benachrichtigungen, Speicher und Laufwerke, in „Sync & Backup“ die Aufgabe „Imagesicherung“ und die "
        "Schnappschüsse. Danach „Erledigt“ – der Hinweis kommt am nächsten Montag wieder.")
VERALTET = "Diese Woche ist vorbei – der Hinweis gilt jetzt der neuen Woche."
NICHT_EINGERICHTET = "Die Überwachung der Sicherung ist hier nicht eingerichtet."


class WocheVorbei(ValueError):
    pass


class NichtEingerichtet(ValueError):
    pass


def woche_von(tag: date) -> date:
    """Der Montag der Woche, in der tag liegt."""
    return tag - timedelta(days=tag.weekday())


def faellig(db: Session, heute: date | None = None) -> date | None:
    """Der Montag der laufenden Woche, solange für sie niemand „Erledigt“ geklickt hat -- sonst None, ebenso ohne Überwachung."""
    if ordner() is None:
        return None
    woche = woche_von(berlin_today() if heute is None else heute)
    erledigt = db.scalar(select(NasMeldungenErledigt.id).where(NasMeldungenErledigt.woche == woche))
    return None if erledigt is not None else woche


def stand(db: Session, heute: date | None = None) -> dict:
    """Für die Antwort an „Start“: die Woche des Hinweises (ISO, der Montag) und der Text -- beides None ohne Hinweis."""
    woche = faellig(db, heute)
    return {"nas_woche": woche, "nas_text": TEXT if woche is not None else None}


def erledigen(db: Session, woche: date, *, user_id: int | None, user_name: str | None, heute: date | None = None) -> None:
    """„Erledigt“ für die Woche, die der Hinweis zeigte. Eine andere als die laufende -> WocheVorbei (die Seite war von letzter Woche). Schon erledigt (ein
    zweiter Klick, ein anderer Admin zugleich): nichts zu tun, kein zweiter Eintrag. Committet."""
    if ordner() is None:
        raise NichtEingerichtet(NICHT_EINGERICHTET)
    if woche != woche_von(berlin_today() if heute is None else heute):
        raise WocheVorbei(VERALTET)
    if faellig(db, heute) is None:
        return  # schon erledigt
    try:
        # Zeile und Eintrag der Historie in einem SAVEPOINT: klickt ein anderer Admin zugleich, scheitert der zweite an UNIQUE(woche) -- beides weg,
        # nichts doppelt (unter SQLite ist der SAVEPOINT selbst die Transaktion, Regel 23)
        with db.begin_nested():
            db.add(NasMeldungenErledigt(woche=woche, erledigt_am=utc_jetzt()))
            record_audit_entry(db, action="nachgesehen und erledigt", entity_type=ART, entity_id=woche.isoformat(),
                               entity_label=f"Woche ab {woche:%d.%m.%Y}", actor_user_id=user_id, actor_name=user_name)
            db.flush()
    except IntegrityError:
        return  # ein anderer Admin war schneller: erledigt ist erledigt
    db.commit()
