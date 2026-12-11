"""Büro-Kalender: Termin der Plantafel nur lesend, Besitzer „(Monteur)“ (seit 1.11.99, Arbeitsliste Nr. 10).

Bis 1.11.98 öffnete ein Termin eines Einsatzes (im Kalender eines Geräts oder seit 1.11.74 einer Person, CalendarEvent.planning_slot_id) den Dialog
„Termin bearbeiten“ mit „Speichern“ und „Löschen“ -- beides lehnte der Server mit 409 ab. Seither sagt die Antwort je Termin `aus_der_plantafel`, und die
Seite öffnet ihn im Dialog zum Lesen (wie einen Serientermin aus Outlook): Überschrift „Termin aus der Plantafel“, Hinweis, Angaben, nur „Schließen“. Gehört
ein Termin einem Konto, das die Auswahl der Besitzer nicht anbietet (nur aktive Büro-Konten), steht dahinter „(Monteur)“ für ein aktives Konto der
Monteurin (`besitzer_vermerk` vom Server), sonst wie bisher „(nicht mehr verfügbar)“. Der Server lehnt Ändern und Löschen weiter mit 409 ab.
Im Browser: scripts/klicktest_einsatz_im_kalender.py (Lese-Dialog, Löschen 409, Besitzer „Ole Offen (Monteur)“).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from app.calendar_events import besitzer_vermerk, event_to_dict, redact_for_busy
from app.models import AppUser, CalendarEvent

ROOT = Path(__file__).resolve().parent.parent


def _konto(rolle, aktiv=True):
    return AppUser(username=f"k-{rolle}-{aktiv}", display_name="Konto", role=rolle, active=aktiv, password_hash="x")


@pytest.mark.parametrize("konto, erwartet", [
    (_konto("field"), "Monteur"),
    (_konto("field", aktiv=False), None),        # deaktiviert: die Seite schreibt „nicht mehr verfügbar“
    (_konto("buero_auftrag"), None),
    (_konto("buero_finanzen"), None),
    (_konto("admin"), None),
    (_konto("buero_auftrag", aktiv=False), None),
    (None, None),                                # ein Gerät ist Besitzer
])
def test_besitzer_vermerk(konto, erwartet):
    assert besitzer_vermerk(konto) == erwartet


def _termin(**werte):
    return CalendarEvent(id=1, title="Einsatz", start_at=datetime(2026, 11, 9), end_at=datetime(2026, 11, 13), all_day=True, is_private=False,
                         external_source="erp", **werte)


def test_antwort_nennt_plantafel_und_vermerk(db_session):
    mit = event_to_dict(db_session, _termin(planning_slot_id=5, owner=_konto("field")))
    ohne = event_to_dict(db_session, _termin())
    assert (mit["aus_der_plantafel"], mit["besitzer_vermerk"]) == (True, "Monteur")
    assert (ohne["aus_der_plantafel"], ohne["besitzer_vermerk"]) == (False, None)
    assert "planning_slot_id" not in mit  # nur das Kennzeichen, keine Kennung des Einsatzes
    # „Belegt“ (privat für andere) bleibt wie bisher ohne beides -- die Seite öffnet ihn gar nicht
    assert set(redact_for_busy(mit)) == {"id", "start_at", "end_at", "all_day", "owner_user_id", "owner_name", "resource_id", "resource_name",
                                         "is_private", "title"}


def _html():
    return (ROOT / "app/templates/calendar.html").read_text(encoding="utf-8")


def _funktion(html, name):
    start = html.index(f"function {name}(")
    return html[start:html.index("\n}\n", start)]


def test_seite_oeffnet_plantafel_nur_lesend():
    html = _html()
    edit = _funktion(html, "openEdit")
    # vor resetModal() und vor jedem Befüllen des Dialogs zum Bearbeiten
    assert edit.index("if(e.aus_der_plantafel){openPlantafel(e);return}") < edit.index("resetModal();")
    lesen = _funktion(html, "openPlantafel")
    assert "lesenOeffnen(''," in lesen and "'Termin aus der Plantafel'" in lesen
    for verboten in ("eventModal", "deleteBtn", "saveEvent", "innerHTML"):
        assert verboten not in lesen, verboten
    # der Dialog zum Lesen hat nur „Schließen“
    anfang = html.index('<div id="seriesModal"')
    dialog = html[anfang:html.index("\n</div>\n", anfang)]  # bis zum Ende des äußeren div (eine Zeile ohne Einzug)
    assert dialog.count("<button") == 1 and "closeSeries()" in dialog
    # Überschrift, Hinweis und Angaben nur als Text -- kein innerHTML im Dialog zum Lesen (auch nicht für Serientermine)
    oeffnen = _funktion(html, "lesenOeffnen")
    assert "getElementById('lesenTitel').textContent=titel" in oeffnen and "getElementById('lesenHinweis').textContent=hinweis" in oeffnen
    assert "x.textContent=inhalt" in oeffnen
    for name in ("lesenOeffnen", "openPlantafel", "openSeries"):
        assert "innerHTML" not in _funktion(html, name), name


def test_besitzer_monteur_statt_nicht_mehr_verfuegbar():
    html = _html()
    assert "fehlt:()=>`${ownerName||'Bisheriges Konto'} (${vermerk||'nicht mehr verfügbar'})`" in html
    assert "ownerOptionsHtml(besitzerWert(e),besitzerName(e),e.besitzer_vermerk)" in _funktion(html, "openEdit")
