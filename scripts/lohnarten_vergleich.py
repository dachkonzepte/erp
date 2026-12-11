"""Vergleich: die Lohndatei des ERP gegen die Datei aus Time 4 -- Aufbau, Summen je Lohnart und je Person und Tag, nur Zahlen und Feldnamen
(seit 1.11.97, Echtprobe November 2026; wieder für den Parallellauf im Januar 2027).

    .venv\\Scripts\\python.exe scripts\\lohnarten_vergleich.py ERP.txt TIME4.txt [--personalnummern-datei DATEI] [--azubis-datei DATEI]
                                                            [--bericht DATEI]

Nur lesend, keine Datenbank, kein Netz. Die Ausgabe nennt nie eine Personalnummer, nie Berater- oder Mandantennummer und nie den Inhalt einer
Zeile: Personen heißen „Person 1“, „Person 2“ … (aufsteigend nach Nummer), der Kopf ist je Feld „gleich“ oder „ungleich“. Personalnummern
kommen nur aus Dateien (eine je Zeile), nie aus der Befehlszeile -- sonst stünden sie im Verlauf der Shell.

    --personalnummern-datei   nur diese Personen, in beiden Dateien (die Probe: eine Person aus einer Datei mit 11)
    --azubis-datei            Azubis -- ihre Zeilen nur im ERP sind erklärt (Time 4 gab Azubis nur mit U und K aus)
    --bericht                 die Ausgabe zusätzlich in diese Datei (UTF-8)

Teile:
  1  Aufbau beider Dateien: Kodierung, BOM, Zeilenende, Trennzeichen, Felder je Zeile, Form von Kopf, Tages- und Monatszeile, Reihenfolge der
     Personen, Paare Kennzeichen/Lohnart.
  2  Summen je Lohnart: je Kennzeichen, Lohnart und Art (Tag, Monat) die Zahl der Zeilen und die Stunden, beide Seiten und die Differenz.
  3  Je Person und Tag über scripts/pruefe_lohndatei.py (lesen(), vergleichen()): „erklärt“ oder „zu klären“, mit derselben Liste der
     erwarteten Abweichungen (Rundung, Pause, Schlechtwetter, Heiligabend, Silvester, Berufsschule, Mehrarbeit, Azubi).

Rückgabe: 0 Aufbau gleich, Summen gleich, nichts zu klären; 1 ein Unterschied; 2 eine Datei nicht lesbar oder so falsch geformt, dass Teil 3
ausfällt.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pruefe_lohndatei  # noqa: E402  (liegt neben diesem Skript)

KOPF = re.compile(r"^(\d+);(\d+);(0[1-9]|1[0-2])/(\d{4})$")
TAG = re.compile(r"^[1-9]\d?$")
KENNZEICHEN = re.compile(r"^[0-9A-Z]{1,2}$")
LOHNART = re.compile(r"^\d{0,4}$")
STUNDEN = re.compile(r"^\d+,\d\d$")
NUMMER = re.compile(r"^\d{1,5}$")
NULL = Decimal("0")


@dataclass
class Aufbau:
    """Was eine Datei über ihre Form sagt -- ohne einen einzigen Wert aus Kopf oder Personalnummer nach außen."""
    lesbar: bool = True
    ascii: bool = True
    bom: bool = False
    crlf: int = 0
    nur_lf: int = 0
    nur_cr: int = 0
    letzte_mit_crlf: bool = True
    felder: dict = field(default_factory=lambda: defaultdict(int))  # Zahl der Felder -> Zeilen
    kopf_form: bool = False
    kopf: tuple = ()  # (Berater, Mandant, MM/JJJJ) -- nur zum Vergleichen, nie ausgegeben
    tageszeilen: int = 0
    monatszeilen: int = 0
    tag_ohne_null: bool = True
    stunden_form: bool = True
    rest_leer: bool = True
    lohnart_leer: int = 0
    nummer_form: bool = True
    nummern: list = field(default_factory=list)  # Reihenfolge der Personen, wie in der Datei (5 Stellen)
    fehler: list = field(default_factory=list)  # „Zeile 7: 10 statt 11 Felder“ -- nie der Inhalt
    zeilen: list = field(default_factory=list)  # (Nummer 5 Stellen, Tag|None, Kennzeichen, Lohnart, Stunden) der Satzzeilen


def aufbau_lesen(roh: bytes) -> Aufbau:
    a = Aufbau()
    if roh.startswith(b"\xef\xbb\xbf"):
        a.bom, roh = True, roh[3:]
    try:
        text = roh.decode("ascii")
    except UnicodeDecodeError:
        a.ascii = False
        text = roh.decode("utf-8", errors="replace")
    a.crlf = text.count("\r\n")
    ohne = text.replace("\r\n", "")
    a.nur_lf, a.nur_cr = ohne.count("\n"), ohne.count("\r")
    a.letzte_mit_crlf = text.endswith("\r\n")
    zeilen = re.split(r"\r\n|\n|\r", text)
    if zeilen and zeilen[-1] == "":
        zeilen.pop()
    if not zeilen:
        a.lesbar = False
        a.fehler.append("leer")
        return a
    k = KOPF.match(zeilen[0])
    a.kopf_form = bool(k)
    if k:
        a.kopf = (k.group(1), k.group(2), f"{k.group(3)}/{k.group(4)}")
    else:
        a.fehler.append("Zeile 1: Kopf nicht Berater;Mandant;MM/JJJJ")
    for nr, z in enumerate(zeilen[1:], start=2):
        f = z.split(";")
        a.felder[len(f)] += 1
        if len(f) != 11:
            a.fehler.append(f"Zeile {nr}: {len(f)} statt 11 Felder")
            continue
        if not NUMMER.match(f[0]):
            a.nummer_form = False
            a.fehler.append(f"Zeile {nr}: Personalnummer nicht 1–5 Ziffern")
            continue
        nummer = f[0].zfill(5)
        if len(f[0]) != 5:
            a.nummer_form = False
        if not a.nummern or a.nummern[-1] != nummer:
            a.nummern.append(nummer)
        if f[1] == "":
            a.monatszeilen += 1
            if f[2] or f[4] or any(f[i] for i in (5, 7, 8, 9, 10)) or not re.match(r"^\d{1,4}$", f[3]) or not STUNDEN.match(f[6]):
                a.fehler.append(f"Zeile {nr}: Monatszeile nicht Personalnummer;;;Lohnart;;;Stunden;;;;")
                a.stunden_form = a.stunden_form and bool(STUNDEN.match(f[6]))
                continue
            a.zeilen.append((nummer, None, "", f[3], Decimal(f[6].replace(",", "."))))
            continue
        a.tageszeilen += 1
        if any(f[5:]):
            a.rest_leer = False
            a.fehler.append(f"Zeile {nr}: Felder 6 bis 11 nicht leer")
        if not TAG.match(f[1]):
            a.tag_ohne_null = False
            a.fehler.append(f"Zeile {nr}: Tag nicht ohne führende Null")
            continue
        if not KENNZEICHEN.match(f[2]) or not LOHNART.match(f[3]):
            a.fehler.append(f"Zeile {nr}: Kennzeichen oder Lohnart nicht im Format")
            continue
        if not STUNDEN.match(f[4]):
            a.stunden_form = False
            a.fehler.append(f"Zeile {nr}: Stunden nicht mit Komma und zwei Stellen")
            continue
        if f[3] == "":
            a.lohnart_leer += 1
        a.zeilen.append((nummer, int(f[1]), f[2], f[3], Decimal(f[4].replace(",", "."))))
    return a


def nur(a: Aufbau, nummern: set[str] | None) -> list[tuple]:
    return [z for z in a.zeilen if nummern is None or z[0] in nummern]


def summen(zeilen: list[tuple]) -> dict:
    """(Kennzeichen, Lohnart, Art) -> [Zeilen, Stunden]; Art „Tag“ oder „Monat“."""
    s = defaultdict(lambda: [0, NULL])
    for _nummer, tag, kz, la, h in zeilen:
        schluessel = (kz, la, "Tag" if tag is not None else "Monat")
        s[schluessel][0] += 1
        s[schluessel][1] += h
    return s


def _h(wert: Decimal) -> str:
    return pruefe_lohndatei._h(wert)


def _ja(wert: bool) -> str:
    return "ja" if wert else "nein"


def _nummern_lesen(pfad: Path | None) -> set[str] | None:
    if pfad is None:
        return None
    nummern = {z.strip().zfill(5) for z in pfad.read_text(encoding="ascii").splitlines() if z.strip()}
    if not nummern or any(not re.fullmatch(r"\d{5}", n) for n in nummern):
        raise ValueError(f"{pfad.name}: je Zeile eine Personalnummer mit 1–5 Ziffern")
    return nummern


def _gefiltert(d: pruefe_lohndatei.Datei, nummern: set[str] | None) -> pruefe_lohndatei.Datei:
    if nummern is None:
        return d
    d.tage = defaultdict(dict, {k: v for k, v in d.tage.items() if k[0] in nummern})
    d.monatszeilen = defaultdict(Decimal, {k: v for k, v in d.monatszeilen.items() if k[0] in nummern})
    d.roh = {k: v for k, v in d.roh.items() if k in nummern}
    return d


def vergleich(erp_pfad: Path, t4_pfad: Path, *, personalnummern: set[str] | None = None, azubis: set[str] | None = None) -> tuple[list[str], int]:
    """Die Zeilen des Berichts und die Rückgabe (0, 1, 2) -- ohne Personalnummer, Berater, Mandant oder Inhalt einer Zeile."""
    raus: list[str] = ["Vergleich Lohndatei ERP gegen Time 4 (nur Zahlen und Feldnamen)"]
    try:
        e, t = aufbau_lesen(erp_pfad.read_bytes()), aufbau_lesen(t4_pfad.read_bytes())
    except OSError as exc:
        return raus + [f"Datei nicht lesbar ({type(exc).__name__})"], 2
    auswahl = sorted(personalnummern) if personalnummern is not None else None
    alle = sorted({z[0] for z in e.zeilen} | {z[0] for z in t.zeilen} | set(auswahl or []))
    personen = {n: i for i, n in enumerate(auswahl if auswahl is not None else alle, start=1)}
    raus.append("Auswahl: " + (f"{len(personen)} Person(en) aus der Datei der Personalnummern" if auswahl is not None else
                               f"alle Personen ({len(personen)})"))
    ez, tz = nur(e, personalnummern), nur(t, personalnummern)
    unterschied = False

    # 1 Aufbau
    def zeile(name, a, b, vergleichen=True):
        nonlocal unterschied
        if vergleichen and a != b:
            unterschied = True
        raus.append(f"  {name:<40} {a!s:<22} {b!s:<22}" + ("" if not vergleichen or a == b else "  <- abweichend"))

    raus += ["", "1 Aufbau", f"  {'':<40} {'ERP':<22} {'Time 4':<22}"]
    zeile("Kodierung", "ASCII" if e.ascii else "nicht ASCII", "ASCII" if t.ascii else "nicht ASCII")
    zeile("BOM", _ja(e.bom), _ja(t.bom))
    zeile("Zeilenende", "CRLF" if not (e.nur_lf or e.nur_cr) else f"gemischt (LF {e.nur_lf}, CR {e.nur_cr})",
          "CRLF" if not (t.nur_lf or t.nur_cr) else f"gemischt (LF {t.nur_lf}, CR {t.nur_cr})")
    zeile("CRLF auch nach der letzten Zeile", _ja(e.letzte_mit_crlf), _ja(t.letzte_mit_crlf))
    zeile("Trennzeichen", ";", ";")
    zeile("Felder je Zeile", ", ".join(str(n) for n in sorted(e.felder)) or "-", ", ".join(str(n) for n in sorted(t.felder)) or "-")
    zeile("Kopf Berater;Mandant;MM/JJJJ", _ja(e.kopf_form), _ja(t.kopf_form))
    if e.kopf and t.kopf:
        for name, i in (("Kopf Berater", 0), ("Kopf Mandant", 1)):
            gleich = e.kopf[i] == t.kopf[i]
            unterschied |= not gleich
            raus.append(f"  {name:<40} {'gleich' if gleich else 'ungleich':<45}" + ("" if gleich else "  <- abweichend"))
        zeile("Kopf Monat", e.kopf[2], t.kopf[2])
    zeile("Tageszeilen (Auswahl)", sum(1 for z in ez if z[1] is not None), sum(1 for z in tz if z[1] is not None))
    zeile("Monatszeilen (Auswahl)", sum(1 for z in ez if z[1] is None), sum(1 for z in tz if z[1] is None))
    if personalnummern is not None:
        zeile("Satzzeilen der ganzen Datei", e.tageszeilen + e.monatszeilen, t.tageszeilen + t.monatszeilen, vergleichen=False)
        zeile("Personen der ganzen Datei", len(set(e.nummern)), len(set(t.nummern)), vergleichen=False)
    zeile("Personen (Auswahl)", len({z[0] for z in ez}), len({z[0] for z in tz}))
    zeile("Personalnummer mit 5 Stellen", _ja(e.nummer_form), _ja(t.nummer_form))
    zeile("Personen aufsteigend, je am Stück", _ja(e.nummern == sorted(set(e.nummern))), _ja(t.nummern == sorted(set(t.nummern))))
    zeile("Tag ohne führende Null", _ja(e.tag_ohne_null), _ja(t.tag_ohne_null))
    zeile("Stunden mit Komma, zwei Stellen", _ja(e.stunden_form), _ja(t.stunden_form))
    zeile("Felder 6 bis 11 der Tageszeile leer", _ja(e.rest_leer), _ja(t.rest_leer))
    zeile("Tageszeilen ohne Lohnart (ganze Datei)", e.lohnart_leer, t.lohnart_leer, vergleichen=False)

    def paare(zs):
        menge = {(z[2], z[3], z[1] is None) for z in zs}
        return ", ".join(f"{kz or '-'}/{la or 'leer'}{' (Monat)' if monat else ''}"
                         for kz, la, monat in sorted(menge, key=lambda p: (p[2], p[0] != "1", p[0], p[1])))
    raus.append(f"  {'Paare Kennzeichen/Lohnart':<40} ERP:    {paare(ez) or '-'}")
    raus.append(f"  {'':<40} Time 4: {paare(tz) or '-'}")
    if {(z[2], z[3], z[1] is None) for z in ez} != {(z[2], z[3], z[1] is None) for z in tz}:
        unterschied = True
        raus.append(f"  {'':<40} <- abweichend")
    for name, a in (("ERP", e), ("Time 4", t)):
        if a.fehler:
            unterschied = True
            raus.append(f"  Formfehler {name}: {len(a.fehler)} -- " + "; ".join(a.fehler[:10]) + (" …" if len(a.fehler) > 10 else ""))

    # 2 Summen je Lohnart
    se, st = summen(ez), summen(tz)
    raus += ["", "2 Summen je Lohnart (Auswahl)",
             f"  {'Kennzeichen':<12}{'Lohnart':<9}{'Art':<7}{'ERP Zeilen':>11}{'Stunden':>11}{'Time 4 Zeilen':>15}{'Stunden':>11}{'Differenz':>11}"]
    for schluessel in sorted(set(se) | set(st), key=lambda s: (s[2] != "Tag", s[0] != "1", s[0], s[1])):
        a, b = se.get(schluessel, [0, NULL]), st.get(schluessel, [0, NULL])
        diff = a[1] - b[1]
        if a != b:
            unterschied = True
        raus.append(f"  {schluessel[0] or '-':<12}{schluessel[1] or 'leer':<9}{schluessel[2]:<7}{a[0]:>11}{_h(a[1]):>11}{b[0]:>15}{_h(b[1]):>11}"
                    f"{_h(diff):>11}" + ("" if a == b else "  <- abweichend"))
    raus.append(f"  {'zusammen':<28}{len(ez):>11}{_h(sum((z[4] for z in ez), NULL)):>11}{len(tz):>15}{_h(sum((z[4] for z in tz), NULL)):>11}")

    # 3 Je Person und Tag
    raus += ["", "3 Je Person und Tag (Prüfweg von scripts/pruefe_lohndatei.py)"]
    rueckgabe_form = 0
    try:
        de = _gefiltert(pruefe_lohndatei.lesen(erp_pfad, "ERP"), personalnummern)
        dt = _gefiltert(pruefe_lohndatei.lesen(t4_pfad, "Time 4"), personalnummern)
    except pruefe_lohndatei.Formfehler:
        raus.append("  fällt aus: eine Datei ist nicht so geformt, wie pruefe_lohndatei.py sie liest (siehe Formfehler oben)")
        rueckgabe_form = 2
    else:
        _kopf, befunde = pruefe_lohndatei.vergleichen(de, dt, azubis=azubis or set(), regeln=[(Decimal("6"), 30), (Decimal("9"), 45)])
        befunde = [b for b in befunde if not (b.tag is None and b.text.startswith("Kopf:"))]  # der Kopf steht oben, ohne Werte
        offen = 0
        for b in befunde:
            if b.tag is None and b.text.startswith("Nummer:"):
                text = "Personalnummer in beiden Dateien verschieden geschrieben" + (" (erklärt)" if b.erklaert else "")
            else:
                text = b.text
            wer = f"Person {personen[b.nummer]}" if b.nummer in personen else "-"
            wann = f"{b.tag:%d.%m.}" if b.tag else "Monat"
            offen += 0 if b.erklaert else 1
            raus.append(f"  {'erklärt   ' if b.erklaert else 'zu klären '} {wer}, {wann}: {text}")
        raus.append(f"  {len(befunde)} Abweichungen, davon {offen} zu klären." if befunde else "  Keine Abweichung je Person und Tag.")
        unterschied |= offen > 0

    rueckgabe = rueckgabe_form or (1 if unterschied else 0)
    raus += ["", "Ergebnis: " + ("gleich -- Aufbau, Summen je Lohnart und jeder Tag stimmen" if rueckgabe == 0 else
                                 "Teil 3 fiel aus (Formfehler)" if rueckgabe == 2 else "Unterschiede, siehe „<- abweichend“ und „zu klären“")]
    return _ohne_nummern(raus, e, t), rueckgabe


def _ohne_nummern(zeilen: list[str], *aufbauten: Aufbau) -> list[str]:
    """Sicherheitsnetz: eine Zeile, die doch eine Personalnummer der Dateien enthält, wird nicht ausgegeben (Kopfwerte stehen nie im Text --
    sie gehen nur in einen Vergleich gleich/ungleich). Gesucht wird die Form mit 5 Stellen: ohne führende Nullen wäre eine Nummer oft eine
    Lohnart oder eine Zahl der Tabelle."""
    nummern = {z[0] for a in aufbauten for z in a.zeilen}
    muster = re.compile(r"(?<!\d)(" + "|".join(sorted(map(re.escape, nummern), key=len, reverse=True)) + r")(?!\d)") if nummern else None
    return [z if muster is None or not muster.search(z) else "  (Zeile unterdrückt: sie enthielt eine Personalnummer)" for z in zeilen]


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Lohndatei des ERP gegen die Datei aus Time 4: Aufbau, Summen je Lohnart, je Person und Tag")
    parser.add_argument("erp", type=Path)
    parser.add_argument("time4", type=Path)
    parser.add_argument("--personalnummern-datei", type=Path, help="nur diese Personen (eine Nummer je Zeile)")
    parser.add_argument("--azubis-datei", type=Path, help="Personalnummern der Azubis (eine je Zeile)")
    parser.add_argument("--bericht", type=Path, help="die Ausgabe zusätzlich in diese Datei")
    args = parser.parse_args(argv)
    try:
        auswahl, azubis = _nummern_lesen(args.personalnummern_datei), _nummern_lesen(args.azubis_datei)
    except (OSError, ValueError) as exc:
        print(f"Aufruf: {exc if isinstance(exc, ValueError) else type(exc).__name__}")
        return 2
    zeilen, rueckgabe = vergleich(args.erp, args.time4, personalnummern=auswahl, azubis=azubis)
    print("\n".join(zeilen))
    if args.bericht:
        args.bericht.write_text("\n".join(zeilen) + "\n", encoding="utf-8")
    return rueckgabe


if __name__ == "__main__":
    sys.exit(main())
