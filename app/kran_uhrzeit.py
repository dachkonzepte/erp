"""Uhrzeit an der Kranvermietung (seit 1.11.67, W1 Variante A; Entscheidungen K-1 bis K-3 und K-7 vom 30.11.2026).

    Wo          nur an einer Kranvermietung mit genau einem Tag (start_date = end_date), beide Werte oder keiner; leer = ganztägig wie bisher. Eine Baustelle
                hat nie eine Uhrzeit. Stunde und Minute, „bis“ nach „von“ (höchstens 23:59).
    Warnungen   zwei Einsätze mit Uhrzeit (am selben Kran oder mit demselben Bediener) warnen nur, wenn sich ihre Zeiten überschneiden (K-2); gegen alles
                Ganztägige -- Baustelle, Einsatz ohne Uhrzeit, Abwesenheit -- zählt der ganze Tag. Ein Termin am Kran mit Uhrzeit zählt gegen eine
                Kranvermietung mit Uhrzeit nach Überschneidung, sonst als ganzer Tag (app/planning.py::_termine_am_einsatz()).
    Tag-Aktionen Verschieben behält die Uhrzeit; Verlängern oder einen Tag dazusetzen macht den Einsatz wieder ganztägig, mit Hinweis (K-3,
                app/tag_aktionen.py::_uhrzeit_folgen()); „Rückgängig“ stellt sie wieder her.
    Outlook     der Termin im Kran-Kalender hat die Uhrzeit (app/kran_kalender.py); „Als Kranvermietung übernehmen“ übernimmt die Uhrzeit des Termins (N3,
                termin_uhrzeit()).

Hier nur, was ohne Datenbank geht -- die Sätze, die Prüfung und die Schreibweise; Schema (app/schemas.py) und Server (app/planning.py) nehmen dieselben.
"""

from __future__ import annotations

from datetime import date, datetime, time

UHRZEIT_PAAR = "Die Uhrzeit braucht „von“ und „bis“ – oder beides leer (ganztägig)."
UHRZEIT_FOLGE = "Die Uhrzeit „bis“ muss nach „von“ liegen."
UHRZEIT_MINUTEN = "Die Uhrzeit bitte in Stunden und Minuten, z. B. 08:00."
UHRZEIT_NUR_KRAN = "Eine Uhrzeit gibt es nur an einer Kranvermietung."
UHRZEIT_EIN_TAG = "Eine Uhrzeit gibt es nur an einem Tag – bitte „Von“ und „Bis“ auf denselben Tag setzen oder die Uhrzeit leeren."
MITTERNACHT_BIS = time(23, 59)  # ein Termin aus Outlook, der um Mitternacht endet, endet als Kranvermietung um 23:59 (termin_uhrzeit())


class UhrzeitUngueltig(ValueError):
    """Die Uhrzeit passt nicht zum Einsatz -- 422."""


def minuten_pruefen(wert: time | None) -> None:
    """Nur Stunde und Minute, ohne Zeitzone."""
    if wert is not None and (wert.second or wert.microsecond or wert.tzinfo is not None):
        raise UhrzeitUngueltig(UHRZEIT_MINUTEN)


def paar_pruefen(von: time | None, bis: time | None) -> None:
    """Beide oder keiner, Minuten, „bis“ nach „von“."""
    if (von is None) != (bis is None):
        raise UhrzeitUngueltig(UHRZEIT_PAAR)
    minuten_pruefen(von)
    minuten_pruefen(bis)
    if von is not None and not von < bis:
        raise UhrzeitUngueltig(UHRZEIT_FOLGE)


def uhrzeit_pruefen(von: time | None, bis: time | None, *, art: str, start: date, ende: date) -> None:
    """Die ganze Regel am Einsatz: Paar, nur an einer Kranvermietung, nur an einem Tag."""
    paar_pruefen(von, bis)
    if von is None:
        return
    if art != "kranvermietung":
        raise UhrzeitUngueltig(UHRZEIT_NUR_KRAN)
    if start != ende:
        raise UhrzeitUngueltig(UHRZEIT_EIN_TAG)


def text(von: time | None, bis: time | None) -> str | None:
    """„08:00–12:00“, ganztägig None."""
    return f"{von:%H:%M}–{bis:%H:%M}" if von is not None and bis is not None else None


def ueberschneiden(a_von: datetime, a_bis: datetime, b_von: datetime, b_bis: datetime) -> bool:
    """Zwei Zeitspannen überschneiden sich -- eine, die endet, wenn die andere beginnt, nicht (08:00–12:00 und 12:00–16:00)."""
    return a_von < b_bis and b_von < a_bis


def spanne(slot) -> tuple[datetime, datetime] | None:
    """Beginn und Ende eines Einsatzes mit Uhrzeit, sonst None (ganztägig)."""
    if slot.zeit_von is None or slot.zeit_bis is None:
        return None
    return datetime.combine(slot.start_date, slot.zeit_von), datetime.combine(slot.start_date, slot.zeit_bis)


def getrennt(a, b) -> bool:
    """K-2: zwei Einsätze mit Uhrzeit, deren Zeiten sich nicht überschneiden -- dann keine Warnung „Person doppelt“ oder „Gerät doppelt“. Ist einer
    ganztägig, zählt der ganze Tag (False)."""
    sa, sb = spanne(a), spanne(b)
    return sa is not None and sb is not None and not ueberschneiden(*sa, *sb)


def termin_uhrzeit(termin) -> tuple[time, time] | None:
    """N3: die Uhrzeit, die eine Kranvermietung aus einem Termin übernimmt -- nur ein Termin mit Uhrzeit an einem Tag (endet er um Mitternacht des
    Folgetags, bis 23:59); ganztägig oder über mehrere Tage None (die Kranvermietung gilt dann ganztägig an seinen Tagen)."""
    if termin.all_day or termin.end_at <= termin.start_at:
        return None
    tag = termin.start_at.date()
    if termin.end_at.date() == tag:
        bis = termin.end_at.time().replace(second=0, microsecond=0)
    elif termin.end_at.time() == time.min and (termin.end_at.date() - tag).days == 1:
        bis = MITTERNACHT_BIS
    else:
        return None
    von = termin.start_at.time().replace(second=0, microsecond=0)
    return (von, bis) if von < bis else None
