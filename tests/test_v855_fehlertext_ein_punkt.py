"""Version 1.11.66 (Antwort 2 des Betriebs vom 03.12.2026): ein Punkt am Ende der Meldung der Schemaprüfung -- zentral in fehlerText().

Bis 1.11.65 hängte fehlerText() (app/templates/_fehlertext.html) an die Liste der Schemaprüfung immer einen Punkt, auch wenn die Meldung schon mit einem
ganzen Satz endete: „Bitte die Eingabe prüfen – Eine Kranvermietung braucht einen Kran: … Gerätetyp)..“ -- auf jeder Seite, deren Schema mit einem Satz
ablehnt (ValueError in einem Validator, z. B. „Enddatum darf nicht vor dem Startdatum liegen.“). Seit 1.11.66 verliert jeder Teil seinen Schlusspunkt
(drei Punkte bleiben), Teile, die sich nur darin unterschieden, stehen einmal da, und am Ende steht ein Punkt -- außer nach ?, ! oder ….

    Baustein     fehlerText() mit Sätzen, Teilen ohne Punkt, mehreren Teilen, Fragezeichen, drei Punkten, doppelten Teilen
    Schema       jede Meldung eines Validators unter app/ (per AST): genau ein Schlusszeichen, kein „..“
    Seiten       die echte Ablehnung des Servers (über die Route) durch die Funktion api() der Seite mit ihren Feldnamen -- auf jeder Seite, die an ein
                 Schema mit einem Satz sendet: Plantafel, Akte (Status, Beteiligte), Einstellungen (Basiszinssatz), Zeiten, Meine Zeiten, Heute,
                 Stammdaten-Formular (Mitarbeiter), Betriebsmittel, Start (Abwesenheit)
Im Browser: scripts/klicktest_kran_vorauswahl.py („ohne Gerät: die Meldung des Schemas“, seit 1.11.66 genau mit einem Punkt).
"""

import ast
import json
import re
from pathlib import Path

import pytest

import app.schemas as schemas
from app.routers import absence_requests, dunning_charges, employees, operational_assets, orders, planning, project_participants, time_tracking
from tests.test_v314_dashboard_month_berlin import _node
from tests.test_v399_teil_updates_geld import js_funktion, klammer, nur_mit_node

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "app" / "templates"
KOPF = "Bitte die Eingabe prüfen – "


def _fehlertext_js() -> str:
    return re.search(r"<script>(.*?)</script>", (TEMPLATES / "_fehlertext.html").read_text(encoding="utf-8"), flags=re.S).group(1)


def _texte(faelle: list) -> list[str]:
    """fehlerText(body, 422, felder) je Fall [body, felder] -- alle in einem node-Lauf."""
    skript = _fehlertext_js() + f"\nprocess.stdout.write(JSON.stringify({json.dumps(faelle, ensure_ascii=False)}.map(([b,f])=>fehlerText(b,422,f))));"
    return _node(skript, "Europe/Berlin")


def _satz(text: str, feld: str | None = None) -> dict:
    """Ein Eintrag der Liste, wie FastAPI ihn für einen Validator schickt (type value_error, „Value error, “ vor dem Satz)."""
    return {"type": "value_error", "loc": ["body"] + ([feld] if feld else []), "msg": "Value error, " + text, "input": None, "ctx": {"error": {}}}


# --- Baustein ---------------------------------------------------------------------------------------------------------------------------------

@nur_mit_node
def test_baustein():
    faelle = [
        ({"detail": [_satz("Enddatum darf nicht vor dem Startdatum liegen.")]}, None),
        ({"detail": [_satz("4 bis 7 Ziffern, ab 1001 (DATEV)", "datev_consultant_number")]}, {"datev_consultant_number": "Beraternummer"}),
        ({"detail": [_satz("Jahr 2000 bis 2100.", "half_year_start"), {"type": "decimal_parsing", "loc": ["body", "rate_percent"], "msg": "x"}]},
         {"half_year_start": "Halbjahr", "rate_percent": "Satz"}),
        ({"detail": [_satz("Wirklich?")]}, None),
        ({"detail": [_satz("Und dann ...")]}, None),
        ({"detail": [_satz("Weiter …")]}, None),
        ({"detail": [_satz("Satz eins."), _satz("Satz eins")]}, None),  # nur der Punkt verschieden: einmal
        ({"detail": [_satz("Frage?"), _satz("Satz.")]}, None),
        ({"detail": [{"type": "missing", "loc": ["body", "titel"], "msg": "Field required"}]}, {"titel": "Titel"}),
        ({"detail": "Ein Satz der Router bleibt, wie er ist."}, None),
    ]
    assert _texte(faelle) == [
        KOPF + "Enddatum darf nicht vor dem Startdatum liegen.",
        KOPF + "Beraternummer: 4 bis 7 Ziffern, ab 1001 (DATEV).",
        KOPF + "Halbjahr: Jahr 2000 bis 2100; Satz muss eine Zahl sein (ohne Tausenderpunkt).",
        KOPF + "Wirklich?",
        KOPF + "Und dann ...",
        KOPF + "Weiter …",
        KOPF + "Satz eins.",
        KOPF + "Frage?; Satz.",
        KOPF + "Titel fehlt.",
        "Ein Satz der Router bleibt, wie er ist.",
    ]


# --- jede Meldung eines Validators unter app/ ---------------------------------------------------------------------------------------------

def _wert(knoten, modul) -> str:
    """Der Text einer Meldung aus dem AST: Konstanten wörtlich, f-Strings mit „1“ für jeden eingesetzten Wert, Namen aus dem Modul, sonst „x“."""
    if isinstance(knoten, ast.Constant):
        return str(knoten.value)
    if isinstance(knoten, ast.JoinedStr):
        return "".join(_wert(t, modul) if isinstance(t, ast.Constant) else "1" for t in knoten.values)
    if isinstance(knoten, ast.Name) and isinstance(getattr(modul, knoten.id, None), str):
        return getattr(modul, knoten.id)
    if isinstance(knoten, ast.BinOp) and isinstance(knoten.op, ast.Add):
        return _wert(knoten.left, modul) + _wert(knoten.right, modul)
    return "x"


def _meldungen_der_validatoren() -> list[str]:
    import importlib
    meldungen = []
    for datei in sorted((ROOT / "app").rglob("*.py")):
        baum = ast.parse(datei.read_text(encoding="utf-8"))
        funktionen = [f for f in ast.walk(baum) if isinstance(f, ast.FunctionDef) and any("validator" in ast.unparse(d) for d in f.decorator_list)]
        if not funktionen:
            continue
        modul = importlib.import_module(".".join(datei.relative_to(ROOT).with_suffix("").parts))
        for f in funktionen:
            for n in ast.walk(f):
                if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call) and getattr(n.exc.func, "id", "") == "ValueError" and n.exc.args:
                    meldungen.append(_wert(n.exc.args[0], modul))
    return meldungen


def test_es_gibt_meldungen_mit_satz():
    meldungen = _meldungen_der_validatoren()
    assert len(meldungen) >= 40, len(meldungen)
    assert sum(m.endswith(".") for m in meldungen) >= 30  # die Fälle, um die es geht
    assert schemas.STATUS_NUR_UEBER_AKTIONEN in meldungen  # auch über einen Namen


@nur_mit_node
def test_jede_meldung_der_schemapruefung_mit_einem_schlusszeichen():
    meldungen = sorted(set(_meldungen_der_validatoren()))
    texte = _texte([({"detail": [_satz(m)]}, None) for m in meldungen] + [({"detail": [_satz(m, "feld")]}, {"feld": "Feld"}) for m in meldungen])
    for m, t in zip(meldungen + meldungen, texte):
        assert not re.search(r"(?<!\.)\.\.(?!\.)", t), (m, t)
        satz = m[:-1] if re.search(r"[^.]\.$", m) else m
        erwartet = satz + ("" if re.search(r"[.!?…]$", satz) else ".")
        assert t in (KOPF + erwartet, KOPF + "Feld: " + erwartet), (m, t)


# --- Seiten: die echte Ablehnung durch die Funktion api() der Seite ----------------------------------------------------------------------

def _api_der_seite(vorlage: str) -> str:
    """api() der Seite (Funktion oder Pfeil) samt der Feldnamen, die sie an fehlerText() gibt."""
    html = (TEMPLATES / vorlage).read_text(encoding="utf-8")
    pfeil = re.search(r"const api=async\(u,o\)=>", html)
    if pfeil:
        rumpf = html.index("{", pfeil.end() - 1)
        api = "const api=async(u,o)=>" + klammer(html, rumpf) + ";"
    else:
        api = js_funktion(vorlage, "api")
    felder = ""
    for name in ("FELDNAMEN", "FELDER"):
        if re.search(rf"fehlerText\([^)]*\b{name}\)", api):
            felder += re.search(rf"(?:const|var) {name}=\{{.*?\}};", html, flags=re.S).group(0) + "\n"
    return felder + api


def _meldung_der_seite(vorlage: str, status: int, body) -> str:
    skript = "\n".join([
        _fehlertext_js(), _api_der_seite(vorlage),
        f"globalThis.fetch=async()=>({{ok:false,status:{status},statusText:'x',headers:{{get:()=>'application/json'}},json:async()=>({json.dumps(body)})}});",
        "api('/x',{method:'POST'}).then(()=>process.stdout.write(JSON.stringify('kein Fehler')),e=>process.stdout.write(JSON.stringify(e.message)));",
    ])
    return _node(skript, "Europe/Berlin")


ZEIT = {"employee_id": 1, "order_id": 1, "work_date": "2026-11-10"}
PLANUNG = {"daily_work_hours": "8", "default_travel_hours_per_employee_day": "0.5", "monday": False, "tuesday": False, "wednesday": False,
           "thursday": False, "friday": False}
SEITEN = [
    ("planning.html", planning.router, "post", "/api/planning/slots",
     {"art": "kranvermietung", "customer_id": 1, "start_date": "2026-11-10", "end_date": "2026-11-10"},
     "Eine Kranvermietung braucht einen Kran: bitte einen Kran wählen (ein Gerät mit „Kran“ im Gerätetyp)."),
    ("akte.html", orders.router, "post", "/api/orders/1/status", {"status": "pausiert"}, "Pausieren und Stornieren brauchen eine Begründung."),
    ("akte.html", project_participants.router, "post", "/api/projects/1/participants", {"role": "architekt", "contact_id": 1, "customer_id": 1},
     "Bitte genau einen Kontakt, Kunden oder Lieferanten wählen."),
    ("settings.html", dunning_charges.router, "post", "/api/base-interest-rates",
     {"half_year_start": "1999-01-01", "rate_percent": "1", "reviewed_on": None, "reviewed_by": None}, "Halbjahr: Jahr 2000 bis 2100."),
    ("settings.html", planning.router, "put", "/api/planning/settings", PLANUNG, "Mindestens ein Arbeitstag pro Woche muss aktiviert sein."),
    ("zeiten.html", time_tracking.router, "post", "/api/time-entries", {**ZEIT, "von": "07:00"}, "Bitte Von und Bis angeben."),
    ("zeiten.html", time_tracking.router, "post", "/api/time-entries", ZEIT, "Bitte die Dauer oder Von und Bis angeben."),
    ("mobil_zeiten.html", time_tracking.router, "post", "/api/time-entries", {**ZEIT, "von": "07:00"}, "Bitte Von und Bis angeben."),
    ("mobil.html", time_tracking.router, "post", "/api/time-entries", {**ZEIT, "bis": "16:00"}, "Bitte Von und Bis angeben."),
    ("master_data_form.html", employees.router, "post", "/api/employees",
     {"first_name": "A", "last_name": "B", "employee_group": "gewerblich", "compensation_type": "hourly"},
     "Für Mitarbeiter, die in die Kalkulation einfließen, ist bei Stundenlohn ein positiver Stundenlohn erforderlich."),
    ("operational_asset.html", operational_assets.router, "post", "/api/operational-assets", {"name": ""},
     "Bezeichnung ist erforderlich, wenn kein vorhandenes Plantafel-Gerät verknüpft wird."),
    ("dashboard.html", absence_requests.router, "post", "/api/absence-requests",
     {"employee_id": 1, "start_date": "2026-11-10", "end_date": "2026-11-09", "absence_category": "urlaub"}, "Enddatum darf nicht vor dem Startdatum liegen."),
]


@nur_mit_node
@pytest.mark.parametrize("vorlage, router, methode, pfad, body, satz", SEITEN, ids=[f"{s[0]}:{s[3]}" for s in SEITEN])
def test_seite_zeigt_einen_punkt(threaded_db_session, router_test_client, vorlage, router, methode, pfad, body, satz):
    antwort = getattr(router_test_client(threaded_db_session, router), methode)(pfad, json=body)
    assert antwort.status_code == 422, antwort.text
    assert satz.split(": ")[-1] in antwort.text  # die echte Meldung des Servers (mit ihrem Punkt)
    assert _meldung_der_seite(vorlage, 422, antwort.json()) == KOPF + satz


def test_jede_seite_der_liste_sendet_dorthin():
    """Die Liste passt zu den Seiten: jede sendet an den Pfad (ohne die Zahl) mit der Methode."""
    for vorlage, _router, methode, pfad, _body, _satz in SEITEN:
        html = (TEMPLATES / vorlage).read_text(encoding="utf-8")
        anfang = pfad.split("/1/")[0] if "/1/" in pfad else pfad
        assert anfang in html, (vorlage, pfad)
        assert re.search(rf"method:\s*'{methode.upper()}'", html, flags=re.I), (vorlage, methode)
