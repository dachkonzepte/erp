"""Version 1.11.61 (NAS-Sicherung, Runde N-2, Teil 2): backup.sh im Repo mit Status (scripts/server/backup.sh) und die Prüfung der Anmeldungen von nasbackup
als root (scripts/server/dk_sicherung_pruefen.py mit dk-sicherung-pruefen.service/.timer).

backup.sh läuft hier in der Bash von Git für Windows als Kindprozess -- mit nachgebautem pg_dump, setfacl und python3 (der Python des Tests), auf einer
Kopie, in der nur die festen Pfade auf einen Ordner des Tests zeigen; tar, gzip, find, date kommen aus Git. Seit 1.11.76 (N-3b) verschlüsselt backup.sh mit
dem echten age für zwei Testschlüssel -- die Testwelt steht in tests/sicherung_welt.py, die Verschlüsselung prüft test_v865. Die Prüfung läuft mit
nachgebautem journalctl und fail2ban-client. Das echte pg_dump, journalctl, fail2ban und die Rechte prüfen die Server-Schritte N-2.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests import sicherung_welt as sw

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "scripts" / "server"
BACKUP = SERVER / "backup.sh"
PRUEFEN = SERVER / "dk_sicherung_pruefen.py"

_spec = importlib.util.spec_from_file_location("dk_sicherung_pruefen_im_test", PRUEFEN)
p = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(p)


# --- 1. backup.sh -------------------------------------------------------------------------------------------------------------------------------------
# Seit 1.11.76 (N-3b) steht die Testwelt in tests/sicherung_welt.py -- mit dem echten age und zwei Testschlüsseln; die Verschlüsselung selbst prüft
# tests/test_v865_sicherung_verschluesselt.py. Hier weiter der Status und die Art der Sicherung.

BASH = sw.BASH
mit_bash = sw.mit_age   # seit 1.11.76 braucht backup.sh auch age


@pytest.fixture(scope="module")
def zwei_empfaenger(tmp_path_factory):
    if sw.AGE is None:
        return None
    ordner = tmp_path_factory.mktemp("schluessel")
    return "".join(sw.schluessel(ordner, n)[1] + "\n" for n in ("a", "b"))


@pytest.fixture
def welt(tmp_path, zwei_empfaenger):
    return sw.welt_bauen(tmp_path / "server", zwei_empfaenger)


_backup, _status = sw.backup, sw.status


@mit_bash
def test_sicherung_gelingt_mit_status(welt):
    aus = _backup(welt)
    assert aus.returncode == 0, aus.stderr.decode("utf-8", "replace")
    stempel = aus.stdout.decode().strip().removeprefix("Backup fertig: ")
    assert len(stempel) == 15 and stempel[8] == "-" and stempel.replace("-", "").isdigit()
    assert sorted(x.name for x in (welt / "home/tobias/backups").iterdir()) == [f"data_{stempel}.tar.gz.age", f"db_{stempel}.sql.gz.age",
                                                                              f"env_{stempel}.age"]   # seit 1.11.76 nur verschlüsselt
    assert list((welt / "home/tobias/backups-unfertig").iterdir()) == []
    assert (welt / "log/pg_dump.txt").read_text().split() == ["-w", "-h", "localhost", "-U", "erp", "dachkonzepte"]
    assert (welt / "log/setfacl.txt").read_text().split()[:2] == ["-m", "u:nasbackup:r"]
    s = _status(welt)
    assert set(s) == {"fassung", "letzte", "gelungen", "zeitplan"} and s["fassung"] == 1
    assert s["letzte"]["rc"] == 0 and s["letzte"]["stempel"] == stempel and s["letzte"]["art"] == "hand" and s["zeitplan"] is None
    assert s["gelungen"] == {k: s["letzte"][k] for k in ("beginn", "ende", "stempel")}
    assert len(s["letzte"]["beginn"]) == 20 and s["letzte"]["beginn"].endswith("Z") and s["letzte"]["beginn"] <= s["letzte"]["ende"]
    assert sorted(x.name for x in (welt / "var/lib/dk-sicherung/sicherung").iterdir()) == ["status.json"]   # nichts liegen geblieben


@mit_bash
@pytest.mark.parametrize("mehr, rc, meldung", [
    ({"DK_TEST_PG_RC": "2"}, 2, "FEHLER: Sicherung"),
    ({"DK_TEST_PG_UNVOLLSTAENDIG": "1"}, 1, "unvollständig"),
])
def test_abbruch_status_mit_rueckgabe_letzte_gelungene_bleibt(welt, mehr, rc, meldung):
    assert _backup(welt).returncode == 0
    gelungen = _status(welt)["gelungen"]
    aus = _backup(welt, **mehr)
    assert aus.returncode == rc
    assert meldung in aus.stderr.decode("utf-8", "replace")
    s = _status(welt)
    assert s["letzte"]["rc"] == rc and s["gelungen"] == gelungen


@mit_bash
def test_abbruch_beim_archiv(welt):
    shutil.rmtree(welt / "home/tobias/erp-data")
    aus = _backup(welt)
    assert aus.returncode != 0 and _status(welt)["letzte"]["rc"] == aus.returncode and _status(welt)["gelungen"] is None
    assert not list((welt / "home/tobias/backups").iterdir())


@mit_bash
def test_kaputter_alter_status(welt):
    (welt / "var/lib/dk-sicherung/sicherung/status.json").write_text("{kaputt", encoding="ascii")
    aus = _backup(welt, DK_TEST_PG_RC="3")
    assert aus.returncode == 3 and _status(welt)["gelungen"] is None


@mit_bash
def test_status_nicht_schreibbar_aendert_die_rueckgabe_nicht(welt):
    shutil.rmtree(welt / "var/lib/dk-sicherung/sicherung")
    aus = _backup(welt)
    assert aus.returncode == 0
    assert "WARNUNG: Status der Sicherung" in aus.stderr.decode("utf-8", "replace")


@mit_bash
def test_alte_sicherungen_und_reste(welt):
    alt = welt / "home/tobias/backups/db_20261101-020000.sql"
    jung = welt / "home/tobias/backups/db_20261125-020000.sql"
    rest = welt / "home/tobias/backups-unfertig"
    rest.mkdir()
    liegen = rest / "db_x.sql"
    for datei, tage in ((alt, 20), (jung, 10), (liegen, 1)):
        datei.write_text("x", encoding="ascii")
        t = time.time() - tage * 86400
        os.utime(datei, (t, t))
    assert _backup(welt).returncode == 0
    assert not alt.exists() and jung.exists() and not liegen.exists()


def test_aufbau_von_backup_sh():
    text = BACKUP.read_bytes().decode("utf-8").replace("\r\n", "\n")
    zeilen = text.splitlines()
    assert zeilen[0] == "#!/bin/bash"
    for pflicht in ("set -euo pipefail\n", "umask 077\n", "pg_dump -w -h localhost -U erp dachkonzepte > \"$TMP/db_$STAMP.sql\"\n",
                    "gzip -t \"$TMP/data_$STAMP.tar.gz\"\n",
                    "chmod 640 \"$TMP/db_$STAMP.sql.gz.age\" \"$TMP/data_$STAMP.tar.gz.age\" \"$TMP/env_$STAMP.age\"\n",
                    "setfacl -m u:nasbackup:r \"$TMP/db_$STAMP.sql.gz.age\" \"$TMP/data_$STAMP.tar.gz.age\" \"$TMP/env_$STAMP.age\"\n",
                    "frist_anwenden\n", "echo \"Backup fertig: $STAMP\"\n"):  # seit 1.11.80 die Frist statt find -mtime +14 (test_v868)
        assert text.count(pflicht) == 1, pflicht
    # seit 1.11.76 räumt der Abbruch zuerst den Zwischenordner dieses Laufs (Klartext), dann der Status
    assert "trap 'rc=$?; trap - ERR; rm -f -- \"$TMP\"/*_\"$STAMP\".* || true; status_schreiben \"$rc\"" in text
    code = chr(10).join(z for z in zeilen if not z.lstrip().startswith("#"))
    assert "plantafel" not in code.lower() and "/opt/" not in code     # NAS-15: der Teil der Plantafel ist entfallen
    assert "PGPASSWORD" not in text      # das Passwort steht nur in ~/.pgpass
    # seit 1.11.76 geht .env verschlüsselt mit -- gelesen (source, „.“) wird sie nie; im Code nur als ENV_DATEI
    assert [z for z in code.splitlines() if ".env" in z] == ["ENV_DATEI=/home/tobias/erp/.env"]
    assert not re.search(r"(^|[;&|]\s*|\s)(source|\.)\s+\S*(ENV_DATEI|\.env)", code, re.M)
    # der Status atomar: erst eine neue Datei neben dem Ziel, dann umbenennen
    assert text.count('neu = f"{pfad}.{os.getpid()}.neu"') == 1 and text.count("os.replace(neu, pfad)") == 1


# --- 2. Prüfung der Anmeldungen ------------------------------------------------------------------------------------------------------------------

NAS, BUERO_FREMD = "192.0.2.10", "198.51.100.7"
T = 1_796_185_200  # 2026-12-02T04:20:00Z


def test_anmeldungen_auswerten():
    zeilen = [
        (T - 90000, f"Failed password for nasbackup from {NAS} port 1 ssh2"),
        (T - 86400, f"Accepted password for nasbackup from {NAS} port 2 ssh2"),
        (T - 3600, f"Failed password for nasbackup from {NAS} port 3 ssh2"),
        (T - 3000, f"Failed password for invalid user admin from {BUERO_FREMD} port 4 ssh2"),
        (T - 2000, f"Failed keyboard-interactive/pam for nasbackup from 203.0.113.5 port 5 ssh2"),
        (T - 1000, f"Connection closed by authenticating user nasbackup {NAS} port 6 [preauth]"),
        (T - 900, f"Failed none for nasbackup from {NAS} port 7 ssh2"),                     # Clients fragen zuerst „none“ -- kein Raten
    ]
    letzte, fehl, adressen = p.anmeldungen_auswerten(zeilen)
    assert letzte == T - 86400 and fehl == [T - 3600, T - 2000] and adressen == {NAS, "203.0.113.5"}


def test_anmeldungen_ohne_anmeldung():
    letzte, fehl, adressen = p.anmeldungen_auswerten([(T, f"Failed password for nasbackup from {NAS} port 1 ssh2")])
    assert letzte is None and fehl == [T] and adressen == {NAS}


def test_ablehnungen_seit_der_letzten_abholung():
    zeilen = [(T - 100, "abgelehnt 1 grund=option wert=--x"), (T - 90, "start 2 art=abholung block=-svtre.iLsfxCIvu optionen=- pfade=/home/tobias/backups/"),
              (T - 80, "ende 2 rc=0"), (T - 50, "start 3 art=auflistung block=-sde.LsfxCIvu optionen=--list-only pfade=/"),
              (T - 40, "abgelehnt 4 grund=ausserhalb wert=/etc/"), (T - 30, "freigabe 5 gilt-nicht=abgelaufen"), (T - 20, "abgelehnt 5 grund=ausserhalb")]
    assert p.ablehnungen_auswerten(zeilen) == [T - 40, T - 20]
    assert p.ablehnungen_auswerten(zeilen[:1]) == [T - 100]
    assert p.ablehnungen_auswerten([]) == []


FAKE_JOURNALCTL = r'''
import json, os, sys
d = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(d, "aufrufe.txt"), "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
art = "abholung" if "dk-nas-abholung" in sys.argv else "sshd"
datei = os.path.join(d, f"{art}.json")
rc = int(open(os.path.join(d, f"{art}.rc")).read()) if os.path.exists(os.path.join(d, f"{art}.rc")) else 0
muster = sys.argv[sys.argv.index("-g") + 1] if "-g" in sys.argv else None
for t, m in (json.load(open(datei, encoding="utf-8")) if os.path.exists(datei) else []):
    if muster is None or muster in (m if isinstance(m, str) else ""):
        print(json.dumps({"__REALTIME_TIMESTAMP": str(int(t * 1_000_000)), "__CURSOR": "x", "MESSAGE": m}))
sys.exit(rc)
'''
FAKE_FAIL2BAN = r'''
import os, sys
d = os.path.dirname(os.path.abspath(__file__))
assert sys.argv[1:] == ["get", "sshd", "banip", "--with-time"], sys.argv
sys.stdout.write(open(os.path.join(d, "sperren.txt"), encoding="utf-8").read() if os.path.exists(os.path.join(d, "sperren.txt")) else "")
sys.exit(int(open(os.path.join(d, "f2b.rc")).read()) if os.path.exists(os.path.join(d, "f2b.rc")) else 0)
'''


@pytest.fixture
def quellen(tmp_path):
    (tmp_path / "journalctl.py").write_text(FAKE_JOURNALCTL, encoding="utf-8")
    (tmp_path / "fail2ban.py").write_text(FAKE_FAIL2BAN, encoding="utf-8")
    return tmp_path


def _setzen(ordner, sshd=(), abholung=(), sperren="", sshd_rc=None, f2b_rc=None):
    (ordner / "sshd.json").write_text(json.dumps(list(sshd)), encoding="utf-8")
    (ordner / "abholung.json").write_text(json.dumps(list(abholung)), encoding="utf-8")
    (ordner / "sperren.txt").write_text(sperren, encoding="utf-8")
    for name, rc in (("sshd.rc", sshd_rc), ("f2b.rc", f2b_rc)):
        if rc is not None:
            (ordner / name).write_text(str(rc), encoding="ascii")


def _pruefen(ordner, jetzt=T):
    return p.pruefen((sys.executable, str(ordner / "journalctl.py")), (sys.executable, str(ordner / "fail2ban.py")), jetzt)


def _ortszeit(t):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def test_pruefen_alles_gut(quellen):
    _setzen(quellen, sshd=[(T - 3600, f"Accepted password for nasbackup from {NAS} port 2 ssh2")],
            abholung=[(T - 3600, "start 9 art=abholung block=-svtre.iLsfxCIvu optionen=- pfade=/home/tobias/backups/"), (T - 3500, "ende 9 rc=0")],
            sperren=f"{BUERO_FREMD} \t{_ortszeit(T - 100)} + 3600 = {_ortszeit(T + 3500)}\n")
    s = _pruefen(quellen)
    assert s == {"fassung": 1, "zeit": "2026-12-02T04:20:00Z", "letzte_anmeldung": "2026-12-02T03:20:00Z", "fehlversuche": 0,
                 "letzter_fehlversuch": None, "gesperrt": False, "gesperrt_bis": None, "ablehnungen": 0, "letzte_ablehnung": None, "fehler": []}
    aufrufe = [json.loads(z) for z in (quellen / "aufrufe.txt").read_text(encoding="utf-8").splitlines()]
    assert aufrufe[0] == ["-q", "--no-pager", "-o", "json", "--output-fields=MESSAGE", "--since", "-15d", "-t", "sshd", "-t", "sshd-session",
                          "-t", "sshd-auth", "-g", "nasbackup"]
    assert aufrufe[1] == ["-q", "--no-pager", "-o", "json", "--output-fields=MESSAGE", "--since", "-15d", "-t", "dk-nas-abholung"]


def test_pruefen_fehlversuche_und_sperre_ohne_adresse(quellen):
    _setzen(quellen, sshd=[(T - 86400, f"Accepted password for nasbackup from {NAS} port 2 ssh2"),
                           *[(T - 600 + i, f"Failed password for nasbackup from {NAS} port {i} ssh2") for i in range(8)]],
            abholung=[(T - 500, "abgelehnt 7 grund=option wert=--neu")],
            sperren=f"{BUERO_FREMD} \t{_ortszeit(T - 100)} + 600 = {_ortszeit(T + 500)}\n{NAS} \t{_ortszeit(T - 60)} + 3600 = {_ortszeit(T + 3540)}\n")
    s = _pruefen(quellen)
    assert s["fehlversuche"] == 8 and s["letzter_fehlversuch"] == "2026-12-02T04:10:07Z"
    assert s["gesperrt"] is True and s["gesperrt_bis"] == "2026-12-02T05:19:00Z"
    assert s["ablehnungen"] == 1 and s["letzte_ablehnung"] == "2026-12-02T04:11:40Z"
    assert NAS not in json.dumps(s) and BUERO_FREMD not in json.dumps(s)          # V8: nie eine Adresse


def test_pruefen_sperre_ohne_lesbares_ende(quellen):
    _setzen(quellen, sshd=[(T - 60, f"Failed password for nasbackup from {NAS} port 1 ssh2")], sperren=f"{NAS}\n")
    s = _pruefen(quellen)
    assert s["gesperrt"] is True and s["gesperrt_bis"] is None


@pytest.mark.parametrize("sshd_rc, f2b_rc, fehler, gesperrt", [
    (3, None, ["journal-sshd"], False), (None, 1, ["fail2ban"], None), (3, 255, ["journal-sshd", "fail2ban"], None),
])
def test_pruefen_quelle_scheitert(quellen, sshd_rc, f2b_rc, fehler, gesperrt):
    _setzen(quellen, sshd=[(T - 60, f"Accepted password for nasbackup from {NAS} port 1 ssh2")], sshd_rc=sshd_rc, f2b_rc=f2b_rc)
    s = _pruefen(quellen)
    assert s["fehler"] == fehler and s["gesperrt"] is gesperrt


def test_pruefen_quelle_fehlt(tmp_path):
    s = p.pruefen((str(tmp_path / "gibt-es-nicht"),), (str(tmp_path / "auch-nicht"),), T)
    assert s["fehler"] == ["journal-sshd", "journal-abholung", "fail2ban"] and s["fehlversuche"] == 0 and s["letzte_anmeldung"] is None


def test_journal_ohne_eintraege_mit_rc_1(quellen):
    _setzen(quellen, sshd_rc=1)
    assert _pruefen(quellen)["fehler"] == []


def test_main_schreibt_status_atomar(quellen, tmp_path, monkeypatch):
    ersetzt = []
    echt = os.replace
    monkeypatch.setattr(p.os, "replace", lambda a, b: (ersetzt.append((a, b)), echt(a, b))[1])
    _setzen(quellen, sshd=[(T - 60, f"Accepted password for nasbackup from {NAS} port 1 ssh2")])
    ziel = tmp_path / "pruefung"
    ziel.mkdir()
    rc = p.main(journalctl=(sys.executable, str(quellen / "journalctl.py")), fail2ban=(sys.executable, str(quellen / "fail2ban.py")),
                status=str(ziel / "status.json"), uhr=lambda: T)
    assert rc == 0 and [x.name for x in ziel.iterdir()] == ["status.json"]
    assert json.loads((ziel / "status.json").read_text(encoding="ascii"))["letzte_anmeldung"] == "2026-12-02T04:19:00Z"
    assert len(ersetzt) == 1 and ersetzt[0][1] == str(ziel / "status.json") and ersetzt[0][0] != ersetzt[0][1]
    assert p.main(journalctl=(sys.executable, str(quellen / "journalctl.py")), fail2ban=(sys.executable, str(quellen / "fail2ban.py")),
                  status=str(tmp_path / "fehlt" / "status.json"), uhr=lambda: T) == 1


def test_pruefskript_aufbau():
    text = PRUEFEN.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "#!/usr/bin/python3 -I"
    baum = ast.parse(text)
    module = {n.module for n in ast.walk(baum) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(baum) if isinstance(n, ast.Import) for a in n.names}
    assert module <= {"__future__", "json", "os", "re", "subprocess", "sys", "time"}
    aufrufe = [n for n in ast.walk(baum) if isinstance(n, ast.Call)]
    assert not [k for n in aufrufe for k in n.keywords if k.arg == "shell"]
    assert not {ast.unparse(n.func) for n in aufrufe} & {"eval", "exec", "os.system", "os.popen"}
    assert p.INSTALLIERT == "/usr/local/lib/dk-sicherung/dk_sicherung_pruefen.py" and p.STATUS == "/var/lib/dk-sicherung/pruefung/status.json"


# --- 3. Einheiten des Prüf-Timers ---------------------------------------------------------------------------------------------------------------

def _einheit(name):
    zeilen = (SERVER / name).read_text(encoding="utf-8").splitlines()
    return [z.strip() for z in zeilen if z.strip() and not z.startswith("#")]


def test_einheiten_des_pruef_timers():
    dienst = _einheit("dk-sicherung-pruefen.service")
    assert f"ExecStart={p.INSTALLIERT}" in dienst and "Type=oneshot" in dienst
    assert not [z for z in dienst if z.startswith(("User=", "Group="))]          # als root: Journal und fail2ban
    assert {"NoNewPrivileges=true", "PrivateTmp=true", "ProtectSystem=full", "ProtectHome=true"} <= set(dienst)
    timer = _einheit("dk-sicherung-pruefen.timer")
    assert "OnCalendar=*-*-* *:05:00" in timer and "WantedBy=timers.target" in timer and "Persistent=true" in timer


# --- seit 1.11.64: Art der Sicherung ---------------------------------------------------------------------------------------------------------------

@mit_bash
def test_zeitplan_und_hand(welt):
    """„--zeitplan“ (nur die Zeile des Zeitplans) setzt „zeitplan“; ein Lauf ohne (update.sh, von Hand) ersetzt die Sicherung des Zeitplans nicht."""
    assert _backup(welt, "--zeitplan").returncode == 0
    s = _status(welt)
    assert s["letzte"]["art"] == "zeitplan" and s["zeitplan"] == s["gelungen"] == {k: s["letzte"][k] for k in ("beginn", "ende", "stempel")}
    nacht = s["zeitplan"]
    time.sleep(1.1)                                                       # der nächste Lauf bekommt einen eigenen Stempel
    assert _backup(welt).returncode == 0
    s = _status(welt)
    assert s["letzte"]["art"] == "hand" and s["gelungen"]["stempel"] == s["letzte"]["stempel"] != nacht["stempel"] and s["zeitplan"] == nacht
    assert _backup(welt, "--zeitplan", DK_TEST_PG_RC="2").returncode == 2  # gescheitert: die Sicherung des Zeitplans bleibt
    s = _status(welt)
    assert s["letzte"]["art"] == "zeitplan" and s["letzte"]["rc"] == 2 and s["zeitplan"] == nacht


@mit_bash
@pytest.mark.parametrize("argument", ["--Zeitplan", "zeitplan", "--zeitplan=ja", "-z"])
def test_nur_genau_zeitplan(welt, argument):
    assert _backup(welt, argument).returncode == 0
    s = _status(welt)
    assert s["letzte"]["art"] == "hand" and s["zeitplan"] is None
