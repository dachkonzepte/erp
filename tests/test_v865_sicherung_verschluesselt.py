"""Version 1.11.76 (NAS-Sicherung, Runde N-3b, Bauplan N-3 NAS-6, Antworten des Betriebs vom 04.12.2026): backup.sh verschlüsselt mit age für zwei
Empfänger (A im Büro, B außer Haus).

backup.sh läuft wie in test_v851 als Kindprozess in der Bash von Git, mit nachgebautem pg_dump und setfacl, aber dem ECHTEN age (tests/sicherung_welt.py):
jede Datei wird mit A und mit B entschlüsselt und mit dem Original verglichen -- mit Post-Quanten-Schlüsseln (Vorgabe von age ab 1.4.0). Dazu: ohne genau
zwei gültige Empfänger entsteht nichts, kein Klartext bleibt liegen, der Kopf jeder Datei nennt genau zwei Empfänger, nie ein privater Schlüssel im Repo,
pruefe_einheiten.py nennt die Empfängerdatei.
Seit 1.11.77 (N3b-1, Variante 2): nur Post-Quanten-Empfänger -- zwei klassische X25519-Schlüssel (age-keygen -pq=false) sind ein Fall „nichts entsteht“,
ein Kopf mit X25519 bricht ab; age nur über "$AGE" (tests/test_v866_age_pruefsumme.py für die Prüfsumme).
"""

from __future__ import annotations

import gzip
import importlib.util
import io
import re
import subprocess
import tarfile
from pathlib import Path

import pytest

from tests import sicherung_welt as sw

ROOT = sw.ROOT
EMPFAENGER_REPO = sw.SERVER / "sicherung-empfaenger.txt"
# Seit 1.11.79 stehen A und B des Betriebs im Repo; nur die Kommentare der Datei sind sie ohne Schlüssel (so stand sie bis 1.11.78 im Repo)
NUR_KOMMENTARE = "".join(z + "\n" for z in EMPFAENGER_REPO.read_bytes().decode("utf-8").split("\n") if z.startswith("#"))

_spec = importlib.util.spec_from_file_location("pruefe_einheiten_v865", ROOT / "scripts" / "pruefe_einheiten.py")
pe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pe)


@pytest.fixture(scope="module")
def schluessel(tmp_path_factory):
    """A und B je als Post-Quanten- und als klassisches Paar, dazu ein drittes PQ-Paar C (für „drei Empfänger“)."""
    if sw.AGE is None:
        return None
    ordner = tmp_path_factory.mktemp("schluessel")
    return {"pq": {n: sw.schluessel(ordner, f"pq_{n}") for n in ("a", "b", "c")},
            "klassisch": {n: sw.schluessel(ordner, f"kl_{n}", pq=False) for n in ("a", "b")}}


def _zeilen(*empfaenger: str) -> str:
    return "# A im Büro\n" + "".join(e + "\n" for e in empfaenger)


def _stempel(aus: subprocess.CompletedProcess) -> str:
    return aus.stdout.decode().strip().removeprefix("Backup fertig: ")


def _kopf(datei: Path) -> list[bytes]:
    zeilen = datei.read_bytes()[:65536].split(b"\n")
    ende = next(i for i, z in enumerate(zeilen) if z.startswith(b"--- "))
    return [z.split(b" ")[1] for z in zeilen[1:ende] if z.startswith(b"-> ")]


# --- 1. Rundreise mit A und mit B -------------------------------------------------------------------------------------------------------------------

@sw.mit_age
def test_rundreise_mit_a_und_b(tmp_path, schluessel):
    paare, typ = schluessel["pq"], b"mlkem768x25519"           # seit 1.11.77 nur Post-Quanten (zwei klassische: siehe Teil 2)
    welt = sw.welt_bauen(tmp_path / "server", _zeilen(paare["a"][1], paare["b"][1]))
    aus = sw.backup(welt)
    assert aus.returncode == 0, aus.stderr.decode("utf-8", "replace")
    st = _stempel(aus)
    assert sw.abgelegt(welt) == [f"data_{st}.tar.gz.age", f"db_{st}.sql.gz.age", f"env_{st}.age"]
    assert sw.liegen_geblieben(welt) == []                                       # kein Klartext, nichts Halbfertiges
    ziel = welt / "home/tobias/backups"
    for name in sw.abgelegt(welt):
        assert _kopf(ziel / name) == [typ, typ], name                             # genau zwei Empfänger, beide von der Art der Schlüssel
        assert not (ziel / name).read_bytes().startswith((b"--", b"\x1f\x8b", b"ERP_"))
    for wer in ("a", "b"):                                                        # jeder der beiden öffnet jede Datei allein
        db = sw.entschluesseln(ziel / f"db_{st}.sql.gz.age", paare[wer][0])
        assert db.returncode == 0, db.stderr
        text = gzip.decompress(db.stdout).decode()
        assert text == "-- Inhalt des Auszugs\n-- PostgreSQL database dump complete\n"
        daten = sw.entschluesseln(ziel / f"data_{st}.tar.gz.age", paare[wer][0])
        assert daten.returncode == 0, daten.stderr
        with tarfile.open(fileobj=io.BytesIO(daten.stdout), mode="r:gz") as tar:
            assert tar.extractfile("erp-data/projekte/a.txt").read() == b"Inhalt A"
            assert tar.extractfile("erp-data/b.bin").read() == (welt / "home/tobias/erp-data/b.bin").read_bytes()
        env = sw.entschluesseln(ziel / f"env_{st}.age", paare[wer][0])
        assert env.returncode == 0 and env.stdout == sw.ENV_INHALT
    # ein fremder Schlüssel öffnet nichts
    fremd = sw.entschluesseln(ziel / f"env_{st}.age", schluessel["pq"]["c"][0])
    assert fremd.returncode != 0 and fremd.stdout == b""
    # setfacl nur für die drei verschlüsselten Dateien
    assert (welt / "log/setfacl.txt").read_text().split() == ["-m", "u:nasbackup:r", *(f"{sw.posix(welt)}/home/tobias/backups-unfertig/{n}" for n in (
        f"db_{st}.sql.gz.age", f"data_{st}.tar.gz.age", f"env_{st}.age"))]
    # die Empfänger werden zuerst geprüft (ein Aufruf ohne -o), dann drei Dateien verschlüsselt
    assert (welt / "log/age.txt").read_text().split() == ["-R", "-R", "-R", "-R"]


@sw.mit_age
def test_sicherung_mit_den_empfaengern_aus_dem_repo(tmp_path):
    """Seit 1.11.79: mit der Empfängerdatei aus dem Repo (A und B des Betriebs) entsteht die Sicherung, im Kopf jeder Datei zwei Post-Quanten-
    Empfänger. Entschlüsseln kann der Test nicht -- die privaten Schlüssel gibt es nur auf den Sticks (Probe am Server mit A, am Rechner mit B)."""
    welt = sw.welt_bauen(tmp_path / "server", EMPFAENGER_REPO.read_bytes())
    aus = sw.backup(welt)
    assert aus.returncode == 0, aus.stderr.decode("utf-8", "replace")
    st = _stempel(aus)
    assert sw.abgelegt(welt) == [f"data_{st}.tar.gz.age", f"db_{st}.sql.gz.age", f"env_{st}.age"]
    assert sw.liegen_geblieben(welt) == []
    for name in sw.abgelegt(welt):
        assert _kopf(welt / "home/tobias/backups" / name) == [b"mlkem768x25519", b"mlkem768x25519"], name


# --- 2. ohne genau zwei gültige Empfänger entsteht nichts -----------------------------------------------------------------------------------------------

def _faelle(s):
    a, b, c = s["pq"]["a"][1], s["pq"]["b"][1], s["pq"]["c"][1]
    k, kb = s["klassisch"]["a"][1], s["klassisch"]["b"][1]
    return {
        "keine Datei": None,
        "nur Kommentare (wie im Repo bis 1.11.78)": NUR_KOMMENTARE,
        "nur einer": _zeilen(a),
        "drei": _zeilen(a, b, c),
        "zweimal derselbe": _zeilen(a, a),
        "privater Schlüssel statt Empfänger": _zeilen(a) + (s["pq"]["b"][0].read_text().splitlines()[-1] + "\n"),
        "Zeilenende CRLF": _zeilen(a, b).replace("\n", "\r\n"),
        "Leerzeichen am Ende": _zeilen(a, b + " "),
        "zwei klassische (X25519)": _zeilen(k, kb),                    # seit 1.11.77: age nähme sie, backup.sh nicht
        "Post-Quanten und klassisch gemischt": _zeilen(a, k),
        "kaputter Empfänger": _zeilen(a, "age1pq1" + "q" * 60),
        # zwei SSH-Schlüssel nähme age an (neben einem Post-Quanten-Schlüssel lehnt age die Mischung selbst ab) -- nur A und B aus age-keygen gelten
        "SSH-Schlüssel statt age1pq1": _zeilen(_ssh_schluessel(), _ssh_schluessel()),
    }


def _ssh_schluessel() -> str:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.OpenSSH, PublicFormat.OpenSSH).decode("ascii")


FALL_NAMEN = ["keine Datei", "nur Kommentare (wie im Repo bis 1.11.78)", "nur einer", "drei", "zweimal derselbe", "privater Schlüssel statt Empfänger",
              "Zeilenende CRLF", "Leerzeichen am Ende", "zwei klassische (X25519)", "Post-Quanten und klassisch gemischt", "kaputter Empfänger",
              "SSH-Schlüssel statt age1pq1"]


@sw.mit_age
@pytest.mark.parametrize("fall", FALL_NAMEN)
def test_ohne_zwei_gueltige_empfaenger_entsteht_nichts(tmp_path, schluessel, fall):
    welt = sw.welt_bauen(tmp_path / "server", _faelle(schluessel)[fall])
    aus = sw.backup(welt)
    fehler = aus.stderr.decode("utf-8", "replace")
    assert aus.returncode == 1, fehler
    assert "Sicherung" in fehler and "nicht angelegt" in fehler and "FEHLER" in fehler
    assert not (welt / "log/pg_dump.txt").exists()                               # vor allem anderen geprüft
    assert sw.abgelegt(welt) == [] and sw.liegen_geblieben(welt) == []
    s = sw.status(welt)
    assert s["letzte"]["rc"] == 1 and s["gelungen"] is None                       # Hinweis auf „Start“ und Mail wie bei jedem Abbruch
    if "AGE-SECRET-KEY" in str(_faelle(schluessel)[fall]):
        assert "AGE-SECRET-KEY" not in fehler                                     # kein privater Schlüssel im Journal


@sw.mit_age
def test_env_fehlt(tmp_path, schluessel):
    welt = sw.welt_bauen(tmp_path / "server", _zeilen(schluessel["pq"]["a"][1], schluessel["pq"]["b"][1]))
    (welt / "home/tobias/erp/.env").unlink()
    aus = sw.backup(welt)
    assert aus.returncode == 1 and ".env fehlt oder ist nicht lesbar" in aus.stderr.decode("utf-8", "replace")
    assert not (welt / "log/pg_dump.txt").exists() and sw.abgelegt(welt) == [] and sw.liegen_geblieben(welt) == []


# --- 3. kein Klartext bleibt liegen, der Kopf wird geprüft -----------------------------------------------------------------------------------------------

@sw.mit_age
def test_abbruch_nach_dem_auszug_laesst_keinen_klartext(tmp_path, schluessel):
    welt = sw.welt_bauen(tmp_path / "server", _zeilen(schluessel["pq"]["a"][1], schluessel["pq"]["b"][1]))
    (welt / "home/tobias/erp-data/projekte/a.txt").unlink()
    (welt / "home/tobias/erp-data/projekte").rmdir()
    (welt / "home/tobias/erp-data/b.bin").unlink()
    (welt / "home/tobias/erp-data").rmdir()                                       # tar scheitert -- nach Auszug und gzip des Auszugs
    aus = sw.backup(welt)
    assert aus.returncode not in (0, None)
    assert (welt / "log/pg_dump.txt").exists()                                    # der Auszug lag schon (als db_*.sql.gz) im Zwischenordner
    assert sw.abgelegt(welt) == [] and sw.liegen_geblieben(welt) == []


@sw.mit_age
@pytest.mark.parametrize("schalter", ["DK_TEST_NUR_EINER", "DK_TEST_KLARTEXT", "DK_TEST_KLASSISCH"])
def test_kopf_mit_einem_empfaenger_oder_klartext_bricht_ab(tmp_path, schluessel, schalter):
    welt = sw.welt_bauen(tmp_path / "server", _zeilen(schluessel["pq"]["a"][1], schluessel["pq"]["b"][1]))
    wert = (f'{schluessel["klassisch"]["a"][1]} {schluessel["klassisch"]["b"][1]}' if schalter == "DK_TEST_KLASSISCH"   # seit 1.11.77: X25519 im Kopf
            else schluessel["pq"]["a"][1])
    aus = sw.backup(welt, **{schalter: wert})
    fehler = aus.stderr.decode("utf-8", "replace")
    assert aus.returncode == 1 and "ist nicht für genau zwei Post-Quanten-Empfänger verschlüsselt" in fehler, fehler
    assert sw.abgelegt(welt) == [] and sw.liegen_geblieben(welt) == []
    assert not (welt / "log/setfacl.txt").exists()                                # nichts freigegeben


# --- 4. Aufbau von backup.sh -------------------------------------------------------------------------------------------------------------------------

def _code() -> str:
    # im Repo und am Server LF; eine frische Arbeitskopie unter Windows (core.autocrlf=true) hat CRLF -- gelesen wie in sicherung_welt.welt_bauen()
    # (Nachtrag 1.11.76: bis dahin verlangte der Test „kein CR“, der Endlauf auf 35eea10d war damit rot)
    text = sw.BACKUP.read_bytes().decode("utf-8").replace("\r\n", "\n")
    return "\n".join(z for z in text.splitlines() if not z.lstrip().startswith("#"))


def test_aufbau():
    code = _code()
    for pflicht in ("export PATH=/usr/local/bin:/usr/bin:/bin\n", "EMPFAENGER=/etc/dk-sicherung/empfaenger.txt\n", "ENV_DATEI=/home/tobias/erp/.env\n",
                    "AGE=/usr/local/bin/age\n", '    if [ ! -x "$AGE" ]; then\n', "    if ! printf 'probe' | \"$AGE\" -R \"$EMPFAENGER\" > /dev/null; then\n",
                    "umask 077\n", 'gzip -n "$TMP/db_$STAMP.sql"\n', 'gzip -t "$TMP/db_$STAMP.sql.gz"\n',
                    '"$AGE" -R "$EMPFAENGER" -o "$TMP/$datei.age" "$TMP/$datei"\n', '    rm -f -- "$TMP/$datei"\n',
                    '"$AGE" -R "$EMPFAENGER" -o "$TMP/env_$STAMP.age" "$ENV_DATEI"\n',
                    'kopf_pruefen "$TMP/db_$STAMP.sql.gz.age" "$TMP/data_$STAMP.tar.gz.age" "$TMP/env_$STAMP.age"\n',
                    'mv "$TMP/db_$STAMP.sql.gz.age" "$TMP/data_$STAMP.tar.gz.age" "$TMP/env_$STAMP.age" "$ZIEL/"\n'):
        assert code.count(pflicht) == 1, pflicht
    # die Reihenfolge: Empfänger und .env vor dem Auszug, Kopf vor der Freigabe
    stellen = [code.index(x) for x in ("\nempfaenger_pruefen\n", 'if [ ! -r "$ENV_DATEI" ]', "pg_dump -w", "kopf_pruefen \"$TMP", "chmod 640", "setfacl -m",
                                       'mv "$TMP')]
    assert stellen == sorted(stellen)
    # jeder Abbruch räumt den Zwischenordner dieses Laufs
    assert "trap 'rc=$?; trap - ERR; rm -f -- \"$TMP\"/*_\"$STAMP\".* || true; status_schreiben" in code
    # nichts Unverschlüsseltes wird freigegeben oder abgelegt: chmod, setfacl und mv nur mit .age
    for zeile in code.splitlines():
        if zeile.startswith(("chmod ", "setfacl ", "mv ")):
            assert all(w.endswith('.age"') or w.startswith(("-", "u:", "640", '"$ZIEL')) or w in ("chmod", "setfacl", "mv")
                       for w in zeile.split()), zeile
    # .env wird nie gelesen (kein source, kein „.“) und nicht nach dem Verschlüsseln gelöscht
    assert not re.search(r"(^|[;&|]\s*|\s)(source|\.)\s+\S*(ENV_DATEI|\.env)", code, re.M)
    assert 'rm -f -- "$ENV_DATEI"' not in code and "-d" not in re.findall(r'"\$AGE"\s+(-\w)', code)
    # seit 1.11.77: age nur über "$AGE" (= /usr/local/bin/age, die Prüfsumme vergleicht update.sh) -- kein Aufruf über den Suchpfad
    assert not re.search(r"(^|[|;&]|\bthen|\bdo)\s*age\s", code, re.M)
    assert len(re.findall(r'"\$AGE" -R "\$EMPFAENGER"', code)) == 3


# --- 5. Empfängerdatei im Repo, keine privaten Schlüssel, pruefe_einheiten ----------------------------------------------------------------------------

PRIVAT = re.compile(rb"AGE-SECRET-KEY-(PQ-)?1[0-9A-Z]{20,}")


def test_kein_privater_schluessel_im_repo():
    dateien = subprocess.run(["git", "ls-files", "-z", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, check=True).stdout.split(b"\0")
    treffer = []
    for name in filter(None, dateien):
        pfad = ROOT / name.decode("utf-8")
        if pfad.is_file() and PRIVAT.search(pfad.read_bytes()):
            treffer.append(name.decode("utf-8"))
    assert treffer == []


def test_empfaengerdatei_im_repo():
    roh = EMPFAENGER_REPO.read_bytes()
    assert b"\r" not in roh and roh.endswith(b"\n") and not PRIVAT.search(roh)
    alle = roh.decode("utf-8").split("\n")
    zeilen = [z for z in alle if z.strip() and not z.startswith("#")]
    # seit 1.11.79 genau zwei verschiedene Post-Quanten-Schlüssel (A und B des Betriebs, je 1959 Zeichen), vor jedem seine Kennung als Kommentar
    assert len(zeilen) == 2 == len(set(zeilen)) and all(re.fullmatch(r"age1pq1[0-9a-z]{1952}", z) for z in zeilen)
    assert [alle[alle.index(z) - 1][:4] for z in zeilen] == ["# A ", "# B "]
    assert pe.empfaenger_bereit()
    if sw.AGE:
        assert subprocess.run([sw.AGE, "-R", str(EMPFAENGER_REPO)], input=b"probe", capture_output=True, timeout=60).returncode == 0


def test_pruefe_einheiten_kennt_die_empfaenger():
    assert ("sicherung-empfaenger.txt", "/etc/dk-sicherung/empfaenger.txt", "sudo install -D -m 644 -o root -g root {quelle} {ziel}") in pe.DATEIEN
    assert pe.ERST_MIT_EMPFAENGERN == ("backup.sh", "sicherung-empfaenger.txt")


def _repo_kopie(ziel: Path, empfaenger: str | None) -> Path:
    ziel.mkdir(parents=True)
    for name, _, _ in pe.DATEIEN:
        (ziel / name).parent.mkdir(parents=True, exist_ok=True)
        (ziel / name).write_bytes((sw.SERVER / name).read_bytes())
    if empfaenger is not None:
        (ziel / "sicherung-empfaenger.txt").write_text(empfaenger, encoding="utf-8", newline="\n")
    return ziel


A_TEST = "age1pq1" + "q" * 60
B_TEST = "age1pq1" + "p" * 60


@pytest.mark.parametrize("empfaenger, bereit", [
    (None, True),                                                          # wie im Repo: A und B des Betriebs (seit 1.11.79)
    (NUR_KOMMENTARE, False),                                               # ohne Schlüssel (so bis 1.11.78 im Repo)
    (_zeilen(A_TEST, B_TEST), True),
    (_zeilen(A_TEST), False),
    (_zeilen(A_TEST, A_TEST), False),
    (_zeilen(A_TEST, B_TEST, "age1pq1" + "z" * 60), False),
    (_zeilen("age1" + "q" * 58, "age1" + "p" * 58), False),                # seit 1.11.77: zwei klassische zählen nicht
    (_zeilen(A_TEST, B_TEST).replace("\n", "\r\n"), False),
    (_zeilen(A_TEST, "AGE-SECRET-KEY-1" + "Q" * 58), False),
])
def test_noch_ohne_empfaenger_kein_befehl(tmp_path, empfaenger, bereit):
    """Weichen backup.sh oder die Empfängerdatei ab, nennt pruefe_einheiten.py den Befehl zum Übernehmen nur mit zwei Empfängern im Repo."""
    ordner = _repo_kopie(tmp_path / "repo", empfaenger)
    wurzel = tmp_path / "wurzel"
    for name, ort, _ in pe.DATEIEN:
        installiert = wurzel.joinpath(*ort.strip("/").split("/"))
        installiert.parent.mkdir(parents=True, exist_ok=True)
        installiert.write_bytes((ordner / name).read_bytes() + (b"# alt\n" if name in pe.ERST_MIT_EMPFAENGERN else b""))
    assert pe.empfaenger_bereit(ordner) is bereit
    zeilen = pe.dateien_vergleichen(wurzel, ordner)
    text = "\n".join(zeilen)
    for name in pe.ERST_MIT_EMPFAENGERN:
        assert f"!!! {name} weicht vom Repo ab" in text
    uebernehmen = [z for z in zeilen if z.startswith("    Übernehmen:")]
    assert len(uebernehmen) == 2
    if bereit:
        assert all("noch nicht" not in z for z in uebernehmen)
        assert any("cp " in z and "backup.sh" in z for z in uebernehmen)
        assert any("sudo install -D -m 644 -o root -g root" in z and "/etc/dk-sicherung/empfaenger.txt" in z for z in uebernehmen)
    else:
        assert all(z == "    Übernehmen: " + pe.NOCH_OHNE_EMPFAENGER for z in uebernehmen)
