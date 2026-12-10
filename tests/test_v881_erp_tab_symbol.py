"""Version 1.11.95 -- dasselbe Tab-Symbol im ERP (Rückfrage vom 10.12.2026, Antwort „Portal und ERP“; das Portal seit 1.11.94).

    Kopf        _ds_kopf.html (jede Seite bindet ihn ein, Regel 37) nennt das Symbol genau einmal als <link rel="icon" type="image/svg+xml"> mit einer
                data:-Adresse -- kein neuer Weg, nichts an der Anmeldeschranke vorbei, keine Anfrage; ohne Link fragte Chrome /favicon.ico (ohne
                Anmeldung die Umleitung auf /login, mit Anmeldung 404)
    Inhalt      die Adresse enthält genau die Datei des Portals (app/portal/seiten/symbol.svg, tests/test_v880_portal_tab_symbol.py) -- eine Bildmarke
                für beide; kodiert sind nur <, > und # (in der Adresse sonst ein Fragment)
    CSP         die CSP des ERP an HTML beschränkt keine Bilder (img-src fehlt) -- die data:-Adresse lädt
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
KOPF = ROOT / "app" / "templates" / "_ds_kopf.html"
SYMBOL = ROOT / "app" / "portal" / "seiten" / "symbol.svg"
ANFANG = "data:image/svg+xml,"
_LINK = re.compile(r'<link rel="icon" type="image/svg\+xml" href="([^"]*)">')


def _adresse(text: str) -> str:
    treffer = _LINK.findall(text)
    assert len(treffer) == 1, treffer
    return treffer[0]


def test_der_kopf_nennt_die_datei_des_portals():
    adresse = _adresse(KOPF.read_text(encoding="utf-8"))
    assert adresse.startswith(ANFANG)
    assert unquote(adresse[len(ANFANG):]) == SYMBOL.read_text(encoding="utf-8").strip()


def test_nur_die_noetigen_zeichen_kodiert():
    rest = _adresse(KOPF.read_text(encoding="utf-8"))[len(ANFANG):]
    assert not re.search(r'[<>#"]', rest)
    assert set(re.findall(r"%[0-9A-F]{2}", rest)) == {"%3C", "%3E", "%23"}


def test_jede_seite_hat_das_symbol(threaded_db_session, router_test_client):
    from app.routers.pages import router as pages_router

    client = router_test_client(threaded_db_session, pages_router)
    for pfad in ("/inspection-templates", "/projects", "/settings"):
        html = client.get(pfad).text
        kopf = html[:html.index("</head>")]
        assert _adresse(kopf) == _adresse(KOPF.read_text(encoding="utf-8")), pfad
        assert html.count('rel="icon"') == 1, pfad


def test_die_csp_des_erp_laesst_das_bild_zu():
    from app.anmeldeschranke import CSP_HTML

    assert not any(teil.split()[0] in ("default-src", "img-src") for teil in CSP_HTML)
