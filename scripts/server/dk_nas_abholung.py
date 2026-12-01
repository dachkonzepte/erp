#!/usr/bin/python3 -I
"""ForceCommand des Kontos nasbackup (NAS-Sicherung, Runde N-1b seit 1.11.59, N-2 seit 1.11.60): nur rsync als Sender, geprüft vor dem Start.

Installiert als /usr/local/lib/dk-sicherung/dk_nas_abholung.py (root:root 755, außerhalb des Repos -- nasbackup liest /home/tobias/erp nicht); sshd startet
es für nasbackup mit der Shell des Kontos (/bin/sh -c, scripts/server/sshd-nasbackup.conf). Nur Standardbibliothek, keine Datenbank.

Angenommen wird genau dies (Archiv „NAS-Sicherung“, Umsetzung 1.11.59 und 1.11.60):
1. SSH_ORIGINAL_COMMAND ist „rsync --server --sender -<Block>“, der Block „Buchstaben e. Buchstaben“ wie vom NAS (beobachtet in N-1a: -svtre.iLsfxCIvu,
   -sde.LsfxCIvu); vor „e.“ steht „s“ und kein Buchstabe einer Option mit Argument (B, T, f, M, e).
2. Wegen -s schickt der Client die übrigen Argumente erst über stdin (die „geschützten Argumente“: je eines mit NUL am Ende, zuletzt ein leeres). Dort nähme
   rsync auch --daemon, --config und --dparam an -- eine eigene rsyncd.conf mit „pre-xfer exec“ führte Befehle aus (rsync 3.4.1 und 3.5.2: main.c,
   options.c, Befund B9). Darum liest dieses Skript sie zuerst, so wie rsync (io.c read_line/read_args), und nimmt nur: „rsync“, Optionen aus ERLAUBT,
   „.“, dann mindestens einen Pfad (PFAD_REGELN).
3. Seit 1.11.60 (NAS-16) die Art nach Block und Pfaden (art_bestimmen()): mit „r“ im Block nur Pfade in QUELLE -- ohne --list-only und ohne „n“ ist das
   eine Abholung, sonst eine Auflistung; ohne „r“ nur --list-only genau von „/“ (so prüfen „Passwort bestätigen“ und „Jetzt sichern“ die Verbindung), jeder
   andere absolute Pfad nur, solange root die Ordnerauswahl freigegeben hat (FREIGABE, höchstens FREIGABE_MAX Sekunden im Voraus).
Dann startet es /usr/bin/rsync mit fester Argumentliste, ohne Shell, mit --confine-root=QUELLE (rsync ab 3.5.0: auch eine Datei, die der Client über eine
Filterregel im Datenstrom nennt, bleibt in QUELLE -- Befund B10), gibt ihm genau die gelesenen Bytes und danach den Rest von stdin; stdout und stderr
gehören rsync, die Rückgabe ist die von rsync. Nach einer Abholung schreibt es den Status (STATUS: nur Zeiten und Rückgabe). Alles andere wird abgelehnt
(Rückgabe 1, „abgelehnt“ auf stderr) und mit Grund ins Journal geschrieben (Kennung dk-nas-abholung, Einrichtung authpriv) -- Art, Befehl, Optionen und
Pfade, nie eine Adresse und nie ein Inhalt.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import threading
import time

try:
    import fcntl
except ImportError:  # nur unter Windows (Tests) -- auf dem Server immer da
    fcntl = None

KENNUNG = "dk-nas-abholung"
RSYNC = "/usr/bin/rsync"
INSTALLIERT = "/usr/local/lib/dk-sicherung/dk_nas_abholung.py"
QUELLE = "/home/tobias/backups"                              # NAS-16: abgeholt wird nur hieraus
STATUS = "/var/lib/dk-sicherung/abholung/status.json"        # Ordner nasbackup:nasbackup 755, Datei 644 -- das ERP liest sie
FREIGABE = "/etc/dk-sicherung/ordnerauswahl-bis"             # root:root 644, Inhalt: Unix-Zeit, bis zu der die Ordnerauswahl frei ist
FREIGABE_MAX = 3600   # Sekunden: eine Freigabe weiter im Voraus gilt nicht
FRIST = 30            # Sekunden, bis die geschützten Argumente da sein müssen
MAX_LAENGE = 4095     # rsync liest je Argument höchstens MAXPATHLEN - 1 Zeichen und schneidet den Rest still ab -- länger wird abgelehnt
MAX_ARGUMENTE = 64
MAX_GESAMT = 65536
O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
O_BINARY = getattr(os, "O_BINARY", 0)   # nur unter Windows (Tests) vorhanden: dort schriebe os.write sonst CR LF statt LF

# Die sichtbare Befehlszeile: genau vier Teile, getrennt durch je ein Leerzeichen.
BEFEHL = re.compile(r"rsync --server --sender (-([A-Za-z]+)e\.[A-Za-z]+)", re.ASCII)
BLOCK = re.compile(r"-([A-Za-z]+)e\.[A-Za-z]+", re.ASCII)
# Buchstaben einer Option mit Argument (rsync 3.4.1 und 3.5.2, options.c): sie schluckten den Rest des Blocks; ein Client schickt sie nie im Block.
MIT_ARGUMENT = frozenset("BTfMe")

# Geschützte Optionen: was server_options() (rsync 3.4.1, unverändert in 3.5.2 bis auf --nice) einem Server schicken kann, wenn der Client empfängt (das NAS
# holt ab) -- ohne --backup-dir und --suffix (Sicherungskopien beim Empfänger; der Block hätte „b“), --files-from, --from0, --no-relative (Dateiliste aus dem
# Datenstrom), --copy-devices, --remove-source-files, --remove-sent-files, --nice (3.5.2, Priorität des Servers) und freie Optionen (-M). Je Wert ein festes
# Muster, nie ein Wert als eigenes Argument. --confine-root und --insecure-links fehlen mit Absicht: sie höben die Grenze von QUELLE auf.
ERLAUBT = frozenset({
    "--list-only", "--specials", "--no-specials", "--msgs2stderr", "--no-msgs2stderr", "--new-compress", "--old-compress",
    "--delete-missing-args", "--ignore-missing-args", "--ignore-errors", "--copy-unsafe-links", "--safe-links", "--numeric-ids", "--use-qsort",
    "--append", "--inplace", "--no-W", "--no-implied-dirs", "--open-noatime",
})
ERLAUBT_MUSTER = re.compile(
    r"--compress-level=-?[0-9]{1,2}"
    r"|-B[0-9]{1,10}"
    r"|--timeout=[0-9]{1,10}"
    r"|--bwlimit=[0-9]{1,10}"
    r"|--checksum-seed=-?[0-9]{1,10}"
    r"|--(?:checksum|compress)-choice=[A-Za-z0-9][A-Za-z0-9,_-]{0,63}"
    r"|--skip-compress=[A-Za-z0-9][A-Za-z0-9/._*?\[\]-]{0,1023}"
    r"|--max-alloc=[0-9][0-9A-Za-z.]{0,19}"
    r"|--(?:info|debug)=[A-Za-z0-9][A-Za-z0-9,]{0,1023}",
    re.ASCII)

PFAD_REGELN = """Ein Pfad: nicht leer, ohne Steuerzeichen, beginnt nicht mit „-“, kein Teil „..“ (rsync zieht „a/../x“ zu „x“ zusammen -- so würde aus
„a/../--daemon“ wieder eine Option); relativ nur ohne Platzhalter (* ? [): rsync erweitert sie gegen das Home, ein Name mit „-“ am Anfang würde zur Option.
Welcher Pfad für welche Art gilt, entscheidet danach art_bestimmen() (seit 1.11.60)."""

ZEIT = "%Y-%m-%dT%H:%M:%SZ"
ZEIT_MUSTER = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", re.ASCII)


class Abgelehnt(Exception):
    def __init__(self, grund: str, wert=None):
        super().__init__(grund)
        self.grund = grund
        self.wert = wert


def befehl_pruefen(befehl: str | None) -> str:
    """Der Block der sichtbaren Befehlszeile, sonst Abgelehnt."""
    if not befehl:
        raise Abgelehnt("ohne-befehl")
    treffer = BEFEHL.fullmatch(befehl)
    if not treffer:
        raise Abgelehnt("befehl", befehl)
    vor_e = treffer.group(2)
    if "s" not in vor_e:
        raise Abgelehnt("ohne-s", befehl)
    if MIT_ARGUMENT & set(vor_e):
        raise Abgelehnt("block", befehl)
    return treffer.group(1)


def buchstaben(block: str) -> str:
    """Die Buchstaben des Blocks vor „e.“ -- die Kurzoptionen (danach folgen nur die Fähigkeiten des Clients)."""
    return BLOCK.fullmatch(block).group(1)


def argumente_lesen(lesen) -> tuple[list[bytes], bytes]:
    """Die geschützten Argumente bis zum leeren und alle dabei gelesenen Bytes (auch die danach) -- rsync bekommt sie unverändert."""
    roh = bytearray()
    anfang = 0
    argumente: list[bytes] = []
    while True:
        ende = roh.find(b"\0", anfang)
        if ende < 0:
            if len(roh) - anfang > MAX_LAENGE:
                raise Abgelehnt("zu-lang", bytes(roh[anfang:anfang + 80]))
            if len(roh) > MAX_GESAMT:
                raise Abgelehnt("zu-gross")
            stueck = lesen(65536)
            if not stueck:
                raise Abgelehnt("unvollstaendig")
            roh += stueck
            continue
        argument = bytes(roh[anfang:ende])
        anfang = ende + 1
        if not argument:
            return argumente, bytes(roh)
        if len(argument) > MAX_LAENGE:
            raise Abgelehnt("zu-lang", argument[:80])
        argumente.append(argument)
        if len(argumente) > MAX_ARGUMENTE:
            raise Abgelehnt("zu-viele")
        if anfang > MAX_GESAMT:
            raise Abgelehnt("zu-gross")


def option_erlaubt(argument: bytes) -> bool:
    try:
        text = argument.decode("ascii")
    except UnicodeDecodeError:
        return False
    return text in ERLAUBT or ERLAUBT_MUSTER.fullmatch(text) is not None


def pfad_erlaubt(pfad: bytes) -> bool:
    """Siehe PFAD_REGELN."""
    if not pfad or pfad.startswith(b"-") or any(b < 0x20 or b == 0x7F for b in pfad):
        return False
    if b".." in pfad.split(b"/"):
        return False
    return pfad.startswith(b"/") or not any(z in pfad for z in b"*?[")


def argumente_pruefen(argumente: list[bytes]) -> tuple[list[str], list[bytes]]:
    """Optionen und Pfade der geschützten Argumente, sonst Abgelehnt."""
    if not argumente or argumente[0] != b"rsync":
        raise Abgelehnt("arg0", argumente[0] if argumente else None)
    if b"." not in argumente:
        raise Abgelehnt("ohne-punkt")
    punkt = argumente.index(b".")
    optionen = argumente[1:punkt]
    pfade = argumente[punkt + 1:]
    for option in optionen:
        if not option_erlaubt(option):
            raise Abgelehnt("option", option)
    if not pfade:
        raise Abgelehnt("ohne-pfad")
    for pfad in pfade:
        if not pfad_erlaubt(pfad):
            raise Abgelehnt("pfad", pfad)
    return [o.decode("ascii") for o in optionen], pfade


def in_quelle(pfad: bytes) -> bool:
    """Genau QUELLE oder ein absoluter Pfad darin („..“ hat pfad_erlaubt() schon abgelehnt)."""
    quelle = QUELLE.encode("ascii")
    return pfad == quelle or pfad.startswith(quelle + b"/")


def art_bestimmen(block: str, optionen: list[str], pfade: list[bytes], freigabe) -> str:
    """„abholung“, „auflistung“ oder „auswahl“ -- sonst Abgelehnt (NAS-16, seit 1.11.60). freigabe() fragt nur, wenn es darauf ankommt."""
    vor_e = buchstaben(block)
    liste = "--list-only" in optionen
    if "r" in vor_e:
        for pfad in pfade:
            if not in_quelle(pfad):
                raise Abgelehnt("ausserhalb", pfad)
        return "auflistung" if liste or "n" in vor_e else "abholung"
    if not liste:
        raise Abgelehnt("ohne-r", block)
    if pfade == [b"/"]:
        return "auflistung"
    if all(p.startswith(b"/") for p in pfade) and freigabe():
        return "auswahl"
    raise Abgelehnt("ausserhalb", b" ".join(pfade))


def vertrauenswuerdig(st) -> bool:
    """Eine Datei, die nur root schreiben kann: regulär, Eigentümer root, weder Gruppe noch andere mit Schreibrecht."""
    return stat.S_ISREG(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022


def freigabe_pruefen(pfad: str, jetzt: float) -> tuple[bool, str | None]:
    """(frei, Vermerk): frei, solange die Datei FREIGABE von root eine Unix-Zeit nach jetzt nennt, höchstens FREIGABE_MAX voraus. Der Vermerk sagt fürs
    Journal, warum eine vorhandene Datei nicht gilt."""
    try:
        fd = os.open(pfad, os.O_RDONLY | O_NOFOLLOW | O_BINARY)
    except FileNotFoundError:
        return False, None
    except OSError:
        return False, "nicht-lesbar"
    try:
        if not vertrauenswuerdig(os.fstat(fd)):
            return False, "nicht-von-root"
        inhalt = os.read(fd, 65).strip()
    except OSError:
        return False, "nicht-lesbar"
    finally:
        os.close(fd)
    if not re.fullmatch(rb"[0-9]{1,12}", inhalt):
        return False, "inhalt"
    bis = int(inhalt)
    if bis <= jetzt:
        return False, "abgelaufen"
    if bis > jetzt + FREIGABE_MAX:
        return False, "zu-weit"
    return True, None


def status_neu(alt, beginn: float, ende: float, rc: int) -> dict:
    """Der Status nach einer Abholung: die letzte (Beginn, Ende, Rückgabe) und die letzte gelungene (aus dem alten Status, wenn diese nicht gelang)."""
    gelungen = None
    if isinstance(alt, dict):
        g = alt.get("gelungen")
        if isinstance(g, dict) and all(isinstance(g.get(k), str) and ZEIT_MUSTER.fullmatch(g[k]) for k in ("beginn", "ende")):
            gelungen = {"beginn": g["beginn"], "ende": g["ende"]}
    letzte = {"beginn": time.strftime(ZEIT, time.gmtime(beginn)), "ende": time.strftime(ZEIT, time.gmtime(ende)), "rc": int(rc)}
    if rc == 0:
        gelungen = {"beginn": letzte["beginn"], "ende": letzte["ende"]}
    return {"fassung": 1, "letzte": letzte, "gelungen": gelungen}


def _alles_schreiben(fd: int, daten: bytes) -> None:
    while daten:
        daten = daten[os.write(fd, daten):]


def status_schreiben(pfad: str, beginn: float, ende: float, rc: int) -> None:
    """Schreibt den Status atomar (neue Datei, dann umbenennen), unter einer Sperre im selben Ordner; OSError geht an den Aufrufer."""
    ordner = os.path.dirname(pfad)
    sperre = os.open(os.path.join(ordner, ".sperre"), os.O_RDWR | os.O_CREAT | O_NOFOLLOW, 0o644)
    try:
        if fcntl is not None:
            fcntl.flock(sperre, fcntl.LOCK_EX)
        try:
            fd = os.open(pfad, os.O_RDONLY | O_NOFOLLOW | O_BINARY)
            try:
                alt = json.loads(os.read(fd, MAX_GESAMT).decode("ascii"))
            finally:
                os.close(fd)
        except (OSError, ValueError):
            alt = None
        daten = (json.dumps(status_neu(alt, beginn, ende, rc), ensure_ascii=True, sort_keys=True) + "\n").encode("ascii")
        neu = os.path.join(ordner, f".status.{os.getpid()}.neu")
        fd = os.open(neu, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | O_NOFOLLOW | O_BINARY, 0o644)
        try:
            _alles_schreiben(fd, daten)
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o644)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(neu, pfad)
    finally:
        os.close(sperre)


def rsync_aufruf(block: str, rsync=(RSYNC,)) -> list[str]:
    """Die feste Argumentliste -- ohne Shell, nichts aus dem Befehl außer dem geprüften Block; --confine-root seit 1.11.60."""
    return [*rsync, "--server", "--sender", f"--confine-root={QUELLE}", block]


def umgebung_fuer_rsync(umgebung) -> dict[str, str]:
    """Nur PATH (fest), HOME, USER, LOGNAME und die Sprache (LANG, LC_*, so wie sshd sie durchlässt)."""
    neu = {"PATH": "/usr/bin:/bin"}
    for name, wert in umgebung.items():
        if name in ("HOME", "USER", "LOGNAME", "LANG") or name.startswith("LC_"):
            neu[name] = wert
    return neu


def anzeige(wert, laenge: int = 160) -> str:
    """Für das Journal: druckbares ASCII, alles andere als \\xNN, gekürzt."""
    if wert is None:
        return ""
    if isinstance(wert, str):
        wert = wert.encode("utf-8", "surrogateescape")
    text = "".join(chr(b) if 0x20 <= b < 0x7F and b != 0x5C else f"\\x{b:02x}" for b in wert[:laenge])
    return text + ("..." if len(wert) > laenge else "")


def journal(text: str) -> None:
    try:
        import syslog
    except ImportError:  # nur ohne syslog (nicht auf dem Server)
        _stderr(f"{KENNUNG}: {text}\n")
        return
    syslog.openlog(KENNUNG, syslog.LOG_PID, syslog.LOG_AUTHPRIV)
    syslog.syslog(syslog.LOG_NOTICE, text)


def _stderr(text: str) -> None:
    try:
        os.write(2, text.encode("utf-8", "replace"))
    except OSError:
        pass


def weiterreichen(eingang: int, ziel, schon: bytes) -> None:
    """Erst die schon gelesenen Bytes an rsync, dann alles weitere von stdin, bis zum Ende; ziel ist stdin von rsync."""
    fd = ziel.fileno()
    try:
        daten = schon
        while True:
            while daten:
                daten = daten[os.write(fd, daten):]
            daten = os.read(eingang, 65536)
            if not daten:
                break
    except OSError:  # rsync ist schon beendet
        pass
    finally:
        try:
            ziel.close()
        except OSError:
            pass


def main(umgebung=None, *, eingang: int = 0, rsync=(RSYNC,), protokoll=None, frist: float = FRIST, status: str = STATUS,
         freigabe: str = FREIGABE, uhr=time.time) -> int:
    umgebung = os.environ if umgebung is None else umgebung
    protokoll = protokoll or journal
    nr = os.getpid()

    def frist_abgelaufen():
        protokoll(f"abgelehnt {nr} grund=frist")
        _stderr("abgelehnt\n")
        os._exit(1)

    def frei() -> bool:
        ja, vermerk = freigabe_pruefen(freigabe, uhr())
        if vermerk:
            protokoll(f"freigabe {nr} gilt-nicht={vermerk}")
        return ja

    try:
        block = befehl_pruefen(umgebung.get("SSH_ORIGINAL_COMMAND"))
        wecker = threading.Timer(frist, frist_abgelaufen)
        wecker.daemon = True
        wecker.start()
        try:
            argumente, roh = argumente_lesen(lambda n: os.read(eingang, n))
        finally:
            wecker.cancel()
        optionen, pfade = argumente_pruefen(argumente)
        art = art_bestimmen(block, optionen, pfade, frei)
    except Abgelehnt as a:
        protokoll(f"abgelehnt {nr} grund={a.grund}" + (f" wert={anzeige(a.wert)}" if a.wert is not None else ""))
        _stderr("abgelehnt\n")
        return 1

    protokoll(f"start {nr} art={art} block={block} optionen={' '.join(optionen) or '-'} pfade={anzeige(b' '.join(pfade), 400)}")
    beginn = uhr()
    try:
        kind = subprocess.Popen(rsync_aufruf(block, rsync), stdin=subprocess.PIPE, env=umgebung_fuer_rsync(umgebung), close_fds=True)
    except OSError as fehler:
        protokoll(f"abgelehnt {nr} grund=start wert={type(fehler).__name__}")
        _stderr("abgelehnt\n")
        rc = 1
    else:
        threading.Thread(target=weiterreichen, args=(eingang, kind.stdin, roh), daemon=True).start()
        rc = kind.wait()
        if rc < 0:
            rc = 128 - rc
        protokoll(f"ende {nr} rc={rc}")
    if art == "abholung":
        try:
            status_schreiben(status, beginn, uhr(), rc)
        except OSError as fehler:
            protokoll(f"status {nr} fehler={type(fehler).__name__}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
