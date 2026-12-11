"""Echtprobe: die Buchungen eines Monats aus Time 4 für eine Person über die normalen Wege des ERP buchen, die Lohndatei und den Stundenzettel
erzeugen und mit der Datei aus Time 4 vergleichen (seit 1.11.97, Echtprobe November 2026 für das Steuerbüro). Testwerkzeug, nicht ins
Produkt eingebunden; nur lokal, nie gegen den Server.

    .venv\\Scripts\\python.exe scripts\\echtprobe_time4.py --datev DATEI.txt --stundenzettel DATEI.xlsx --personalnummer-datei DATEI
                                                       [--blatt N] [--ausgabe ORDNER] [--erfundener-kopf]

Quellen (alle aus Time 4, nur lokal):
  --datev                 die Lohndatei aus Time 4 für den Monat (Monat aus dem Kopf; Urlaub U und Krankheit K der Person von dort)
  --stundenzettel         die Excel der Stundenzettel aus Time 4 (je Person ein Blatt: Wochentag, Datum, Beginn, Ende, Pause, Ist, Soll, Mehr,
                          dann die Kürzel); die Arbeitszeit der Person je Tag von dort
  --personalnummer-datei  eine Datei mit genau der Personalnummer der Person -- nie auf der Befehlszeile (Verlauf der Shell)
  --blatt                 das Blatt der Person; ohne: das eine Blatt, dessen Ist-Stunden zu jeder Zeile der Person in --datev passen

Ablauf:
  1  Berater- und Mandantennummer werden verdeckt im Terminal abgefragt (getpass: keine Anzeige, nicht im Verlauf). Das Werkzeug gibt sie nie
     aus und schreibt sie nirgends hin außer an den Endpunkt der Einstellungen und, vom ERP selbst, in den Kopf der Lohndatei.
  2  Eine Wegwerf-Instanz (SQLite, Ablage und Schlüssel in einem Temp-Ordner, Regel 16; Hilfen aus scripts/cdp_klicktest.py), angelegt wird
     darin direkt nur das Admin-Konto mit seiner Sitzung (wie in jedem Klicktest). Alles andere über HTTP mit Anmeldung, durch die
     Anmeldeschranke, dieselben Endpunkte wie die Seiten: Mitarbeiter (erfundener Name), Lohnstammdaten (Personalnummer, Umfang „alles“),
     Kunde und Schnellauftrag (neutral), je Tag mit Arbeitszeit ein Nachtrag mit Von und Bis (die Pause rechnet das ERP nach Lesart A, die
     feste Pause von Time 4 wird nicht gebucht), je Tag mit U oder K eine Abwesenheit (beantragt und genehmigt), Berater und Mandant,
     Abschluss des Monats, „Lohndatei erzeugen“, Herunterladen, Stundenzettel als PDF.
  3  Ablage in --ausgabe (Vorgabe: der Ordner von --datev): PROBE_<Name der Lohndatei im ERP>, PROBE_<Name des Stundenzettels im ERP>,
     PROBE_Summen_je_Lohnart_<JJJJ-MM>.txt (der Vergleich aus scripts/lohnarten_vergleich.py, nur für diese Person). Liegt eine Datei schon
     da, bricht das Werkzeug vor dem Start ab.
  4  Die Instanz wird über ihre PID beendet (Regel 12), der Temp-Ordner gelöscht.

Nicht übernommen und genannt (nur Zahl und Kürzel): andere Kennzeichen als 1, U, K, F in --datev (F kennt das ERP selbst), Monatszeilen,
Kürzel-Spalten der Excel mit Werten, Tage, deren Ist nicht Ende − Beginn − Pause ist (Lücke zwischen Buchungen: als eine Buchung gebucht).

--erfundener-kopf (nur für Tests): Berater 1234567, Mandant 12345 statt der Abfrage; die Dateien heißen dann PROBE_TEST_….

Die Ausgabe nennt nie die Personalnummer, nie Berater oder Mandant, nie einen Namen. Rückgabe: die des Vergleichs (0 gleich, 1 Unterschiede,
2 Formfehler), 3 Abbruch vor dem Vergleich.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from datetime import time as uhrzeit
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import cdp_klicktest  # noqa: E402  (Wegwerf-Umgebung, Ports, Beenden über die PID)
import lohnarten_vergleich  # noqa: E402

WOCHENTAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
ABWESENHEIT = {"U": "urlaub", "K": "krankheit"}  # Kennzeichen in der Datei aus Time 4 -> Kategorie im ERP
ERFUNDEN = ("1234567", "12345")  # --erfundener-kopf: erfundene Berater- und Mandantennummer, nur für Tests
PRAEFIX, PRAEFIX_TEST = "PROBE_", "PROBE_TEST_"
VIERTEL = Decimal("0.25")


class Abbruch(Exception):
    """Ein Schritt ging nicht -- die Meldung ist schon ohne Personalnummer, Berater und Mandant."""


# --- Quellen aus Time 4 --------------------------------------------------------------------------------------------------------------------

@dataclass
class Tag:
    datum: date
    beginn: uhrzeit | None
    ende: uhrzeit | None
    pause: Decimal
    ist: Decimal
    kuerzel: dict = field(default_factory=dict)  # Kürzel -> Wert (nur Spalten mit Wert)


@dataclass
class Quelle:
    erster: date
    zeilen: dict  # Tag (int) -> {Kennzeichen: Stunden} der Person aus der Datei aus Time 4
    monatszeilen: int
    blatt: int
    tage: dict  # date -> Tag


def _dezimal(wert) -> Decimal:
    if wert in (None, ""):
        return Decimal("0")
    return Decimal(str(round(float(wert), 4))) if isinstance(wert, float) else Decimal(str(wert).replace(",", "."))


def _uhr(wert) -> uhrzeit | None:
    if wert in (None, ""):
        return None
    if isinstance(wert, datetime):
        return wert.time()
    if isinstance(wert, uhrzeit):
        return wert
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", str(wert).strip())
    if not m:
        raise Abbruch("Excel: eine Uhrzeit ist nicht im Format HH:MM")
    return uhrzeit(int(m.group(1)), int(m.group(2)))


def _datum(wert, erster: date) -> date | None:
    if isinstance(wert, datetime):
        return wert.date()
    if isinstance(wert, date):
        return wert
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})?", str(wert or "").strip())
    if not m:
        return None
    return date(erster.year, int(m.group(2)), int(m.group(1)))


def datev_lesen(pfad: Path, pnr: str) -> tuple[date, dict, int]:
    """Monat aus dem Kopf (Berater und Mandant werden nicht gelesen), dazu je Tag die Kennzeichen der Person und die Zahl ihrer Monatszeilen."""
    text = pfad.read_bytes().decode("ascii")
    zeilen = text.split("\r\n")
    m = re.fullmatch(r"\d+;\d+;(0[1-9]|1[0-2])/(\d{4})", zeilen[0])
    if not m:
        raise Abbruch("Datei aus Time 4: Kopf nicht Berater;Mandant;MM/JJJJ")
    erster = date(int(m.group(2)), int(m.group(1)), 1)
    je_tag: dict[int, dict[str, Decimal]] = {}
    monat = 0
    for z in zeilen[1:]:
        f = z.split(";")
        if len(f) != 11 or f[0].zfill(5) != pnr:
            continue
        if f[1] == "":
            monat += 1
            continue
        je_tag.setdefault(int(f[1]), {})
        je_tag[int(f[1])][f[2]] = je_tag[int(f[1])].get(f[2], Decimal("0")) + Decimal(f[4].replace(",", "."))
    if not je_tag and not monat:
        raise Abbruch("Datei aus Time 4: keine Zeile mit der Personalnummer aus der Datei")
    return erster, je_tag, monat


def blaetter_lesen(pfad: Path, erster: date) -> list[dict]:
    """Je Blatt der Excel die Tage {date: Tag}; die Spalten über die Kopfzeile (Beginn, Ende, Pause, dann Ist, Soll, Mehr, dann die Kürzel)."""
    import openpyxl

    wb = openpyxl.load_workbook(pfad, read_only=True, data_only=True)
    ergebnis = []
    for ws in wb.worksheets:
        zeilen = list(ws.iter_rows(values_only=True))
        kopf = next((r for r in zeilen if r and "Beginn" in r and "Ende" in r and "Pause" in r), None)
        tage: dict[date, Tag] = {}
        if kopf is not None:
            i_beginn, i_ende, i_pause = kopf.index("Beginn"), kopf.index("Ende"), kopf.index("Pause")
            i_ist = i_pause + 1
            kuerzel = {i: str(k).strip() for i, k in enumerate(kopf) if i > i_pause + 3 and k and re.fullmatch(r"[A-Z]{1,4}(-[A-Z])?", str(k).strip())}
            for r in zeilen:
                if not r or len(r) <= i_ist or r[i_beginn - 2] not in WOCHENTAGE:
                    continue
                d = _datum(r[i_beginn - 1], erster)
                if d is None or (d.year, d.month) != (erster.year, erster.month):
                    continue
                beginn, ende = _uhr(r[i_beginn]), _uhr(r[i_ende])
                if beginn == ende:
                    beginn = ende = None  # 00:00–00:00: keine Arbeitszeit
                tage[d] = Tag(d, beginn, ende, _dezimal(r[i_pause]), _dezimal(r[i_ist]),
                              {k: r[i] for i, k in kuerzel.items() if i < len(r) and r[i] not in (None, "", 0)})
        ergebnis.append(tage)
    return ergebnis


def _viertel(wert: Decimal) -> Decimal:
    return (wert / VIERTEL).quantize(Decimal("1"), ROUND_HALF_UP) * VIERTEL


def passt(tage: dict, erster: date, je_tag: dict) -> int:
    """Wie viele Zeilen der Person (1, U, K, F) das Ist des Blatts trifft -- Arbeit auf 0,25 h gerundet."""
    treffer = 0
    for tag_nr, kz in je_tag.items():
        t = tage.get(erster.replace(day=tag_nr))
        wert = next((kz[k] for k in ("1", "U", "K", "F") if k in kz), None)
        if t is not None and wert is not None and (t.ist == wert or _viertel(t.ist) == wert):
            treffer += 1
    return treffer


def quelle_lesen(datev: Path, xlsx: Path, pnr: str, blatt: int | None) -> Quelle:
    erster, je_tag, monat = datev_lesen(datev, pnr)
    blaetter = blaetter_lesen(xlsx, erster)
    soll = len(je_tag)
    if blatt is None:
        voll = [i for i, tage in enumerate(blaetter, start=1) if tage and passt(tage, erster, je_tag) == soll]
        if len(voll) != 1:
            raise Abbruch(f"Excel: {len(voll)} Blätter passen zu allen {soll} Tagen der Person -- bitte --blatt angeben")
        blatt = voll[0]
    if not 1 <= blatt <= len(blaetter):
        raise Abbruch(f"Excel: Blatt {blatt} gibt es nicht ({len(blaetter)} Blätter)")
    tage = blaetter[blatt - 1]
    if passt(tage, erster, je_tag) != soll:
        print(f"Hinweis: Blatt {blatt} trifft {passt(tage, erster, je_tag)} von {soll} Tagen der Person in der Datei aus Time 4.", flush=True)
    return Quelle(erster, je_tag, monat, blatt, tage)


@dataclass
class Plan:
    buchungen: list  # (date, von, bis)
    abwesenheiten: list  # (date, Kategorie)
    nicht: list  # Texte ohne Werte der Person außer Tag, Kürzel und Zahl


def planen(q: Quelle) -> Plan:
    p = Plan([], [], [])
    luecken, kuerzel_tage = [], {}
    for d, t in sorted(q.tage.items()):
        if t.beginn is not None and t.ende is not None:
            p.buchungen.append((d, t.beginn, t.ende))
            dauer = Decimal((datetime.combine(d, t.ende) - datetime.combine(d, t.beginn)).seconds) / 3600
            if (dauer - t.pause).quantize(Decimal("0.01")) != t.ist.quantize(Decimal("0.01")):
                luecken.append(d)
        for k in t.kuerzel:
            kuerzel_tage[k] = kuerzel_tage.get(k, 0) + 1
    andere = {}
    for tag_nr, kz in sorted(q.zeilen.items()):
        for k in kz:
            if k in ABWESENHEIT:
                p.abwesenheiten.append((q.erster.replace(day=tag_nr), ABWESENHEIT[k]))
            elif k not in ("1", "F"):
                andere[k] = andere.get(k, 0) + 1
    if luecken:
        p.nicht.append(f"{len(luecken)} Tag(e), deren Ist nicht Ende − Beginn − Pause ist (Lücke zwischen Buchungen), als eine Buchung von Beginn bis "
                       f"Ende gebucht: " + ", ".join(f"{d:%d.%m.}" for d in luecken))
    for k, n in sorted(kuerzel_tage.items()):
        p.nicht.append(f"Kürzel {k} der Excel an {n} Tag(en) -- im ERP ohne Entsprechung, nicht gebucht")
    for k, n in sorted(andere.items()):
        p.nicht.append(f"Kennzeichen {k} der Datei aus Time 4 an {n} Tag(en) -- nicht gebucht")
    if q.monatszeilen:
        p.nicht.append(f"{q.monatszeilen} Monatszeile(n) der Datei aus Time 4 -- nicht gebucht")
    return p


# --- die Wegwerf-Instanz -------------------------------------------------------------------------------------------------------------------

def befuellen(db, k):
    """Im Kindprozess (cdp_klicktest._befuellen_im_kindprozess): nur das Admin-Konto und seine Sitzung -- alles andere geht über HTTP."""
    from app.models import AppUser

    konto = AppUser(username="echtprobe", display_name="Echtprobe", role="admin", password_hash=k.passwort(secrets.token_urlsafe(24)))
    db.add(konto)
    db.flush()
    return {"cookie": k.cookies(konto)}


class Instanz:
    """Anfragen an die Wegwerf-Instanz wie eine Seite des ERP: Cookie der Sitzung, Origin der Instanz (Regel 33)."""

    def __init__(self, basis: str, cookie: dict, geheim: list[str]):
        self.basis, self.cookie, self.geheim = basis, "; ".join(f"{n}={w}" for n, w in cookie.items()), geheim

    def maskieren(self, text: str) -> str:
        for wert in sorted({g for g in self.geheim if g}, key=len, reverse=True):
            text = re.sub(rf"(?<!\d){re.escape(wert)}(?!\d)", "<…>", text)
        return text

    def anfrage(self, methode: str, pfad: str, daten=None, *, was: str, erwartet=(200, 201), geheim: bool = False):
        kopf = {"Cookie": self.cookie, "Origin": self.basis, "Accept": "application/json"}
        body = None
        if daten is not None:
            body = json.dumps(daten, default=str).encode("utf-8")
            kopf["Content-Type"] = "application/json"
        req = urllib.request.Request(self.basis + pfad, data=body, method=methode, headers=kopf)
        try:
            with urllib.request.urlopen(req, timeout=120) as antwort:
                status, inhalt, kopfzeilen = antwort.status, antwort.read(), antwort.headers
        except urllib.error.HTTPError as exc:
            status, inhalt, kopfzeilen = exc.code, exc.read(), exc.headers
        if status not in erwartet:
            raise Abbruch(f"{was}: HTTP {status}" + self._grund(inhalt, geheim))
        return inhalt, kopfzeilen

    def json(self, *a, **k):
        inhalt, _ = self.anfrage(*a, **k)
        return json.loads(inhalt.decode("utf-8") or "null")

    def _grund(self, inhalt: bytes, geheim: bool) -> str:
        """Der Grund der Ablehnung ohne Eingabewerte: bei 422 nur Feld und Meldung (nie „input“), bei einer Liste nur ihre Texte."""
        try:
            d = json.loads(inhalt.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return ""
        teile = []
        detail = d.get("detail") if isinstance(d, dict) else None
        if isinstance(detail, str) and not geheim:
            teile.append(detail)
        elif isinstance(detail, list):
            teile += [f"{'.'.join(str(x) for x in e.get('loc', [])[1:])} {e.get('msg', '')}".strip() for e in detail if isinstance(e, dict)]
        if isinstance(d, dict) and isinstance(d.get("liste"), list) and not geheim:
            teile += [str(e.get("text", "")) for e in d["liste"] if isinstance(e, dict) and e.get("text")]
        return (" -- " + self.maskieren("; ".join(teile))) if teile else ""


def instanz_starten(ordner: Path):
    """(Server-Prozess, Basis-URL, Cookie) -- Umgebung wie die Klicktests (cdp_klicktest._isolierte_umgebung), ohne Chrome."""
    for sub in ("data",):
        (ordner / sub).mkdir(parents=True, exist_ok=True)
    (ordner / cdp_klicktest.MARKER).write_text("Wegwerf-Instanz der Echtprobe, darf gelöscht werden.\n", encoding="utf-8")
    env = cdp_klicktest._isolierte_umgebung(ordner)
    seed = ordner / "seed.json"
    kind = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--nur-befuellen", str(seed)], env=env, cwd=ROOT,
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=300)
    if kind.returncode != 0 or not seed.exists():
        raise Abbruch("Wegwerf-Instanz: Befüllen fehlgeschlagen" + _ende(kind.stderr.decode("utf-8", errors="replace")))
    cookie = json.loads(seed.read_text(encoding="utf-8"))["cookie"]

    def starten(port: int, kennung: str):
        env[cdp_klicktest.INSTANZ_ENV] = kennung
        with open(ordner / "server.out.log", "ab") as out, open(ordner / "server.err.log", "ab") as err:
            return subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port),
                                     "--log-level", "warning"], env=env, cwd=ROOT, stdout=out, stderr=err)

    gestartet = cdp_klicktest._mit_eigenem_port(
        starten, lambda proc, port, kennung: cdp_klicktest._eigene_instanz_bereit(proc, f"http://127.0.0.1:{port}/health", kennung, 60),
        erster_port=cdp_klicktest._freier_port(), fest=False, name="Wegwerf-Instanz")
    if gestartet is None:
        raise Abbruch("Wegwerf-Instanz antwortet nicht")
    proc, port = gestartet
    return proc, f"http://127.0.0.1:{port}", cookie


def _ende(text: str, zeilen: int = 12) -> str:
    """Die letzten Zeilen einer Fehlerausgabe zur Diagnose (in der Wegwerf-Instanz stehen vor dem Speichern von Berater und Mandant nur
    erfundene Daten; die Meldung geht vor der Ausgabe noch durch maskieren())."""
    rest = [z for z in text.strip().splitlines() if z.strip()][-zeilen:]
    return ("\n    " + "\n    ".join(rest)) if rest else ""


def _ordner_loeschen(ordner: Path) -> bool:
    for _ in range(20):
        shutil.rmtree(ordner, ignore_errors=True)
        if not ordner.exists():
            return True
        time.sleep(0.5)
    return False


def _dateiname(kopfzeilen) -> str:
    m = re.search(r'filename="([^"]+)"', kopfzeilen.get("Content-Disposition", ""))
    if not m:
        raise Abbruch("Antwort ohne Dateinamen")
    return Path(m.group(1)).name


def durchfuehren(i: Instanz, q: Quelle, p: Plan, pnr: str, berater: str, mandant: str) -> tuple[bytes, str, bytes, str]:
    """Die Schritte über HTTP; (Lohndatei, ihr Name, Stundenzettel, sein Name)."""
    letzter = (q.erster.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    m = i.json("POST", "/api/employees", {"first_name": "Echtprobe", "last_name": "Mitarbeiter", "employee_group": "gewerblich",
                                          "compensation_type": "hourly", "hourly_wage": "1.00"}, was="Mitarbeiter anlegen")
    i.json("PUT", f"/api/time-backoffice/payroll-employees/{m['id']}", {"datev_personnel_number": pnr, "export_umfang": "alles", "azubi": False},
           was="Lohnstammdaten")
    kunde = i.json("POST", "/api/customers", {"last_name": "Echtprobe", "is_consumer": False}, was="Kunde anlegen")
    auftrag = i.json("POST", "/api/quick-service-orders", {"customer_id": kunde["id"], "order_type": "reparatur", "title": "Echtprobe Time 4"},
                     was="Auftrag anlegen")
    print("Mitarbeiter, Lohnstammdaten, Kunde und Auftrag angelegt.", flush=True)
    for d, von, bis in p.buchungen:
        i.json("POST", "/api/time-entries", {"employee_id": m["id"], "order_id": auftrag["order_id"], "work_date": d.isoformat(),
                                             "entry_type": "site", "von": von.strftime("%H:%M"), "bis": bis.strftime("%H:%M"),
                                             "break_minutes": 0}, was=f"Nachtrag {d:%d.%m.}")
    print(f"{len(p.buchungen)} Nachträge mit Von und Bis gebucht.", flush=True)
    for d, kategorie in p.abwesenheiten:
        antrag = i.json("POST", "/api/absence-requests", {"employee_id": m["id"], "absence_category": kategorie, "start_date": d.isoformat(),
                                                         "end_date": d.isoformat()}, was=f"Abwesenheit {d:%d.%m.}")
        if antrag.get("status") != "approved":
            i.json("POST", f"/api/absence-requests/{antrag['id']}/review", {"decision": "approved"}, was=f"Abwesenheit {d:%d.%m.} genehmigen")
    print(f"{len(p.abwesenheiten)} Abwesenheit(en) eingetragen und genehmigt.", flush=True)
    i.anfrage("PUT", "/api/time-backoffice/datev-nummern", {"beraternummer": berater, "mandantennummer": mandant},
              was="Berater- und Mandantennummer", geheim=True)
    print("Berater- und Mandantennummer gespeichert (nicht angezeigt).", flush=True)
    i.json("PUT", "/api/time-backoffice/lock", {"locked_until": letzter.isoformat()}, was=f"Abschluss bis {letzter:%d.%m.%Y}")
    print(f"Abgeschlossen bis {letzter:%d.%m.%Y}.", flush=True)
    abgelegt = i.json("POST", "/api/time-backoffice/lohndateien", {"monat": f"{q.erster:%Y-%m}"}, was="Lohndatei erzeugen")
    lohndatei, kopf = i.anfrage("GET", f"/api/time-backoffice/lohndateien/{abgelegt['id']}/datei", was="Lohndatei herunterladen")
    name = _dateiname(kopf)
    stundenzettel, kopf = i.anfrage("GET", f"/api/time-backoffice/timesheet.pdf?start_date={q.erster.isoformat()}&end_date={letzter.isoformat()}"
                                           f"&employee_id={m['id']}", was="Stundenzettel")
    print("Lohndatei erzeugt und heruntergeladen, Stundenzettel erzeugt.", flush=True)
    return lohndatei, name, stundenzettel, _dateiname(kopf)


# --- Einstieg ------------------------------------------------------------------------------------------------------------------------------

def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Echtprobe: Buchungen aus Time 4 über die Wege des ERP, Lohndatei und Vergleich")
    parser.add_argument("--datev", type=Path)
    parser.add_argument("--stundenzettel", type=Path)
    parser.add_argument("--personalnummer-datei", type=Path)
    parser.add_argument("--blatt", type=int)
    parser.add_argument("--ausgabe", type=Path)
    parser.add_argument("--erfundener-kopf", action="store_true", help="nur für Tests: erfundene Berater- und Mandantennummer")
    parser.add_argument("--nur-befuellen", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.nur_befuellen:
        cdp_klicktest._befuellen_im_kindprozess(befuellen, args.nur_befuellen)
        return 0
    if not (args.datev and args.stundenzettel and args.personalnummer_datei):
        parser.error("--datev, --stundenzettel und --personalnummer-datei sind Pflicht")
    pnr = args.personalnummer_datei.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"\d{5}", pnr):
        print("Abbruch: die Datei der Personalnummer enthält nicht genau eine Nummer mit 5 Ziffern.")
        return 3
    geheim = [pnr, pnr.lstrip("0")]
    try:
        q = quelle_lesen(args.datev, args.stundenzettel, pnr, args.blatt)
        p = planen(q)
    except Abbruch as exc:
        print(f"Abbruch: {exc}")
        return 3
    ausgabe = args.ausgabe or args.datev.parent
    praefix = PRAEFIX_TEST if args.erfundener_kopf else PRAEFIX
    vorhanden = sorted(x.name for x in ausgabe.glob(f"{praefix}*") if x.name.startswith(praefix) and f"{q.erster:%Y-%m}" in x.name
                       and not (praefix == PRAEFIX and x.name.startswith(PRAEFIX_TEST)))
    if vorhanden:
        print(f"Abbruch: in {ausgabe} liegen schon Dateien der Probe für {q.erster:%m/%Y} ({len(vorhanden)}) -- erst wegräumen.")
        return 3
    print(f"Echtprobe {q.erster:%m/%Y}: Blatt {q.blatt} der Excel, {len(p.buchungen)} Tage mit Arbeitszeit, "
          f"{len(p.abwesenheiten)} Abwesenheit(en) aus der Datei aus Time 4.", flush=True)
    for text in p.nicht:
        print(f"Nicht übernommen: {text}", flush=True)
    if args.erfundener_kopf:
        berater, mandant = ERFUNDEN
    else:
        berater = getpass.getpass("Beraternummer (wird nicht angezeigt): ").strip()
        mandant = getpass.getpass("Mandantennummer (wird nicht angezeigt): ").strip()
    geheim += [berater, mandant]

    ordner = Path(tempfile.mkdtemp(prefix="erp-echtprobe-"))
    proc = None
    try:
        proc, basis, cookie = instanz_starten(ordner)
        print("Wegwerf-Instanz läuft.", flush=True)
        i = Instanz(basis, cookie, geheim)
        lohndatei, name, stundenzettel, pdf_name = durchfuehren(i, q, p, pnr, berater, mandant)
    except Abbruch as exc:
        log = ordner / "server.err.log"
        server = _ende(log.read_text(encoding="utf-8", errors="replace")) if log.exists() else ""
        print(f"Abbruch: {Instanz('', {}, geheim).maskieren(str(exc))}" + (f"\n  Server:{Instanz('', {}, geheim).maskieren(server)}" if server else ""))
        return 3
    finally:
        if proc is not None:
            cdp_klicktest.beenden(proc.pid)
        print("Wegwerf-Instanz beendet und gelöscht." if _ordner_loeschen(ordner) else
              f"ACHTUNG: der Temp-Ordner der Wegwerf-Instanz ließ sich nicht ganz löschen -- bitte von Hand: {ordner}", flush=True)
    ziel_lohndatei = ausgabe / f"{praefix}{name}"
    ziel_pdf = ausgabe / f"{praefix}{pdf_name}"
    ziel_summen = ausgabe / f"{praefix}Summen_je_Lohnart_{q.erster:%Y-%m}.txt"
    ziel_lohndatei.write_bytes(lohndatei)
    ziel_pdf.write_bytes(stundenzettel)
    zeilen, rueckgabe = lohnarten_vergleich.vergleich(ziel_lohndatei, args.datev, personalnummern={pnr})
    ziel_summen.write_text("\n".join(zeilen) + "\n", encoding="utf-8")
    print("\n".join(zeilen))
    print(f"\nAbgelegt in {ausgabe}: {ziel_lohndatei.name}, {ziel_pdf.name}, {ziel_summen.name}")
    return rueckgabe


if __name__ == "__main__":
    sys.exit(main())
