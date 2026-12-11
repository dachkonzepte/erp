"""Versandverlauf: lange Adressen brechen um, die Spalte rollt nicht seitlich (seit 1.11.99, Arbeitsliste Nr. 1, N3).

Bis 1.11.98 bestimmte eine lange Adresse unter An (ohne Leerzeichen) die Breite der Zeile: die mittlere Spalte des Rasters war `1fr` (Mindestbreite = der
längste Wortteil), die schmale rechte Spalte der Rechnungsseite rollte seitlich, das Kennzeichen „Gesendet“ war angeschnitten. Seither ist die mittlere
Spalte `minmax(0,1fr)` mit `min-width:0` und `overflow-wrap:anywhere`, unter 640 px eine Spalte. Im Browser: scripts/klicktest_versandverlauf_breite.py
(1440 px hell und dunkel: die Spalte rollt nicht, „Gesendet“ ganz sichtbar, die Adresse bricht um; 412 px ohne Überlauf).
"""

import re
from pathlib import Path

BAUSTEIN = Path(__file__).resolve().parent.parent / "app" / "templates" / "_email_dispatch.html"


def _css():
    text = BAUSTEIN.read_text(encoding="utf-8")
    return text[text.index("<style"):text.index("</style>")]


def test_mittlere_spalte_darf_schrumpfen_und_bricht_um():
    css = _css()
    raster = re.search(r"\.dh-row\{[^}]*grid-template-columns:([^;}]*)", css).group(1)
    spalten = re.findall(r"minmax\([^)]*\)|auto|[\d.]+fr", raster)
    assert spalten == ["minmax(130px,auto)", "minmax(0,1fr)", "auto"], raster
    assert ".dh-row>div:nth-child(2){min-width:0;overflow-wrap:anywhere}" in css


def test_schmal_eine_spalte():
    assert "@media (max-width:640px){.dh-row{grid-template-columns:minmax(0,1fr)}.dh-row .dh-end{text-align:left}}" in _css()
