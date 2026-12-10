"""Version 1.11.94 -- ein Tab-Symbol fürs Portal (Betreiberangabe vom 10.12.2026: in der Konsole des Portals „GET /favicon.ico 404“, „bitte ein Tab-Symbol
fürs Portal“; Rückfrage, Antwort „Portal und ERP“: dieselbe Bildmarke in beiden, das ERP folgt in 1.11.95).

    Datei       app/portal/seiten/symbol.svg: die Bildmarke (genau die Flächen aus _bildmarke.html und dem Makro bildmarke() der Seite) mittig auf einer
                weißen, quadratischen Kachel mit runden Ecken -- auch im dunklen Tab-Streifen auf Weiß wie in der Leiste; nur svg, rect, polygon, ohne
                Skript, Verweis oder Stil
    Weg         GET/HEAD /s/symbol.svg in OEFFENTLICH, Typ fest image/svg+xml, ein Jahr im Speicher, mit der CSP des Portals
    Seite       nennt es im Kopf genau einmal als <link rel="icon" type="image/svg+xml"> mit ?v=<Prüfsumme des Inhalts> -- auch die Fehlerseite
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi.routing import APIRoute

from app.portal import routen, seiten
from tests.test_v801_portal_dienst import EIGEN
from tests.test_v811_portal_seiten import dienst, lesen  # noqa: F401 -- dienst ist die Fixture des Dienstes

ROOT = Path(__file__).resolve().parent.parent
SYMBOL = ROOT / "app" / "portal" / "seiten" / "symbol.svg"
SVG = "{http://www.w3.org/2000/svg}"
_FLAECHE = re.compile(r"""<polygon fill=["'](#[0-9A-Fa-f]{6})["'] points=["']([0-9, ]+)["']\s*/>""")
_VIEWBOX = re.compile(r"""<svg[^>]* viewBox=["']([-0-9. ]+)["']""")


def flaechen(text: str) -> list[tuple[str, str]]:
    return [(farbe.upper(), punkte) for farbe, punkte in _FLAECHE.findall(text)]


def test_dieselben_flaechen_wie_die_bildmarke():
    marke = (ROOT / "app" / "templates" / "_bildmarke.html").read_text(encoding="utf-8")
    makro = (ROOT / "app" / "portal" / "seiten" / "portal.html").read_text(encoding="utf-8")
    makro = makro[makro.index("{% macro bildmarke() %}"):makro.index("{% endmacro %}")]
    symbol = SYMBOL.read_text(encoding="utf-8")
    assert len(flaechen(marke)) == 3
    assert flaechen(symbol) == flaechen(marke) == flaechen(makro)


def test_mittig_auf_weisser_quadratischer_kachel():
    wurzel = ET.fromstring(SYMBOL.read_text(encoding="utf-8"))
    x, y, b, h = (float(z) for z in wurzel.get("viewBox").split())
    assert b == h  # quadratisch
    mx, my, mb, mh = (float(z) for z in _VIEWBOX.search((ROOT / "app" / "templates" / "_bildmarke.html").read_text(encoding="utf-8")).group(1).split())
    assert (x + b / 2, y + h / 2) == (mx + mb / 2, my + mh / 2)  # die Marke in der Mitte
    assert b > mb and h > mh  # mit Rand
    kachel = wurzel[0]
    assert kachel.tag == SVG + "rect" and kachel.get("fill").upper() == "#FFFFFF"
    assert [float(kachel.get(k)) for k in ("x", "y", "width", "height")] == [x, y, b, h]
    assert 0 < float(kachel.get("rx")) <= b / 4  # runde Ecken, keine Scheibe


def test_nur_flaechen_ohne_skript_verweis_oder_stil():
    wurzel = ET.fromstring(SYMBOL.read_bytes())
    erlaubt = {SVG + "svg": {"viewBox"}, SVG + "rect": {"x", "y", "width", "height", "rx", "fill"}, SVG + "polygon": {"fill", "points"}}
    for knoten in wurzel.iter():
        assert knoten.tag in erlaubt, knoten.tag
        assert set(knoten.attrib) <= erlaubt[knoten.tag], (knoten.tag, knoten.attrib)
        assert not (knoten.text or "").strip() and not (knoten.tail or "").strip()
    text = SYMBOL.read_text(encoding="utf-8")
    assert not re.search(r"script|href|style|on[a-z]+=|<!|<\?", text, re.I)


def test_weg_oeffentlich_nur_lesend():
    pfade = {r.path: r.methods for r in routen.router.routes if isinstance(r, APIRoute)}
    assert "/s/symbol.svg" in routen.OEFFENTLICH and pfade["/s/symbol.svg"] == {"GET", "HEAD"}
    assert seiten.DATEIEN["symbol.svg"] == "image/svg+xml"


def test_ausgeliefert_mit_festem_typ_und_der_csp_des_portals(dienst):  # noqa: F811
    client, app, _e = dienst
    a = client.get("/s/symbol.svg")
    assert (a.status_code, a.headers["content-type"], a.content) == (200, "image/svg+xml", SYMBOL.read_bytes())
    assert a.headers["cache-control"] == seiten.DAUERHAFT and a.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in a.headers["content-security-policy"]
    assert client.head("/s/symbol.svg").status_code == 200
    assert client.post("/s/symbol.svg", headers=EIGEN).status_code in (404, 405)
    assert app.app.state.seiten.version["symbol.svg"] == hashlib.sha256(SYMBOL.read_bytes()).hexdigest()[:10]


def test_die_seite_nennt_das_symbol_im_kopf(dienst):  # noqa: F811
    client, app, _e = dienst
    v = app.app.state.seiten.version["symbol.svg"]
    for pfad, status in (("/", 200), ("/gibt-es-nicht", 404)):
        r = client.get(pfad)
        assert r.status_code == status
        kopf = r.text[:r.text.index("</head>")]
        symbole = [a for t, a in lesen(r.text).tags if t == "link" and a.get("rel") == "icon"]
        assert symbole == [{"rel": "icon", "type": "image/svg+xml", "href": f"/s/symbol.svg?v={v}"}], pfad
        assert f'href="/s/symbol.svg?v={v}"' in kopf
