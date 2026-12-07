"""Version 1.11.80 (NAS-Sicherung N-3c): die Frist der Sicherungen in scripts/server/backup.sh -- im Ordner bleiben die täglichen Stände 30 Tage und je
Monat ein Stand 12 Monate, gerechnet nach dem Stempel im Namen; alles andere wie bis 1.11.79 nach 14 Tagen (NAS-4, NAS-5 „F2 mit Imagesicherung“, Antworten
des Betriebs vom 04.12.2026; Archiv „NAS-Sicherung“, „Umsetzung 1.11.80“).

Teil 1 ruft den Python-Teil von frist_anwenden() genau so, wie backup.sh ihn ruft (der Text aus der Datei, über stdin, mit festem Stempel) -- die Grenzen
auf den Tag genau. Teil 2 lässt backup.sh als Ganzes in der Testwelt laufen (tests/sicherung_welt.py, echtes age), mit Ständen weit weg von jeder Grenze
(die Bash von Git nimmt die Uhr des Rechners).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pytest

from tests.sicherung_welt import BACKUP, abgelegt, backup, mit_age, schluessel, status, welt_bauen

TEILE = ("db_{}.sql.gz.age", "data_{}.tar.gz.age", "env_{}.age")
HEUTE = "20271215-020000"           # Lauf am 15.12.2027 (Teil 1)


def _code() -> str:
    """Der Python-Teil von frist_anwenden() wörtlich aus backup.sh."""
    text = BACKUP.read_bytes().decode("utf-8").replace("\r\n", "\n")
    kopf = "frist_anwenden() {\n    python3 -I - \"$ZIEL\" \"$STAMP\" <<'PY'\n"
    assert text.count(kopf) == 1
    return text.split(kopf, 1)[1].split("\nPY\n}\n", 1)[0] + "\n"


def _frist(ziel: Path, stempel: str = HEUTE) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", "-", str(ziel), stempel], input=_code().encode("utf-8"), capture_output=True, timeout=60)


def _stand(ziel: Path, stempel: str, teile=TEILE) -> None:
    for t in teile:
        (ziel / t.format(stempel)).write_bytes(b"x")


def _alt(pfad: Path, tage: float) -> Path:
    """Die Datei (angelegt, wenn sie fehlt) mit einer Zeit vor tage Tagen."""
    if not pfad.exists():
        pfad.write_bytes(b"x")
    t = time.time() - tage * 86400
    os.utime(pfad, (t, t))
    return pfad


def _staende(ziel: Path) -> list[str]:
    """Die Stempel im Ordner, je Stempel mit der Zahl seiner Dateien, wenn es nicht drei sind."""
    je = {}
    for x in ziel.iterdir():
        m = re.fullmatch(r"(db|data|env)_([0-9]{8}-[0-9]{6})\..*age", x.name)
        if m:
            je[m.group(2)] = je.get(m.group(2), 0) + 1
    return sorted(st if n == 3 else f"{st}/{n}" for st, n in je.items())


@pytest.fixture
def ziel(tmp_path):
    z = tmp_path / "backups"
    z.mkdir()
    _stand(z, HEUTE)
    return z


def _ok(aus: subprocess.CompletedProcess) -> None:
    assert aus.returncode == 0, aus.stderr.decode("utf-8", "replace")
    assert aus.stdout == b""                       # auf stdout steht in backup.sh nur „Backup fertig“


# --- 1. Die Regel, auf den Tag genau --------------------------------------------------------------------------------------------------------------

def test_taeglich_30_tage(ziel):
    # 15.11. liegt 30 Tage vor dem 15.12. -- weg; der 16.11. (29 Tage) bleibt; der 10.11. bleibt als Monatsstand des Novembers
    for st in ("20271110-020000", "20271115-020000", "20271116-020000", "20271214-020000"):
        _stand(ziel, st)
    _ok(_frist(ziel))
    assert _staende(ziel) == ["20271110-020000", "20271116-020000", "20271214-020000", HEUTE]


def test_monatsstand_12_monate(ziel):
    # je Monat ein Stand am 3., Oktober 2026 bis November 2027: Dezember 2026 liegt 12 Monate vor dem Dezember 2027 -- weg; Januar 2027 (11) bleibt
    monate = [(2026, 10), (2026, 11), (2026, 12)] + [(2027, m) for m in range(1, 12)]
    for j, m in monate:
        _stand(ziel, f"{j}{m:02d}03-020000")
    _ok(_frist(ziel))
    assert _staende(ziel) == [f"2027{m:02d}03-020000" for m in range(1, 12)] + [HEUTE]


def test_monatsstand_ist_die_aelteste_vollstaendige(ziel):
    _stand(ziel, "20270601-010000", TEILE[:2])        # unvollständig (env fehlt) -- nie Monatsstand
    for st in ("20270602-020000", "20270602-143000", "20270603-020000", "20270615-020000"):
        _stand(ziel, st)
    _ok(_frist(ziel))
    assert _staende(ziel) == ["20270602-020000", HEUTE]


def test_unvollstaendig_bleibt_30_tage(ziel):
    _stand(ziel, "20270910-020000", TEILE[1:])        # nur unvollständige im September: kein Monatsstand, weg
    _stand(ziel, "20271201-020000", TEILE[:1])        # 14 Tage alt: bleibt wie jeder tägliche Stand
    _ok(_frist(ziel))
    assert _staende(ziel) == ["20271201-020000/1", HEUTE]


def test_nach_dem_stempel_nicht_nach_der_zeit_der_datei(ziel):
    _stand(ziel, "20271205-020000")
    _stand(ziel, "20271001-020000")
    _stand(ziel, "20271002-020000")
    for t in TEILE:
        _alt(ziel / t.format("20271205-020000"), 400)   # Zeit der Datei alt, Stempel jung: bleibt
        os.utime(ziel / t.format("20271002-020000"))     # Zeit der Datei jetzt, Stempel 74 Tage und nicht Monatsstand: weg
    _ok(_frist(ziel))
    assert _staende(ziel) == ["20271001-020000", "20271205-020000", HEUTE]


def test_zukunft_bleibt(ziel):
    _stand(ziel, "20280105-020000")
    _stand(ziel, "20280110-020000")                   # nicht Monatsstand: bleibt nur, weil sein Tag nach dem Lauf liegt
    _ok(_frist(ziel))
    assert _staende(ziel) == [HEUTE, "20280105-020000", "20280110-020000"]


def test_andere_dateien_nach_14_tagen_wie_bisher(ziel):
    (ziel / "unter").mkdir()
    weg = [_alt(ziel / "db_20271101-020000.sql.gz", 15), _alt(ziel / "data_20271101-020000.tar.gz", 20), _alt(ziel / "notiz.txt", 15.2),
           _alt(ziel / "db_20271340-020000.sql.gz.age", 20),            # kein Datum: wie jede andere Datei
           _alt(ziel / "db_20200101-020000.age", 15), _alt(ziel / "unter" / "x.bin", 30)]
    bleibt = [_alt(ziel / "plantafel_20271201-020000.tar.gz", 14.9),       # find -mtime +14: erst ab 15 ganzen Tagen
              _alt(ziel / "db_20200101-020000.age.teil", 3), _alt(ziel / "unter" / "y.bin", 3)]
    _ok(_frist(ziel))
    assert [p.name for p in weg if p.exists()] == []
    assert [p.name for p in bleibt if not p.exists()] == []
    assert (ziel / "unter").is_dir()                  # Ordner bleiben (wie find -type f)
    assert _staende(ziel) == [HEUTE]


def test_ohne_die_sicherung_dieses_laufs_nichts_geloescht(tmp_path):
    z = tmp_path / "backups"
    z.mkdir()
    _stand(z, "20260101-020000")
    alt = _alt(z / "notiz.txt", 100)
    _stand(z, HEUTE, TEILE[:2])                       # env fehlt
    aus = _frist(z)
    assert aus.returncode == 1 and aus.stdout == b""
    assert f"Sicherung {HEUTE} liegt nicht vollständig" in aus.stderr.decode("utf-8")
    assert _staende(z) == ["20260101-020000", f"{HEUTE}/2"] and alt.exists()
    aus = _frist(z, "20271215-020001")                # ein anderer Stempel: ebenso
    assert aus.returncode == 1 and _staende(z) == ["20260101-020000", f"{HEUTE}/2"]


def test_stempel_kein_datum(ziel):
    _stand(ziel, "20260101-020000")
    aus = _frist(ziel, "20271399-020000")
    assert aus.returncode == 1 and "ist kein Datum" in aus.stderr.decode("utf-8") and "20260101-020000" in _staende(ziel)


def test_links_folgt_sie_nicht(ziel, tmp_path):
    draussen = tmp_path / "draussen"
    draussen.mkdir()
    ziel_datei = _alt(draussen / "wichtig.txt", 100)
    try:
        os.symlink(ziel_datei, ziel / "db_20260101-020000.sql.gz.age")
        os.symlink(draussen, ziel / "ordner", target_is_directory=True)
    except (OSError, NotImplementedError) as e:
        pytest.skip(f"keine Links auf diesem Rechner: {e}")
    _ok(_frist(ziel))
    assert ziel_datei.exists() and (ziel / "db_20260101-020000.sql.gz.age").is_symlink() and (ziel / "ordner").is_symlink()


class _Link:
    """Ein Eintrag von os.scandir(), der ein Link ist (auf Windows ohne Recht für Links nicht echt anzulegen): name im Ordner, path das echte Ziel --
    gefolgt sähe er aus wie dieses (Datei oder Ordner)."""

    def __init__(self, name: str, ziel: Path):
        self.name, self.path, self._ordner = name, str(ziel), ziel.is_dir()

    def is_symlink(self):
        return True

    def is_dir(self, follow_symlinks=True):
        return follow_symlinks and self._ordner

    def is_file(self, follow_symlinks=True):
        return follow_symlinks and not self._ordner


def test_links_folgt_sie_nicht_nachgestellt(ziel, monkeypatch):
    """Wie test_links_folgt_sie_nicht, auf jedem Rechner: der Python-Teil im selben Prozess, Links von os.scandir() und os.path.islink() nachgestellt,
    os.remove() nur mitgeschrieben."""
    (ziel / "unter").mkdir()
    in_unter = _alt(ziel / "unter" / "link-auf-etwas", 100)
    echte = list(os.scandir(ziel))
    draussen = ziel.parent / "draussen"
    draussen.mkdir()
    links = [_Link("db_20260101-020000.sql.gz.age", _alt(draussen / "wichtig.txt", 100)),     # gefolgt: ein alter Stand
             _Link("ordner", draussen)]                                                     # gefolgt: ein Ordner mit alter Datei
    entfernt = []
    echt_islink, echt_scandir = os.path.islink, os.scandir
    monkeypatch.setattr(os, "scandir", lambda pfad: iter(echte + links) if str(pfad) == str(ziel) else echt_scandir(pfad))  # os.walk() nimmt den echten
    monkeypatch.setattr(os.path, "islink", lambda pfad: str(pfad) == str(in_unter) or echt_islink(pfad))
    monkeypatch.setattr(os, "remove", entfernt.append)
    monkeypatch.setattr(sys, "argv", ["-", str(ziel), HEUTE])
    exec(compile(_code(), "frist_anwenden", "exec"), {"__name__": "__main__"})
    assert entfernt == []


# --- 2. Der Aufbau in backup.sh -------------------------------------------------------------------------------------------------------------------

def test_aufbau():
    text = BACKUP.read_bytes().decode("utf-8").replace("\r\n", "\n")
    code = "\n".join(z for z in text.splitlines() if not z.lstrip().startswith("#"))
    assert "-mtime" not in code and 'find "$ZIEL"' not in code          # bis 1.11.79: find "$ZIEL" -type f -mtime +14 -delete
    assert code.count("\nfrist_anwenden\n") == 1
    # die Frist nur nach einer gelungenen Sicherung: nach dem Verschieben in den Ordner, vor „Backup fertig“
    mv = code.index('mv "$TMP/db_$STAMP.sql.gz.age" "$TMP/data_$STAMP.tar.gz.age" "$TMP/env_$STAMP.age" "$ZIEL/"\n')
    assert mv < code.index("\nfrist_anwenden\n") < code.index('echo "Backup fertig: $STAMP"')
    assert "TAGE, MONATE, SONST_TAGE = 30, 12, 14\n" in _code()


# --- 3. backup.sh als Ganzes ----------------------------------------------------------------------------------------------------------------------

def _monat(tag: date, zurueck: int, am: int) -> str:
    j, m = divmod(tag.year * 12 + tag.month - 1 - zurueck, 12)
    return f"{j}{m + 1:02d}{am:02d}-020000"


@mit_age
def test_backup_sh_mit_frist(tmp_path):
    _, a = schluessel(tmp_path / "schluessel", "a")
    _, b = schluessel(tmp_path / "schluessel", "b")
    welt = welt_bauen(tmp_path / "welt", f"# A\n{a}\n# B\n{b}\n")
    z = welt / "home/tobias/backups"
    heute = date.today()                                       # weit weg von jeder Grenze: die Uhr der Bash darf einen Tag abweichen
    jung = (heute - timedelta(days=3)).strftime("%Y%m%d") + "-020000"
    sehr_alt = _monat(heute, 14, 15)                            # 13 oder 14 Monate: weg
    mitte, mitte_spaeter, mitte_frueh = _monat(heute, 6, 15), _monat(heute, 6, 20), _monat(heute, 6, 10)
    for st in (jung, sehr_alt, mitte, mitte_spaeter):
        _stand(z, st)
    _stand(z, mitte_frueh, TEILE[:1])                            # unvollständig: nie Monatsstand
    klartext_alt, klartext_jung = _alt(z / "db_20261101-020000.sql", 20), _alt(z / "data_20261201-020000.tar.gz", 10)
    aus = backup(welt)
    assert aus.returncode == 0, aus.stderr.decode("utf-8", "replace")
    assert re.fullmatch(rb"Backup fertig: [0-9]{8}-[0-9]{6}\n", aus.stdout)
    st = aus.stdout.decode().strip().removeprefix("Backup fertig: ")
    assert _staende(z) == sorted([jung, mitte, st])
    assert not klartext_alt.exists() and klartext_jung.exists()
    assert status(welt)["letzte"]["rc"] == 0
    assert sorted(abgelegt(welt)) == sorted([t.format(s) for s in (jung, mitte, st) for t in TEILE] + [klartext_jung.name])
