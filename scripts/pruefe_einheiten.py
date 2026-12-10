"""Einheiten und Dateien vergleichen (seit 1.11.26, Frage F2 aus 1.11.22; Dateien der NAS-Sicherung seit 1.11.63): liegen die Einheiten aus
scripts/server/ so in /etc/systemd/system und die übrigen Dateien des Servers dort, wo sie hingehören, wie das Repo sie hat?

update.sh holt mit git pull die Dateien des Repos, installiert sie aber nicht -- nach einer Änderung (etwa 1.11.22: gunicorn ohne Steuer-Socket) liefe der
Dienst sonst still mit der alten Fassung weiter. Dieses Skript ruft update.sh vor der Zeile FERTIG auf (Server-Schritt S11). Es vergleicht nur und meldet
jede Abweichung mit dem Befehl zum Ansehen und zum Übernehmen; es installiert nichts, startet nichts neu und schreibt nichts (Betreibervorgabe 25.11.2026).

Seit 1.11.63 (NAS-Sicherung N-2, Vorgabe des Betriebs vom 01.12.2026) dazu DATEIEN: backup.sh, der ForceCommand von nasbackup („Wächter“), die Prüfung der
Anmeldungen, der Match-Block für sshd und die beiden Dateien von fail2ban -- und es meldet eine authorized_keys bei nasbackup (NIE_DA), die es nach N-1b
nicht mehr geben soll.

Seit 1.11.75 (N-3a, Vorgabe des Betriebs vom 04.12.2026) dazu die Rechte der beiden Ordner (ordner_pruefen()): jeder Ordner in erp-data, in den der
aufrufende Benutzer (update.sh: tobias) nicht schreiben oder nicht hinein kann -- Schreibprobe über access(2), es wird nichts geschrieben (Anlass:
project_files ohne u+w seit dem Umzug, 500 beim Hochladen am 03.12.2026); jeder Eintrag in erp-data mit Rechten für andere; backups nicht genau 0750 (die
Gruppenbits sind dort die Maske der ACL von nasbackup). Nur unter Linux; als root ohne Aussage (root darf überall schreiben). Seit 1.11.78 (Einspielen von
N-3a, Betreiberangabe 07.12.2026) dazu die Standard-ACL von backups: ein Eintrag für andere darin hieße Rechte für andere an jeder dort neu angelegten Datei
(sie gilt statt der umask). Gelesen über das erweiterte Attribut system.posix_acl_default (Standardbibliothek, ohne getfacl); keine Standard-ACL ist kein
Befund.

Seit 1.11.76 (N-3b) dazu die Empfängerdatei der Verschlüsselung (sicherung-empfaenger.txt -> /etc/dk-sicherung/empfaenger.txt). Solange im Repo keine zwei
Empfänger stehen (empfaenger_bereit()), nennt die Meldung für backup.sh und die Empfängerdatei statt des Befehls „noch nicht“ -- backup.sh ab 1.11.76 bräche
ohne Empfänger jede Nacht ab. Seit 1.11.79 stehen beide im Repo (A und B des Betriebs); „noch nicht“ bleibt als Schutz, falls die Datei wieder ohne zwei
Empfänger ist.

Seit 1.11.77 (Frage N3b-1, Antwort des Betriebs vom 07.12.2026: Variante 2) dazu age (age_pruefen()): backup.sh ruft nur /usr/local/bin/age, die Fassung
1.4.0 von der Release-Seite. Ihre SHA-256 steht im Repo in scripts/server/age.sha256 (zwei Zeilen im Format von sha256sum: die Datei von der Release-Seite,
wie GitHub sie angibt, und age/age daraus -- die Einrichtung prüft beide mit sha256sum -c); verglichen wird die installierte Datei mit der Zeile age/age.
Fehlt sie oder weicht sie ab, eine Meldung ohne Befehl (Einrichtung in den Server-Schritten). Die Empfänger gelten seit 1.11.77 nur als Post-Quanten-
Schlüssel (age1pq1…), wie backup.sh sie verlangt.

Seit 1.11.82 (Rückmeldung des Betriebs zu N-3c, 08.12.2026) dazu die ACL von /home/tobias (home_pruefen()): nasbackup darf dort seit N-1b nur hinein
(user:nasbackup:--x), um /home/tobias/backups zu erreichen. Für den Assistenten von UGOS bekommt es vorübergehend r-x (sonst lässt sich /home/tobias in der
Ordnerauswahl nicht aufklappen) -- bleibt das stehen oder fehlt der Eintrag, eine Meldung mit dem Befehl zum Zurückstellen. Geprüft wird der Eintrag selbst
(was getfacl als Eintrag zeigt und setfacl setzt), gelesen über system.posix_acl_access. Nur unter Linux; sonst keine Zeile.

Seit 1.11.84 (Zertifikate) dazu in DATEIEN die Prüfung der Zertifikate (dk_zertifikate_pruefen.py); ihre Einheiten vergleicht es wie jede andere.

Seit 1.11.87 (Befund Schutz-Kopfzeilen, Antwort 3 des Betriebs vom 10.12.2026) dazu die nginx-Datei des ERP (nginx-erp.conf ->
/etc/nginx/sites-available/erp) und ihre Seite für 502/504 (erp-wartung.html -> /etc/nginx/dk-erp/wartung.html), die Seite zuerst: lädt nginx die neue
Datei, muss die Seite schon da sein. Vor dem Übernehmen der nginx-Datei sichert der Befehl die installierte nach /home/tobias (…vor-<VERSION>, tobias
gehört sie, lesbar ohne sudo -- wie jede Sicherung der Server-Schritte, Vorgabe des Betriebs vom 28.11.2026).

Seit 1.11.88 (Antworten 1 und 4 des Betriebs vom 10.12.2026) dazu die nginx-Datei des Portals (nginx-kunde.conf ->
/etc/nginx/conf.d/kunde.dachkonzepte.gmbh.conf) und ihre Seite für 502/504 (portal-wartung.html -> /etc/nginx/dk-portal/wartung.html), die Seite zuerst.
Und jeder Befehl „Übernehmen“ -- Einheit wie Datei -- sichert vorher die installierte Fassung nach /home/tobias/<Name>.vor-<VERSION> (_mit_sicherung(),
tobias gehört sie; ein „/“ im Namen wird „-“). Gemeldet wird „Übernehmen“ nur für eine Datei, die da ist und abweicht -- die Sicherung findet also immer
eine Quelle; „noch nicht“ (ohne Empfänger) bleibt ohne Befehl.

Rückgabe 0: alles wie im Repo. 1: mindestens eine Abweichung, eine fehlende oder nicht lesbare Datei, eine authorized_keys bei nasbackup, age fehlt oder
weicht ab, ein Befund an der ACL von /home/tobias oder an den Ordnern. Nur Standardbibliothek, keine Datenbank, keine Umgebung. --ziel und --wurzel nur für Tests (auf dem Server /etc/systemd/system und /).
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import os
import re
import stat
import sys
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parents[1]
EINHEITEN = REPO / "scripts" / "server"
ZIEL = Path("/etc/systemd/system")
ROOT_INSTALL = "sudo install -m 755 -o root -g root {quelle} {ziel}"
CONF_INSTALL = "sudo install -m 644 -o root -g root {quelle} {ziel}"
FAIL2BAN_NEU = " && sudo fail2ban-client -t && sudo systemctl restart fail2ban"
NGINX_NEU = " && sudo nginx -t && sudo systemctl reload nginx && sleep 2"
# seit 1.11.87: die Fassung des Repos für den Namen der Sicherung (Betreibervorgabe 28.11.2026: Sicherungen nach /home/tobias/…vor-<Version>);
# seit 1.11.88 vor jedem Befehl „Übernehmen“ (Antwort 4 des Betriebs vom 10.12.2026)
FASSUNG = (REPO / "VERSION").read_text(encoding="utf-8").strip() if (REPO / "VERSION").exists() else "unbekannt"
SICHERUNG = "sudo install -m 644 -o tobias -g tobias {ort} /home/tobias/{name}.vor-{fassung}"
# (Datei in scripts/server/, Ort auf dem Server, Befehl zum Übernehmen)
DATEIEN = (
    ("backup.sh", "/home/tobias/backup.sh", "cp {quelle} {ziel}   (als tobias; behält die Rechte der installierten Datei)"),
    ("dk_nas_abholung.py", "/usr/local/lib/dk-sicherung/dk_nas_abholung.py", ROOT_INSTALL),
    ("dk_sicherung_pruefen.py", "/usr/local/lib/dk-sicherung/dk_sicherung_pruefen.py", ROOT_INSTALL),
    ("sshd-nasbackup.conf", "/etc/ssh/sshd_config.d/nasbackup-regeln.conf",
     CONF_INSTALL + " && sudo sshd -t && sudo systemctl reload ssh && sleep 2   (vorher sshd -T wie in den Server-Schritten N-2)"),
    ("fail2ban-dachkonzepte.local", "/etc/fail2ban/jail.d/dachkonzepte.local", CONF_INSTALL + FAIL2BAN_NEU),
    ("fail2ban.local", "/etc/fail2ban/fail2ban.local", CONF_INSTALL + FAIL2BAN_NEU),
    # seit 1.11.75 (N-3a): die UMask des ERP -- erp.service selbst bleibt von Hand eingerichtet (S6b)
    ("erp.service.d/umask.conf", "/etc/systemd/system/erp.service.d/umask.conf",
     "sudo install -D -m 644 -o root -g root {quelle} {ziel} && sudo systemctl daemon-reload && sudo systemctl restart erp"),
    # seit 1.11.76 (N-3b): die beiden Empfänger der Verschlüsselung (A, B) -- öffentliche Schlüssel, liest backup.sh als tobias
    ("sicherung-empfaenger.txt", "/etc/dk-sicherung/empfaenger.txt", "sudo install -D -m 644 -o root -g root {quelle} {ziel}"),
    # seit 1.11.84: die Prüfung der Zertifikate (läuft als dkzert über dk-zertifikate-pruefen.timer -- kein Neustart nötig)
    ("dk_zertifikate_pruefen.py", "/usr/local/lib/dk-zertifikate/dk_zertifikate_pruefen.py", ROOT_INSTALL),
    # seit 1.11.87: die Seite von nginx für 502/504 und die nginx-Datei des ERP -- die Seite zuerst (die Datei verweist auf sie); nach dem Neuladen
    # sleep 2 (Betreibervorgabe 28.11.2026); die Sicherung davor setzt seit 1.11.88 _mit_sicherung() wie für jede Datei
    ("erp-wartung.html", "/etc/nginx/dk-erp/wartung.html", "sudo install -D -m 644 -o root -g root {quelle} {ziel}"),
    ("nginx-erp.conf", "/etc/nginx/sites-available/erp", CONF_INSTALL + NGINX_NEU),
    # seit 1.11.88 (Antwort 1 des Betriebs vom 10.12.2026): dasselbe für das Portal, der Ort am Server laut Betrieb
    ("portal-wartung.html", "/etc/nginx/dk-portal/wartung.html", "sudo install -D -m 644 -o root -g root {quelle} {ziel}"),
    ("nginx-kunde.conf", "/etc/nginx/conf.d/kunde.dachkonzepte.gmbh.conf", CONF_INSTALL + NGINX_NEU),
)
# Seit 1.11.76: solange im Repo keine zwei Empfänger stehen, nennt die Meldung für diese beiden statt des Befehls den Grund -- backup.sh ab 1.11.76 bricht
# ohne Empfänger jede Nacht ab, die alte Fassung sichert bis dahin weiter.
EMPFAENGER = "sicherung-empfaenger.txt"
ERST_MIT_EMPFAENGERN = ("backup.sh", EMPFAENGER)
NOCH_OHNE_EMPFAENGER = ("noch nicht -- im Repo stehen noch keine zwei Empfänger (scripts/server/sicherung-empfaenger.txt); "
                        "backup.sh ab 1.11.76 bräche ohne sie jede Nacht ab")
# Seit N-1b (Betreiberangabe 01.12.2026): nasbackup meldet sich nur mit Passwort an, sshd liest für nasbackup keine authorized_keys mehr.
NIE_DA = ("/home/nasbackup/.ssh/authorized_keys", "/home/nasbackup/.ssh/authorized_keys2")
# Seit 1.11.75 (N-3a): die Rechte im Datenordner und im Ordner der Sicherungen.
DATENORDNER = "/home/tobias/erp-data"
SICHERUNGEN = "/home/tobias/backups"
SICHERUNGEN_MODUS = 0o750
# Seit 1.11.78: die Standard-ACL im Format des Kernels -- Kopf 4 Bytes (Fassung 2, little-endian), je Eintrag 8 Bytes (Art u16, Rechte u16, ID u32).
STANDARD_ACL = "system.posix_acl_default"
_ACL_FASSUNG = 2
_ACL_ANDERE = 0x20
# Seit 1.11.82: nasbackup auf /home/tobias genau --x (seit N-1b; der UGOS-Assistent braucht vorübergehend r-x).
HOME = "/home/tobias"
NASBACKUP = "nasbackup"
HOME_SOLL = 0o1
ZUGRIFFS_ACL = "system.posix_acl_access"
_ACL_BENUTZER = 0x02
ZURUECKSTELLEN = f"setfacl -m u:{NASBACKUP}:--x {HOME}"
HOECHSTENS = 20  # so viele Ordner nennt die Meldung, dann „… und N weitere“
# Seit 1.11.77 (N3b-1): age 1.4.0 von der Release-Seite; die Prüfsummen im Repo (Format von sha256sum, ohne Kommentar -- sha256sum -c am Server).
AGE = "/usr/local/bin/age"
AGE_PRUEFSUMMEN = "age.sha256"
AGE_IN_DER_DATEI = "age/age"
_PRUEFSUMMEN_ZEILE = re.compile(r"([0-9a-f]{64})  (\S+)")
_RELEASE_DATEI = re.compile(r"age-v([0-9]+\.[0-9]+\.[0-9]+)-linux-amd64\.tar\.gz")


def empfaenger_bereit(ordner: Path = EINHEITEN) -> bool:
    """Seit 1.11.76: stehen in der Empfängerdatei des Repos genau zwei verschiedene Zeilen „age1pq1…“ (wie backup.sh sie verlangt; seit 1.11.77 nur
    Post-Quanten-Schlüssel)?"""
    try:
        text = (ordner / EMPFAENGER).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    zeilen = [z for z in text.split("\n") if z.strip() and not z.startswith("#")]
    return len(zeilen) == 2 and len(set(zeilen)) == 2 and all(re.fullmatch(r"age1pq1[0-9a-z]+", z) for z in zeilen)


def age_soll(ordner: Path = EINHEITEN) -> tuple[str, str] | None:
    """Seit 1.11.77: (Fassung, SHA-256 von age/age) aus scripts/server/age.sha256 -- genau zwei Zeilen „<64 Hex>  <Name>“, eine für die Datei von der
    Release-Seite (age-v<Fassung>-linux-amd64.tar.gz), eine für age/age; sonst None."""
    try:
        zeilen = (ordner / AGE_PRUEFSUMMEN).read_bytes().decode("ascii").split("\n")
    except (OSError, UnicodeDecodeError):
        return None
    if zeilen[-1:] != [""] or len(zeilen) != 3:
        return None
    treffer = [_PRUEFSUMMEN_ZEILE.fullmatch(z) for z in zeilen[:2]]
    if not all(treffer):
        return None
    namen = {m.group(2): m.group(1) for m in treffer}
    release = [_RELEASE_DATEI.fullmatch(n) for n in namen if n != AGE_IN_DER_DATEI]
    if AGE_IN_DER_DATEI not in namen or len(release) != 1 or release[0] is None:
        return None
    return release[0].group(1), namen[AGE_IN_DER_DATEI]


def _sha256(pfad: Path) -> str:
    summe = hashlib.sha256()
    with open(pfad, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            summe.update(block)
    return summe.hexdigest()


def age_pruefen(wurzel: Path = Path("/"), ordner: Path = EINHEITEN, *, soll: tuple[str, str] | None = None) -> list[str]:
    """Seit 1.11.77: die Zeilen der Meldung zu /usr/local/bin/age; leer, wenn die Datei die Prüfsumme aus dem Repo hat. Ändert nichts.
    soll nur für Tests (Fassung, Prüfsumme) -- sonst aus scripts/server/age.sha256."""
    soll = soll or age_soll(ordner)
    if soll is None:
        return [f"!!! scripts/server/{AGE_PRUEFSUMMEN} fehlt oder hat nicht genau die zwei Zeilen von sha256sum -- age nicht geprüft."]
    fassung, summe = soll
    pfad = _auf_dem_server(wurzel, AGE)
    if not pfad.exists():
        return [f"!!! age {fassung} ist nicht installiert ({AGE} fehlt) -- Einrichtung in den Server-Schritten."]
    try:
        ist = _sha256(pfad)
    except OSError as fehler:
        return [f"!!! {AGE} nicht lesbar ({type(fehler).__name__})."]
    if ist != summe:
        return [f"!!! {AGE} hat nicht die Prüfsumme aus dem Repo -- nicht die geprüfte Datei von der Release-Seite (age {fassung}).",
                f"    Ist:  {ist}",
                f"    Soll: {summe}   (scripts/server/{AGE_PRUEFSUMMEN}, Zeile {AGE_IN_DER_DATEI})",
                "    Neu einrichten wie in den Server-Schritten (Datei von der Release-Seite, sha256sum -c, install)."]
    return []


def _modus(pfad: Path) -> int:
    return pfad.lstat().st_mode


def _acl_eintraege(roh: bytes) -> list[tuple[int, int, int]] | None:
    """(Art, Rechte, ID) je Eintrag einer ACL im Format des Kernels; None, wenn der Inhalt nicht dem Format entspricht (seit 1.11.82 gemeinsam)."""
    if len(roh) < 4 or (len(roh) - 4) % 8 or int.from_bytes(roh[:4], "little") != _ACL_FASSUNG:
        return None
    return [(int.from_bytes(roh[i:i + 2], "little"), int.from_bytes(roh[i + 2:i + 4], "little"), int.from_bytes(roh[i + 4:i + 8], "little"))
            for i in range(4, len(roh), 8)]


def andere_in_standard_acl(roh: bytes) -> int | None:
    """Seit 1.11.78: die Rechte für andere (0–7) aus dem Inhalt von system.posix_acl_default; None, wenn er nicht dem Format entspricht."""
    eintraege = _acl_eintraege(roh)
    if eintraege is None:
        return None
    andere = [rechte for art, rechte, _id in eintraege if art == _ACL_ANDERE]
    return andere[0] & 0o7 if len(andere) == 1 else None


def rechte_des_benutzers(roh: bytes | None, uid: int) -> int | None:
    """Seit 1.11.82: die Rechte (0–7) des benannten Eintrags user:<uid> einer Zugriffs-ACL; None ohne erweiterte ACL oder ohne Eintrag für uid.
    ValueError bei unbekanntem Format oder mehr als einem Eintrag für uid."""
    if roh is None:
        return None
    eintraege = _acl_eintraege(roh)
    if eintraege is None:
        raise ValueError("ACL in unbekanntem Format")
    treffer = [rechte & 0o7 for art, rechte, kennung in eintraege if art == _ACL_BENUTZER and kennung == uid]
    if len(treffer) > 1:
        raise ValueError("mehr als ein Eintrag für denselben Benutzer")
    return treffer[0] if treffer else None


def _acl_lesen(pfad: Path, name: str) -> bytes | None:
    """Der Inhalt des erweiterten Attributs name (system.posix_acl_…), ohne Verknüpfungen zu folgen; None, wenn es fehlt (keine erweiterte ACL bzw. keine
    Standard-ACL) oder das Dateisystem keine ACL kennt. Jeder andere Fehler geht weiter."""
    if not hasattr(os, "getxattr"):
        return None
    try:
        return os.getxattr(pfad, name, follow_symlinks=False)
    except OSError as fehler:
        if fehler.errno in (errno.ENODATA, errno.ENOTSUP, errno.EOPNOTSUPP):
            return None
        raise


def _standard_acl(pfad: Path) -> bytes | None:
    """Der Inhalt von system.posix_acl_default; None, wenn der Ordner keine Standard-ACL hat (oder das Dateisystem keine ACL kennt)."""
    return _acl_lesen(pfad, STANDARD_ACL)


def _zugriffs_acl(pfad: Path) -> bytes | None:
    """Seit 1.11.82: der Inhalt von system.posix_acl_access; None ohne erweiterte ACL (oder ohne ACL im Dateisystem)."""
    return _acl_lesen(pfad, ZUGRIFFS_ACL)


def _uid(name: str) -> int | None:
    """Seit 1.11.82: die uid des Benutzers; None, wenn es ihn nicht gibt (oder kein pwd -- nicht Linux)."""
    try:
        import pwd
    except ImportError:
        return None
    try:
        return pwd.getpwnam(name).pw_uid
    except KeyError:
        return None


def _rechte_text(rechte: int) -> str:
    return "".join(z if rechte & b else "-" for z, b in (("r", 4), ("w", 2), ("x", 1)))


def home_pruefen(wurzel: Path = Path("/"), *, acl=None, uid: int | None = None) -> list[str] | None:
    """Seit 1.11.82: die Zeilen der Meldung zur ACL von /home/tobias für nasbackup; leer, wenn der Eintrag genau --x ist; None, wenn nicht geprüft (kein
    Linux). Ändert nichts. acl und uid nur für Tests (sonst system.posix_acl_access und die uid aus pwd)."""
    if acl is None and uid is None and os.name != "posix":
        return None
    acl = acl or _zugriffs_acl
    if uid is None:
        uid = _uid(NASBACKUP)
        if uid is None:
            return [f"!!! Benutzer {NASBACKUP} fehlt -- die ACL von {HOME} nicht geprüft."]
    try:
        rechte = rechte_des_benutzers(acl(_auf_dem_server(wurzel, HOME)), uid)
    except OSError as fehler:
        return [f"!!! {HOME}: ACL nicht lesbar ({type(fehler).__name__}) -- prüfen mit: getfacl -p {HOME}"]
    except ValueError as fehler:
        return [f"!!! {HOME}: {fehler} -- prüfen mit: getfacl -p {HOME}"]
    if rechte is None:
        return [f"!!! {HOME}: kein Eintrag für {NASBACKUP} in der ACL -- eingerichtet ist --x (N-1b), ohne kommt die Abholung nicht bis backups; "
                f"setzen: {ZURUECKSTELLEN}"]
    if rechte == HOME_SOLL:
        return []
    if rechte & ~HOME_SOLL:
        return [f"!!! {HOME}: {NASBACKUP} hat {_rechte_text(rechte)} statt --x -- mehr als die Abholung braucht (nach dem UGOS-Assistenten "
                f"zurückstellen); zurückstellen: {ZURUECKSTELLEN}"]
    return [f"!!! {HOME}: {NASBACKUP} hat {_rechte_text(rechte)} statt --x -- so kommt die Abholung nicht bis backups; zurückstellen: {ZURUECKSTELLEN}"]


def _darf(pfad: Path) -> bool:
    """Schreibprobe ohne Schreiben: darf der aufrufende Benutzer in den Ordner schreiben und hinein (access(2), auch ACL und nur lesbare Mounts)?"""
    return os.access(pfad, os.W_OK | os.X_OK)


def _als_root() -> bool:
    return os.name == "posix" and os.geteuid() == 0


def einheiten(ordner: Path = EINHEITEN) -> list[Path]:
    """Jede Einheit des Repos (*.service, *.timer), nach Namen."""
    return sorted([*ordner.glob("*.service"), *ordner.glob("*.timer")], key=lambda p: p.name)


def _uebernehmen(datei: Path, ziel: Path) -> str:
    befehl = f"sudo install -m 644 -o root -g root {datei.as_posix()} {ziel.as_posix()}/ && sudo systemctl daemon-reload"
    if datei.suffix == ".service" and (datei.with_suffix(".timer")).exists():
        return befehl + f"   (läuft über {datei.stem}.timer -- kein Neustart nötig)"
    return befehl + f" && sudo systemctl restart {datei.name}"


def _mit_sicherung(ort: str, name: str, befehl: str) -> str:
    """Seit 1.11.88: vor dem Befehl die installierte Fassung nach /home/tobias (Antwort 4 des Betriebs vom 10.12.2026)."""
    return SICHERUNG.format(ort=ort, name=name.replace("/", "-"), fassung=FASSUNG) + " && " + befehl


def _auf_dem_server(wurzel: Path, ort: str) -> Path:
    """Der Ort unter der Wurzel (auf dem Server „/“, in Tests ein Ordner)."""
    return wurzel.joinpath(*PurePosixPath(ort).parts[1:])


def _gleich(quelle: Path, installiert: Path, name: str, zeilen: list[str], befehl: str, *, anzeige: str, mit_cmp: bool = False) -> None:
    if not installiert.exists():
        zeilen.append(f"!!! {name} ist nicht installiert ({anzeige} fehlt) -- Einrichtung in den Server-Schritten.")
        return
    try:
        gleich = installiert.read_bytes() == quelle.read_bytes()
    except OSError as fehler:
        zeilen.append(f"!!! {name}: {anzeige} nicht lesbar ({type(fehler).__name__})."
                      + (f" Prüfen mit: sudo cmp {anzeige} {quelle.as_posix()}" if mit_cmp else ""))
        return
    if not gleich:
        zeilen += [f"!!! {name} weicht vom Repo ab -- installiert ist eine andere Fassung.",
                   f"    Ansehen:    diff -u {anzeige} {quelle.as_posix()}",
                   f"    Übernehmen: {befehl}"]


def vergleichen(ziel: Path = ZIEL, ordner: Path = EINHEITEN) -> list[str]:
    """Die Zeilen der Meldung je abweichender, fehlender oder nicht lesbarer Einheit; leer, wenn alle wie im Repo sind."""
    zeilen: list[str] = []
    for datei in einheiten(ordner):
        installiert = ziel / datei.name
        _gleich(datei, installiert, datei.name, zeilen, _mit_sicherung(installiert.as_posix(), datei.name, _uebernehmen(datei, ziel)),
                anzeige=installiert.as_posix())
    return zeilen


def dateien_vergleichen(wurzel: Path = Path("/"), ordner: Path = EINHEITEN) -> list[str]:
    """Seit 1.11.63: dasselbe für DATEIEN, dazu je Fund in NIE_DA eine Zeile."""
    zeilen: list[str] = []
    bereit = empfaenger_bereit(ordner)
    for name, ort, befehl in DATEIEN:
        quelle = ordner / name
        installiert = _auf_dem_server(wurzel, ort)
        if name in ERST_MIT_EMPFAENGERN and not bereit:
            befehl = NOCH_OHNE_EMPFAENGER
        else:
            befehl = _mit_sicherung(ort, name, befehl.format(quelle=quelle.as_posix(), ziel=ort))
        _gleich(quelle, installiert, name, zeilen, befehl, anzeige=ort, mit_cmp=True)
    for ort in NIE_DA:
        pfad = _auf_dem_server(wurzel, ort)
        try:
            da = pfad.lstat() is not None
        except FileNotFoundError:
            da = False
        except OSError as fehler:
            zeilen.append(f"!!! {ort} nicht prüfbar ({type(fehler).__name__}) -- prüfen mit: sudo ls -la {PurePosixPath(ort).parent}")
            continue
        if da:
            # seit 1.11.93 (Antwort 3 des Betriebs vom 10.12.2026) beiseite nach /home/tobias wie jede Sicherung (_mit_sicherung), erst dann entfernen --
            # bis 1.11.92 „sudo mv … /root/“
            beiseite = _mit_sicherung(ort, f"nasbackup-{PurePosixPath(ort).name}", f"sudo rm {ort}")
            zeilen += [f"!!! {ort} ist da -- nasbackup meldet sich nur mit Passwort an (N-1b), ein Schlüssel wäre ein zweiter Weg.",
                       f"    Ansehen und entfernen: sudo ls -la {ort} && {beiseite}   (dann prüfen, woher er kam)"]
    return zeilen


def ordner_pruefen(wurzel: Path = Path("/"), *, modus=None, darf=None, gehen=os.walk, standard_acl=None) -> list[str] | None:
    """Seit 1.11.75: die Zeilen der Meldung zu erp-data und backups; leer, wenn alles stimmt; None, wenn nicht geprüft (kein Linux). Ändert nichts.
    modus, darf, gehen, standard_acl nur für Tests (sonst lstat, access, os.walk, system.posix_acl_default)."""
    if modus is None and darf is None and os.name != "posix":
        return None
    modus, schreibprobe = modus or _modus, darf is not None or not _als_root()
    darf = darf or _darf
    standard_acl = standard_acl or _standard_acl
    zeilen: list[str] = []
    daten = _auf_dem_server(wurzel, DATENORDNER)
    if not daten.is_dir():
        zeilen.append(f"!!! {DATENORDNER} fehlt oder ist kein Ordner -- nicht geprüft.")
    else:
        nicht_beschreibbar: list[str] = []
        fehler: list[OSError] = []
        andere = 0
        for ordner, unterordner, dateien in gehen(daten, onerror=fehler.append, followlinks=False):
            ort = PurePosixPath(DATENORDNER, Path(ordner).relative_to(daten).as_posix()).as_posix()
            if schreibprobe and not darf(Path(ordner)):
                nicht_beschreibbar.append(ort)
            for eintrag in [ordner, *(os.path.join(ordner, d) for d in dateien)]:
                try:
                    m = modus(Path(eintrag))
                except OSError:
                    continue  # eben gelöscht
                if not stat.S_ISLNK(m) and m & 0o007:
                    andere += 1
        for f in fehler:
            ort = PurePosixPath(DATENORDNER, Path(f.filename).relative_to(daten).as_posix()).as_posix()
            nicht_beschreibbar.append(f"{ort}   (nicht lesbar: {type(f).__name__})")
        if not schreibprobe:
            zeilen.append("!!! Schreibprobe in erp-data als root ohne Aussage -- bitte als tobias aufrufen (wie update.sh).")
        if nicht_beschreibbar:
            zeilen.append(f"!!! erp-data: in {len(nicht_beschreibbar)} Ordner(n) kann der Benutzer nicht schreiben -- Hochladen dorthin scheitert (500):")
            zeilen += [f"    {ort}" for ort in sorted(nicht_beschreibbar)[:HOECHSTENS]]
            if len(nicht_beschreibbar) > HOECHSTENS:
                zeilen.append(f"    … und {len(nicht_beschreibbar) - HOECHSTENS} weitere")
            zeilen.append("    Beheben je Ordner: sudo chown tobias:tobias ORDNER && sudo chmod u+rwx ORDNER")
        if andere:
            zeilen.append(f"!!! erp-data: {andere} Einträge mit Rechten für andere -- beheben: chmod -R o-rwx {DATENORDNER}")
    sicherungen = _auf_dem_server(wurzel, SICHERUNGEN)
    if not sicherungen.is_dir():
        zeilen.append(f"!!! {SICHERUNGEN} fehlt -- nicht geprüft.")
    else:
        m = modus(sicherungen)
        if stat.S_IMODE(m) != SICHERUNGEN_MODUS:
            zeilen.append(f"!!! {SICHERUNGEN} hat {stat.S_IMODE(m):04o} statt {SICHERUNGEN_MODUS:04o} -- beheben: chmod 750 {SICHERUNGEN}   "
                          "(die ACL für nasbackup bleibt wirksam, ihre Maske wird r-x; danach die Abholung prüfen)")
        try:
            roh = standard_acl(sicherungen)
        except OSError as fehler:
            zeilen.append(f"!!! {SICHERUNGEN}: Standard-ACL nicht lesbar ({type(fehler).__name__}) -- prüfen mit: getfacl -d {SICHERUNGEN}")
        else:
            andere = None if roh is None else andere_in_standard_acl(roh)
            if roh is not None and andere is None:
                zeilen.append(f"!!! {SICHERUNGEN}: Standard-ACL in unbekanntem Format -- prüfen mit: getfacl -d {SICHERUNGEN}")
            elif andere:
                rechte = "".join(z if andere & b else "-" for z, b in (("r", 4), ("w", 2), ("x", 1)))
                zeilen.append(f"!!! {SICHERUNGEN}: die Standard-ACL gibt anderen {rechte} -- jede dort neu angelegte Datei bekäme diese Rechte; "
                              f"beheben: setfacl -d -m o::--- {SICHERUNGEN}")
    return zeilen


def main(argv=None, *, ausgabe=print, modus=None, darf=None, gehen=os.walk, standard_acl=None, age_erwartet=None, home_acl=None,
         nasbackup_uid=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ziel", default=str(ZIEL), help="Ordner der installierten Einheiten (nur für Tests)")
    parser.add_argument("--wurzel", default="/", help="Wurzel für die übrigen Dateien (nur für Tests)")
    args = parser.parse_args(argv)
    namen = [d.name for d in einheiten()]
    zeilen = vergleichen(Path(args.ziel))
    datei_zeilen = dateien_vergleichen(Path(args.wurzel))
    soll = age_erwartet or age_soll()   # age_erwartet nur für Tests
    age_zeilen = age_pruefen(Path(args.wurzel), soll=soll)
    home_zeilen = home_pruefen(Path(args.wurzel), acl=home_acl, uid=nasbackup_uid)   # seit 1.11.82; home_acl, nasbackup_uid nur für Tests
    ordner_zeilen = ordner_pruefen(Path(args.wurzel), modus=modus, darf=darf, gehen=gehen, standard_acl=standard_acl)
    for zeile in zeilen + datei_zeilen + age_zeilen + (home_zeilen or []) + (ordner_zeilen or []):
        ausgabe(zeile)
    if zeilen:
        ausgabe(f"Einheiten: {len(namen)} im Repo, mindestens eine weicht ab -- nichts installiert.")
    else:
        ausgabe(f"Einheiten wie im Repo: {', '.join(namen)}.")
    if datei_zeilen:
        ausgabe(f"Dateien: {len(DATEIEN)} im Repo, mindestens eine weicht ab oder eine authorized_keys ist da -- nichts installiert.")
    else:
        ausgabe(f"Dateien wie im Repo: {', '.join(name for name, _, _ in DATEIEN)}; keine authorized_keys bei nasbackup.")
    if age_zeilen:
        ausgabe("age: fehlt, weicht ab oder nicht geprüft -- nichts installiert.")
    else:
        ausgabe(f"age: {AGE} mit der Prüfsumme aus dem Repo ({soll[0]}).")
    if home_zeilen:
        ausgabe(f"Home: Befund an der ACL von {HOME} -- nichts geändert.")
    elif home_zeilen is not None:
        ausgabe(f"Home: {NASBACKUP} auf {HOME} nur --x.")
    if ordner_zeilen is None:
        ausgabe("Ordner: nicht geprüft (nur unter Linux).")
    elif ordner_zeilen:
        ausgabe("Ordner: mindestens ein Befund an erp-data oder backups -- nichts geändert.")
    else:
        ausgabe(f"Ordner: in erp-data jeder Ordner beschreibbar, nichts für andere; backups {SICHERUNGEN_MODUS:04o}, Standard-ACL ohne andere.")
    return 1 if zeilen or datei_zeilen or age_zeilen or home_zeilen or ordner_zeilen else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
