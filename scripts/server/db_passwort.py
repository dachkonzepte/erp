"""Passwort einer Datenbankrolle wechseln (seit 1.11.98) -- Hilfe für die Server-Schritte „Passwort der Datenbank wechseln“. Gibt nie ein Passwort aus.
Nur Standardbibliothek (python3 -I); „verbinden“ mit /home/tobias/erp/.venv/bin/python -I (psycopg). Jede Datei, die es schreibt: 600, nie über eine
vorhandene. Aufrufe:
  pruefen   ENV [PGPASS]               Felder ohne Passwort (ENV: Benutzer, Rechner, Port, Datenbank; PGPASS: Felder 1-4)
  neu       ZIEL                       neues Passwort, 40 Zeichen 0-9a-f
  alt       ENV ZIEL                   das jetzige Passwort aus DATABASE_URL (roh, wie in der Adresse, wie in .pgpass -- je eine Zeile für grep -F -f)
  env       ENV ROLLE PWDATEI ZIEL     ENV mit dem Passwort aus PWDATEI in DATABASE_URL; sonst Byte für Byte gleich
  pgpass    PGPASS ROLLE PWDATEI ZIEL  PGPASS mit dem Passwort aus PWDATEI in jeder Zeile der ROLLE; sonst Byte für Byte gleich
  sql       ROLLE PWDATEI              ALTER ROLE mit dem SCRAM-Prüfwert des Passworts -- nur in eine Pipe (psql), nie aufs Terminal
  zurueck   ROLLE PRUEFWERTDATEI       ALTER ROLE mit einem gesicherten Prüfwert aus pg_authid (Rückweg) -- nur in eine Pipe
  verbinden ENV [ALTDATEI]             Verbindung wie DATABASE_URL; mit ALTDATEI muss das alte Passwort scheitern
"""
# Festlegungen DB-1 bis DB-9 (bestätigt am 11.12.2026), docs/archiv/serverbetrieb-und-anmeldesicherheit.md, „Passwort der Datenbank wechseln“.
# An PostgreSQL geht nur der Prüfwert (SCRAM-SHA-256, 4096 Runden), nie der Klartext; die Sitzung schaltet vorher jedes Protokoll der Anweisung ab.
# Tests: tests/test_v883_db_passwort.py. Kein Import aus dem ERP -- das Skript läuft mit dem python3 des Servers.
import base64
import hashlib
import hmac
import os
import re
import secrets
import stat
import sys
import urllib.parse

URL = re.compile(r"(?P<schema>postgresql\+psycopg)://(?P<benutzer>[^:/@]*)(?::(?P<passwort>[^@]*))?@(?P<rechner>[^/?#@]*)/(?P<rest>.*)")
ROLLE = re.compile(r"[a-z_][a-z0-9_]{0,62}")
PRUEFWERT = re.compile(r"SCRAM-SHA-256\$\d+:[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+:[A-Za-z0-9+/=]+|md5[0-9a-f]{32}")
RUNDEN = 4096
# Vor dem ALTER ROLE: keine Anweisung ins Protokoll -- weder als Anweisung (log_statement), noch bei einem Fehler (log_min_error_statement), noch mit
# ihrer Dauer (log_min_duration_statement; „-1“ = nie). Alle drei nur für diese Sitzung, psql läuft als postgres.
SITZUNG = ("SET log_statement = 'none';", "SET log_min_error_statement = 'panic';", "SET log_min_duration_statement = -1;")


class Abbruch(Exception):
    pass


def raus(text):
    raise Abbruch(text)


def schreiben(pfad, daten):
    try:
        fd = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raus(f"Abbruch: {pfad} gibt es schon -- nichts geschrieben.")
    with os.fdopen(fd, "wb") as f:
        f.write(daten)
    if stat.S_IMODE(os.stat(os.path.dirname(os.path.abspath(pfad))).st_mode) & 0o077:
        print(f"Hinweis: der Ordner von {pfad} ist für andere lesbar.")


def eine_zeile(pfad, muster, was):
    """Genau eine Zeile aus druckbarem ASCII, die zu muster passt -- sonst Abbruch ohne den Inhalt."""
    daten = open(pfad, "rb").read()
    zeilen = daten.splitlines()
    if len(zeilen) != 1 or not re.fullmatch(muster, zeilen[0]):
        raus(f"Abbruch: {pfad} hat nicht genau eine Zeile mit {was}.")
    return zeilen[0].decode("ascii")


def passwort_lesen(pfad):
    return eine_zeile(pfad, rb"[\x21-\x7e]{16,}", "mindestens 16 druckbaren ASCII-Zeichen")


def text(z):
    try:
        return z.decode("utf-8")
    except UnicodeDecodeError:
        raus("Abbruch: eine Zeile ist nicht UTF-8 -- nichts geschrieben.")


def env_zeile(daten):
    """Die eine Zeile DATABASE_URL: (Index, Zeilen, Präfix, Anführung, Treffer)."""
    zeilen = daten.splitlines(keepends=True)
    treffer = [i for i, z in enumerate(zeilen) if re.match(rb"\s*(export\s+)?DATABASE_URL=", z)]
    if len(treffer) != 1:
        raus(f"Abbruch: DATABASE_URL steht {len(treffer)}-mal in der Datei (erwartet genau einmal).")
    i = treffer[0]
    praefix, wert = text(zeilen[i]).rstrip("\r\n").split("=", 1)
    anf = wert[0] if wert[:1] in ("'", '"') and len(wert) > 1 and wert[-1] == wert[0] else ""
    m = URL.fullmatch(wert[1:-1] if anf else wert)
    if not m:
        raus("Abbruch: DATABASE_URL ist keine Adresse postgresql+psycopg://BENUTZER:…@RECHNER/DATENBANK.")
    return i, zeilen, praefix, anf, m


def beschreibung(m):
    rechner = m["rechner"]
    port = rechner.rsplit(":", 1)[1] if re.search(r":\d+$", rechner) else "(Vorgabe 5432)"
    rechner = rechner.rsplit(":", 1)[0] if re.search(r":\d+$", rechner) else rechner
    return f"Benutzer {m['benutzer']}, Rechner {rechner}, Port {port}, Datenbank {m['rest'].split('?')[0]}"


def pgpass_zeilen(daten):
    """Je Zeile: (Zeile, Felder 1-4 entkodiert oder None, Start des Passworts). Das Passwortfeld selbst liest diese Funktion nicht."""
    aus = []
    for z in daten.splitlines(keepends=True):
        t = text(z).rstrip("\r\n")
        if not t.strip() or t.lstrip().startswith("#"):
            aus.append((z, None, None))
            continue
        felder, feld, i = [], "", 0
        while i < len(t) and len(felder) < 4:
            if t[i] == "\\" and i + 1 < len(t):
                feld += t[i + 1]
                i += 2
            elif t[i] == ":":
                felder.append(feld)
                feld, i = "", i + 1
            else:
                feld += t[i]
                i += 1
        aus.append((z, felder if len(felder) == 4 else None, i if len(felder) == 4 else None))
    return aus


def pruefen(env, pgpass=None):
    daten = open(env, "rb").read()
    i, zeilen, praefix, anf, m = env_zeile(daten)
    pw = urllib.parse.unquote(m["passwort"] or "")
    print(f"{env}: {len(zeilen)} Zeilen; DATABASE_URL in Zeile {i + 1} ({praefix.strip()}, Anführung {anf or 'keine'}): {beschreibung(m)}")
    print(f"  Passwort in DATABASE_URL: {'ja' if pw else 'nein'}")
    if pw:
        sonst = sum(z.decode("utf-8", "replace").count(pw) for k, z in enumerate(zeilen) if k != i)
        print(f"  dasselbe Passwort in anderen Zeilen: {sonst}")
    namen = sorted({z.split(b"=", 1)[0].strip().decode("utf-8", "replace") for z in zeilen if re.match(rb"\s*(export\s+)?PG[A-Z]*=", z)})
    print(f"  Variablen PG…: {', '.join(namen) or 'keine'}; weitere Zeilen mit „postgresql“: "
          f"{sum(1 for k, z in enumerate(zeilen) if k != i and b'postgresql' in z)}")
    if pgpass:
        for nr, (z, felder, start) in enumerate(pgpass_zeilen(open(pgpass, "rb").read()), 1):
            if felder is None:
                print(f"{pgpass} Zeile {nr}: {'leer oder Kommentar' if not z.strip() or z.lstrip().startswith(b'#') else 'UNLESBAR (weniger als 5 Felder)'}")
                continue
            print(f"{pgpass} Zeile {nr}: Felder 1-4 {':'.join(felder)}")


def neu(ziel):
    schreiben(ziel, (secrets.token_hex(20) + "\n").encode("ascii"))
    print(f"neu: {ziel} (600), 40 Zeichen 0-9a-f")


def alt(env, ziel):
    _, _, _, _, m = env_zeile(open(env, "rb").read())
    roh = urllib.parse.unquote(m["passwort"] or "")
    if not roh:
        raus("Abbruch: DATABASE_URL enthält kein Passwort -- nichts geschrieben.")
    muster = []
    for p in (roh, m["passwort"], roh.replace("\\", "\\\\").replace(":", "\\:")):  # roh, wie in der Adresse, wie in .pgpass
        if p not in muster:
            muster.append(p)
    if any("\n" in p or "\r" in p for p in muster):
        raus("Abbruch: Passwort nicht als Suchmuster brauchbar -- nichts geschrieben.")
    schreiben(ziel, ("\n".join(muster) + "\n").encode("utf-8"))
    print(f"alt: {ziel} (600), {len(muster)} Suchmuster" + (" -- kürzer als 10 Zeichen, die Suche kann Fremdes finden" if len(roh) < 10 else ""))


def env_neu(env, rolle, pwdatei, ziel):
    pw = passwort_lesen(pwdatei)
    daten = open(env, "rb").read()
    i, zeilen, praefix, anf, m = env_zeile(daten)
    if m["benutzer"] != rolle:
        raus(f"Abbruch: DATABASE_URL nennt Benutzer {m['benutzer']}, erwartet {rolle} -- nichts geschrieben.")
    if not m["passwort"]:
        raus("Abbruch: DATABASE_URL enthält kein Passwort -- nichts geschrieben.")
    ende = zeilen[i][len(zeilen[i].rstrip(b"\r\n")):]
    wert = f"{m['schema']}://{m['benutzer']}:{urllib.parse.quote(pw, safe='')}@{m['rechner']}/{m['rest']}"
    zeilen[i] = f"{praefix}={anf}{wert}{anf}".encode("utf-8") + ende
    neu_daten = b"".join(zeilen)
    alt_zeilen, neu_zeilen = daten.splitlines(keepends=True), neu_daten.splitlines(keepends=True)
    if len(alt_zeilen) != len(neu_zeilen) or [k for k in range(len(alt_zeilen)) if alt_zeilen[k] != neu_zeilen[k]] != [i]:
        raus("Abbruch: mehr als die eine Zeile wäre anders -- nichts geschrieben.")
    _, _, _, _, m2 = env_zeile(neu_daten)
    if urllib.parse.unquote(m2["passwort"]) != pw or beschreibung(m2) != beschreibung(m):
        raus("Abbruch: die neue Zeile liest sich nicht zurück -- nichts geschrieben.")
    schreiben(ziel, neu_daten)
    print(f"env: {ziel} (600), Zeile {i + 1} geändert ({beschreibung(m)}), übrige {len(alt_zeilen) - 1} Zeilen gleich")


def pgpass_neu(pgpass, rolle, pwdatei, ziel):
    pw = passwort_lesen(pwdatei)
    if ":" in pw or "\\" in pw:
        raus("Abbruch: das neue Passwort enthält : oder \\ -- nichts geschrieben.")
    daten = open(pgpass, "rb").read()
    aus, geaendert = [], []
    for nr, (z, felder, start) in enumerate(pgpass_zeilen(daten), 1):
        if felder and felder[3] == rolle:
            ende = z[len(z.rstrip(b"\r\n")):]
            z = text(z).rstrip("\r\n")[:start].encode("utf-8") + pw.encode("ascii") + ende
            geaendert.append(f"{nr} ({':'.join(felder)})")
        aus.append(z)
    if not geaendert:
        raus(f"Abbruch: keine Zeile mit Benutzer {rolle} -- nichts geschrieben.")
    schreiben(ziel, b"".join(aus))
    print(f"pgpass: {ziel} (600), geändert Zeile {', '.join(geaendert)}, übrige {len(aus) - len(geaendert)} Zeilen gleich")


def pruefwert(pw, runden=RUNDEN, salz=None):
    """SCRAM-SHA-256 nach RFC 5802/7677, so wie PostgreSQL ihn in pg_authid ablegt; salz nur für Tests."""
    salz = secrets.token_bytes(16) if salz is None else salz
    salted = hashlib.pbkdf2_hmac("sha256", pw.encode("ascii"), salz, runden)
    stored = hashlib.sha256(hmac.new(salted, b"Client Key", "sha256").digest()).digest()
    server = hmac.new(salted, b"Server Key", "sha256").digest()

    def b64(x):
        return base64.b64encode(x).decode("ascii")
    return f"SCRAM-SHA-256${runden}:{b64(salz)}${b64(stored)}:{b64(server)}"


def am_terminal():
    try:
        return os.isatty(sys.stdout.fileno())
    except (AttributeError, OSError, ValueError):
        return False


def nur_in_eine_pipe():
    """Vor dem Lesen jeder Datei: am Terminal gäbe „sql“ den Prüfwert aus -- dann nichts lesen, nichts rechnen."""
    if am_terminal():
        raus("Abbruch: die Ausgabe gehört in eine Pipe zu psql, nicht aufs Terminal.")


def sql_ausgeben(rolle, wert):
    if not ROLLE.fullmatch(rolle):
        raus("Abbruch: Rolle ungültig.")
    if not PRUEFWERT.fullmatch(wert):
        raus("Abbruch: kein gültiger Prüfwert.")
    for zeile in SITZUNG:
        print(zeile)
    print(f"ALTER ROLE {rolle} PASSWORD '{wert}';")


def sql(rolle, pwdatei):
    nur_in_eine_pipe()
    sql_ausgeben(rolle, pruefwert(passwort_lesen(pwdatei)))


def zurueck(rolle, pruefwertdatei):
    nur_in_eine_pipe()
    sql_ausgeben(rolle, eine_zeile(pruefwertdatei, PRUEFWERT.pattern.encode("ascii"), "einem Prüfwert (SCRAM-SHA-256 oder md5)"))


def maskiert(text_, *geheim):
    for g in geheim:
        if g:
            text_ = text_.replace(g, "***")
    return text_


def verbinden(env, altdatei=None):
    import psycopg
    _, _, _, _, m = env_zeile(open(env, "rb").read())
    teile = urllib.parse.urlsplit("//" + m["rechner"])
    ziel = dict(host=teile.hostname, port=teile.port or 5432, dbname=m["rest"].split("?")[0], user=m["benutzer"], connect_timeout=5)
    pw = urllib.parse.unquote(m["passwort"] or "")
    alt_pw = open(altdatei, encoding="utf-8").read().splitlines()[0] if altdatei else None
    try:
        with psycopg.connect(password=pw, **ziel) as c:
            with c.cursor() as cur:
                cur.execute("SET default_transaction_read_only = on")
                cur.execute("SELECT current_user, current_database(), inet_server_addr()::text, "
                            "(SELECT version_num FROM alembic_version LIMIT 1)")
                print("neues Passwort: verbunden als %s, Datenbank %s, Adresse %s, Revision %s" % cur.fetchone())
    except psycopg.Error as e:
        zeile = (str(e).strip().splitlines() or [""])[0]
        raus(f"!!! neues Passwort: keine Verbindung ({type(e).__name__}, {getattr(e, 'sqlstate', None) or '-'}): "
             f"{maskiert(zeile, pw, m['passwort'], alt_pw)[:200]}")
    if altdatei:
        try:
            psycopg.connect(password=alt_pw, **ziel).close()
        except psycopg.OperationalError as e:
            meldung = str(e)
            ok = getattr(e, "sqlstate", None) == "28P01" or "password authentication failed" in meldung or "Passwort-Authentifizierung" in meldung
            if not ok:
                raus(f"altes Passwort: abgelehnt, aber anders: {type(e).__name__}")
            print("altes Passwort: abgelehnt (wie erwartet)")
            return
        raus("!!! altes Passwort: VERBUNDEN -- es gilt noch.")


BEFEHLE = {"pruefen": (pruefen, (1, 2)), "neu": (neu, (1,)), "alt": (alt, (2,)), "env": (env_neu, (4,)), "pgpass": (pgpass_neu, (4,)),
           "sql": (sql, (2,)), "zurueck": (zurueck, (2,)), "verbinden": (verbinden, (1, 2))}


def main(a):
    """Rückgabe 0 = fertig, 1 = Abbruch (Text mit „Abbruch:“ oder „!!!“), 2 = unerwarteter Fehler -- nur Art und Datei, nie die Meldung."""
    try:
        if not a or a[0] not in BEFEHLE or len(a) - 1 not in BEFEHLE[a[0]][1]:
            raus(__doc__.strip())
        os.umask(0o077)
        BEFEHLE[a[0]][0](*a[1:])
        return 0
    except Abbruch as e:
        print(e)
        return 1
    except OSError as e:
        print(f"Abbruch: {e.strerror or type(e).__name__}" + (f": {e.filename}" if e.filename else "") + " -- nichts geschrieben.")
        return 1
    except Exception as e:  # die Meldung könnte Teile einer Datei enthalten -- nur die Art
        print(f"Abbruch: unerwarteter Fehler ({type(e).__name__}) -- nichts geschrieben.")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
