"""Version 1.11.98 (Befund „Passwort der Datenbank wechseln“, Festlegungen DB-1 bis DB-9 bestätigt am 11.12.2026): scripts/server/db_passwort.py, die Hilfe
für die Server-Schritte. Alle Passwörter hier sind erfunden.

    nie ein Passwort   keine Ausgabe -- auch kein Abbruch, kein unerwarteter Fehler -- enthält ein Passwort (roh, wie in der Adresse, wie in .pgpass)
                       oder einen Prüfwert; „sql“ und „zurueck“ geben den Prüfwert nur in eine Pipe, nie das Passwort
    Terminal           „sql“ und „zurueck“ brechen ab, wenn die Ausgabe ein Terminal ist -- bevor sie eine Datei lesen
    eine Zeile         „env“ ändert nur die Zeile DATABASE_URL, „pgpass“ nur die Zeilen der Rolle; alles andere Byte für Byte gleich (LF und CRLF,
                       Anführung, export, prozentkodiert, maskierter Doppelpunkt)
    Abbruch            jeder Abbruchfall mit Rückgabe 1 und ohne geschriebene Datei; vorhandene Zieldatei bleibt unverändert
    Prüfwert           SCRAM-SHA-256 nach RFC 7677 (Testwerte der RFC), 4096 Runden, 16 Byte Salz je Aufruf neu
    Sitzung            vor dem ALTER ROLE log_statement none, log_min_error_statement panic, log_min_duration_statement -1
    Dateien            jede neue Datei mit O_EXCL und 600, umask 077
    verbinden          mit einer Attrappe von psycopg: neues gilt und altes abgelehnt = 0, sonst 1; eine Fehlermeldung mit Passwort wird maskiert
    python3 -I         als Kindprozess aus einem anderen Ordner, auf Modulebene nur Standardbibliothek
"""

import ast
import base64
import hashlib
import hmac
import importlib.util
import io
import os
import re
import subprocess
import sys
import types
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKRIPT = ROOT / "scripts" / "server" / "db_passwort.py"


def _modul():
    spec = importlib.util.spec_from_file_location("db_passwort", SKRIPT)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


dp = _modul()

ALT = "Alt:Pw\\mit@Zeichen%und#Raute"            # erfunden; Doppelpunkt, Backslash, @, % und # -- alle drei Schreibweisen verschieden
ALT_URL = urllib.parse.quote(ALT, safe="")
ALT_PGPASS = ALT.replace("\\", "\\\\").replace(":", "\\:")
NEU = "0123456789abcdef0123456789abcdef01234567"   # erfunden, Form wie „neu“
ANDERES = "fremdes-pw-der-dkportal-zeile"          # erfunden; steht in einer Zeile, die nicht geändert werden darf
# erfundener alter Prüfwert (wie aus pg_authid)
ALT_PRUEFWERT = dp.pruefwert(ALT.replace("\\", "x"), salz=b"erfundenes-salz!")
GEHEIM = [ALT, ALT_URL, ALT_PGPASS, NEU, ANDERES, *re.split(r"[$:]", ALT_PRUEFWERT)[2:]]


def _env(zeilenende="\n", anfuehrung='"', export=True, url=None):
    url = url or f"postgresql+psycopg://erp:{ALT_URL}@localhost:5432/dachkonzepte"
    zeilen = ["# Einstellungen des ERP (erfunden)", "ERP_ENV=production",
              f"{'export ' if export else ''}DATABASE_URL={anfuehrung}{url}{anfuehrung}",
              "ERP_SECRET_KEY=erfunden-nicht-echt", "DK_ANDERE=postgresql://andere@localhost/x", ""]
    return zeilenende.join(zeilen).encode("utf-8")


def _pgpass(zeilenende="\n"):
    zeilen = ["# erfunden", f"localhost:5432:dachkonzepte:erp:{ALT_PGPASS}", f"127.0.0.1:5432:*:erp:{ALT_PGPASS}",
              f"localhost:5432:spielwiese:dkportal:{ANDERES}", "", "kaputt:zeile", f"h\\:x:5432:db:erp2:{ANDERES}", ""]
    return zeilenende.join(zeilen).encode("utf-8")


@pytest.fixture(autouse=True)
def _umask_zurueck():
    """main() setzt umask 077 -- für den Testprozess danach wieder die alte."""
    alt = os.umask(0o022)
    os.umask(alt)
    yield
    os.umask(alt)


@pytest.fixture
def welt(tmp_path):
    (tmp_path / "env").write_bytes(_env())
    (tmp_path / "pgpass").write_bytes(_pgpass())
    (tmp_path / "erp.neu").write_bytes((NEU + "\n").encode("ascii"))
    (tmp_path / "alt.pruefwert").write_bytes((ALT_PRUEFWERT + "\n").encode("ascii"))
    return tmp_path


def lauf(capsys, *args):
    rc = dp.main([str(a) for a in args])
    aus = capsys.readouterr()
    return rc, aus.out + aus.err


def kind(*args, cwd=None):
    # -X utf8: am Server ist die Ausgabe UTF-8 (Locale C.UTF-8); unter Windows wäre die Pipe sonst cp1252 (-I lässt PYTHONIOENCODING weg)
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(SKRIPT), *map(str, args)], capture_output=True, cwd=cwd, timeout=60)
    return r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8")


def ohne_geheimnis(text, *ausser):
    for g in GEHEIM:
        if g in ausser:
            continue
        assert g not in text, "ein Geheimnis steht in der Ausgabe"


# --- pruefen, neu, alt -------------------------------------------------------------------------------------------------------------------------------

def test_pruefen_nennt_felder_ohne_passwort(welt, capsys):
    rc, aus = lauf(capsys, "pruefen", welt / "env", welt / "pgpass")
    assert rc == 0
    assert "DATABASE_URL in Zeile 3 (export DATABASE_URL, Anführung \"): Benutzer erp, Rechner localhost, Port 5432, Datenbank dachkonzepte" in aus
    assert "Passwort in DATABASE_URL: ja" in aus and "dasselbe Passwort in anderen Zeilen: 0" in aus
    assert "Variablen PG…: keine; weitere Zeilen mit „postgresql“: 1" in aus
    assert "Zeile 2: Felder 1-4 localhost:5432:dachkonzepte:erp" in aus and "Zeile 3: Felder 1-4 127.0.0.1:5432:*:erp" in aus
    assert "Zeile 1: leer oder Kommentar" in aus and "Zeile 6: UNLESBAR (weniger als 5 Felder)" in aus
    assert "Zeile 7: Felder 1-4 h:x:5432:db:erp2" in aus          # maskierter Doppelpunkt entkodiert
    ohne_geheimnis(aus)


def test_pruefen_ohne_passwort_in_der_adresse(welt, capsys):
    (welt / "env").write_bytes(_env(url="postgresql+psycopg://erp@localhost/dachkonzepte"))
    rc, aus = lauf(capsys, "pruefen", welt / "env")
    assert rc == 0 and "Passwort in DATABASE_URL: nein" in aus and "Port (Vorgabe 5432)" in aus


def test_neu_40_zeichen_nie_angezeigt(welt, capsys):
    rc, aus = lauf(capsys, "neu", welt / "a")
    rc2, aus2 = lauf(capsys, "neu", welt / "b")
    a, b = (welt / "a").read_bytes(), (welt / "b").read_bytes()
    assert rc == rc2 == 0 and re.fullmatch(rb"[0-9a-f]{40}\n", a) and a != b
    assert a.strip().decode() not in aus and b.strip().decode() not in aus2
    assert "40 Zeichen 0-9a-f" in aus


def test_alt_drei_schreibweisen(welt, capsys):
    rc, aus = lauf(capsys, "alt", welt / "env", welt / "erp.alt")
    assert rc == 0 and "3 Suchmuster" in aus and "kürzer als 10" not in aus
    assert (welt / "erp.alt").read_text(encoding="utf-8").splitlines() == [ALT, ALT_URL, ALT_PGPASS]
    ohne_geheimnis(aus)


def test_alt_kurzes_passwort_mit_hinweis(welt, capsys):
    (welt / "env").write_bytes(_env(url="postgresql+psycopg://erp:q7x@localhost/dachkonzepte"))
    rc, aus = lauf(capsys, "alt", welt / "env", welt / "erp.alt")
    assert rc == 0 and "1 Suchmuster -- kürzer als 10 Zeichen" in aus and "q7x" not in aus


# --- env und pgpass: nur die eine Zeile bzw. die Zeilen der Rolle --------------------------------------------------------------------------------------

@pytest.mark.parametrize("zeilenende", ["\n", "\r\n"])
@pytest.mark.parametrize("anfuehrung,export", [('"', True), ("'", False), ("", False), ("", True)])
def test_env_aendert_nur_die_eine_zeile(welt, capsys, zeilenende, anfuehrung, export):
    alt = _env(zeilenende, anfuehrung, export)
    (welt / "env").write_bytes(alt)
    rc, aus = lauf(capsys, "env", welt / "env", "erp", welt / "erp.neu", welt / "env.neu")
    assert rc == 0, aus
    neu = (welt / "env.neu").read_bytes()
    a, n = alt.splitlines(keepends=True), neu.splitlines(keepends=True)
    assert len(a) == len(n) and [k for k in range(len(a)) if a[k] != n[k]] == [2]
    assert n[2] == (f"{'export ' if export else ''}DATABASE_URL={anfuehrung}postgresql+psycopg://erp:{NEU}@localhost:5432/dachkonzepte"
                    f"{anfuehrung}{zeilenende}").encode()
    assert (welt / "env").read_bytes() == alt
    assert "Zeile 3 geändert (Benutzer erp, Rechner localhost, Port 5432, Datenbank dachkonzepte), übrige 4 Zeilen gleich" in aus
    ohne_geheimnis(aus)


def test_env_kodiert_das_neue_passwort(welt, capsys):
    (welt / "erp.neu").write_text("Neu:Pw/mit?Zeichen#und@x\n", encoding="ascii")
    rc, aus = lauf(capsys, "env", welt / "env", "erp", welt / "erp.neu", welt / "env.neu")
    assert rc == 0
    i, _, _, _, m = dp.env_zeile((welt / "env.neu").read_bytes())
    assert urllib.parse.unquote(m["passwort"]) == "Neu:Pw/mit?Zeichen#und@x" and m["rechner"] == "localhost:5432"


@pytest.mark.parametrize("zeilenende", ["\n", "\r\n"])
def test_pgpass_aendert_nur_die_zeilen_der_rolle(welt, capsys, zeilenende):
    alt = _pgpass(zeilenende)
    (welt / "pgpass").write_bytes(alt)
    rc, aus = lauf(capsys, "pgpass", welt / "pgpass", "erp", welt / "erp.neu", welt / "pgpass.neu")
    assert rc == 0, aus
    a, n = alt.splitlines(keepends=True), (welt / "pgpass.neu").read_bytes().splitlines(keepends=True)
    assert len(a) == len(n) and [k for k in range(len(a)) if a[k] != n[k]] == [1, 2]
    assert n[1] == f"localhost:5432:dachkonzepte:erp:{NEU}{zeilenende}".encode()
    assert n[2] == f"127.0.0.1:5432:*:erp:{NEU}{zeilenende}".encode()
    assert "geändert Zeile 2 (localhost:5432:dachkonzepte:erp), 3 (127.0.0.1:5432:*:erp), übrige 5 Zeilen gleich" in aus
    ohne_geheimnis(aus)


# --- Abbruchfälle ------------------------------------------------------------------------------------------------------------------------------------

def _url(url):
    return lambda w: (w / "env").write_bytes(_env(url=url))


ABBRUCH = {
    "env ohne DATABASE_URL": (lambda w: (w / "env").write_bytes(b"ERP_ENV=production\n"), "env", "DATABASE_URL steht 0-mal"),
    "env DATABASE_URL zweimal": (lambda w: (w / "env").write_bytes(_env() + b"DATABASE_URL=postgresql+psycopg://erp:x@localhost/y\n"),
                                 "env", "DATABASE_URL steht 2-mal"),
    "env anderer Treiber": (_url(f"postgresql+psycopg2://erp:{ALT_URL}@localhost/dachkonzepte"), "env", "keine Adresse postgresql+psycopg"),
    "env @ nicht kodiert": (_url("postgresql+psycopg://erp:a@b@localhost/dachkonzepte"), "env", "keine Adresse postgresql+psycopg"),
    "env ohne Passwort": (_url("postgresql+psycopg://erp@localhost/dachkonzepte"), "env", "enthält kein Passwort"),
    "env falscher Benutzer": (_url(f"postgresql+psycopg://dkportal:{ALT_URL}@127.0.0.1/dachkonzepte"), "env", "nennt Benutzer dkportal, erwartet erp"),
    "env nicht UTF-8": (lambda w: (w / "env").write_bytes(b"DATABASE_URL=postgresql+psycopg://erp:\xe4\xff@localhost/x\n"), "env", "nicht UTF-8"),
    "env Ziel vorhanden": (lambda w: (w / "ziel").write_bytes(b"vorher"), "env", "gibt es schon"),
    "env Passwortdatei kurz": (lambda w: (w / "erp.neu").write_bytes(b"zu-kurz\n"), "env", "nicht genau eine Zeile"),
    "env Passwortdatei zwei Zeilen": (lambda w: (w / "erp.neu").write_bytes((NEU + "\n" + NEU + "\n").encode()), "env", "nicht genau eine Zeile"),
    "env Passwortdatei Umlaut": (lambda w: (w / "erp.neu").write_bytes("äöü-langes-passwort-xyz\n".encode()), "env", "nicht genau eine Zeile"),
    "env Passwortdatei Leerzeichen": (lambda w: (w / "erp.neu").write_bytes(b"mit leerzeichen dazwischen\n"), "env", "nicht genau eine Zeile"),
    "env Datei fehlt": (lambda w: (w / "env").unlink(), "env", "Abbruch:"),
    "pgpass ohne die Rolle": (lambda w: (w / "pgpass").write_bytes(f"localhost:5432:*:dkportal:{ANDERES}\n".encode()), "pgpass",
                              "keine Zeile mit Benutzer erp"),
    "pgpass Passwort mit Doppelpunkt": (lambda w: (w / "erp.neu").write_bytes(b"0123456789:abcdef0123\n"), "pgpass", "enthält : oder \\"),
    "pgpass Passwort mit Backslash": (lambda w: (w / "erp.neu").write_bytes(b"0123456789\\abcdef0123\n"), "pgpass", "enthält : oder \\"),
    "pgpass Ziel vorhanden": (lambda w: (w / "ziel").write_bytes(b"vorher"), "pgpass", "gibt es schon"),
    "alt ohne Passwort": (_url("postgresql+psycopg://erp@localhost/dachkonzepte"), "alt", "enthält kein Passwort"),
    "alt Ziel vorhanden": (lambda w: (w / "ziel").write_bytes(b"vorher"), "alt", "gibt es schon"),
    "neu Ziel vorhanden": (lambda w: (w / "ziel").write_bytes(b"vorher"), "neu", "gibt es schon"),
    "sql Rolle ungültig": (lambda w: None, "sql-rolle", "Rolle ungültig"),
    "sql Passwortdatei kurz": (lambda w: (w / "erp.neu").write_bytes(b"zu-kurz\n"), "sql", "nicht genau eine Zeile"),
    "zurueck kein Prüfwert": (lambda w: (w / "alt.pruefwert").write_bytes(b"SCRAM-SHA-256$4096:kaputt\n"), "zurueck", "nicht genau eine Zeile"),
    "zurueck zwei Zeilen": (lambda w: (w / "alt.pruefwert").write_bytes((ALT_PRUEFWERT + "\n" + ALT_PRUEFWERT + "\n").encode()), "zurueck",
                            "nicht genau eine Zeile"),
    "zurueck Rolle ungültig": (lambda w: None, "zurueck-rolle", "Rolle ungültig"),
}


def _aufruf(welt, art):
    return {"env": ["env", welt / "env", "erp", welt / "erp.neu", welt / "ziel"],
            "pgpass": ["pgpass", welt / "pgpass", "erp", welt / "erp.neu", welt / "ziel"],
            "alt": ["alt", welt / "env", welt / "ziel"], "neu": ["neu", welt / "ziel"],
            "sql": ["sql", "erp", welt / "erp.neu"], "sql-rolle": ["sql", "erp; DROP ROLE x", welt / "erp.neu"],
            "zurueck": ["zurueck", "erp", welt / "alt.pruefwert"], "zurueck-rolle": ["zurueck", "Erp", welt / "alt.pruefwert"]}[art]


@pytest.mark.parametrize("fall", list(ABBRUCH))
def test_abbruch(welt, capsys, fall):
    vorbereiten, art, text = ABBRUCH[fall]
    vorbereiten(welt)
    vorher = {p.name: p.read_bytes() for p in welt.iterdir()}
    rc, aus = lauf(capsys, *_aufruf(welt, art))
    assert rc == 1 and "Abbruch:" in aus and text in aus, aus
    assert {p.name: p.read_bytes() for p in welt.iterdir()} == vorher       # nichts geschrieben, nichts geändert
    assert "ALTER ROLE" not in aus and "SCRAM-SHA-256$" not in aus
    ohne_geheimnis(aus)


@pytest.mark.parametrize("args", [[], ["gibt-es-nicht"], ["neu"], ["neu", "a", "b"], ["env", "a", "b"], ["sql", "erp"], ["verbinden"]])
def test_aufruf_falsch_nennt_die_anleitung(capsys, args):
    rc, aus = lauf(capsys, *args)
    assert rc == 1 and "Aufrufe:" in aus and "verbinden ENV [ALTDATEI]" in aus


def test_unerwarteter_fehler_nur_die_art(welt, capsys, monkeypatch):
    def wirft(*a, **k):
        raise ValueError(f"enthielte {NEU}")
    monkeypatch.setattr(dp, "pruefwert", wirft)
    rc, aus = lauf(capsys, "sql", "erp", welt / "erp.neu")
    assert rc == 2 and aus.strip() == "Abbruch: unerwarteter Fehler (ValueError) -- nichts geschrieben."


# --- sql und zurueck: nur in eine Pipe, Prüfwert statt Passwort --------------------------------------------------------------------------------------

class _Terminal(io.StringIO):
    def fileno(self):
        return 1


@pytest.mark.parametrize("befehl,datei", [("sql", "erp.neu"), ("zurueck", "alt.pruefwert"), ("sql", "gibt-es-nicht"), ("zurueck", "gibt-es-nicht")])
def test_am_terminal_abbruch(welt, monkeypatch, befehl, datei):
    terminal = _Terminal()
    monkeypatch.setattr(sys, "stdout", terminal)
    monkeypatch.setattr(dp.os, "isatty", lambda fd: fd == 1)
    rc = dp.main([befehl, "erp", str(welt / datei)])
    aus = terminal.getvalue()
    assert rc == 1 and aus.strip() == "Abbruch: die Ausgabe gehört in eine Pipe zu psql, nicht aufs Terminal."
    ohne_geheimnis(aus)


def _sql_zeilen(aus):
    return aus.strip().splitlines()


def test_sql_prueft_wert_statt_passwort(welt, capsys):
    rc, aus = lauf(capsys, "sql", "erp", welt / "erp.neu")
    assert rc == 0
    zeilen = _sql_zeilen(aus)
    assert zeilen[:3] == ["SET log_statement = 'none';", "SET log_min_error_statement = 'panic';", "SET log_min_duration_statement = -1;"]
    m = re.fullmatch(r"ALTER ROLE erp PASSWORD '(SCRAM-SHA-256\$4096:([^$]+)\$([^:]+):(.+))';", zeilen[3])
    assert m and len(zeilen) == 4
    salz = base64.b64decode(m[2])
    assert len(salz) == 16 and dp.pruefwert(NEU, salz=salz) == m[1]
    ohne_geheimnis(aus)
    rc2, aus2 = lauf(capsys, "sql", "erp", welt / "erp.neu")
    assert _sql_zeilen(aus2)[3] != zeilen[3]                                 # Salz je Aufruf neu


def test_zurueck_gibt_den_gesicherten_pruefwert(welt, capsys):
    rc, aus = lauf(capsys, "zurueck", "erp", welt / "alt.pruefwert")
    assert rc == 0 and _sql_zeilen(aus)[3] == f"ALTER ROLE erp PASSWORD '{ALT_PRUEFWERT}';" and len(_sql_zeilen(aus)) == 4
    (welt / "md5").write_bytes(b"md5" + b"0123456789abcdef" * 2 + b"\n")
    rc, aus = lauf(capsys, "zurueck", "erp", welt / "md5")
    assert rc == 0 and _sql_zeilen(aus)[3] == "ALTER ROLE erp PASSWORD 'md50123456789abcdef0123456789abcdef';"
    ohne_geheimnis(aus)


def test_pruefwert_nach_rfc_7677():
    """Testwerte aus RFC 7677, Abschnitt 3 (Benutzer user, Passwort pencil): ServerSignature und ClientProof passen zum Prüfwert."""
    salz = base64.b64decode("W22ZaJ0SNY7soEsUEjb6gQ==")
    wert = dp.pruefwert("pencil", 4096, salz)
    assert wert.startswith("SCRAM-SHA-256$4096:W22ZaJ0SNY7soEsUEjb6gQ==$")
    stored, server = (base64.b64decode(x) for x in wert.rsplit("$", 1)[1].split(":"))
    r = b"rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0"
    auth = b"n=user,r=rOprNGfwEbeRWgbNEkqO,r=" + r + b",s=W22ZaJ0SNY7soEsUEjb6gQ==,i=4096,c=biws,r=" + r
    assert base64.b64encode(hmac.new(server, auth, "sha256").digest()) == b"6rriTRBi23WpRR/wtup+mMhUZUn/dB5nLTJRsjl95G4="
    beweis = base64.b64decode("dHzbZapWIk4jUhN+Ute9ytag9zjfMHgsqmmiz7AndVQ=")
    client_key = bytes(a ^ b for a, b in zip(beweis, hmac.new(stored, auth, "sha256").digest()))
    assert hashlib.sha256(client_key).digest() == stored


# --- Dateien: O_EXCL, 600, umask 077 -----------------------------------------------------------------------------------------------------------------

def test_dateien_exklusiv_und_600(welt, capsys, monkeypatch):
    geoeffnet, masken = [], []
    echt_open, echt_umask = dp.os.open, dp.os.umask
    monkeypatch.setattr(dp.os, "open", lambda p, f, m=0o777: (geoeffnet.append((f, m)), echt_open(p, f, m))[1])
    monkeypatch.setattr(dp.os, "umask", lambda m: (masken.append(m), echt_umask(echt_umask(0o022)))[1])
    for args in (["neu", welt / "a"], ["alt", welt / "env", welt / "b"], ["env", welt / "env", "erp", welt / "erp.neu", welt / "c"],
                 ["pgpass", welt / "pgpass", "erp", welt / "erp.neu", welt / "d"]):
        assert lauf(capsys, *args)[0] == 0
    assert len(geoeffnet) == 4 and all(m == 0o600 and f & os.O_EXCL and f & os.O_CREAT for f, m in geoeffnet)
    assert masken == [0o077] * 4
    if os.name == "posix":
        assert all((welt / n).stat().st_mode & 0o777 == 0o600 for n in "abcd")


# --- verbinden mit einer Attrappe von psycopg ----------------------------------------------------------------------------------------------------------

class _Fehler(Exception):
    pass


class _OperationalError(_Fehler):
    def __init__(self, text, sqlstate=None):
        super().__init__(text)
        self.sqlstate = sqlstate


def _psycopg(monkeypatch, gilt, fehler_alt=None, fehler_neu=None):
    aufrufe = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql):
            pass

        def fetchone(self):
            return ("erp", "dachkonzepte", "127.0.0.1/32", "abc123def456")

    class Verbindung:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def cursor(self):
            return Cursor()

        def close(self):
            pass

    def connect(password, **ziel):
        aufrufe.append((password, ziel))
        if password == NEU and fehler_neu:
            raise fehler_neu
        if password not in gilt:
            raise fehler_alt or _OperationalError('connection failed: FATAL:  password authentication failed for user "erp"', "28P01")
        return Verbindung()

    modul = types.ModuleType("psycopg")
    modul.connect, modul.Error, modul.OperationalError = connect, _Fehler, _OperationalError
    monkeypatch.setitem(sys.modules, "psycopg", modul)
    return aufrufe


@pytest.fixture
def nach_dem_wechsel(welt, capsys):
    assert lauf(capsys, "env", welt / "env", "erp", welt / "erp.neu", welt / "env.neu")[0] == 0
    assert lauf(capsys, "alt", welt / "env", welt / "erp.alt")[0] == 0
    return welt


def test_verbinden_neues_gilt_altes_abgelehnt(nach_dem_wechsel, capsys, monkeypatch):
    aufrufe = _psycopg(monkeypatch, gilt={NEU})
    rc, aus = lauf(capsys, "verbinden", nach_dem_wechsel / "env.neu", nach_dem_wechsel / "erp.alt")
    assert rc == 0, aus
    assert aus.splitlines() == ["neues Passwort: verbunden als erp, Datenbank dachkonzepte, Adresse 127.0.0.1/32, Revision abc123def456",
                                "altes Passwort: abgelehnt (wie erwartet)"]
    assert [a[0] for a in aufrufe] == [NEU, ALT]
    assert aufrufe[0][1] == dict(host="localhost", port=5432, dbname="dachkonzepte", user="erp", connect_timeout=5)
    ohne_geheimnis(aus)


def test_verbinden_altes_gilt_noch(nach_dem_wechsel, capsys, monkeypatch):
    _psycopg(monkeypatch, gilt={NEU, ALT})
    rc, aus = lauf(capsys, "verbinden", nach_dem_wechsel / "env.neu", nach_dem_wechsel / "erp.alt")
    assert rc == 1 and "!!! altes Passwort: VERBUNDEN -- es gilt noch." in aus
    ohne_geheimnis(aus)


def test_verbinden_altes_anders_abgelehnt(nach_dem_wechsel, capsys, monkeypatch):
    _psycopg(monkeypatch, gilt={NEU}, fehler_alt=_OperationalError(f"timeout expired ({ALT})", None))
    rc, aus = lauf(capsys, "verbinden", nach_dem_wechsel / "env.neu", nach_dem_wechsel / "erp.alt")
    assert rc == 1 and "altes Passwort: abgelehnt, aber anders: _OperationalError" in aus
    ohne_geheimnis(aus)


def test_verbinden_neues_scheitert_maskiert(nach_dem_wechsel, capsys, monkeypatch):
    _psycopg(monkeypatch, gilt=set(), fehler_neu=_OperationalError(f'FATAL: password authentication failed for "{NEU}" / {ALT}', "28P01"))
    rc, aus = lauf(capsys, "verbinden", nach_dem_wechsel / "env.neu", nach_dem_wechsel / "erp.alt")
    assert rc == 1 and "!!! neues Passwort: keine Verbindung (_OperationalError, 28P01): FATAL: password authentication failed for \"***\"" in aus
    ohne_geheimnis(aus)


def test_verbinden_ohne_altdatei(nach_dem_wechsel, capsys, monkeypatch):
    aufrufe = _psycopg(monkeypatch, gilt={NEU})
    rc, aus = lauf(capsys, "verbinden", nach_dem_wechsel / "env.neu")
    assert rc == 0 and len(aus.splitlines()) == 1 and len(aufrufe) == 1


# --- als Kindprozess mit python3 -I, nur Standardbibliothek ------------------------------------------------------------------------------------------

def test_kindprozess_ganzer_ablauf_ohne_geheimnis(welt, tmp_path):
    ordner = tmp_path / "anderswo"
    ordner.mkdir()
    ausgaben = []
    for args in (["pruefen", welt / "env", welt / "pgpass"], ["neu", welt / "n"], ["alt", welt / "env", welt / "erp.alt"],
                 ["env", welt / "env", "erp", welt / "n", welt / "env.neu"], ["pgpass", welt / "pgpass", "erp", welt / "n", welt / "pgpass.neu"],
                 ["pruefen", welt / "env.neu", welt / "pgpass.neu"]):
        rc, out, err = kind(*args, cwd=ordner)
        assert rc == 0 and err == "", (args, out, err)
        ausgaben.append(out)
    neu = (welt / "n").read_text(encoding="ascii").strip()
    rc, out, err = kind("sql", "erp", welt / "n", cwd=ordner)
    assert rc == 0 and err == "" and neu not in out and out.count("ALTER ROLE erp PASSWORD 'SCRAM-SHA-256$4096:") == 1
    rc, out2, err = kind("zurueck", "erp", welt / "alt.pruefwert", cwd=ordner)
    assert rc == 0 and err == "" and ALT_PRUEFWERT in out2 and ALT not in out2 and neu not in out2     # nur in die Pipe
    rc, out3, err = kind("env", welt / "env", "erp", welt / "n", welt / "env.neu", cwd=ordner)
    assert rc == 1 and "gibt es schon" in out3 and err == ""
    alles = "".join(ausgaben) + out3
    assert neu not in alles
    ohne_geheimnis(alles)
    ohne_geheimnis(out)


def _importe_ausserhalb_von_funktionen(knoten):
    """Jeder Import, der beim Laden läuft -- auch in try/if auf Modulebene, nicht in einer Funktion oder Klasse."""
    for n in ast.iter_child_nodes(knoten):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(n, ast.Import):
            yield from (a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            yield (n.module or "").split(".")[0]
        else:
            yield from _importe_ausserhalb_von_funktionen(n)


def test_nur_standardbibliothek_auf_modulebene():
    text = SKRIPT.read_text(encoding="utf-8")
    baum = ast.parse(text)
    oben = set(_importe_ausserhalb_von_funktionen(baum))
    assert oben == {"base64", "hashlib", "hmac", "os", "re", "secrets", "stat", "sys", "urllib"}
    assert "__import__" not in text and "importlib" not in text
    innen = {(f.name, a.name) for f in ast.walk(baum) if isinstance(f, ast.FunctionDef) for n in ast.walk(f) if isinstance(n, ast.Import)
             for a in n.names}
    assert innen == {("verbinden", "psycopg")}
    assert not re.search(r"^\s*(from|import)\s+app\b", SKRIPT.read_text(encoding="utf-8"), re.M)


def test_keine_ausgabe_ausser_print():
    """Keine Meldung geht an stderr oder an ein Protokoll -- jede Zeile über print() und damit über die Prüfungen oben."""
    text = SKRIPT.read_text(encoding="utf-8")
    assert "stderr" not in text and "logging" not in text and "syslog" not in text and "traceback" not in text
