"""Seit 1.11.97 (Echtprobe November 2026): scripts/echtprobe_time4.py und scripts/lohnarten_vergleich.py -- Testwerkzeuge, nicht im Produkt.

Alle Daten hier sind erfunden (Personalnummern 0009x, Kopf 1234567;12345 wie --erfundener-kopf). Geprüft wird: die Ausgabe nennt nie eine
Personalnummer, nie Berater oder Mandant; Berater und Mandant nur verdeckt über getpass; in der Wegwerf-Instanz legt das Werkzeug direkt nur das
Admin-Konto an, alles andere über HTTP; die Dateien heißen wie im ERP mit PROBE_ (bzw. PROBE_TEST_) davor; vorhandene Dateien der Probe brechen
vor dem Start ab; die Instanz räumt ihren Temp-Ordner weg; der Vergleich gibt 0 nur bei gleichem Aufbau, gleichen Summen und nichts zu klären.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import subprocess
import sys
from datetime import date, time
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
ECHTPROBE = SCRIPTS / "echtprobe_time4.py"
VERGLEICH = SCRIPTS / "lohnarten_vergleich.py"

KOPF = "1234567;12345;11/2026"
PROBE, ANDERE = "00091", "00092"
# die Person der Probe, November 2026 (KW 45: Sollzeit 8,00 h); Pause nach Lesart A gleich der festen Pause von Time 4
PROBE_ZEILEN = [f"{PROBE};2;1;1000;6,50;;;;;;", f"{PROBE};3;1;1000;8,50;;;;;;", f"{PROBE};6;U;8000;8,00;;;;;;", f"{PROBE};7;1;1000;3,00;;;;;;",
                f"{PROBE};9;1;1000;10,00;;;;;;"]
ANDERE_ZEILEN = [f"{ANDERE};2;1;1000;8,00;;;;;;", f"{ANDERE};3;K;1650;8,00;;;;;;"]
# Excel wie aus Time 4: Wochentag, Datum, Beginn, Ende, Pause, Ist, Soll, Mehr, Kürzel, Ort
KUERZEL = ["AT", "EZ", "FEI", "KA", "KK", "KOL", "KU", "SKUG", "SW-S", "SW-W", "ZFE", "ZN", "ZSA", "ZSO"]
PROBE_TAGE = {2: ("07:00", "14:00", 0.5, 6.5), 3: ("07:00", "16:00", 0.5, 8.5), 6: ("00:00", "00:00", 0, 8), 7: ("08:00", "11:00", 0, 3),
              9: ("07:00", "17:45", 0.75, 10)}
ANDERE_TAGE = {2: ("06:30", "15:00", 0.5, 8), 3: ("00:00", "00:00", 0, 8)}


def _modul(pfad: Path, name: str):
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, pfad)
    modul = importlib.util.module_from_spec(spec)
    sys.modules[name] = modul  # Dataclasses lesen ihr Modul aus sys.modules
    spec.loader.exec_module(modul)
    return modul


def _datev(ordner: Path, zeilen: list[str], kopf: str = KOPF, name: str = "time4.txt") -> Path:
    pfad = ordner / name
    pfad.write_bytes(("\r\n".join([kopf, *zeilen]) + "\r\n").encode("ascii"))
    return pfad


def _xlsx(ordner: Path, *, at_am: int | None = 4) -> Path:
    import openpyxl

    wb = openpyxl.Workbook()
    for nr, (titel, tage) in enumerate((("Blatt A", ANDERE_TAGE), ("Blatt B", PROBE_TAGE))):
        ws = wb.active if nr == 0 else wb.create_sheet()
        ws.title = titel
        ws.append([])
        ws.append([None, "Stundenzettel November 2026 (erfunden)"])
        ws.append([])
        ws.append([None, None, None, "Beginn", "Ende", "Pause", "Ist-Zeit", "Soll-Zeit", "Mehrarbeit", *KUERZEL, "Ort"])
        for tag in range(1, 31):
            d = date(2026, 11, tag)
            beginn, ende, pause, ist = tage.get(tag, ("00:00", "00:00", 0, 0))
            soll = 0 if d.weekday() >= 5 else 8
            kuerzel = [2 if (titel == "Blatt B" and k == "AT" and tag == at_am) else None for k in KUERZEL]
            ws.append([None, ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")[d.weekday()], f"{tag:02d}.11.26", beginn, ende, pause, ist, soll,
                       ist - soll, *kuerzel, None])
    pfad = ordner / "stundenzettel.xlsx"
    wb.save(pfad)
    return pfad


def _pnr(ordner: Path) -> Path:
    pfad = ordner / "probe_pn.txt"
    pfad.write_text(PROBE + "\n", encoding="ascii")
    return pfad


def _geheim_in(text: str) -> list[str]:
    return [w for w in (PROBE, ANDERE, "1234567", "12345", "7654321", "54321") if re.search(rf"(?<!\d){w}(?!\d)", text)]


# --- lohnarten_vergleich.py -----------------------------------------------------------------------------------------------------------------

def test_gleiche_dateien_ergeben_0_und_die_summen(tmp_path):
    v = _modul(VERGLEICH, "lohnarten_vergleich_v882")
    erp = _datev(tmp_path, PROBE_ZEILEN, name="erp.txt")
    t4 = _datev(tmp_path, PROBE_ZEILEN + ANDERE_ZEILEN)
    zeilen, rueckgabe = v.vergleich(erp, t4, personalnummern={PROBE})
    text = "\n".join(zeilen)
    assert rueckgabe == 0, text
    assert re.search(r"1\s+1000\s+Tag\s+4\s+28,00\s+4\s+28,00\s+0,00", text), text
    assert re.search(r"U\s+8000\s+Tag\s+1\s+8,00\s+1\s+8,00\s+0,00", text), text
    assert "Keine Abweichung je Person und Tag." in text
    assert _geheim_in(text) == []


def test_ohne_auswahl_alle_personen_und_unterschiede_ergeben_1(tmp_path):
    v = _modul(VERGLEICH, "lohnarten_vergleich_v882b")
    erp = _datev(tmp_path, PROBE_ZEILEN, name="erp.txt")
    t4 = _datev(tmp_path, PROBE_ZEILEN + ANDERE_ZEILEN)
    zeilen, rueckgabe = v.vergleich(erp, t4)
    text = "\n".join(zeilen)
    assert rueckgabe == 1
    assert "zu klären  Person 2, 02.11.: 1: ERP 0,00, Time 4 8,00" in text and "zu klären  Person 2, 03.11.: K / 1650 8,00 nur in Time 4" in text, text
    assert _geheim_in(text) == []


def test_kopf_nur_gleich_oder_ungleich(tmp_path):
    """Berater und Mandant gehen nur in einen Vergleich -- auch verschieden steht keiner der Werte in der Ausgabe; ungleich ist ein Unterschied."""
    v = _modul(VERGLEICH, "lohnarten_vergleich_v882c")
    erp = _datev(tmp_path, PROBE_ZEILEN, kopf="7654321;54321;11/2026", name="erp.txt")
    t4 = _datev(tmp_path, PROBE_ZEILEN)
    zeilen, rueckgabe = v.vergleich(erp, t4)
    text = "\n".join(zeilen)
    assert rueckgabe == 1
    assert re.search(r"Kopf Berater\s+ungleich", text) and re.search(r"Kopf Mandant\s+ungleich", text), text
    assert _geheim_in(text) == []


def test_formfehler_ohne_inhalt_der_zeile(tmp_path):
    """BOM, ein LF statt CRLF, eine Zeile mit 10 Feldern: genannt mit Zeile und Art, nie mit dem Inhalt; Teil 3 fällt aus (2)."""
    v = _modul(VERGLEICH, "lohnarten_vergleich_v882d")
    erp = tmp_path / "erp.txt"
    erp.write_bytes(b"\xef\xbb\xbf" + (KOPF + "\r\n" + PROBE_ZEILEN[0] + "\n" + PROBE_ZEILEN[1][:-1] + "\r\n").encode("ascii"))
    t4 = _datev(tmp_path, PROBE_ZEILEN)
    zeilen, rueckgabe = v.vergleich(erp, t4)
    text = "\n".join(zeilen)
    assert rueckgabe == 2, text
    assert re.search(r"BOM\s+ja\s+nein", text) and "gemischt (LF 1, CR 0)" in text and "Zeile 3: 10 statt 11 Felder" in text, text
    assert _geheim_in(text) == []


def test_monatszeile_und_schlechtwetter_je_tag(tmp_path):
    """Time 4: 8110 als Monatszeile; das ERP: WA / 8195 je Tag -- beide Zeilen in den Summen, je Person erklärt."""
    v = _modul(VERGLEICH, "lohnarten_vergleich_v882e")
    erp = _datev(tmp_path, [f"{PROBE};2;WA;8195;7,50;;;;;;", f"{PROBE};3;WA;8195;7,50;;;;;;"], kopf="1234567;12345;12/2026", name="erp.txt")
    t4 = _datev(tmp_path, [f"{PROBE};;;8110;;;15,00;;;;"], kopf="1234567;12345;12/2026")
    zeilen, rueckgabe = v.vergleich(erp, t4)
    text = "\n".join(zeilen)
    assert re.search(r"WA\s+8195\s+Tag\s+2\s+15,00\s+0\s+0,00", text) and re.search(r"-\s+8110\s+Monat\s+0\s+0,00\s+1\s+15,00", text), text
    assert "erklärt    Person 1, Monat: Monatszeile 8110 (Time 4) 15,00 h, im ERP WA je Tag 15,00 h an 2 Tagen" in text, text
    assert rueckgabe == 1  # die Summen je Lohnart unterscheiden sich -- das sagt der Vergleich, auch wenn die Tage erklärt sind


def test_nur_die_summen_weichen_ab(tmp_path):
    """Gleicher Aufbau, je Tag erklärt (Rundung auf 0,25 h) -- die Summe je Lohnart weicht trotzdem ab: Rückgabe 1, die Zeile ist markiert."""
    v = _modul(VERGLEICH, "lohnarten_vergleich_v882g")
    erp = _datev(tmp_path, [f"{PROBE};2;1;1000;9,25;;;;;;"], name="erp.txt")
    t4 = _datev(tmp_path, [f"{PROBE};2;1;1000;9,13;;;;;;"])
    zeilen, rueckgabe = v.vergleich(erp, t4)
    text = "\n".join(zeilen)
    assert "erklärt    Person 1, 02.11.: 1: ERP 9,25, Time 4 9,13 -- Rundung: die Arbeit des Tags auf 0,25 h" in text, text
    assert "abweichend" not in text.split("2 Summen je Lohnart")[0], text
    assert re.search(r"1\s+1000\s+Tag\s+1\s+9,25\s+1\s+9,13\s+0,12\s+<- abweichend", text), text
    assert rueckgabe == 1


def test_sicherheitsnetz_unterdrueckt_eine_zeile_mit_personalnummer(tmp_path):
    v = _modul(VERGLEICH, "lohnarten_vergleich_v882f")
    a = v.aufbau_lesen(("\r\n".join([KOPF, *PROBE_ZEILEN]) + "\r\n").encode("ascii"))
    assert v._ohne_nummern(["Person 1", f"etwas {PROBE} etwas", "Lohnart 1000"], a) == [
        "Person 1", "  (Zeile unterdrückt: sie enthielt eine Personalnummer)", "Lohnart 1000"]


def test_personalnummern_nur_aus_dateien():
    """Weder der Vergleich noch die Echtprobe nimmt eine Personalnummer, einen Berater oder einen Mandanten als Argument -- sonst stünden sie im
    Verlauf der Shell."""
    for pfad in (VERGLEICH, ECHTPROBE):
        for n in ast.walk(ast.parse(pfad.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "add_argument":
                namen = [a.value for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                for name in namen:
                    if re.search(r"personalnummer|azubi|pnr|nummer|berater|mandant", name, re.I):
                        assert name.endswith("-datei"), f"{pfad.name}: {name}"


# --- echtprobe_time4.py ----------------------------------------------------------------------------------------------------------------------

def _baum():
    return ast.parse(ECHTPROBE.read_text(encoding="utf-8"))


def test_berater_und_mandant_nur_verdeckt():
    """Abgefragt nur über getpass (zweimal), nie input(); nie in einer Ausgabe (print, f-String) und nur an den Endpunkt der Einstellungen,
    dort mit geheim=True (die Ablehnung nennt dann keinen Wert)."""
    baum = _baum()
    aufrufe = [n for n in ast.walk(baum) if isinstance(n, ast.Call)]
    assert sum(1 for n in aufrufe if isinstance(n.func, ast.Attribute) and n.func.attr == "getpass") == 2
    assert not [n for n in aufrufe if isinstance(n.func, ast.Name) and n.func.id == "input"]
    for n in ast.walk(baum):
        if isinstance(n, ast.JoinedStr) or (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "print"):
            namen = {x.id for x in ast.walk(n) if isinstance(x, ast.Name)}
            assert not namen & {"berater", "mandant", "pnr", "cookie"}, ast.unparse(n)[:120]
    datev = [n for n in aufrufe if any(isinstance(a, ast.Constant) and a.value == "/api/time-backoffice/datev-nummern" for a in n.args)]
    assert len(datev) == 1 and any(k.arg == "geheim" and getattr(k.value, "value", None) is True for k in datev[0].keywords)


def test_direkt_nur_das_admin_konto():
    """befuellen() legt nur ein AppUser an; sonst greift das Werkzeug nie auf die Datenbank zu (kein SessionLocal, keine Engine, kein Modell)."""
    baum = _baum()
    befuellen = next(n for n in baum.body if isinstance(n, ast.FunctionDef) and n.name == "befuellen")
    konstruktoren = {n.func.id for n in ast.walk(befuellen) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id[:1].isupper()}
    assert konstruktoren == {"AppUser"}
    imports = [n for n in ast.walk(baum) if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("app")]
    assert [(n.module, [a.name for a in n.names]) for n in imports] == [("app.models", ["AppUser"])]
    quelle = ECHTPROBE.read_text(encoding="utf-8")
    assert "SessionLocal" not in quelle and "create_engine" not in quelle


def test_quelle_und_plan(tmp_path):
    e = _modul(ECHTPROBE, "echtprobe_time4_v882")
    q = e.quelle_lesen(_datev(tmp_path, PROBE_ZEILEN + ANDERE_ZEILEN), _xlsx(tmp_path), PROBE, None)
    assert q.blatt == 2 and q.erster == date(2026, 11, 1)
    p = e.planen(q)
    assert p.buchungen == [(date(2026, 11, 2), time(7), time(14)), (date(2026, 11, 3), time(7), time(16)), (date(2026, 11, 7), time(8), time(11)),
                           (date(2026, 11, 9), time(7), time(17, 45))]
    assert p.abwesenheiten == [(date(2026, 11, 6), "urlaub")]
    assert p.nicht == ["Kürzel AT der Excel an 1 Tag(en) -- im ERP ohne Entsprechung, nicht gebucht"]
    # eine Lücke zwischen zwei Buchungen (Ist ≠ Ende − Beginn − Pause) und ein Kennzeichen ohne Weg werden genannt
    q.tage[date(2026, 11, 10)] = e.Tag(date(2026, 11, 10), time(7), time(17), Decimal("0.5"), Decimal("9"))
    q.zeilen[10] = {"FE": Decimal("8")}
    assert e.planen(q).nicht[0].startswith("1 Tag(e), deren Ist nicht Ende − Beginn − Pause ist") and \
        "Kennzeichen FE der Datei aus Time 4 an 1 Tag(en) -- nicht gebucht" in e.planen(q).nicht


def _lauf(tmp_path: Path, *extra: str) -> subprocess.CompletedProcess:
    temp = tmp_path / "temp"
    temp.mkdir(exist_ok=True)
    # wie im Terminal des Betriebs: ohne die Umgebung der Tests (das Werkzeug setzt die der Wegwerf-Instanz selbst), Temp-Ordner im Test
    env = {k: v for k, v in os.environ.items() if not k.startswith("ERP_") and k != "DATABASE_URL"}
    env.update({"TEMP": str(temp), "TMP": str(temp), "PYTHONIOENCODING": "utf-8"})
    return subprocess.run([sys.executable, str(ECHTPROBE), "--datev", str(_datev(tmp_path, PROBE_ZEILEN + ANDERE_ZEILEN)),
                           "--stundenzettel", str(_xlsx(tmp_path)), "--personalnummer-datei", str(_pnr(tmp_path)), "--erfundener-kopf",
                           "--ausgabe", str(tmp_path / "aus"), *extra],
                          cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=280)


@pytest.mark.zeitgrenze(300)
def test_ende_zu_ende(tmp_path):
    """Über die Wege des ERP gebucht ergibt die Lohndatei der Person genau ihre Zeilen aus Time 4; drei Dateien mit PROBE_TEST_ vor dem Namen des
    ERP; die Ausgabe ohne Nummern und Kopfwerte; der Temp-Ordner der Instanz ist danach leer; getpass wird mit --erfundener-kopf nie gefragt."""
    (tmp_path / "aus").mkdir()
    lauf = _lauf(tmp_path)
    ausgabe = lauf.stdout + lauf.stderr
    assert lauf.returncode == 0, ausgabe
    assert sorted(p.name for p in (tmp_path / "aus").iterdir()) == [
        "PROBE_TEST_DATEV_Lohndaten_2026-11.txt", "PROBE_TEST_Stundenzettel_2026-11-01_2026-11-30.pdf", "PROBE_TEST_Summen_je_Lohnart_2026-11.txt"]
    datei = (tmp_path / "aus" / "PROBE_TEST_DATEV_Lohndaten_2026-11.txt").read_bytes()
    assert datei == ("\r\n".join([KOPF, *PROBE_ZEILEN]) + "\r\n").encode("ascii")
    assert (tmp_path / "aus" / "PROBE_TEST_Stundenzettel_2026-11-01_2026-11-30.pdf").read_bytes().startswith(b"%PDF-")
    summen = (tmp_path / "aus" / "PROBE_TEST_Summen_je_Lohnart_2026-11.txt").read_text(encoding="utf-8")
    assert "Ergebnis: gleich" in summen and "Ergebnis: gleich" in ausgabe
    assert "Nicht übernommen: Kürzel AT der Excel an 1 Tag(en)" in ausgabe and "Wegwerf-Instanz beendet und gelöscht." in ausgabe
    assert _geheim_in(ausgabe) == [] and _geheim_in(summen) == []
    assert list((tmp_path / "temp").iterdir()) == []


def test_vorhandene_dateien_brechen_vor_dem_start_ab(tmp_path):
    (tmp_path / "aus").mkdir()
    (tmp_path / "aus" / "PROBE_TEST_DATEV_Lohndaten_2026-11.txt").write_bytes(b"alt")
    lauf = _lauf(tmp_path)
    assert lauf.returncode == 3, lauf.stdout + lauf.stderr
    assert "liegen schon Dateien der Probe für 11/2026 (1)" in lauf.stdout
    assert "Wegwerf-Instanz" not in lauf.stdout and list((tmp_path / "temp").iterdir()) == []
    assert (tmp_path / "aus" / "PROBE_TEST_DATEV_Lohndaten_2026-11.txt").read_bytes() == b"alt"
