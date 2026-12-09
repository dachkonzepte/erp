"""Seit 1.11.83: HEAD für /login und / -- wie GET, ohne Inhalt (die Ausfallüberwachung fragt mit HEAD, /login antwortete 405).

Auftrag des Betriebs vom 09.12.2026: HEAD nicht pauschal freigeben (eine GET-Route mit Nebenwirkung dürfte per HEAD nicht auslösbar werden), mindestens
/login und /, wie GET ohne Inhalt. Geprüft:
1. gegen echten uvicorn (h11 und httptools, gunicorn nimmt im Betrieb httptools): je Anmeldung und Adresse dieselbe Antwort wie GET -- Status, Ziel einer
   Umleitung, Typ, Schutz-Kopfzeilen, Cache-Control --, ohne Inhalt und ohne Content-Length;
2. HEAD zeichnet keine Vorlage und schreibt nichts in die Datenbank;
3. nur diese Routen beantworten HEAD (MIT_HEAD) -- eine neue kommt mit Grund dazu.
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest
from sqlalchemy import event

from app.auth import COOKIE_NAME
from tests.anmeldung import app_mit_schranke, browser_client, neue_datenbank
from tests.test_v433_schranke_alle_methoden import _anfrage, _uvicorn

# Pfad -> Grund. Jede Route unter app/routers/, die HEAD beantwortet.
MIT_HEAD = {
    "/health": "Prüfung von außen (seit 1.8.129)",
    "/api/mobile-icon/{size}.png": "Symbol der PWA, öffentlich wie /manifest.json (seit 1.8.130)",
    "/login": "Ausfallüberwachung (seit 1.11.83)",
    "/": "Ausfallüberwachung (seit 1.11.83)",
}

ADRESSEN = ["/login", "/login?next=%2Fprojects", "/login?next=https%3A%2F%2Fboese.example%2F", "/", "/?x=1"]
VERGLEICHEN = ("content-type", "x-frame-options", "x-content-type-options", "content-security-policy", "cache-control", "referrer-policy",
               "strict-transport-security")


@pytest.fixture(scope="module")
def welt():
    from app.models import AppUser
    from app.routers import pages
    from app.sitzungen import neue_sitzung

    engine, make_session = neue_datenbank()
    cookies = {None: None}
    with make_session() as db:
        for name, rolle, faktor in (("ada", "admin", True), ("adb", "admin", False), ("bea", "buero_auftrag", True), ("fin", "field", True)):
            nutzer = AppUser(username=name, display_name=name.upper(), role=rolle, password_hash="x")
            db.add(nutzer)
            db.commit()
            cookies[name] = f"{COOKIE_NAME}={neue_sitzung(db, nutzer, zweiter_faktor=faktor)}"
            db.commit()
    yield {"engine": engine, "app": app_mit_schranke(make_session, pages.router), "cookies": cookies}
    engine.dispose()


@pytest.mark.parametrize("http_art", ["h11", "httptools"])
def test_head_wie_get_gegen_echten_uvicorn(welt, http_art):
    server, faden, port = _uvicorn(welt["app"], http_art)
    try:
        gesehen = set()
        for wer, cookie in welt["cookies"].items():
            kopf = {"Cookie": cookie} if cookie else {}
            for adresse in ADRESSEN:
                g_status, g_kopf, g_body = _anfrage(port, "GET", adresse, kopf)
                h_status, h_kopf, h_body = _anfrage(port, "HEAD", adresse, kopf)
                wo = (http_art, wer, adresse)
                assert h_status == g_status, (wo, h_status, g_status)
                assert h_kopf.get("location") == g_kopf.get("location"), wo
                assert h_body == b"", wo
                for name in VERGLEICHEN:
                    assert h_kopf.get(name) == g_kopf.get(name), (wo, name, h_kopf.get(name), g_kopf.get(name))
                if g_status == 200:
                    assert g_body and g_kopf["content-type"] == "text/html; charset=utf-8", wo
                    assert "content-length" not in h_kopf, (wo, h_kopf)
                    # ohne Content-Length setzt h11 selbst „transfer-encoding: chunked“ (ohne Inhalt, harmlos); httptools -- im Betrieb über
                    # gunicorn -- setzt nichts
                    assert h_kopf.get("transfer-encoding") == ("chunked" if http_art == "h11" else None), (wo, h_kopf)
                gesehen.add((wer, adresse.split("?")[0], g_status, (g_kopf.get("location") or "").split("?")[0]))
        # die Fälle, die vorkommen müssen (sonst prüfte der Vergleich oben weniger, als er vorgibt)
        assert {(None, "/login", 200, ""), (None, "/", 302, "/login"), ("ada", "/login", 302, "/"), ("ada", "/", 200, ""),
                ("adb", "/login", 302, "/account"), ("bea", "/", 200, ""), ("fin", "/", 302, "/mobil"), ("fin", "/login", 302, "/mobil")} <= gesehen
        # nicht pauschal: eine andere Seite und andere öffentliche GET-Routen bleiben ohne HEAD
        assert _anfrage(port, "HEAD", "/projects", {"Cookie": welt["cookies"]["ada"]})[0] == 405
        assert _anfrage(port, "GET", "/projects", {"Cookie": welt["cookies"]["ada"]})[0] == 200
    finally:
        server.should_exit = True
        faden.join(15)


def test_head_zeichnet_nicht_und_schreibt_nicht(welt, monkeypatch):
    """HEAD zeichnet keine Vorlage (sie läse über die Jinja-Globals die Datenbank) und schreibt nichts."""
    from app.routers import pages

    gezeichnet, geschrieben = [], []

    def zeichnen(*args, **kwargs):
        gezeichnet.append(kwargs.get("name"))
        raise AssertionError("HEAD zeichnet eine Vorlage")

    def mitschreiben(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().split(None, 1)[0].upper() in ("INSERT", "UPDATE", "DELETE"):
            geschrieben.append(statement)

    monkeypatch.setattr(pages.templates, "TemplateResponse", zeichnen)
    event.listen(welt["engine"], "before_cursor_execute", mitschreiben)
    ergebnis = {}
    try:
        client = browser_client(welt["app"], follow_redirects=False)
        for wer, cookie in welt["cookies"].items():
            client.cookies.clear()
            if cookie:
                name, wert = cookie.split("=", 1)
                client.cookies.set(name, wert, domain="testserver.local")
            for adresse in ("/login", "/"):
                antwort = client.head(adresse)
                ergebnis[(wer, adresse)] = (antwort.status_code, antwort.headers.get("location", "").split("?")[0])
    finally:
        event.remove(welt["engine"], "before_cursor_execute", mitschreiben)
    assert gezeichnet == [] and geschrieben == []
    # jede Anmeldung kommt an (sonst prüfte der Test nur den anonymen Fall)
    assert ergebnis == {(None, "/login"): (200, ""), (None, "/"): (302, "/login"), ("ada", "/login"): (302, "/"), ("ada", "/"): (200, ""),
                        ("adb", "/login"): (302, "/account"), ("adb", "/"): (200, ""), ("bea", "/login"): (302, "/"), ("bea", "/"): (200, ""),
                        ("fin", "/login"): (302, "/mobil"), ("fin", "/"): (302, "/mobil")}


def test_head_nicht_in_der_schnittstellenbeschreibung():
    """Wie /health (seit 1.8.129): die HEAD-Routen stehen nicht in der Schnittstellenbeschreibung -- /login und / dort nur mit GET."""
    from fastapi import FastAPI

    from app.routers import pages

    app = FastAPI()
    app.include_router(pages.router)
    pfade = app.openapi()["paths"]
    assert {pfad: sorted(pfade[pfad]) for pfad in ("/login", "/", "/health")} == {"/login": ["get"], "/": ["get"], "/health": ["get"]}


def test_nur_diese_routen_mit_head():
    """Jede Route unter app/routers/, die HEAD beantwortet, steht in MIT_HEAD -- und jede dort genannte gibt es (ohne app.main zu importieren)."""
    import app.routers as routers_package

    mit_head = set()
    for modul in pkgutil.iter_modules(routers_package.__path__, prefix="app.routers."):
        router = getattr(importlib.import_module(modul.name), "router", None)
        for route in getattr(router, "routes", []):
            if "HEAD" in (getattr(route, "methods", None) or set()):
                mit_head.add(route.path)
    assert mit_head == set(MIT_HEAD), (sorted(mit_head - set(MIT_HEAD)), sorted(set(MIT_HEAD) - mit_head))
