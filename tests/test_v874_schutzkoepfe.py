"""Version 1.11.86 -- der volle Satz an Schutz-Kopfzeilen an jeder Antwort des ERP (Befund Schutz-Kopfzeilen vom 09.12.2026, Antworten des Betriebs vom
10.12.2026).

    Satz        an jeder Antwort genau einmal: X-Frame-Options DENY, X-Content-Type-Options nosniff, Referrer-Policy same-origin (Antwort 1),
                Permissions-Policy wie im Portal, Cross-Origin-Opener-Policy und Cross-Origin-Resource-Policy same-origin, frame-ancestors 'none', HSTS (wo
                das Cookie Secure ist) -- Seiten, /api, Umleitungen, 401/403/404/405/422/500/503, Dateien, Design-Dateien, jede Methode
    HTML        dazu object-src 'none', base-uri 'none', form-action 'self' -- nur an HTML; PDFs und Dateien behalten ihre CSP (sandbox), wie sie war
    Cache       Cache-Control no-store an jeder Antwort, auch ohne Anmeldung (Antwort 2); nur eine Design-Datei mit 200 ein Jahr
    Draht       gegen einen echten uvicorn: jede Kopfzeile genau einmal auf der Leitung

Das Soll steht hier fest (SOLL), nicht aus der App gelesen -- ein geänderter Wert in app/anmeldeschranke.py macht den Test rot. Bis 1.11.85 prüften die Tests
nur, was festgelegt war (test_v403: no-store angemeldet, test_v409: Einrahmen, test_v412: HSTS); nosniff an Seiten und /api war nie festgelegt (Befund,
Abschnitt 5). Gegenproben: docs/archiv/serverbetrieb-und-anmeldesicherheit.md, „Umsetzung 1.11.86“."""

from __future__ import annotations

import http.client
import re
import socket
import threading
import time
from io import BytesIO

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import BaseModel

from app import anmeldeschranke, design_dateien, sitzungen
from app.auth import COOKIE_NAME, hash_password
from app.dateiauslieferung import datei_antwort
from app.models import AppUser
from app.routers import auth as auth_router
from app.routers import pages as pages_router
from tests.anmeldung import EIGENE_SEITE, app_mit_schranke, client_mit_schranke, neue_datenbank
from tests.test_v326_monteur_datengrenze import _buero_welt, _routers_in_betriebsreihenfolge
from tests.test_v403_kein_cache import _logo, _rundgang
from tests.uhr import uhr_festhalten
from tests.vorlagen_js import TEMPLATES, alle_vorlagen

HSTS = "max-age=31536000"
SOLL = {
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    # seit 1.11.89 ohne interest-cohort (Chrome: „Unrecognized feature“)
    "permissions-policy": "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), payment=(), usb=()",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
}
NUR_HTML = ("object-src 'none'", "base-uri 'none'", "form-action 'self'")
DAUERHAFT = "public, max-age=31536000, immutable"
EINMAL = (*SOLL, "content-security-policy", "cache-control", "strict-transport-security")


def abweichungen(kopf: list[tuple[str, str]], *, cache: str = "no-store", hsts: str | None = HSTS) -> list[str]:
    """Was an einer Antwort vom Soll abweicht (leer = alles wie verlangt). kopf: alle Zeilen, wie sie kamen (Name, Wert)."""
    werte: dict[str, list[str]] = {}
    for name, wert in kopf:
        werte.setdefault(name.lower(), []).append(wert)
    fehlt = [f"{name} doppelt: {werte[name]}" for name in EINMAL if len(werte.get(name, [])) > 1]
    einzeln = {name: liste[0] for name, liste in werte.items()}
    fehlt += [f"{name}={einzeln.get(name)!r}" for name, wert in SOLL.items() if einzeln.get(name) != wert]
    csp = [t.strip() for t in einzeln.get("content-security-policy", "").split(";") if t.strip()]
    if "frame-ancestors 'none'" not in csp:
        fehlt.append(f"frame-ancestors fehlt: {csp}")
    html = einzeln.get("content-type", "").lower().startswith("text/html")
    for teil in NUR_HTML:
        if (teil in csp) != html:
            fehlt.append(f"{teil} {'fehlt an HTML' if html else 'an Nicht-HTML'}")
    if einzeln.get("cache-control") != cache:
        fehlt.append(f"cache-control={einzeln.get('cache-control')!r}")
    if einzeln.get("strict-transport-security") != hsts:
        fehlt.append(f"hsts={einzeln.get('strict-transport-security')!r}")
    return fehlt


# ---------------------------------------------------------------------------
# Rundgang: jede GET-Route als Admin, Monteurin und ohne Anmeldung, mit HSTS wie in Produktion
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def durchlauf():
    engine, make_session = neue_datenbank()
    try:
        with uhr_festhalten(), pytest.MonkeyPatch.context() as mp:
            mp.setattr(anmeldeschranke, "HSTS", HSTS)
            with make_session() as db:
                welt = _buero_welt(db)
                _logo(db)
                werte = {"admin": sitzungen.neue_sitzung(db, db.get(AppUser, welt["admin_id"]), zweiter_faktor=True),
                         "monteurin": sitzungen.neue_sitzung(db, db.get(AppUser, welt["user_id"])), "ohne Anmeldung": None}
                db.commit()
            routers = _routers_in_betriebsreihenfolge()
            ergebnis = {}
            for name, wert in werte.items():
                client = client_mit_schranke(make_session, *routers, raise_server_exceptions=False)
                if wert:
                    client.cookies.set(COOKIE_NAME, wert, domain="testserver.local")
                ergebnis[name] = _rundgang(client, welt, routers)
            yield ergebnis
    finally:
        engine.dispose()


@pytest.mark.parametrize("wer", ["admin", "monteurin", "ohne Anmeldung"])
def test_jede_antwort_des_rundgangs_traegt_den_vollen_satz(durchlauf, wer):
    antworten = [a for a in durchlauf[wer] if a["status"] is not None]
    ohne = [f"{a['route']} ({a['status']}): {', '.join(abweichungen(a['kopf']))}" for a in antworten if abweichungen(a["kopf"])]
    assert ohne == [], f"{wer}: " + "; ".join(ohne)


def test_der_rundgang_trifft_seiten_pdfs_dateien_und_umleitungen(durchlauf):
    """Sonst prüfte er nur eine Art: angemeldet Seiten (HTML), PDFs, das Logo, JSON; ohne Anmeldung Umleitungen auf /login und 401."""
    admin = [a for a in durchlauf["admin"] if a["status"] == 200]
    arten = {a["art"].split(";")[0] for a in admin}
    assert {"text/html", "application/pdf", "application/json", "image/png"} <= arten, arten
    ohne = durchlauf["ohne Anmeldung"]
    assert {a["status"] for a in ohne} >= {200, 302, 401}
    assert len(ohne) > 300


# ---------------------------------------------------------------------------
# Jede Art von Antwort einzeln: Fehler, Methoden, Dateien, Design-Dateien, Ersteinrichtung
# ---------------------------------------------------------------------------

_probe = APIRouter()


class _Eingabe(BaseModel):
    zahl: int


@_probe.post("/api/probe/eingabe")
def _eingabe(eingabe: _Eingabe):
    return {"ok": eingabe.zahl}


@_probe.get("/api/probe/fehler")
def _fehler():
    raise RuntimeError("Probe")


def _png() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (4, 4), "white").save(buf, format="PNG")
    return buf.getvalue()


PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@_probe.get("/api/probe/pdf")
def _pdf():
    return datei_antwort(PDF, "probe.pdf")


@_probe.get("/api/probe/download")
def _download():
    return datei_antwort(b"<script>alert(1)</script>", "probe.html")


@_probe.get("/api/probe/svg")
def _svg():
    return datei_antwort(b'<svg xmlns="http://www.w3.org/2000/svg"/>', "logo.svg", svg_als_bild=True)


@_probe.get("/api/probe/eigener-cache")
def _eigener_cache():
    """Ein Endpunkt mit eigenem Cache-Control und eigener Referrer-Policy -- beides ersetzt die Schranke."""
    from fastapi.responses import JSONResponse
    return JSONResponse({"ok": True}, headers={"Cache-Control": "private, max-age=3600", "Referrer-Policy": "unsafe-url"})


@pytest.fixture
def welt(monkeypatch):
    monkeypatch.setattr(anmeldeschranke, "HSTS", HSTS)
    engine, make_session = neue_datenbank()
    with make_session() as db:
        nutzer = AppUser(username="anna", display_name="Anna", role="admin", active=True, password_hash=hash_password("Pw-12345678"))
        db.add(nutzer)
        db.commit()
        wert = sitzungen.neue_sitzung(db, nutzer, zweiter_faktor=True)
        db.commit()
    app = app_mit_schranke(make_session, auth_router.router, pages_router.router, _probe)
    design_dateien.einbinden(app)
    yield app, wert
    engine.dispose()


def _client(app, wert=None) -> TestClient:
    c = TestClient(app, headers=dict(EIGENE_SEITE), raise_server_exceptions=False)
    if wert:
        c.cookies.set(COOKIE_NAME, wert, domain="testserver.local")
    return c


DS = f"/static/ds/ds.css?v={design_dateien.pruefsumme('ds.css')}"
FAELLE = [
    # (angemeldet, Methode, Pfad, Kopfzeilen, Status, Cache)
    (False, "GET", "/login", {}, 200, "no-store"),
    (False, "HEAD", "/login", {}, 200, "no-store"),
    (False, "GET", "/", {}, 302, "no-store"),
    (False, "GET", "/api/auth/status", {}, 200, "no-store"),
    (False, "GET", "/health", {}, 200, "no-store"),
    (False, "GET", "/api/probe/pdf", {}, 401, "no-store"),
    (False, "OPTIONS", "/api/probe/pdf", {}, 401, "no-store"),
    (False, "TRACE", "/login", {}, 401, "no-store"),
    (False, "POST", "/api/probe/eingabe", {"sec-fetch-site": "cross-site"}, 403, "no-store"),
    (False, "POST", "/api/probe/eingabe", {"sec-fetch-site": "same-site"}, 403, "no-store"),
    (False, "GET", DS, {}, 200, DAUERHAFT),
    (False, "HEAD", DS, {}, 200, DAUERHAFT),
    (False, "GET", "/static/ds/gibt-es-nicht.css", {}, 404, "no-store"),
    (True, "GET", "/", {}, 200, "no-store"),
    (True, "GET", "/api/gibt-es-nicht", {}, 404, "no-store"),
    (True, "GET", "/kunden-gibt-es-nicht", {}, 404, "no-store"),
    (True, "DELETE", "/api/probe/pdf", {}, 405, "no-store"),
    (True, "POST", "/api/probe/eingabe", {}, 422, "no-store"),
    (True, "GET", "/api/probe/fehler", {}, 500, "no-store"),
    (True, "GET", "/api/probe/pdf", {}, 200, "no-store"),
    (True, "GET", "/api/probe/download", {}, 200, "no-store"),
    (True, "GET", "/api/probe/svg", {}, 200, "no-store"),
    (True, "GET", "/api/probe/eigener-cache", {}, 200, "no-store"),
    (True, "GET", DS, {}, 200, DAUERHAFT),
]


@pytest.mark.parametrize("angemeldet, methode, pfad, kopf, status, cache", FAELLE)
def test_jede_art_von_antwort(welt, angemeldet, methode, pfad, kopf, status, cache):
    app, wert = welt
    antwort = _client(app, wert if angemeldet else None).request(methode, pfad, headers=kopf, follow_redirects=False)
    assert antwort.status_code == status
    assert abweichungen(antwort.headers.multi_items(), cache=cache) == []


def test_dateien_behalten_ihre_csp(welt):
    """PDF und Dateien: nur frame-ancestors dazu, nie object-src und die übrigen Zusätze von HTML (Chrome zeigt ein PDF über ein eingebettetes Element)."""
    app, wert = welt
    c = _client(app, wert)
    assert c.get("/api/probe/pdf").headers["content-security-policy"] == "frame-ancestors 'none'"
    assert c.get("/api/probe/download").headers["content-security-policy"] == "sandbox; frame-ancestors 'none'"
    assert c.get("/api/probe/svg").headers["content-security-policy"] == (
        "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'")


def test_html_mit_den_zusaetzen(welt):
    app, wert = welt
    for c, pfad in ((_client(app), "/login"), (_client(app, wert), "/")):
        assert c.get(pfad).headers["content-security-policy"] == (
            "frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"), pfad


def test_ersteinrichtung_und_ueberlastet(monkeypatch):
    """Ohne Konto (Seite und API, 503) und bei leerem Pool (503) -- der volle Satz."""
    monkeypatch.setattr(anmeldeschranke, "HSTS", HSTS)
    engine, make_session = neue_datenbank()
    app = app_mit_schranke(make_session, pages_router.router, _probe)
    c = _client(app)
    for pfad in ("/login", "/api/probe/pdf"):
        antwort = c.get(pfad)
        assert antwort.status_code == 503 and abweichungen(antwort.headers.multi_items()) == [], pfad
    antwort = anmeldeschranke._ueberlastet_antwort()
    assert antwort.status_code == 503 and abweichungen(list(antwort.headers.items())) == []
    engine.dispose()


def test_der_satz_der_schranke_ist_das_soll():
    """Dieselben Werte stehen in der App -- und die Permissions-Policy ist die des Portals (Entscheidung: wie im Portal)."""
    from app.portal.schranke import PERMISSIONS
    assert {k.lower(): v for k, v in anmeldeschranke.SCHUTZKOEPFE.items()} == SOLL
    assert anmeldeschranke.PERMISSIONS == PERMISSIONS
    assert anmeldeschranke.REFERRER == "same-origin" and anmeldeschranke.CSP_HTML == NUR_HTML


def test_die_zusaetze_der_csp_aendern_an_den_seiten_nichts():
    """object-src 'none', base-uri 'none' und form-action 'self' wirken nur, wenn eine Vorlage <object>, <embed>, <base>, ein Formular an eine fremde
    Adresse oder formaction hat -- keine hat es (sonst erst klären, dann die CSP)."""
    funde = []
    for name in alle_vorlagen():
        text = (TEMPLATES / name).read_text(encoding="utf-8")
        for muster in (r"<object\b", r"<embed\b", r"<base\b", r"\bformaction\s*=", r"<form\b[^>]*\baction\s*=\s*[\"']?(?:https?:)?//"):
            funde += [f"{name}: {m.group(0)}" for m in re.finditer(muster, text, re.I)]
    assert funde == []


# ---------------------------------------------------------------------------
# Draht: gegen einen echten uvicorn -- jede Kopfzeile genau einmal auf der Leitung
# ---------------------------------------------------------------------------

def _uvicorn(app):
    import uvicorn

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, http="h11", log_level="warning", lifespan="off"))
    faden = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    faden.start()
    ende = time.monotonic() + 15
    while not server.started:
        assert time.monotonic() < ende, "uvicorn startet nicht"
        time.sleep(0.05)
    return server, faden, sock.getsockname()[1]


def _auf_der_leitung(port: int, methode: str, pfad: str, kopf: dict) -> tuple[int, list[tuple[str, str]]]:
    verbindung = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        verbindung.putrequest(methode, pfad, skip_host=True, skip_accept_encoding=True)
        verbindung.putheader("Host", "testserver")
        for k, v in kopf.items():
            verbindung.putheader(k, v)
        verbindung.putheader("Content-Length", "0")
        verbindung.endheaders()
        antwort = verbindung.getresponse()
        antwort.read()
        return antwort.status, antwort.getheaders()
    finally:
        verbindung.close()


def test_auf_der_leitung_jede_kopfzeile_genau_einmal(welt):
    app, wert = welt
    server, faden, port = _uvicorn(app)
    try:
        for angemeldet, methode, pfad, kopf, status, cache in FAELLE:
            if methode == "TRACE" or pfad.endswith("/fehler"):
                continue  # TRACE und die 500 prüfen die Fälle oben über ASGI
            kopf = {"origin": "http://testserver", "sec-fetch-site": "same-origin", **kopf}  # klein wie in FAELLE, sonst gingen beide hinaus
            if angemeldet:
                kopf["Cookie"] = f"{COOKIE_NAME}={wert}"
            erhalten, zeilen = _auf_der_leitung(port, methode, pfad, kopf)
            assert erhalten == status, (methode, pfad)
            assert abweichungen(zeilen, cache=cache) == [], (methode, pfad)
    finally:
        server.should_exit = True
        faden.join(10)


def test_gegenprobe_der_pruefung():
    """Die Prüfung selbst: eine fehlende, eine doppelte und eine falsche Zeile fallen auf."""
    gut = [(k, v) for k, v in SOLL.items()] + [("content-security-policy", "frame-ancestors 'none'"), ("cache-control", "no-store"),
                                                ("strict-transport-security", HSTS), ("content-type", "application/json")]
    assert abweichungen(gut) == []
    assert abweichungen([z for z in gut if z[0] != "x-content-type-options"]) == ["x-content-type-options=None"]
    assert abweichungen(gut + [("X-Frame-Options", "DENY")]) == ["x-frame-options doppelt: ['DENY', 'DENY']"]
    assert abweichungen([(k, "no-referrer" if k == "referrer-policy" else v) for k, v in gut]) == ["referrer-policy='no-referrer'"]
    html = [(k, "text/html; charset=utf-8" if k == "content-type" else v) for k, v in gut]
    assert abweichungen(html) == [f"{t} fehlt an HTML" for t in NUR_HTML]
