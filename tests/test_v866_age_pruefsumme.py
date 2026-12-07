"""Version 1.11.77 (NAS-Sicherung N-3b, Frage N3b-1, Antwort des Betriebs vom 07.12.2026: Variante 2): age 1.4.0 von der Release-Seite in /usr/local/bin,
Post-Quanten-Schlüssel; update.sh vergleicht die Prüfsumme (scripts/pruefe_einheiten.py::age_pruefen(), Soll aus scripts/server/age.sha256).

    Datei        age.sha256: genau zwei Zeilen im Format von sha256sum (LF, kein Kommentar -- sha256sum -c am Server): die Datei von der Release-Seite
                 (age-v1.4.0-linux-amd64.tar.gz, Prüfsumme wie GitHub sie angibt) und age/age daraus; .gitattributes hält sie bei LF
    Release      gegen die heruntergeladene Datei von der Release-Seite (ERP_TEST_AGE_RELEASE, sonst %LOCALAPPDATA%\\age-portable\\v1.4.0\\linux-amd64\\
                 age-v1.4.0-linux-amd64.tar.gz; ohne sie übersprungen): beide Zeilen stimmen, die echte Datei besteht age_pruefen()
    Vergleich    gleich, fehlt, weicht ab, nicht lesbar; age.sha256 kaputt -- je eine Meldung ohne Befehl, nichts geschrieben
    backup.sh    ruft age nur als AGE=/usr/local/bin/age (derselbe Ort wie pruefe_einheiten.AGE); fehlt es, entsteht nichts
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import subprocess
import tarfile
from pathlib import Path

import pytest

from tests import sicherung_welt as sw

ROOT = sw.ROOT
PRUEFSUMMEN = sw.SERVER / "age.sha256"
# Angabe von GitHub für die Datei von der Release-Seite (API der Release v1.4.0, Feld „digest“, abgerufen am 07.12.2026); age/age daraus selbst gerechnet
GITHUB_RELEASE = ("age-v1.4.0-linux-amd64.tar.gz", "63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd")

_spec = importlib.util.spec_from_file_location("pruefe_einheiten_v866", ROOT / "scripts" / "pruefe_einheiten.py")
pe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pe)

FEHLT = "!!! age 1.4.0 ist nicht installiert (/usr/local/bin/age fehlt) -- Einrichtung in den Server-Schritten."
KAPUTT = "!!! scripts/server/age.sha256 fehlt oder hat nicht genau die zwei Zeilen von sha256sum -- age nicht geprüft."


def _release_datei() -> Path | None:
    kandidaten = []
    if os.environ.get("ERP_TEST_AGE_RELEASE"):
        kandidaten.append(Path(os.environ["ERP_TEST_AGE_RELEASE"]))
    if os.environ.get("LOCALAPPDATA"):
        kandidaten.append(Path(os.environ["LOCALAPPDATA"]) / "age-portable" / "v1.4.0" / "linux-amd64" / "age-v1.4.0-linux-amd64.tar.gz")
    return next((k for k in kandidaten if k.is_file()), None)


def _stand(ordner: Path) -> dict[str, bytes]:
    return {p.relative_to(ordner).as_posix(): (p.read_bytes() if p.is_file() else b"<ordner>") for p in sorted(ordner.rglob("*"))}


# --- 1. die Datei im Repo ----------------------------------------------------------------------------------------------------------------------------

def test_pruefsummen_datei():
    roh = PRUEFSUMMEN.read_bytes()
    assert b"\r" not in roh and roh.endswith(b"\n") and roh.isascii()
    zeilen = roh.decode("ascii").split("\n")
    assert len(zeilen) == 3 and zeilen[2] == ""
    paare = [re.fullmatch(r"([0-9a-f]{64})  (\S+)", z).groups()[::-1] for z in zeilen[:2]]
    assert paare[0] == GITHUB_RELEASE and paare[1][0] == "age/age"
    assert pe.age_soll() == ("1.4.0", paare[1][1])
    assert pe.AGE_PRUEFSUMMEN == PRUEFSUMMEN.name


def test_lf_ueber_gitattributes():
    """Auch eine frische Arbeitskopie unter Windows (core.autocrlf=true) bekommt beide Dateien mit LF -- sha256sum -c und backup.sh lesen die rohen Bytes."""
    aus = subprocess.run(["git", "check-attr", "eol", "--", "scripts/server/age.sha256", "scripts/server/sicherung-empfaenger.txt"], cwd=ROOT,
                         capture_output=True, text=True, check=True)
    assert aus.stdout.splitlines() == ["scripts/server/age.sha256: eol: lf", "scripts/server/sicherung-empfaenger.txt: eol: lf"]


@pytest.mark.skipif(_release_datei() is None, reason="Datei von der Release-Seite nicht da (ERP_TEST_AGE_RELEASE, siehe Kopf)")
def test_gegen_die_datei_der_release_seite(tmp_path):
    datei = _release_datei()
    assert hashlib.sha256(datei.read_bytes()).hexdigest() == GITHUB_RELEASE[1]       # die heruntergeladene Datei ist die von GitHub angegebene
    with tarfile.open(datei, mode="r:gz") as tar:
        age = tar.extractfile("age/age").read()
    assert hashlib.sha256(age).hexdigest() == pe.age_soll()[1]
    wurzel = tmp_path / "wurzel"
    ziel = pe._auf_dem_server(wurzel, pe.AGE)
    ziel.parent.mkdir(parents=True)
    ziel.write_bytes(age)
    assert pe.age_pruefen(wurzel) == []                                              # Soll aus dem Repo, nichts eingespeist


# --- 2. der Vergleich ---------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fall", ["gleich", "fehlt", "weicht ab", "nicht lesbar"])
def test_vergleich(tmp_path, fall):
    wurzel = tmp_path / "wurzel"
    ziel = pe._auf_dem_server(wurzel, pe.AGE)
    ziel.parent.mkdir(parents=True)
    soll = ("1.4.0", hashlib.sha256(b"geprueft").hexdigest())
    if fall == "gleich":
        ziel.write_bytes(b"geprueft")
    elif fall == "weicht ab":
        ziel.write_bytes(b"anders")
    elif fall == "nicht lesbar":
        ziel.mkdir()                                                                 # ein Ordner statt der Datei
    vorher = _stand(wurzel)
    zeilen = pe.age_pruefen(wurzel, soll=soll)
    assert _stand(wurzel) == vorher                                                  # nichts geschrieben, nichts installiert
    if fall == "gleich":
        assert zeilen == []
    elif fall == "fehlt":
        assert zeilen == [FEHLT]
    elif fall == "weicht ab":
        assert zeilen == [
            "!!! /usr/local/bin/age hat nicht die Prüfsumme aus dem Repo -- nicht die geprüfte Datei von der Release-Seite (age 1.4.0).",
            f"    Ist:  {hashlib.sha256(b'anders').hexdigest()}",
            f"    Soll: {soll[1]}   (scripts/server/age.sha256, Zeile age/age)",
            "    Neu einrichten wie in den Server-Schritten (Datei von der Release-Seite, sha256sum -c, install)."]
    else:
        assert len(zeilen) == 1 and zeilen[0].startswith("!!! /usr/local/bin/age nicht lesbar (") and zeilen[0].endswith(").")


TAR = f"{GITHUB_RELEASE[1]}  {GITHUB_RELEASE[0]}\n"
AGE_ZEILE = f"{'a' * 64}  age/age\n"


@pytest.mark.parametrize("inhalt, gilt", [
    (TAR + AGE_ZEILE, True),
    (AGE_ZEILE + TAR, True),                                                         # die Reihenfolge zählt nicht
    (None, False),                                                                   # Datei fehlt
    (AGE_ZEILE, False),                                                              # nur eine Zeile
    (TAR + AGE_ZEILE + AGE_ZEILE, False),
    ((TAR + AGE_ZEILE).replace("\n", "\r\n"), False),                                # CR -- sha256sum -c läse es als Teil des Namens
    ("# age 1.4.0\n" + TAR + AGE_ZEILE, False),                                      # Kommentar
    (TAR + AGE_ZEILE.upper().replace("AGE/AGE", "age/age"), False),                  # Großbuchstaben
    (TAR + AGE_ZEILE.rstrip("\n"), False),                                           # ohne Zeilenende
    (TAR.replace("linux-amd64", "linux-arm64") + AGE_ZEILE, False),                  # andere Datei der Release-Seite
    (TAR + AGE_ZEILE.replace("age/age", "age/age-keygen"), False),
    (TAR + AGE_ZEILE.replace("  ", " "), False),                                     # ein Leerzeichen statt zwei
])
def test_pruefsummen_im_repo_kaputt(tmp_path, inhalt, gilt):
    ordner = tmp_path / "server"
    ordner.mkdir()
    if inhalt is not None:
        (ordner / "age.sha256").write_bytes(inhalt.encode("ascii"))
    wurzel = tmp_path / "wurzel"
    ziel = pe._auf_dem_server(wurzel, pe.AGE)
    ziel.parent.mkdir(parents=True)
    ziel.write_bytes(b"irgendwas")
    if gilt:
        assert pe.age_soll(ordner) == ("1.4.0", "a" * 64)
        assert pe.age_pruefen(wurzel, ordner)[0].startswith("!!! /usr/local/bin/age hat nicht die Prüfsumme aus dem Repo")
    else:
        assert pe.age_soll(ordner) is None
        assert pe.age_pruefen(wurzel, ordner) == [KAPUTT]


# --- 3. backup.sh ruft nur die geprüfte Datei ----------------------------------------------------------------------------------------------------------

def test_backup_sh_ruft_den_geprueften_ort():
    text = sw.BACKUP.read_bytes().decode("utf-8").replace("\r\n", "\n")
    assert text.count("\nAGE=/usr/local/bin/age\n") == 1 and pe.AGE == "/usr/local/bin/age"


@sw.mit_age
def test_backup_ohne_age_entsteht_nichts(tmp_path):
    a, b = (sw.schluessel(tmp_path / "schluessel", n)[1] for n in ("a", "b"))
    welt = sw.welt_bauen(tmp_path / "server", f"# A\n{a}\n# B\n{b}\n")
    (welt / "bin" / "age").unlink()                                                  # /usr/local/bin/age fehlt (das Paket aus Ubuntu nähme backup.sh nie)
    aus = sw.backup(welt)
    fehler = aus.stderr.decode("utf-8", "replace")
    assert aus.returncode == 1 and "/bin/age fehlt (age 1.4.0 von der Release-Seite) -- Sicherung" in fehler and "nicht angelegt" in fehler, fehler
    assert not (welt / "log/pg_dump.txt").exists() and sw.abgelegt(welt) == [] and sw.liegen_geblieben(welt) == []
    assert sw.status(welt)["letzte"]["rc"] == 1
