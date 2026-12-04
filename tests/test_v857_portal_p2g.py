"""Version 1.11.68 (Stufe P2g, Punkte 1, 2 und 4–11 der Liste des Betriebs vom 03.12.2026): Kleinigkeiten im Kundenportal nach dem Rauchtest P2f.

    1  Fuß        Impressum und Datenschutz öffnen einen neuen Tab, ohne Opener und ohne Referrer -- auf jeder Seite des Portals (auch der Fehlerseite) und
                  auf der Wartungsseite von nginx (tests/test_v812_portal_wartung.py)
    2  Ansehen    öffnet einen neuen Tab: im Klick leer geöffnet (sonst sperrt ihn der Browser), die Adresse erst nach der Anforderung; scheitert sie, geht
                  der leere Tab wieder zu und die Meldung steht im Tab des Portals; Herunterladen ohne neuen Tab
    4  Übersicht  „Zuletzt: …“ nennt das Datum nur einmal
    5  Unterlagen breit (ab 900 px) Art und Datum nur in ihren Spalten, nicht noch einmal unter dem Titel
    6  Rechnungen die Warnfarbe erst ab „fällig seit“ -- jeder Hinweis sagt selbst, ob er warnt
    7  nicht mehr verfügbar  der Bereich lädt neu (die Zeile verschwindet), danach der Hinweis
    8  Dateiwege  als Seite aufgerufen (Tab, Lesezeichen, Neuladen) ohne Sitzung „Sie sind abgemeldet“ mit 401, ohne Anforderung „Diese Seite gibt es nicht“
                  mit 404 -- fetch() und <img> weiter JSON
    9  Fehlerseite „Diese Seite gibt es nicht“ mit „Zur Startseite des Portals“ (/)
   10  Anmeldung  „angemeldet, solange Sie das Kundenportal mindestens alle 30 Tage öffnen“ wie in der Übersicht
   11  Foto groß  Höhe nach dem sichtbaren Bereich (dvh), Platz für den Rand unten; der Titel bekommt beim Öffnen den Fokus, nicht „Schließen“
    gemessen      im Browser: scripts/klicktest_portal_bereiche.py (2, 5, 6, 7, 9, 11) und scripts/klicktest_portal_dateien.py (8)
"""

from __future__ import annotations

import re
from datetime import date

import pytest

from app.portal import bereiche, routen
from tests.test_v811_portal_seiten import CSS, JS, _client, _ohne_kommentare, lesen

WEBSEITE = "https://www.example.invalid"
NAVIGATION = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


def _funktion(name: str) -> str:
    code = _ohne_kommentare(JS)
    anfang = code.index(f"function {name}(")
    ende = code.find("\n  function ", anfang + 1)
    return code[anfang:ende if ende > 0 else len(code)]


# --- 1 Fuß ----------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("pfad,status", [("/", 200), ("/gibt-es-nicht", 404)])
def test_impressum_und_datenschutz_im_neuen_tab(pfad, status):
    client, _a, _e = _client()
    with client:
        r = client.get(pfad)
    assert r.status_code == status
    links = [a for t, a in lesen(r.text).tags if t == "a" and a.get("href") in (f"{WEBSEITE}/impressum", f"{WEBSEITE}/datenschutz")]
    assert len(links) == 2
    for a in links:
        assert (a.get("target"), a.get("rel")) == ("_blank", "noopener noreferrer"), a
    # dazu seit 1.11.71 (P2g-N1) die Webseite in der Kontaktkarte der Übersicht (bis 1.11.70: nur diese beiden, die Webseite im selben Tab)
    assert sum(1 for t, a in lesen(r.text).tags if t == "a" and a.get("target")) == 3


# --- 2 Ansehen im neuen Tab -----------------------------------------------------------------------------------------------------------------------------

def test_ansehen_oeffnet_den_tab_im_klick_und_setzt_die_adresse_danach():
    anf = _funktion("anfordern")
    # der Tab entsteht vor der Anfrage (im Klick), nur zum Ansehen
    assert "var tab = herunterladen ? null : leererTab();" in anf
    assert anf.index("leererTab()") < anf.index("anfrage('POST', '/api/datei/anfordern'")
    # erst nach der Antwort 200 die Adresse; jede andere Antwort schließt den leeren Tab, bevor die Meldung kommt
    assert "zurDatei(freigabe, herunterladen, tab);" in anf
    nach = anf[anf.index("zurDatei(freigabe, herunterladen, tab);"):]
    assert nach.index("tabSchliessen(tab);") < nach.index("fehler('lesezeichen')") < nach.index("nichtVerfuegbar(behaelter)")
    leer = _funktion("leererTab")
    assert "window.open('', '_blank')" in leer and "tab.opener = null;" in leer
    zur = _funktion("zurDatei")
    assert "if (tab) { if (!tab.closed) tab.location.replace('/datei/' + n); return; }" in zur
    # Herunterladen und ein gesperrter Tab bleiben in diesem Tab
    assert "window.location.assign('/datei/' + n + (herunterladen ? '/herunterladen' : ''));" in zur


def test_das_grosse_foto_oeffnet_keinen_tab():
    assert "leererTab" not in _funktion("fotoGross")


# --- 4 Übersicht: Datum einmal ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("titel,tag,text", [
    ("Pläne vom 03.12.2026", date(2026, 12, 3), "Pläne vom 03.12.2026"),            # der Vorschlag des ERP trägt das Datum schon
    ("Abnahmeprotokoll", date(2026, 11, 18), "Abnahmeprotokoll vom 18.11.2026"),
    ("Pläne vom 03.12.2026", date(2026, 12, 4), "Pläne vom 03.12.2026 vom 04.12.2026"),  # ein anderes Datum im Titel: beide
    ("Plan Süd", None, "Plan Süd"),
])
def test_zuletzt_mit_dem_datum_nur_einmal(titel, tag, text):
    assert bereiche.mit_datum(titel, tag) == text
    z = {"offen_anzahl": 0, "offen_summe": 0, "faellig_titel": None, "faellig_nummer": None, "faellig_am": None, "einsatz_von": None, "einsatz_bis": None,
         "einsatz_betreff": None, "einsatz_objekt": None, "unterlagen": 1, "unterlage_titel": titel, "unterlage_datum": tag, "fotos": 0, "foto_am": None}
    assert bereiche.uebersicht(z)["unterlagen"]["zuletzt"] == text


# --- 5 Unterlagen breit ----------------------------------------------------------------------------------------------------------------------------------

def test_art_und_datum_breit_nur_in_den_spalten():
    assert "@media (min-width: 900px) { .zeile-art { display: none; } }" in CSS
    zeichne = _funktion("zeichneUnterlagen")
    assert "neu('span', 'leise zeile-art', z.art_text + ' · ' + z.datum)" in zeichne  # schmal bleibt die Zeile unter dem Titel
    assert "'leise nur-breit zeile-art-breit'" in zeichne and "'mono nur-breit zeile-datum'" in zeichne


# --- 6 Warnfarbe erst ab „fällig seit“ -------------------------------------------------------------------------------------------------------------------

def _rechnung(zustand, *, offen="100", ueber=False):
    return {"freigabe": 1, "art": "rechnung", "titel": "Rechnung", "nummer": "R-1", "datum": date(2026, 11, 20), "betrag": "100", "zustand": zustand,
            "offen": offen, "faellig": date(2026, 12, 4), "ueberfaellig": ueber, "bezug": None, "zu_freigabe": None, "auftrag": "A-1",
            "betreff": "Dach", "objekt": "Musterweg 12"}


@pytest.mark.parametrize("zustand,ueber,hinweis", [
    ("offen", False, [{"text": "fällig am 04.12.2026", "warn": False}]),
    ("offen", True, [{"text": "fällig seit 04.12.2026", "warn": True}]),
    ("teilweise_bezahlt", False, [{"text": "noch offen 100,00 €", "warn": False}, {"text": "fällig am 04.12.2026", "warn": False}]),
    ("teilweise_bezahlt", True, [{"text": "noch offen 100,00 €", "warn": False}, {"text": "fällig seit 04.12.2026", "warn": True}]),
])
def test_nur_faellig_seit_warnt(zustand, ueber, hinweis):
    (g,) = bereiche.rechnungen([_rechnung(zustand, ueber=ueber)])["gruppen"]
    assert g["zeilen"][0]["hinweis"] == hinweis
    routen.RechnungenOut(stand={"text": None, "alt": True}, offen=None, alles_bezahlt=False, gruppen=[g])  # das Schema nimmt es an (extra verboten)


def test_warnfarbe_nur_an_der_klasse_warn():
    assert re.search(r"\.zustand-hinweis \{ font-size: 14px; color: var\(--ds-text-2\); \}", CSS)
    assert ".zustand-hinweis.warn { color: var(--ds-signal-text); }" in CSS
    assert "neu('span', 'zustand-hinweis' + (h.warn ? ' warn' : ''), h.text)" in _funktion("zeichneRechnungen")


# --- 7 nicht mehr verfügbar: Liste neu ------------------------------------------------------------------------------------------------------------------

def test_nicht_mehr_verfuegbar_laedt_den_bereich_neu():
    nv = _funktion("nichtVerfuegbar")
    assert "bereichLaden(name).then(function (ok)" in nv and "if (ok && bereich === name) hinweisIn(behaelter, 'nicht_verfuegbar', true);" in nv
    assert "dialog.close();" in nv  # das große Foto geht zu
    assert "if (r.status === 404) return nichtVerfuegbar(behaelter);" in _funktion("anfordern")
    assert "if (r.status === 404) return nichtVerfuegbar(el('bereich-fotos'));" in _funktion("fotoGross")
    laden = _funktion("bereichLaden")
    assert "{ ZEICHNEN[name](r.daten); return true; }" in laden and "return true" not in laden.replace("{ ZEICHNEN[name](r.daten); return true; }", "")
    assert "'nicht_verfuegbar'" not in _funktion("anfordern")  # der Hinweis nur nach dem Neuladen


def test_hinweis_rollt_ins_bild():
    """Seit 1.11.68: der Hinweis steht oben im Bereich -- wer weiter unten geklickt hat, sieht ihn trotzdem (die Liste darüber lädt eben neu)."""
    hinweis = _funktion("hinweisIn")
    assert hinweis.index("behaelter.prepend(h);") < hinweis.index("h.scrollIntoView({ block: 'nearest' });")


# --- 8 Dateiwege als Seite -------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kopf,seite", [
    (NAVIGATION, True),                                                                      # Tab, Lesezeichen, Neuladen
    ({"Accept": "text/html,*/*"}, True),                                                     # ältere Safari ohne Sec-Fetch-*
    ({"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty", "Accept": "text/html"}, False),   # fetch(), auch wenn es HTML annähme
    ({"Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image", "Accept": "image/avif,image/webp,*/*"}, False),  # <img>
    ({"Accept": "*/*"}, False),                                                              # ohne beides
])
def test_aufruf_als_seite(kopf, seite):
    from starlette.requests import Request
    anfrage = Request({"type": "http", "method": "GET", "path": "/datei/5", "headers": [(k.lower().encode(), v.encode()) for k, v in kopf.items()]})
    assert routen.aufruf_als_seite(anfrage) is seite


@pytest.fixture
def dienst_dateien(monkeypatch):
    client, app, engine = _client()
    db = app.app.state.db
    stand = {"datei": ("ungueltig", None, None, None, None), "vorschau": ("ungueltig", None)}
    monkeypatch.setattr(db, "datei", lambda _s, _f: stand["datei"])
    monkeypatch.setattr(db, "vorschau", lambda _s, _f: stand["vorschau"])
    with client:
        yield client, stand


@pytest.mark.parametrize("pfad", ["/datei/5", "/datei/5/herunterladen", "/datei/5/vorschau"])
def test_dateiweg_als_seite_ohne_sitzung_abgemeldet(dienst_dateien, pfad):
    client, stand = dienst_dateien
    for keks in (None, "x" * 43):  # ohne Cookie und mit einer Sitzung, die nicht (mehr) gilt
        kopf = {**NAVIGATION, **({"Cookie": f"{routen.COOKIE}={keks}"} if keks else {})}
        r = client.get(pfad, headers=kopf)
        assert (r.status_code, r.headers["content-type"], r.headers["cache-control"]) == (401, "text/html; charset=utf-8", "no-store"), (pfad, keks)
        assert '<body data-fall="abgemeldet">' in r.text and "x-accel-redirect" not in r.headers and "set-cookie" not in r.headers
        j = client.get(pfad, headers={**kopf, "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"})
        assert (j.status_code, j.json()) == (401, {"fehler": "sitzung"})
    assert client.head(pfad, headers=NAVIGATION).status_code == 401  # HEAD ohne Seite


@pytest.mark.parametrize("pfad", ["/datei/5", "/datei/5/herunterladen", "/datei/5/vorschau"])
def test_dateiweg_als_seite_ohne_anforderung_nicht_gefunden(dienst_dateien, pfad):
    client, stand = dienst_dateien
    stand["datei"], stand["vorschau"] = ("unbekannt", None, None, None, None), ("unbekannt", None)
    kopf = {**NAVIGATION, "Cookie": f"{routen.COOKIE}={'x' * 43}"}
    r = client.get(pfad, headers=kopf)
    assert (r.status_code, r.headers["content-type"]) == (404, "text/html; charset=utf-8") and '<body data-fall="nicht_gefunden">' in r.text
    img = client.get(pfad, headers={**kopf, "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"})
    assert (img.status_code, img.json()) == (404, {"fehler": "nicht_gefunden"})


def test_fall_abgemeldet_kennt_seite_und_skript():
    from app.portal import seiten
    assert "abgemeldet" in seiten.FAELLE
    assert "abgemeldet: ['Sie sind abgemeldet', 'Zum erneuten Anmelden öffnen Sie den Link aus unserer E-Mail.']" in JS


# --- 9 Startseite von der Fehlerseite -------------------------------------------------------------------------------------------------------------------

def test_fehlerseite_mit_weg_zur_startseite():
    client, _a, _e = _client()
    with client:
        r = client.get("/gibt-es-nicht")
    (start,) = [a for t, a in lesen(r.text).tags if t == "a" and a.get("id") == "e-start"]
    assert start["href"] == "/" and "hidden" in start and ">Zur Startseite des Portals</a>" in r.text
    assert "el('e-start').hidden = fall !== 'nicht_gefunden';" in _funktion("fehler")


# --- 10 Anmeldung: 30 Tage wie in der Übersicht ---------------------------------------------------------------------------------------------------------

def test_dreissig_tage_wie_in_der_uebersicht():
    client, _a, _e = _client()
    with client:
        html_ = client.get("/").text
    satz = "angemeldet, solange Sie das Kundenportal mindestens alle 30 Tage öffnen."
    assert "<p class=\"leise\">Danach bleiben Sie auf diesem Gerät " + satz + "</p>" in html_
    assert "Sie bleiben auf diesem Gerät " + satz in html_
    assert "30 Tage angemeldet" not in html_


# --- 11 Foto groß ----------------------------------------------------------------------------------------------------------------------------------------

def test_foto_gross_nach_dem_sichtbaren_bereich_und_fokus_auf_dem_titel():
    regel = re.search(r"\n\.foto-gross \{([^}]*)\}", CSS).group(1)
    assert regel.index("height: min(100vh, 900px)") < regel.index("height: min(100dvh, 900px)")  # vh als Rückfall davor
    assert regel.index("max-height: 100vh") < regel.index("max-height: 100dvh")
    schmal = CSS[CSS.index("@media (max-width: 599.98px) {\n  body.angemeldet"):]
    assert ".foto-gross { width: 100vw; height: 100vh; height: 100dvh; border-radius: 0; }" in schmal
    assert "padding-bottom: max(18px, env(safe-area-inset-bottom));" in re.search(r"\.foto-gross-fuss \{([^}]*)\}", CSS).group(1)
    client, _a, _e = _client()
    with client:
        html_ = client.get("/").text
    assert '<h2 id="foto-gross-titel" tabindex="-1" autofocus></h2>' in html_
    assert ".foto-gross-kopf h2:focus { outline: none; }" in CSS
    assert not re.search(r"(?m)^[^/]*:focus(?!-visible)[^{]*foto-gross-zu", CSS) and "#foto-gross-zu" not in CSS  # Schließen nur mit :focus-visible
