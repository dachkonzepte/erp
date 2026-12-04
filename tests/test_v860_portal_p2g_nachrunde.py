"""Version 1.11.71 (Stufe P2g, Nebenbefunde N1, N3 und N4; Entscheidung des Betriebs vom 04.12.2026): drei Kleinigkeiten im Kundenportal.

    N1  Kontaktkarte  der Link zur Webseite (nur in der Übersicht -- die Kontaktkarte der Fehlerseiten hat keinen) öffnet einen neuen Tab, ohne Opener und
                      ohne Referrer, wie Impressum und Datenschutz im Fuß (1.11.68)
    N3  Rechnungen    das Kennzeichen „offen“ bzw. „teilweise bezahlt“ steht nur in der Signalfarbe, wenn „fällig seit …“ darunter steht -- sonst neutral;
                      ebenso der Zähler „N offen“ auf der Kachel „Rechnungen“ der Übersicht (`faellig_seit` vom Server)
    N4  Unterlagen    der Satz darüber sagt „„Ansehen“ öffnet die Unterlage in einem neuen Tab.“ (bis 1.11.70 „hier im Browser“)
    gemessen          im Browser: scripts/klicktest_portal_bereiche.py
"""

from __future__ import annotations

from datetime import date

import pytest

from app.portal import bereiche, routen
from tests.test_v811_portal_seiten import JS, ORDNER, _client, _ohne_kommentare, lesen

HTML_DATEI = ORDNER / "portal.html"


def _funktion(name: str) -> str:
    code = _ohne_kommentare(JS)
    anfang = code.index(f"function {name}(")
    ende = code.find("\n  function ", anfang + 1)
    return code[anfang:ende if ende > 0 else len(code)]


# --- N1 Webseite im neuen Tab ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("pfad,status", [("/", 200), ("/gibt-es-nicht", 404)])
def test_webseite_der_kontaktkarte_im_neuen_tab(pfad, status):
    client, _a, _e = _client()
    with client:
        r = client.get(pfad)
    assert r.status_code == status
    tags = lesen(r.text).tags
    (web,) = [a for t, a in tags if t == "a" and a.get("href") == "https://www.example.invalid"]
    assert (web.get("target"), web.get("rel")) == ("_blank", "noopener noreferrer")
    assert "kontakt-knopf" in web.get("class", "")
    # Telefon und E-Mail bleiben im selben Tab (tel:, mailto:)
    assert all(not a.get("target") for t, a in tags if t == "a" and (a.get("href") or "").startswith(("tel:", "mailto:")))


def test_fehlerseite_hat_keinen_link_zur_webseite():
    """N1 nannte auch die Fehlerseiten -- dort steht die Kontaktkarte in der Art „e“ (Anrufen und E-Mail wie im Entwurf), ohne Webseite."""
    text = HTML_DATEI.read_text(encoding="utf-8")
    makro = text[text.index("{% macro kontakt("):text.index("{% endmacro %}", text.index("{% macro kontakt("))]
    (zeile,) = [z for z in makro.splitlines() if 'symbol("web")' in z]
    assert zeile.lstrip().startswith('{% if art == "d" and f.webseite %}')
    assert 'target="_blank" rel="noopener noreferrer"' in zeile


# --- N3 Kennzeichen erst ab „fällig seit“ in der Signalfarbe --------------------------------------------------------------------------------------------

def _rechnung(zustand, *, ueber=False, faellig=date(2026, 12, 4)):
    return {"freigabe": 1, "art": "rechnung", "titel": "Rechnung", "nummer": "R-1", "datum": date(2026, 11, 20), "betrag": "100", "zustand": zustand,
            "offen": "100", "faellig": faellig, "ueberfaellig": ueber, "bezug": None, "zu_freigabe": None, "auftrag": "A-1",
            "betreff": "Dach", "objekt": "Musterweg 12"}


@pytest.mark.parametrize("zustand,ueber,faellig,farbe", [
    ("offen", False, date(2026, 12, 4), "neutral"),
    ("offen", True, date(2026, 12, 4), "warn"),
    ("teilweise_bezahlt", False, date(2026, 12, 4), "neutral"),
    ("teilweise_bezahlt", True, date(2026, 12, 4), "warn"),
    ("offen", False, None, "neutral"),          # ohne Fälligkeit kein „fällig seit“, also neutral
    ("bezahlt", False, date(2026, 12, 4), "ok"),
    ("guthaben", False, None, "info"),
])
def test_kennzeichen_in_der_signalfarbe_nur_mit_faellig_seit(zustand, ueber, faellig, farbe):
    (g,) = bereiche.rechnungen([_rechnung(zustand, ueber=ueber, faellig=faellig)])["gruppen"]
    z = g["zeilen"][0]
    assert z["farbe"] == farbe
    # die Signalfarbe am Kennzeichen genau dann, wenn ein Hinweis warnt („fällig seit“)
    assert (z["farbe"] == "warn") == any(h["warn"] for h in z["hinweis"])
    routen.RechnungenOut(stand={"text": None, "alt": True}, offen=None, alles_bezahlt=False, gruppen=[g])


def _uebersicht(faellig_am, offen=1):
    return {"einsatz_von": None, "einsatz_bis": None, "einsatz_betreff": None, "einsatz_objekt": None, "faellig_nummer": "R-2026-0031" if offen else None,
            "faellig_titel": "Schlussrechnung" if offen else None, "faellig_am": faellig_am if offen else None, "offen_anzahl": offen,
            "offen_summe": "2380" if offen else 0, "unterlagen": 0, "unterlage_titel": None, "unterlage_datum": None, "fotos": 0, "foto_am": None}


@pytest.mark.parametrize("heute,seit", [(date(2026, 12, 5), True), (date(2026, 12, 4), False), (None, False)])
def test_zaehler_der_kachel_nur_mit_faellig_seit(heute, seit):
    r = bereiche.uebersicht(_uebersicht(date(2026, 12, 4)), heute)["rechnungen"]
    assert r["faellig_seit"] is seit
    assert ("fällig seit" in r["faellig"]) is seit
    routen.KachelRechnungen(**r)
    assert bereiche.uebersicht(_uebersicht(None, offen=0), date(2026, 12, 5))["rechnungen"]["faellig_seit"] is False


def test_zaehler_bekommt_die_farbe_vom_server():
    text = HTML_DATEI.read_text(encoding="utf-8")
    assert '<span class="chip" id="k-rechnungen-zahl" hidden></span>' in text  # ohne feste Farbe in der Seite (bis 1.11.70 „chip warn“)
    assert "el('k-rechnungen-zahl').classList.toggle('warn', !!r.faellig_seit);" in _funktion("zeichneUebersicht")


# --- N4 Satz unter „Unterlagen“ -------------------------------------------------------------------------------------------------------------------------

def test_satz_unter_unterlagen_nennt_den_neuen_tab():
    text = HTML_DATEI.read_text(encoding="utf-8")
    assert "„Ansehen“ öffnet die Unterlage in einem neuen Tab.</span>" in text
    assert "hier im Browser" not in text
