"""1.11.99 (Arbeitsliste Nr. 7, Rauchtest 1.11.67): jede Seite mit einem Datums- oder Uhrfeld (type="date", "time", "datetime-local", "month",
"week" -- im Markup oder im Skript gebaut) setzt im Dunkelmodus `color-scheme: dark` auf :root. Ohne sie zeichnet Chrome Kalender- und Uhrsymbol
dunkel auf dunklem Grund (kaum sichtbar). Die Plantafel verlor die Zeile mit ihrem Umzug (1.9.247); bis 1.11.98 fehlte sie nur dort.

Eine neue Seite mit solchen Feldern bekommt dieselben zwei Regeln wie die übrigen: `:root{color-scheme:light}:root[data-theme="dark"]{color-scheme:dark}`."""

import re

from tests.vorlagen_js import seiten, zusammensetzen

DATUM = re.compile(r"""type=\\?["']?(date|time|datetime-local|month|week)\b""")
DUNKEL = re.compile(r""":root\[data-theme=["']?dark["']?\]\s*\{[^}]*color-scheme\s*:\s*dark""")


def _mit_datumsfeld() -> list[str]:
    return [s for s in seiten() if DATUM.search(zusammensetzen(s)[0])]


def test_jede_seite_mit_datumsfeld_hat_das_dunkle_farbschema():
    fehlt = [s for s in _mit_datumsfeld() if not DUNKEL.search(zusammensetzen(s)[0])]
    assert fehlt == [], f"ohne color-scheme:dark im Dunkelmodus: {fehlt}"


def test_die_plantafel_ist_dabei():
    # Der Scanner findet die Felder der Plantafel (edVon, edBis, edZeitVon, edZeitBis, absenceStart, absenceEnd) -- sonst prüfte er sie nicht.
    assert "planning.html" in _mit_datumsfeld()


def test_scanner_erkennt_beide_schreibweisen():
    assert DATUM.search('<input id="x" type="date">') and DATUM.search("'<input type=\\'time\\'>'") and DATUM.search("type=month")
    assert not DATUM.search('type="datum"')
    assert DUNKEL.search(':root{color-scheme:light}:root[data-theme="dark"]{color-scheme:dark}')
    assert not DUNKEL.search(':root[data-theme="dark"]{--bg:#000}')
