"""Version 1.11.73: der Baustein „Im Portal zeigen“ bringt das Aussehen jeder Klasse, die er vergibt, selbst mit.

Anlass: auf der Objektseite stand der Hinweis zu PDFs als große, fette Zeile ohne Kasten (Klasse „notice warning“, die nur Akte und Kundenakte
gestalten), die Kennzeichen an den Dateien ohne Form (Klasse „chip“) -- seit 1.11.39 (docs/archiv/webseite-und-kundenportal.md, „Umsetzung 1.11.73“).

    Regel       jede Klasse des Bausteins -- im Markup (class="…") und im Skript (className, classList, die Klassen der Kennzeichen) -- hat eine Regel
                im <style> des Bausteins oder steht zentral (app/static/ds/*.css); keine Seite muss eine Klasse des Bausteins kennen
    Skript      className und classList setzen nur Klassen mit dem Präfix ip-
    hidden      die letzte Regel des Stils ist #imPortalDialog [hidden]{display:none} -- ein verborgener Teil des Dialogs bleibt auch auf einer Seite
                verborgen, deren [hidden]-Regel schwächer ist als display der Teile (Objektseite: das Feld „Auftrag im Portal“ stand bei jeder Datei)
    Rundgang    der Scanner findet die bekannten Klassen (sonst prüfte er still nichts)

Das Aussehen selbst misst scripts/klicktest_kundenportal_an_dateien.py (Objektseite gegen Kundenakte, getComputedStyle).
"""

import re
from pathlib import Path

from tests import vorlagen_js as vj

BAUSTEIN = "_im_portal.html"
ZENTRAL = sorted(Path(__file__).resolve().parents[1].joinpath("app", "static", "ds").glob("*.css"))  # nicht über TEMPLATES (v428)
# Klassen, die der Baustein heute vergibt -- der Rundgang verlangt, dass der Scanner jede findet
BEKANNT = {"ip", "ip-kopf", "ip-was", "ip-vorschau", "ip-auswahl", "ip-feld", "ip-hinweis", "ip-knoepfe", "ip-meldung", "ip-warnung", "ip-status",
           "secondary", "ip-wahl", "ip-datei", "ip-chip", "ip-chip-ok", "ip-chip-info", "ip-chip-warn", "ip-chip-neutral", "ip-knopf"}


def _text():
    return vj.TEMPLATES.joinpath(BAUSTEIN).read_text(encoding="utf-8")


def _teile(text):
    """(Stil, Markup ohne Stil, Skript und Jinja-Kommentare, Skript)."""
    stil = "\n".join(re.findall(r"<style>(.*?)</style>", text, re.S))
    skript = "\n".join(re.findall(r"<script>(.*?)</script>", text, re.S))
    markup = re.sub(r"<style>.*?</style>|<script>.*?</script>|\{#.*?#\}", "", text, flags=re.S)
    return stil, markup, skript


def _literale(code):
    return re.findall(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"", code)


def _klassen_im_skript(skript):
    """Jede Klasse mit Präfix ip- in einem String des Skripts (nicht data-ip-…, nicht im-portal-…)."""
    aus = set()
    for a, b in _literale(skript):
        aus |= set(re.findall(r"(?<![-\w])ip-[a-z0-9-]*[a-z0-9]", a or b))
    return aus


def _zuweisungen(skript):
    """Die String-Teile jeder Zuweisung an className und jedes classList.add/remove/toggle."""
    teile = re.findall(r"\.className\s*=\s*([^;\n]+)", skript) + re.findall(r"classList\.(?:add|remove|toggle)\(([^)]*)\)", skript)
    return [w for teil in teile for a, b in _literale(teil) for w in (a or b).split()]


def _klassen(text):
    stil, markup, skript = _teile(text)
    im_markup = {k for wert in re.findall(r'\bclass="([^"]*)"', markup) for k in wert.split()}
    return im_markup | _klassen_im_skript(skript) | set(_zuweisungen(skript))


def _hat_regel(css, klasse):
    return re.search(r"\." + re.escape(klasse) + r"(?![\w-])", css) is not None


def _ohne_regel(text):
    stil = _teile(text)[0]
    zentral = "\n".join(p.read_text(encoding="utf-8") for p in ZENTRAL)
    return sorted(k for k in _klassen(text) if not _hat_regel(stil, k) and not (k.startswith("ds-") and _hat_regel(zentral, k)))


def test_jede_klasse_des_bausteins_hat_ihre_regel():
    assert _ohne_regel(_text()) == []


def test_skript_setzt_nur_klassen_mit_praefix():
    falsch = [w for w in _zuweisungen(_teile(_text())[2]) if not w.startswith("ip-")]
    assert falsch == []


def test_rundgang_findet_die_bekannten_klassen():
    assert BEKANNT <= _klassen(_text()), sorted(BEKANNT - _klassen(_text()))


def test_scanner_erkennt_klassen_ohne_regel():
    """Die Prüfung selbst: eine Klasse der Seite (wie bis 1.11.72) fällt auf -- im Markup, im className und in den Kennzeichen."""
    text = _text()
    assert _ohne_regel(text.replace('class="ip-meldung ip-warnung"', 'class="notice warning"')) == ["notice", "warning"]
    assert _ohne_regel(text.replace("knopf.className = 'ip-knopf';", "knopf.className = 'secondary klein';")) == ["klein"]
    assert _ohne_regel(text.replace("['ip-chip-ok', 'Im Portal']", "['ip-chip-gruen', 'Im Portal']")) == ["ip-chip-gruen"]


def test_hidden_gilt_im_dialog_ohne_regel_der_seite():
    """hidden im Dialog über die eigene Regel, zuletzt im Stil -- nach jeder Regel des Dialogs, die display setzt (sonst schlüge .ip-feld{display:flex}
    die [hidden]-Regel der Objektseite, wie bis 1.11.73)."""
    stil = _teile(_text())[0]
    regeln = [r.strip() for r in re.findall(r"([^{}]+\{[^{}]*\})", re.sub(r"/\*.*?\*/", "", stil, flags=re.S))]
    letzte = regeln[-1]
    assert letzte == "#imPortalDialog [hidden]{display:none}", letzte
    mit_display = [r for r in regeln[:-1] if "#imPortalDialog" in r.split("{")[0] and re.search(r"(?<![-\w])display\s*:", r)]
    assert mit_display, "Rundgang: der Dialog hat Regeln mit display"
    assert all("!important" not in r for r in mit_display)


def test_kein_hinweis_mit_klassen_der_seite():
    """Die drei Stellen von 1.11.72 tragen die Klassen des Bausteins."""
    _stil, markup, skript = _teile(_text())
    assert '<div class="ip-meldung ip-warnung" id="imPortalPdf" hidden>' in markup
    assert '<div class="ip-meldung" id="imPortalAus" hidden>' in markup
    assert '<span class="ip-status" id="imPortalStatus" role="status"></span>' in markup
    assert "chip.className = 'ip-chip ' + klasse;" in skript
    assert not re.search(r"""['"](chip|chip-\w+|notice|warning|sml|klein)['" ]""", skript)
