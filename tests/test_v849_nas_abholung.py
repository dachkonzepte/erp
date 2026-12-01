"""Version 1.11.59 (NAS-Sicherung, Runde N-1b): der ForceCommand des Kontos nasbackup (scripts/server/dk_nas_abholung.py) und der Match-Block für sshd
(scripts/server/sshd-nasbackup.conf).

Ein echtes rsync gibt es auf dem Entwicklungsrechner nicht -- die Ende-zu-Ende-Prüfungen laufen mit einem nachgebauten rsync als Kindprozess (Argumente,
Umgebung und jedes Byte von stdin festgehalten, Binärdaten auf stdout, Rückgabe wählbar); das echte rsync prüfen die Server-Schritte N-1b und N-2.
Seit 1.11.60 (N-2) angepasst: --confine-root im Aufruf, Art im Journal, Status der Abholung in einen Ordner des Tests, Match-Block ohne Schlüssel; die
neuen Regeln (Art, Pfade, Freigabe, Status) prüft tests/test_v850_nas_abholung_n2.py.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKRIPT = ROOT / "scripts" / "server" / "dk_nas_abholung.py"
SSHD = ROOT / "scripts" / "server" / "sshd-nasbackup.conf"

_spec = importlib.util.spec_from_file_location("dk_nas_abholung_im_test", SKRIPT)
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)

UEBERTRAGUNG = "rsync --server --sender -svtre.iLsfxCIvu"   # N-1a: geplanter Lauf und „Jetzt sichern“
AUSWAHL = "rsync --server --sender -sde.LsfxCIvu"           # N-1a: Ordnerauswahl und „Jetzt sichern“


def _geschuetzt(*argumente: bytes) -> bytes:
    """Die geschützten Argumente so, wie ein rsync-Client sie schickt: „rsync“, je eines mit NUL am Ende, zuletzt ein leeres."""
    return b"".join(a + b"\0" for a in (b"rsync", *argumente)) + b"\0"


def _abgelehnt(funktion, *args):
    with pytest.raises(m.Abgelehnt) as fehler:
        funktion(*args)
    return fehler.value.grund


# --- 1. die sichtbare Befehlszeile ------------------------------------------------------------------------------------------------------------------

def test_beobachtete_befehle_werden_angenommen():
    assert m.befehl_pruefen(UEBERTRAGUNG) == "-svtre.iLsfxCIvu"
    assert m.befehl_pruefen(AUSWAHL) == "-sde.LsfxCIvu"


@pytest.mark.parametrize("block", ["-se.LsfxCIvu", "-svtrze.iLsfxCIvu", "-sogDtpre.iLsfxCIvu", "-sre.i", "-sHXAxe.iLsfxCIvux"])
def test_andere_bloecke_derselben_form_werden_angenommen(block):
    """Ein Update des NAS soll nicht still sperren: jeder Block „Buchstaben e. Buchstaben“ mit „s“ und ohne Option mit Argument."""
    assert m.befehl_pruefen(f"rsync --server --sender {block}") == block


@pytest.mark.parametrize("befehl, grund", [
    (None, "ohne-befehl"),
    ("", "ohne-befehl"),
    ("/usr/lib/openssh/sftp-server", "befehl"),
    ("internal-sftp", "befehl"),
    ("sftp-server", "befehl"),
    ("scp -f /home/tobias/backups/x", "befehl"),
    ("true", "befehl"),
    ("rsync --server -svtre.iLsfxCIvu", "befehl"),                     # ohne --sender: rsync empfinge und schriebe
    ("rsync --server -svtre.iLsfxCIvu .", "befehl"),
    ("rsync --sender --server -svtre.iLsfxCIvu", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu .", "befehl"),          # zusätzliche Argumente
    ("rsync --server --sender -svtre.iLsfxCIvu . /home/tobias/backups/", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu --iconv=utf8", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu; id", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu;id", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu && id", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu | id", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu|id", "befehl"),
    ("rsync --server --sender $(id)", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu$(id)", "befehl"),
    ("rsync --server --sender `id`", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu\nid", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu\n", "befehl"),
    ("rsync --server --sender -svtre.iLsfxCIvu ", "befehl"),
    (" rsync --server --sender -svtre.iLsfxCIvu", "befehl"),
    ("rsync  --server --sender -svtre.iLsfxCIvu", "befehl"),
    ("rsync --server --sender\t-svtre.iLsfxCIvu", "befehl"),
    ("/usr/bin/rsync --server --sender -svtre.iLsfxCIvu", "befehl"),   # anderer Pfad zu rsync
    ("/tmp/rsync --server --sender -svtre.iLsfxCIvu", "befehl"),
    ("./rsync --server --sender -svtre.iLsfxCIvu", "befehl"),
    ("RSYNC --server --sender -svtre.iLsfxCIvu", "befehl"),
    ("rsync --server --sender -svtre31.0iLsfxCIvu", "befehl"),          # Ziffern
    ("rsync --server --sender -svtre.iLs3fx", "befehl"),
    ("rsync --server --sender -svtr", "befehl"),                        # ohne „e.“
    ("rsync --server --sender -svtre.", "befehl"),
    ("rsync --server --sender -svtre", "befehl"),
    ("rsync --server --sender svtre.iLsfxCIvu", "befehl"),
    ("rsync --server --sender --daemon", "befehl"),
    ("rsync --server --daemon .", "befehl"),
    ("rsync --server --sender -svträe.iLs", "befehl"),
    ("rsync --server --sender -vtre.iLsfxCIvu", "ohne-s"),              # ohne „s“ kämen die Pfade in der Befehlszeile
    ("rsync --server --sender -sde.LsfxCIvu".replace("-sd", "-d"), "ohne-s"),
    ("rsync --server --sender -sBe.iLsfx", "block"),                    # Optionen mit Argument schluckten den Rest
    ("rsync --server --sender -sTe.iLsfx", "block"),
    ("rsync --server --sender -sfe.iLsfx", "block"),
    ("rsync --server --sender -sMe.iLsfx", "block"),
    ("rsync --server --sender -svee.iLsfx", "block"),
])
def test_abgelehnte_befehle(befehl, grund):
    assert _abgelehnt(m.befehl_pruefen, befehl) == grund


# --- 2. die geschützten Argumente lesen ---------------------------------------------------------------------------------------------------------------

def _leser(daten: bytes, stueck: int):
    rest = [daten]

    def lesen(n):
        d = rest[0][:min(n, stueck)]
        rest[0] = rest[0][len(d):]
        return d
    return lesen


@pytest.mark.parametrize("stueck", [1, 3, 7, 65536])
def test_lesen_wie_rsync_auch_in_kleinen_stuecken(stueck):
    danach = b"\x1f\x00\x00\x00rest des protokolls"
    daten = _geschuetzt(b"--timeout=600", b".", b"/home/tobias/backups/") + danach
    argumente, roh = m.argumente_lesen(_leser(daten, stueck))
    assert argumente == [b"rsync", b"--timeout=600", b".", b"/home/tobias/backups/"]
    assert daten.startswith(roh) and roh.startswith(_geschuetzt(b"--timeout=600", b".", b"/home/tobias/backups/"))


def test_lesen_ohne_ende_wird_abgelehnt():
    """rsync nähme bei EOF, was da ist -- hier abgelehnt."""
    assert _abgelehnt(m.argumente_lesen, _leser(b"rsync\0.\0/home/tobias/backups/\0", 5)) == "unvollstaendig"
    assert _abgelehnt(m.argumente_lesen, _leser(b"rsync\0.\0/home/tobias/backups", 5)) == "unvollstaendig"
    assert _abgelehnt(m.argumente_lesen, _leser(b"", 5)) == "unvollstaendig"


def test_lesen_grenzen():
    """rsync schneidet ein Argument nach 4095 Zeichen still ab -- länger wird abgelehnt, damit beide dasselbe sehen."""
    genau = b"/" + b"a" * 4094
    argumente, _ = m.argumente_lesen(_leser(_geschuetzt(b".", genau), 512))
    assert argumente[-1] == genau
    assert _abgelehnt(m.argumente_lesen, _leser(_geschuetzt(b".", genau + b"a"), 512)) == "zu-lang"
    assert _abgelehnt(m.argumente_lesen, _leser(b"rsync\0" + b"x" * 5000, 512)) == "zu-lang"
    assert _abgelehnt(m.argumente_lesen, _leser(_geschuetzt(b".", *[b"/p"] * 70), 4096)) == "zu-viele"
    assert _abgelehnt(m.argumente_lesen, _leser(_geschuetzt(b".", *[b"/" + b"p" * 3000] * 30), 4096)) == "zu-gross"


# --- 3. die geschützten Argumente prüfen --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("argumente", [
    [b".", b"/home/tobias/backups/"],
    [b".", b"/home/tobias/backups"],
    [b"--list-only", b".", b"/"],
    [b".", b"/home/"],
    [b"--timeout=600", b"--bwlimit=1000", b"-B1024", b"--info=flist0,progress1", b"--debug=none", b".", b"/home/tobias/backups/*"],
    [b"--checksum-choice=xxh128", b"--compress-choice=zstd", b"--compress-level=3", b"--skip-compress=gz/jpg/mp[34]/7z", b".", b"/x"],
    [b"--max-alloc=1G", b"--checksum-seed=-1", b"--numeric-ids", b"--ignore-errors", b"--safe-links", b"--no-implied-dirs", b".", b"/x"],
    [b".", b"."],
    [b".", b"home/tobias/backups"],
    [b".", b"./x"],
    [b".", b"/a b/c"],
    [b".", b"/home/tobias/backups/.", b"/home/tobias/backups/./x"],
])
def test_angenommene_geschuetzte_argumente(argumente):
    optionen, pfade = m.argumente_pruefen([b"rsync", *argumente])
    punkt = argumente.index(b".")
    assert optionen == [a.decode() for a in argumente[:punkt]]
    assert pfade == argumente[punkt + 1:]


GEFAEHRLICH = [
    b"--daemon", b"--config=/etc/systemd/journald.conf", b"--dparam=use chroot=no", b"-Mpre-xfer exec=/bin/sh", b"-M--daemon", b"--remote-option=--daemon",
    b"--log-file=/tmp/x", b"--log-file-format=%f", b"--remove-source-files", b"--remove-sent-files", b"--files-from=-", b"--files-from", b"--from0",
    b"--no-relative", b"--backup-dir", b"--backup-dir=/tmp", b"--suffix=~", b"--temp-dir=/tmp", b"-T/tmp", b"--copy-devices", b"--server", b"--sender",
    b"--no-s", b"--no-protect-args", b"--protect-args", b"--iconv=utf8", b"--rsync-path=sh", b"-e", b"-esh", b"--rsh=sh", b"--", b"-", b"--timeout",
    b"--timeout=abc", b"--timeout=1 --daemon", b"--checksum-choice=--daemon", b"--info=--daemon", b"--list", b"-sv", b"--write-batch=/tmp/x",
    b"--only-write-batch=/tmp/x", b"--read-batch=/tmp/x", b"--super", b"--fake-super", b"--chmod=777", b"--include-from=/etc/x", b"--exclude-from=/etc/x",
    b"--filter=. /etc/x", b"-f. /etc/x", b"--password-file=/etc/x", b"--early-input=/etc/x", b"--port=1", b"--address=0.0.0.0", b"--sockopts=x",
    b"--compare-dest=/tmp", b"--link-dest=/tmp", b"--mkpath", b"--delete", b"--max-delete=1", b"--usermap=*:root", b"--copy-links", b"-L",
    b"--timeout=600\n--daemon", b"--list-only\0", "--list-onlyä".encode(), b"/home/tobias/backups/",
]


@pytest.mark.parametrize("option", GEFAEHRLICH)
def test_abgelehnte_optionen(option):
    assert _abgelehnt(m.argumente_pruefen, [b"rsync", option, b".", b"/home/tobias/backups/"]) == "option"


@pytest.mark.parametrize("pfad", [
    b"-x", b"--daemon", b"--config=/tmp/x", b"a/../--daemon", b"a/./../--daemon", b"x/../../--daemon", b"/home/../etc", b"..", b"../x", b"/..",
    b"*", b"home/*", b"?", b"[a]x", b"x\nid", b"x\tid", b"\x7f", b"a\x1bb",
])
def test_abgelehnte_pfade(pfad):
    assert _abgelehnt(m.argumente_pruefen, [b"rsync", b".", pfad]) == "pfad"


def test_option_nach_dem_punkt_ist_ein_pfad_und_wird_abgelehnt():
    """popt läse eine Option auch nach „.“ -- dort steht nur, was als Pfad gilt."""
    assert _abgelehnt(m.argumente_pruefen, [b"rsync", b".", b"/home/tobias/backups/", b"--daemon"]) == "pfad"


@pytest.mark.parametrize("argumente, grund", [
    ([], "arg0"),
    ([b"rsyncd", b".", b"/x"], "arg0"),
    ([b"/usr/bin/rsync", b".", b"/x"], "arg0"),
    ([b"--daemon", b".", b"/x"], "arg0"),
    ([b"rsync", b"/x"], "ohne-punkt"),
    ([b"rsync", b"--list-only", b"/x"], "ohne-punkt"),
    ([b"rsync", b"."], "ohne-pfad"),
    ([b"rsync", b"--list-only", b"."], "ohne-pfad"),
])
def test_aufbau_der_geschuetzten_argumente(argumente, grund):
    assert _abgelehnt(m.argumente_pruefen, argumente) == grund


# --- 4. Aufruf, Umgebung, Journal ---------------------------------------------------------------------------------------------------------------------

def test_feste_argumentliste():
    assert m.RSYNC == "/usr/bin/rsync"
    assert m.rsync_aufruf("-svtre.iLsfxCIvu") == ["/usr/bin/rsync", "--server", "--sender", "--confine-root=/home/tobias/backups", "-svtre.iLsfxCIvu"]


def test_umgebung_fuer_rsync():
    umgebung = {"HOME": "/home/nasbackup", "USER": "nasbackup", "LOGNAME": "nasbackup", "LANG": "C.UTF-8", "LC_ALL": "C", "PATH": "/tmp:/usr/bin",
                "SSH_ORIGINAL_COMMAND": UEBERTRAGUNG, "SSH_CONNECTION": "x", "SSH_CLIENT": "x", "RSYNC_ICONV": "x", "RSYNC_PROTECT_ARGS": "0",
                "LD_PRELOAD": "/tmp/x.so", "PYTHONPATH": "/tmp", "BASH_ENV": "/tmp/x", "ENV": "/tmp/x", "SHELL": "/bin/sh"}
    assert m.umgebung_fuer_rsync(umgebung) == {"PATH": "/usr/bin:/bin", "HOME": "/home/nasbackup", "USER": "nasbackup", "LOGNAME": "nasbackup",
                                               "LANG": "C.UTF-8", "LC_ALL": "C"}


def test_anzeige_im_journal():
    assert m.anzeige(b"a\nb\\c\x00\xff") == "a\\x0ab\\x5cc\\x00\\xff"
    assert m.anzeige("x" * 200, 10) == "x" * 10 + "..."
    assert m.anzeige(None) == ""


# --- 5. Ende zu Ende: das Skript als Kindprozess, rsync nachgebaut -----------------------------------------------------------------------------------

HARNESS = r'''
import importlib.util, os, stat, sys, types
log = open(sys.argv[2], "a", encoding="utf-8")
fake = types.ModuleType("syslog")
fake.LOG_PID, fake.LOG_AUTHPRIV, fake.LOG_NOTICE = 1, 80, 5
fake.openlog = lambda *a, **k: None
def _syslog(prio, text):
    log.write(text + "\n"); log.flush()
fake.syslog = _syslog
sys.modules["syslog"] = fake
spec = importlib.util.spec_from_file_location("dk_nas_abholung", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
if os.name == "nt":  # Python unter Windows startet ohne SYSTEMROOT nicht; Eigentümer und Rechte wie unter Linux gibt es dort nicht
    orig = m.umgebung_fuer_rsync
    m.umgebung_fuer_rsync = lambda u: {**orig(u), "SYSTEMROOT": os.environ["SYSTEMROOT"]}
    m.vertrauenswuerdig = lambda st: stat.S_ISREG(st.st_mode)
rsync = tuple(sys.argv[3:]) or (m.RSYNC,)
sys.exit(m.main(rsync=rsync, frist=float(os.environ.get("DK_TEST_FRIST", m.FRIST)),
                status=os.environ.get("DK_TEST_STATUS", m.STATUS), freigabe=os.environ.get("DK_TEST_FREIGABE", m.FREIGABE)))
'''

FAKE_RSYNC = r'''
import json, os, sys
d = os.path.dirname(os.path.abspath(__file__))
daten = sys.stdin.buffer.read()
with open(os.path.join(d, "aufruf.json"), "w", encoding="utf-8") as f:
    json.dump({"argv": sys.argv[1:], "umgebung": sorted(os.environ)}, f)
with open(os.path.join(d, "stdin.bin"), "wb") as f:
    f.write(daten)
sys.stdout.buffer.write(bytes(range(256)) * 400 + b"\r\n\x00ende")
sys.stdout.buffer.flush()
sys.exit(int(open(os.path.join(d, "rc.txt")).read()))
'''


@pytest.fixture
def umgebung(tmp_path):
    (tmp_path / "harness.py").write_text(HARNESS, encoding="utf-8")
    rsync_ordner = tmp_path / "rsync"
    rsync_ordner.mkdir()
    (rsync_ordner / "fake_rsync.py").write_text(FAKE_RSYNC, encoding="utf-8")
    (rsync_ordner / "rc.txt").write_text("0", encoding="utf-8")
    (tmp_path / "status").mkdir()
    return tmp_path


def _env(befehl, **mehr):
    env = {k: v for k, v in os.environ.items() if k in ("SYSTEMROOT", "PATH", "TEMP", "TMP")}
    env.update({"HOME": "/home/nasbackup", "USER": "nasbackup", "LOGNAME": "nasbackup", "LANG": "C.UTF-8", "RSYNC_PROTECT_ARGS": "0",
                "SSH_CONNECTION": "192.0.2.1 1 192.0.2.2 22"})
    if befehl is not None:
        env["SSH_ORIGINAL_COMMAND"] = befehl
    env.update(mehr)
    return env


def _aufruf(ordner: Path, *, mit_rsync=True):
    rsync = [sys.executable, str(ordner / "rsync" / "fake_rsync.py")] if mit_rsync else [str(ordner / "gibt-es-nicht" / "rsync")]
    return [sys.executable, str(ordner / "harness.py"), str(SKRIPT), str(ordner / "journal.txt"), *rsync]


def _laufen(ordner: Path, befehl, eingabe: bytes, *, mehr=None, **kw):
    env = _env(befehl, **{"DK_TEST_STATUS": str(ordner / "status" / "status.json"), "DK_TEST_FREIGABE": str(ordner / "freigabe"), **(mehr or {})})
    return subprocess.run(_aufruf(ordner, **kw), input=eingabe, capture_output=True, env=env, timeout=120)


def _journal(ordner: Path) -> list[str]:
    datei = ordner / "journal.txt"
    return datei.read_text(encoding="utf-8").splitlines() if datei.exists() else []


def test_ende_zu_ende_angenommen_jedes_byte_weitergereicht(umgebung):
    rest = os.urandom(300_000)
    eingabe = _geschuetzt(b"--timeout=600", b".", b"/home/tobias/backups/") + rest
    aus = _laufen(umgebung, UEBERTRAGUNG, eingabe)
    assert aus.returncode == 0, aus.stderr
    aufruf = json.loads((umgebung / "rsync" / "aufruf.json").read_text(encoding="utf-8"))
    assert aufruf["argv"] == ["--server", "--sender", "--confine-root=/home/tobias/backups", "-svtre.iLsfxCIvu"]
    assert (umgebung / "rsync" / "stdin.bin").read_bytes() == eingabe          # dieselben Bytes, auch die schon gelesenen
    assert aus.stdout == bytes(range(256)) * 400 + b"\r\n\x00ende"             # stdout gehört rsync, unverändert
    zeilen = _journal(umgebung)
    assert len(zeilen) == 2
    assert zeilen[0].startswith("start ") and " art=abholung block=-svtre.iLsfxCIvu optionen=--timeout=600 pfade=/home/tobias/backups/" in zeilen[0]
    assert zeilen[1].startswith("ende ") and zeilen[1].endswith(" rc=0")
    assert zeilen[0].split()[1] == zeilen[1].split()[1]                         # dieselbe Nummer
    assert "192.0.2" not in "\n".join(zeilen)                                   # nie eine Adresse


def test_ende_zu_ende_rueckgabe_von_rsync(umgebung):
    (umgebung / "rsync" / "rc.txt").write_text("23", encoding="utf-8")
    aus = _laufen(umgebung, AUSWAHL, _geschuetzt(b"--list-only", b".", b"/"))   # seit 1.11.60 ohne „r“ nur --list-only von „/“
    assert aus.returncode == 23
    assert _journal(umgebung)[-1].endswith(" rc=23")


def test_ende_zu_ende_umgebung_von_rsync(umgebung):
    aus = _laufen(umgebung, UEBERTRAGUNG, _geschuetzt(b".", b"/home/tobias/backups/"))
    assert aus.returncode == 0, aus.stderr
    namen = set(json.loads((umgebung / "rsync" / "aufruf.json").read_text(encoding="utf-8"))["umgebung"]) - {"SYSTEMROOT"}
    assert {"PATH", "HOME", "USER", "LOGNAME", "LANG"} <= namen
    assert not namen & {"SSH_ORIGINAL_COMMAND", "SSH_CONNECTION", "RSYNC_PROTECT_ARGS"}


@pytest.mark.parametrize("befehl, eingabe, grund", [
    ("/usr/lib/openssh/sftp-server", b"", "befehl"),
    (None, b"", "ohne-befehl"),
    (UEBERTRAGUNG + " ; id", b"", "befehl"),
    ("rsync --server -svtre.iLsfxCIvu", _geschuetzt(b".", b"/tmp/"), "befehl"),
    (UEBERTRAGUNG, _geschuetzt(b"--daemon", b"--config=/etc/systemd/journald.conf", b"-Mpre-xfer exec=/bin/sh", b"."), "option"),
    (UEBERTRAGUNG, _geschuetzt(b".", b"a/../--daemon"), "pfad"),
    (UEBERTRAGUNG, b"rsync\0.\0/home/tobias/backups/\0", "unvollstaendig"),
])
def test_ende_zu_ende_abgelehnt_ohne_rsync(umgebung, befehl, eingabe, grund):
    aus = _laufen(umgebung, befehl, eingabe)
    assert aus.returncode == 1
    assert aus.stderr == b"abgelehnt\n" and aus.stdout == b""
    assert not (umgebung / "rsync" / "aufruf.json").exists()                   # rsync nie gestartet
    zeilen = _journal(umgebung)
    assert len(zeilen) == 1 and zeilen[0].startswith("abgelehnt ") and f" grund={grund}" in zeilen[0]


def test_ende_zu_ende_rsync_fehlt(umgebung):
    aus = _laufen(umgebung, UEBERTRAGUNG, _geschuetzt(b".", b"/home/tobias/backups/"), mit_rsync=False)   # seit 1.11.60 nur Pfade in der Quelle
    assert aus.returncode == 1 and aus.stderr == b"abgelehnt\n"
    assert " grund=start " in _journal(umgebung)[-1]


def test_ende_zu_ende_argumente_in_teilen(umgebung):
    eingabe = _geschuetzt(b"--timeout=600", b".", b"/home/tobias/backups/") + b"\x1f\x00\x00\x00"
    kind = subprocess.Popen(_aufruf(umgebung), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=_env(UEBERTRAGUNG, DK_TEST_STATUS=str(umgebung / "status" / "status.json")))
    for teil in (eingabe[:4], eingabe[4:13], eingabe[13:]):
        kind.stdin.write(teil)
        kind.stdin.flush()
        time.sleep(0.2)
    kind.stdin.close()
    assert kind.wait(timeout=60) == 0
    assert (umgebung / "rsync" / "stdin.bin").read_bytes() == eingabe


def test_ende_zu_ende_frist(umgebung):
    """Kommen die geschützten Argumente nicht, endet das Skript nach der Frist -- es hält keine Anmeldung offen."""
    kind = subprocess.Popen(_aufruf(umgebung), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=_env(UEBERTRAGUNG, DK_TEST_FRIST="1"))
    kind.stdin.write(b"rsync\0")
    kind.stdin.flush()
    try:
        rc = kind.wait(timeout=30)
    finally:
        kind.stdin.close()
        if kind.poll() is None:
            kind.kill()
    assert rc == 1
    assert " grund=frist" in _journal(umgebung)[-1]
    assert not (umgebung / "rsync" / "aufruf.json").exists()


# --- 6. Wächter: Aufbau des Skripts und der sshd-Datei ------------------------------------------------------------------------------------------------

def test_erste_zeile_und_nur_standardbibliothek():
    text = SKRIPT.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "#!/usr/bin/python3 -I"   # -I: keine PYTHON*-Variablen, kein Benutzerordner, nicht der Ordner des Skripts
    baum = ast.parse(text)
    module = {n.module for n in ast.walk(baum) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(baum) if isinstance(n, ast.Import) for a in n.names}
    assert module <= {"__future__", "fcntl", "json", "os", "re", "stat", "subprocess", "sys", "threading", "time", "syslog"}


def test_nie_eine_shell_nie_eval():
    baum = ast.parse(SKRIPT.read_text(encoding="utf-8"))
    aufrufe = [n for n in ast.walk(baum) if isinstance(n, ast.Call)]
    namen = {ast.unparse(n.func) for n in aufrufe}
    verboten = {"eval", "exec", "compile", "os.system", "os.popen", "subprocess.run", "subprocess.call", "subprocess.check_call",
                "subprocess.check_output", "subprocess.getoutput", "subprocess.getstatusoutput"}
    assert not namen & verboten
    assert not any(n.startswith(("os.exec", "os.spawn", "os.posix_spawn")) for n in namen)
    assert not [k for n in aufrufe for k in n.keywords if k.arg == "shell"]
    popen = [n for n in aufrufe if ast.unparse(n.func) == "subprocess.Popen"]
    assert len(popen) == 1 and ast.unparse(popen[0].args[0]) == "rsync_aufruf(block, rsync)"


def _sshd_zeilen():
    return [z.strip() for z in SSHD.read_text(encoding="utf-8").splitlines() if z.strip() and not z.strip().startswith("#")]


def test_sshd_match_block():
    assert _sshd_zeilen() == [
        "Match User nasbackup",
        f"ForceCommand {m.INSTALLIERT}",
        "PubkeyAuthentication no",       # seit 1.11.60: kein Schlüssel für nasbackup
        "AuthorizedKeysFile none",
        "PermitTTY no",
        "AllowTcpForwarding no",
        "AllowStreamLocalForwarding no",
        "X11Forwarding no",
        "AllowAgentForwarding no",
        "PermitTunnel no",
        "PermitUserRC no",
    ]
    assert SSHD.read_bytes().isascii()
    assert m.INSTALLIERT == "/usr/local/lib/dk-sicherung/dk_nas_abholung.py"


def test_keine_einheit_fuer_pruefe_einheiten():
    """Skript und sshd-Datei liegen in scripts/server/, sind aber keine Einheiten -- seit 1.11.63 vergleicht pruefe_einheiten.py sie als Dateien."""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import pruefe_einheiten
    finally:
        sys.path.pop(0)
    namen = {p.name for p in pruefe_einheiten.einheiten()}
    assert not namen & {SKRIPT.name, SSHD.name}
    assert {(SKRIPT.name, m.INSTALLIERT), (SSHD.name, "/etc/ssh/sshd_config.d/nasbackup-regeln.conf")} <= {d[:2] for d in pruefe_einheiten.DATEIEN}
