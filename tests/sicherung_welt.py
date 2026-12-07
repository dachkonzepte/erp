"""Testwelt für scripts/server/backup.sh (seit 1.11.76 aus tests/test_v851_sicherung_status.py herausgezogen, N-3b).

backup.sh läuft in der Bash von Git für Windows als Kindprozess -- mit nachgebautem pg_dump, setfacl und python3 (der Python des Tests) und dem ECHTEN age
(seit 1.11.76), auf einer Kopie, in der nur die festen Pfade auf einen Ordner des Tests zeigen; tar, gzip, find, date kommen aus Git.

age: ERP_TEST_AGE (Pfad zu age bzw. age.exe), sonst unter Windows %LOCALAPPDATA%\\age-portable\\v1.4.0\\entpackt\\age\\age.exe (von der Release-Seite,
SHA-256 gegen die Angabe von GitHub geprüft, nicht im Repo), sonst age im Suchpfad. age-keygen liegt daneben. Ohne age überspringen die Tests mit Grund.
Seit 1.11.77 ruft backup.sh age nur als /usr/local/bin/age -- die Kopie zeigt mit AGE auf die Hülle in bin/.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "scripts" / "server"
BACKUP = SERVER / "backup.sh"


def _bash() -> str | None:
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")
    if not git:
        return None
    for teil in (("usr", "bin", "bash.exe"), ("bin", "bash.exe")):   # usr/bin zuerst: bin/bash.exe ist ein Starter, der usr/bin vor PATH setzt
        for oben in Path(git).resolve().parents:
            kandidat = oben.joinpath(*teil)
            if kandidat.exists():
                return str(kandidat)
    return None


def _age() -> tuple[str | None, str | None]:
    kandidaten = []
    if os.environ.get("ERP_TEST_AGE"):
        kandidaten.append(Path(os.environ["ERP_TEST_AGE"]))
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        kandidaten.append(Path(os.environ["LOCALAPPDATA"]) / "age-portable" / "v1.4.0" / "entpackt" / "age" / "age.exe")
    if shutil.which("age"):
        kandidaten.append(Path(shutil.which("age")))
    for age in kandidaten:
        keygen = age.with_name("age-keygen.exe" if age.suffix == ".exe" else "age-keygen")
        if age.is_file() and keygen.is_file():
            return str(age), str(keygen)
    return None, None


BASH = _bash()
AGE, AGE_KEYGEN = _age()
mit_bash = pytest.mark.skipif(BASH is None, reason="keine Bash (Git für Windows) gefunden")
mit_age = pytest.mark.skipif(BASH is None or AGE is None, reason="keine Bash oder kein age (ERP_TEST_AGE, siehe tests/sicherung_welt.py)")

FESTE_PFADE = ["ZIEL=/home/tobias/backups\n", "TMP=/home/tobias/backups-unfertig\n", "-C /home/tobias erp-data",
               "STATUS=/var/lib/dk-sicherung/sicherung/status.json\n", "EMPFAENGER=/etc/dk-sicherung/empfaenger.txt\n",
               "ENV_DATEI=/home/tobias/erp/.env\n", "export PATH=/usr/local/bin:/usr/bin:/bin\n", "AGE=/usr/local/bin/age\n"]
ENV_INHALT = b"ERP_ENV=production\nERP_SECRET_KEY=erfunden-nur-fuer-den-test\nDATABASE_URL=postgresql+psycopg://erp:erfunden@localhost/dachkonzepte\n"


def posix(pfad: Path) -> str:
    """C:\\x\\y -> /c/x/y für die Bash von Git (tar läse „C:“ sonst als entfernten Rechner)."""
    text = pfad.as_posix()
    if os.name == "nt" and len(text) > 1 and text[1] == ":":
        return f"/{text[0].lower()}{text[2:]}"
    return text


FAKE_PG_DUMP = r'''#!/bin/sh
echo "$@" >> "$DK_TEST_LOG/pg_dump.txt"
[ -n "$DK_TEST_PG_RC" ] && exit "$DK_TEST_PG_RC"
echo "-- Inhalt des Auszugs"
[ -n "$DK_TEST_PG_UNVOLLSTAENDIG" ] || echo "-- PostgreSQL database dump complete"
exit 0
'''
FAKE_SETFACL = '#!/bin/sh\necho "$@" >> "$DK_TEST_LOG/setfacl.txt"\n'
# Hülle um das echte age: zählt die Aufrufe; DK_TEST_NUR_EINER verschlüsselt Dateien nur für diesen einen Empfänger, DK_TEST_KLARTEXT kopiert sie
# unverschlüsselt, DK_TEST_KLASSISCH („<Empfänger> <Empfänger>“, seit 1.11.77) verschlüsselt sie für zwei klassische Schlüssel -- alles muss die Prüfung
# des Kopfs abfangen.
AGE_HUELLE = r'''#!/bin/sh
echo "$1" >> "$DK_TEST_LOG/age.txt"
if [ "$1" = "-R" ] && [ "$3" = "-o" ]; then
    if [ -n "$DK_TEST_KLARTEXT" ]; then cat "$5" > "$4"; exit 0; fi
    if [ -n "$DK_TEST_NUR_EINER" ]; then shift 2; exec "{age}" -r "$DK_TEST_NUR_EINER" "$@"; fi
    if [ -n "$DK_TEST_KLASSISCH" ]; then shift 2; exec "{age}" -r "${DK_TEST_KLASSISCH%% *}" -r "${DK_TEST_KLASSISCH##* }" "$@"; fi
fi
exec "{age}" "$@"
'''


def schluessel(ordner: Path, name: str, *, pq: bool = True) -> tuple[Path, str]:
    """Ein Schlüsselpaar mit dem echten age-keygen: (Datei des privaten Schlüssels, Empfänger „age1…“)."""
    ordner.mkdir(parents=True, exist_ok=True)
    datei = ordner / f"{name}.key"
    subprocess.run([AGE_KEYGEN, *([] if pq else ["-pq=false"]), "-o", str(datei)], check=True, capture_output=True, timeout=60)
    empfaenger = subprocess.run([AGE_KEYGEN, "-y", str(datei)], check=True, capture_output=True, timeout=60).stdout.decode("ascii").strip()
    assert empfaenger.startswith("age1pq1" if pq else "age1") and "\n" not in empfaenger
    return datei, empfaenger


def entschluesseln(datei: Path, schluessel_datei: Path) -> subprocess.CompletedProcess:
    return subprocess.run([AGE, "-d", "-i", str(schluessel_datei), str(datei)], capture_output=True, timeout=120)


def welt_bauen(basis: Path, empfaenger: str | bytes | None) -> Path:
    """Ordner des Servers unter basis, backup.sh mit umgebogenen Pfaden, Attrappen in bin/. empfaenger: Inhalt der Empfängerdatei (None: keine Datei)."""
    for ordner in ("home/tobias/erp-data/projekte", "home/tobias/erp", "home/tobias/backups", "var/lib/dk-sicherung/sicherung", "etc/dk-sicherung", "bin", "log"):
        (basis / ordner).mkdir(parents=True)
    (basis / "home/tobias/erp-data/projekte/a.txt").write_text("Inhalt A", encoding="utf-8")
    (basis / "home/tobias/erp-data/b.bin").write_bytes(os.urandom(2048))
    (basis / "home/tobias/erp/.env").write_bytes(ENV_INHALT)
    if empfaenger is not None:
        (basis / "etc/dk-sicherung/empfaenger.txt").write_bytes(empfaenger.encode("utf-8") if isinstance(empfaenger, str) else empfaenger)
    text = BACKUP.read_bytes().decode("utf-8").replace("\r\n", "\n")
    for fest in FESTE_PFADE:
        assert text.count(fest) == 1, fest
    b = posix(basis)
    text = (text.replace("ZIEL=/home/tobias/backups\n", f"ZIEL={b}/home/tobias/backups\n")
            .replace("TMP=/home/tobias/backups-unfertig\n", f"TMP={b}/home/tobias/backups-unfertig\n")
            .replace("-C /home/tobias erp-data", f"-C {b}/home/tobias erp-data")
            .replace("STATUS=/var/lib/dk-sicherung/sicherung/status.json\n", f"STATUS={b}/var/lib/dk-sicherung/sicherung/status.json\n")
            .replace("EMPFAENGER=/etc/dk-sicherung/empfaenger.txt\n", f"EMPFAENGER={b}/etc/dk-sicherung/empfaenger.txt\n")
            .replace("ENV_DATEI=/home/tobias/erp/.env\n", f"ENV_DATEI={b}/home/tobias/erp/.env\n")
            .replace("export PATH=/usr/local/bin:/usr/bin:/bin\n", "# Suchpfad: der des Tests\n")
            .replace("AGE=/usr/local/bin/age\n", f"AGE={b}/bin/age\n"))
    (basis / "backup.sh").write_bytes(text.encode("utf-8"))
    (basis / "bin" / "pg_dump").write_bytes(FAKE_PG_DUMP.encode())
    (basis / "bin" / "setfacl").write_bytes(FAKE_SETFACL.encode())
    (basis / "bin" / "python3").write_bytes(f'#!/bin/sh\nexec "{posix(Path(sys.executable))}" "$@"\n'.encode())
    if AGE:
        (basis / "bin" / "age").write_bytes(AGE_HUELLE.replace("{age}", posix(Path(AGE))).encode())
    return basis


def backup(welt: Path, *argumente: str, **mehr) -> subprocess.CompletedProcess:
    git_bin = Path(BASH).parent
    pfade = [str(welt / "bin"), str(git_bin)] + ([str(git_bin.parent / "usr" / "bin")] if (git_bin.parent / "usr" / "bin").exists() else [])
    env = {"PATH": os.pathsep.join(pfade), "HOME": str(welt / "home" / "tobias"), "LANG": "C.UTF-8", "DK_TEST_LOG": posix(welt / "log"),
           **({"SYSTEMROOT": os.environ["SYSTEMROOT"]} if os.name == "nt" else {}), **mehr}
    return subprocess.run([BASH, posix(welt / "backup.sh"), *argumente], capture_output=True, env=env, timeout=180, cwd=str(welt))


def status(welt: Path):
    datei = welt / "var/lib/dk-sicherung/sicherung/status.json"
    return json.loads(datei.read_text(encoding="ascii")) if datei.exists() else None


def abgelegt(welt: Path) -> list[str]:
    return sorted(x.name for x in (welt / "home/tobias/backups").iterdir())


def liegen_geblieben(welt: Path) -> list[str]:
    unfertig = welt / "home/tobias/backups-unfertig"
    return sorted(x.name for x in unfertig.iterdir()) if unfertig.exists() else []
