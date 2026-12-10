"""Version 1.11.26 (Frage F2 aus 1.11.22, bestätigt 25.11.2026): update.sh vergleicht die Einheiten aus scripts/server/ mit den installierten und meldet
jede Abweichung mit dem Befehl -- es installiert nichts (scripts/pruefe_einheiten.py). Den Aufruf fügt scripts/server/update_einheiten_einfuegen.py einmal
in update.sh ein, nur vor genau einer Zeile FERTIG (Server-Schritt S11).

    vergleichen  alle gleich: Rückgabe 0, eine Zeile; abweichend: „!!! … weicht vom Repo ab“ mit diff- und install-Befehl, fehlend: „ist nicht installiert“,
                 Rückgabe 1; ein Dienst mit gleichnamigem Timer ohne Neustart; der Ordner der installierten Einheiten bleibt unverändert
    Kindprozess  wie update.sh es aufruft, aus einem anderen Ordner (das Skript findet das Repo über seinen eigenen Pfad)
    einfügen     vor der Zeile FERTIG, genau einmal; ein zweites Mal ändert nichts; 0 oder 2 Zeilen FERTIG oder Windows-Zeilenenden: Rückgabe 1, nichts geändert
    Dateien      seit 1.11.63 (NAS-Sicherung N-2): backup.sh, ForceCommand, Prüfung, sshd-Datei, fail2ban -- je mit eigenem Befehl; eine authorized_keys
                 bei nasbackup ist eine Meldung; ohne --wurzel prüft das Skript unter „/“, darum geben die Tests eine Wurzel mit; seit 1.11.75 dazu
                 erp.service.d/umask.conf (N-3a)
    Ordner       seit 1.11.75: die dritte Zusammenfassung „Ordner: …“; in-process mit eingespeisten Rechten (GUT), als Kindprozess die echten (unter
                 Windows „nicht geprüft“) -- die Prüfung selbst in tests/test_v864_rechte_erp_data.py
    age          seit 1.11.77: die Zusammenfassung „age: …“ vor „Ordner: …“; die Wurzel trägt eine Attrappe von /usr/local/bin/age, in-process mit
                 ihrer Prüfsumme (GUT), als Kindprozess aus einer Kopie des Repos, deren age.sha256 sie nennt -- die Prüfung selbst in
                 tests/test_v866_age_pruefsumme.py
    Sicherung    seit 1.11.88 (Antwort 4 des Betriebs vom 10.12.2026): jeder Befehl „Übernehmen“, Einheit wie Datei, sichert zuerst die installierte
                 Fassung nach /home/tobias/<Name>.vor-<VERSION> (tobias gehört sie, „/“ im Namen wird „-“); dazu nginx-kunde.conf und
                 portal-wartung.html (Antwort 1)
"""

import hashlib
import importlib.util
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()   # seit 1.11.88: die Fassung im Namen der Sicherung
# seit 1.11.61 dazu der Timer der NAS-Sicherung (dk-sicherung-pruefen, als root), seit 1.11.62 der Timer der Mail (erp-sicherung), seit 1.11.84 die
# Prüfung der Zertifikate (dk-zertifikate-pruefen, als dkzert)
EINHEITEN = ["dk-sicherung-pruefen.service", "dk-sicherung-pruefen.timer", "dk-zertifikate-pruefen.service", "dk-zertifikate-pruefen.timer",
             "erp-portal.service", "erp-portalpost.service", "erp-sicherung.service", "erp-sicherung.timer", "erp-webanfragen.service",
             "erp-webanfragen.timer"]


def _modul(name: str, pfad: Path):
    spec = importlib.util.spec_from_file_location(name, pfad)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


pe = _modul("pruefe_einheiten", ROOT / "scripts" / "pruefe_einheiten.py")
ue = _modul("update_einheiten_einfuegen", ROOT / "scripts" / "server" / "update_einheiten_einfuegen.py")


def _installiert(tmp_path: Path, *, ohne=(), anders=()) -> Path:
    ziel = tmp_path / "system"
    ziel.mkdir()
    for datei in pe.einheiten():
        if datei.name in ohne:
            continue
        inhalt = datei.read_bytes()
        (ziel / datei.name).write_bytes(inhalt + "# von Hand geändert\n".encode() if datei.name in anders else inhalt)
    return ziel


DATEIEN = ["backup.sh", "dk_nas_abholung.py", "dk_sicherung_pruefen.py", "sshd-nasbackup.conf", "fail2ban-dachkonzepte.local", "fail2ban.local",
           "erp.service.d/umask.conf", "sicherung-empfaenger.txt", "dk_zertifikate_pruefen.py",       # seit 1.11.84 die Prüfung der Zertifikate
           "erp-wartung.html", "nginx-erp.conf",                                                    # seit 1.11.87 nginx des ERP
           "portal-wartung.html", "nginx-kunde.conf"]                                               # seit 1.11.88 nginx des Portals
# seit 1.11.78 mit der Standard-ACL von backups
ORDNER_GUT = "Ordner: in erp-data jeder Ordner beschreibbar, nichts für andere; backups 0750, Standard-ACL ohne andere."
AGE_GUT = "age: /usr/local/bin/age mit der Prüfsumme aus dem Repo (1.4.0)."                       # seit 1.11.77
ALLES_GLEICH = ["Einheiten wie im Repo: " + ", ".join(EINHEITEN) + ".",
                "Dateien wie im Repo: " + ", ".join(DATEIEN) + "; keine authorized_keys bei nasbackup.", AGE_GUT, ORDNER_GUT]
# seit 1.11.77: an Stelle von age (7 MB, nicht im Repo) eine Attrappe, in-process mit ihrer Prüfsumme als Soll
AGE_ATTRAPPE = b"#!/bin/sh\n# Attrappe von age fuer die Tests\n"
AGE_ERWARTET = ("1.4.0", hashlib.sha256(AGE_ATTRAPPE).hexdigest())


def _modus_gut(pfad: Path) -> int:
    return stat.S_IFDIR | 0o750 if pfad.is_dir() else stat.S_IFREG | 0o640


GUT = {"modus": _modus_gut, "darf": lambda pfad: True,   # seit 1.11.75: Rechte wie nach N-3a, unabhängig vom Betriebssystem der Tests
       "age_erwartet": AGE_ERWARTET}                       # seit 1.11.77: die Prüfsumme der Attrappe


def _wurzel(tmp_path: Path, *, ohne=(), anders=(), schluessel=()) -> Path:
    """Die übrigen Dateien so unter einer Wurzel, wie sie auf dem Server liegen (seit 1.11.63)."""
    wurzel = tmp_path / "wurzel"
    for name, ort, _ in pe.DATEIEN:
        if name in ohne:
            continue
        ziel = pe._auf_dem_server(wurzel, ort)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        inhalt = (pe.EINHEITEN / name).read_bytes()
        ziel.write_bytes(inhalt + b"# von Hand\n" if name in anders else inhalt)
    for ort in schluessel:
        ziel = pe._auf_dem_server(wurzel, ort)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_text("ssh-ed25519 AAAA nas\n", encoding="ascii")
    for ort in (pe.DATENORDNER + "/project_files", pe.SICHERUNGEN):     # seit 1.11.75
        ordner = pe._auf_dem_server(wurzel, ort)
        ordner.mkdir(parents=True, exist_ok=True)
        os.chmod(ordner, 0o750)
    os.chmod(pe._auf_dem_server(wurzel, pe.DATENORDNER), 0o750)
    if "age" not in ohne:                                             # seit 1.11.77
        age = pe._auf_dem_server(wurzel, pe.AGE)
        age.parent.mkdir(parents=True, exist_ok=True)
        age.write_bytes(AGE_ATTRAPPE)
    return wurzel


def _stand(ordner: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(ordner.iterdir())}


def test_die_einheiten_des_repos():
    assert [d.name for d in pe.einheiten()] == EINHEITEN


def test_alle_wie_im_repo(tmp_path):
    ziel = _installiert(tmp_path)
    vorher, zeilen = _stand(ziel), []
    assert pe.main(["--ziel", str(ziel), "--wurzel", str(_wurzel(tmp_path))], ausgabe=zeilen.append, **GUT) == 0
    assert zeilen == ALLES_GLEICH
    assert _stand(ziel) == vorher


def test_abweichung_und_fehlende_mit_befehl_nichts_installiert(tmp_path):
    ziel = _installiert(tmp_path, anders=("erp-portal.service",), ohne=("erp-webanfragen.timer",))
    vorher, zeilen = _stand(ziel), []
    assert pe.main(["--ziel", str(ziel), "--wurzel", str(_wurzel(tmp_path))], ausgabe=zeilen.append, **GUT) == 1
    text = "\n".join(zeilen)
    quelle, installiert = (ROOT / "scripts" / "server" / "erp-portal.service").as_posix(), (ziel / "erp-portal.service").as_posix()
    assert "!!! erp-portal.service weicht vom Repo ab -- installiert ist eine andere Fassung." in zeilen
    assert f"    Ansehen:    diff -u {installiert} {quelle}" in zeilen
    assert (f"    Übernehmen: sudo install -m 644 -o tobias -g tobias {installiert} /home/tobias/erp-portal.service.vor-{VERSION} && "  # seit 1.11.88
            f"sudo install -m 644 -o root -g root {quelle} {ziel.as_posix()}/ && sudo systemctl daemon-reload "
            "&& sudo systemctl restart erp-portal.service") in zeilen
    assert f"!!! erp-webanfragen.timer ist nicht installiert ({(ziel / 'erp-webanfragen.timer').as_posix()} fehlt)" in text
    assert "erp-portalpost.service" not in text and "erp-webanfragen.service" not in text  # gleich -- nicht gemeldet
    assert zeilen[-4:] == [f"Einheiten: {len(EINHEITEN)} im Repo, mindestens eine weicht ab -- nichts installiert.", *ALLES_GLEICH[1:]]
    assert _stand(ziel) == vorher  # nichts installiert, nichts geschrieben


def test_dienst_mit_timer_ohne_neustart(tmp_path):
    ziel = _installiert(tmp_path, anders=("erp-webanfragen.service",))
    zeilen = []
    assert pe.main(["--ziel", str(ziel), "--wurzel", str(_wurzel(tmp_path))], ausgabe=zeilen.append, **GUT) == 1
    [uebernehmen] = [z for z in zeilen if "Übernehmen:" in z]
    assert uebernehmen.endswith("sudo systemctl daemon-reload   (läuft über erp-webanfragen.timer -- kein Neustart nötig)"), uebernehmen
    assert uebernehmen.startswith(f"    Übernehmen: sudo install -m 644 -o tobias -g tobias {(ziel / 'erp-webanfragen.service').as_posix()} "
                                  f"/home/tobias/erp-webanfragen.service.vor-{VERSION} && sudo install -m 644 -o root -g root "), uebernehmen
    assert "restart" not in uebernehmen


def _repo_mit_attrappe(tmp_path: Path) -> Path:
    """Seit 1.11.77: scripts/pruefe_einheiten.py und scripts/server/ als Kopie, age.sha256 mit der Prüfsumme der Attrappe statt age/age (sonst
    byte-gleich) -- als Kindprozess lässt sich das Soll nicht einspeisen, das Skript findet das Repo über seinen eigenen Pfad."""
    repo = tmp_path / "repo"
    shutil.copytree(pe.EINHEITEN, repo / "scripts" / "server")
    shutil.copy2(ROOT / "scripts" / "pruefe_einheiten.py", repo / "scripts" / "pruefe_einheiten.py")
    pruefsummen = repo / "scripts" / "server" / pe.AGE_PRUEFSUMMEN
    alt = pruefsummen.read_bytes().replace(b"\r\n", b"\n")
    neu = b"".join((AGE_ERWARTET[1].encode() + b"  age/age\n") if z.endswith(b"  age/age") else z + b"\n" for z in alt.splitlines())
    assert neu != alt and neu.count(b"\n") == 2
    pruefsummen.write_bytes(neu)
    return repo


def test_als_kindprozess_wie_update_sh(tmp_path):
    ziel = _installiert(tmp_path, anders=("erp-portalpost.service",))
    wurzel = _wurzel(tmp_path)
    skript = _repo_mit_attrappe(tmp_path) / "scripts" / "pruefe_einheiten.py"
    r = subprocess.run([sys.executable, str(skript), "--ziel", str(ziel), "--wurzel", str(wurzel)], cwd=str(tmp_path),
                       capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=60, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    assert r.returncode == 1 and "!!! erp-portalpost.service weicht vom Repo ab" in r.stdout and r.stderr == "", r
    (tmp_path / "zwei").mkdir()
    gleich = _installiert(tmp_path / "zwei")
    r = subprocess.run([sys.executable, str(skript), "--ziel", str(gleich), "--wurzel", str(wurzel)], cwd=str(tmp_path),
                       capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=60, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    ordner = ORDNER_GUT if os.name == "posix" else "Ordner: nicht geprüft (nur unter Linux)."   # als Kindprozess die echten Rechte
    assert r.returncode == 0 and r.stdout == "\n".join([*ALLES_GLEICH[:3], ordner]) + "\n" and r.stderr == "", r
    # dasselbe ohne age: Meldung, Rückgabe 1 (wie update.sh es vor der Einrichtung zeigt)
    pe._auf_dem_server(wurzel, pe.AGE).unlink()
    r = subprocess.run([sys.executable, str(skript), "--ziel", str(gleich), "--wurzel", str(wurzel)], cwd=str(tmp_path), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=60, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    assert r.returncode == 1 and r.stdout == "\n".join([
        "!!! age 1.4.0 ist nicht installiert (/usr/local/bin/age fehlt) -- Einrichtung in den Server-Schritten.", *ALLES_GLEICH[:2],
        "age: fehlt, weicht ab oder nicht geprüft -- nichts installiert.", ordner]) + "\n", r


UPDATE = (b"#!/bin/bash\nset -e\ncd /home/tobias/erp\nPHASE=\"Neustart\"\necho \"=== Neustart ===\"\n"
          b"sudo systemctl restart erp erp-portal erp-portalpost\n" + ue.ANKER + b"exit 0\n")


def test_einfuegen_vor_fertig_und_nur_einmal(tmp_path):
    datei = tmp_path / "update.sh"
    datei.write_bytes(UPDATE)
    zeilen = []
    assert ue.main([str(datei)], ausgabe=zeilen.append) == 0
    neu = datei.read_bytes()
    assert neu == UPDATE.replace(ue.ANKER, ue.EINSCHUB + ue.ANKER)
    assert neu.index(b'echo "=== Einheiten ==="') < neu.index(b'echo "=== FERTIG')
    assert b"/home/tobias/erp/.venv/bin/python /home/tobias/erp/scripts/pruefe_einheiten.py || echo" in neu
    assert zeilen == ["update.sh geändert: der Vergleich der Einheiten steht vor der Zeile FERTIG."]
    assert ue.main([str(datei)], ausgabe=zeilen.append) == 0 and datei.read_bytes() == neu  # ein zweites Mal: nichts geändert
    assert zeilen[-1] == "Der Vergleich der Einheiten steht schon in update.sh -- nichts geändert."


@pytest.mark.parametrize("inhalt, grund", [
    (UPDATE.replace(ue.ANKER, b""), "die Zeile FERTIG steht 0-mal"),
    (UPDATE + ue.ANKER, "die Zeile FERTIG steht 2-mal"),
    (UPDATE.replace(b"\n", b"\r\n"), "Windows-Zeilenenden"),
])
def test_nur_bei_eindeutiger_stelle(tmp_path, inhalt, grund):
    datei = tmp_path / "update.sh"
    datei.write_bytes(inhalt)
    zeilen = []
    assert ue.main([str(datei)], ausgabe=zeilen.append) == 1
    assert datei.read_bytes() == inhalt and grund in zeilen[-1] and "nichts geändert" in zeilen[-1]


# --- seit 1.11.63: die übrigen Dateien der NAS-Sicherung -------------------------------------------------------------------------------------------

def test_die_dateien_des_repos():
    assert [d[0] for d in pe.DATEIEN] == DATEIEN and all((pe.EINHEITEN / d).exists() for d in DATEIEN)
    orte = dict(d[:2] for d in pe.DATEIEN)
    nas = _modul("dk_nas_abholung", pe.EINHEITEN / "dk_nas_abholung.py")
    pruefung = _modul("dk_sicherung_pruefen", pe.EINHEITEN / "dk_sicherung_pruefen.py")
    zertifikate = _modul("dk_zertifikate_pruefen", pe.EINHEITEN / "dk_zertifikate_pruefen.py")
    assert orte == {"backup.sh": "/home/tobias/backup.sh", "dk_nas_abholung.py": nas.INSTALLIERT, "dk_sicherung_pruefen.py": pruefung.INSTALLIERT,
                    "sshd-nasbackup.conf": "/etc/ssh/sshd_config.d/nasbackup-regeln.conf",
                    "fail2ban-dachkonzepte.local": "/etc/fail2ban/jail.d/dachkonzepte.local", "fail2ban.local": "/etc/fail2ban/fail2ban.local",
                    "erp.service.d/umask.conf": "/etc/systemd/system/erp.service.d/umask.conf",
                    "sicherung-empfaenger.txt": "/etc/dk-sicherung/empfaenger.txt",
                    "dk_zertifikate_pruefen.py": zertifikate.INSTALLIERT,
                    "erp-wartung.html": "/etc/nginx/dk-erp/wartung.html", "nginx-erp.conf": "/etc/nginx/sites-available/erp",
                    "portal-wartung.html": "/etc/nginx/dk-portal/wartung.html",                      # seit 1.11.88, Ort laut Betrieb
                    "nginx-kunde.conf": "/etc/nginx/conf.d/kunde.dachkonzepte.gmbh.conf"}
    assert pe.NIE_DA == ("/home/nasbackup/.ssh/authorized_keys", "/home/nasbackup/.ssh/authorized_keys2")


def test_fail2ban_wie_am_server():
    """Die Dateien von fail2ban sind byte-genau die, die N-1b am Server angelegt hat (Prüfsummen aus den Server-Schritten, vom Betrieb bestätigt)."""
    import hashlib
    for name, summe in (("fail2ban-dachkonzepte.local", "1758f08c9021eec025dbe19769bfc585e02b2075a76841e782ec413d82cd9eb6"),
                        ("fail2ban.local", "38ef256b8fad90c8c954dd2050ba7b348a45d503de3e9dbb14cb915c3d6b1ad2")):
        inhalt = (pe.EINHEITEN / name).read_bytes().replace(b"\r\n", b"\n")
        assert inhalt.isascii() and hashlib.sha256(inhalt).hexdigest() == summe, name


SICHERUNG_NAME = {"erp.service.d/umask.conf": "erp.service.d-umask.conf"}   # seit 1.11.88: kein „/“ im Namen der Sicherung


@pytest.mark.parametrize("name, befehl", [
    ("backup.sh", "cp {quelle} /home/tobias/backup.sh   (als tobias; behält die Rechte der installierten Datei)"),
    ("dk_nas_abholung.py", "sudo install -m 755 -o root -g root {quelle} /usr/local/lib/dk-sicherung/dk_nas_abholung.py"),
    ("dk_sicherung_pruefen.py", "sudo install -m 755 -o root -g root {quelle} /usr/local/lib/dk-sicherung/dk_sicherung_pruefen.py"),
    ("sshd-nasbackup.conf", "sudo install -m 644 -o root -g root {quelle} /etc/ssh/sshd_config.d/nasbackup-regeln.conf && sudo sshd -t && "
                            "sudo systemctl reload ssh && sleep 2   (vorher sshd -T wie in den Server-Schritten N-2)"),
    ("fail2ban-dachkonzepte.local", "sudo install -m 644 -o root -g root {quelle} /etc/fail2ban/jail.d/dachkonzepte.local && sudo fail2ban-client -t && "
                                    "sudo systemctl restart fail2ban"),
    ("fail2ban.local", "sudo install -m 644 -o root -g root {quelle} /etc/fail2ban/fail2ban.local && sudo fail2ban-client -t && "
                       "sudo systemctl restart fail2ban"),
    ("erp.service.d/umask.conf", "sudo install -D -m 644 -o root -g root {quelle} /etc/systemd/system/erp.service.d/umask.conf && "
                                 "sudo systemctl daemon-reload && sudo systemctl restart erp"),
    ("sicherung-empfaenger.txt", "sudo install -D -m 644 -o root -g root {quelle} /etc/dk-sicherung/empfaenger.txt"),
    ("dk_zertifikate_pruefen.py", "sudo install -m 755 -o root -g root {quelle} /usr/local/lib/dk-zertifikate/dk_zertifikate_pruefen.py"),  # 1.11.84
    ("erp-wartung.html", "sudo install -D -m 644 -o root -g root {quelle} /etc/nginx/dk-erp/wartung.html"),     # seit 1.11.87
    ("nginx-erp.conf", "sudo install -m 644 -o root -g root "
                       "{quelle} /etc/nginx/sites-available/erp && sudo nginx -t && sudo systemctl reload nginx && sleep 2"),
    ("portal-wartung.html", "sudo install -D -m 644 -o root -g root {quelle} /etc/nginx/dk-portal/wartung.html"),     # seit 1.11.88
    ("nginx-kunde.conf", "sudo install -m 644 -o root -g root {quelle} /etc/nginx/conf.d/kunde.dachkonzepte.gmbh.conf && sudo nginx -t && "
                         "sudo systemctl reload nginx && sleep 2"),
])
def test_datei_weicht_ab_mit_befehl(tmp_path, name, befehl):
    ort = dict(d[:2] for d in pe.DATEIEN)[name]
    if name in pe.ERST_MIT_EMPFAENGERN and not pe.empfaenger_bereit():
        befehl = pe.NOCH_OHNE_EMPFAENGER       # seit 1.11.76: ohne zwei Empfänger im Repo kein Befehl für backup.sh und die Empfängerdatei
    else:                                      # seit 1.11.88: davor die Sicherung nach /home/tobias (Antwort 4 des Betriebs vom 10.12.2026)
        befehl = f"sudo install -m 644 -o tobias -g tobias {ort} /home/tobias/{SICHERUNG_NAME.get(name, name)}.vor-{VERSION} && " + befehl
    wurzel = _wurzel(tmp_path, anders=(name,))
    vorher, zeilen = _stand_tief(wurzel), []
    assert pe.main(["--ziel", str(_installiert(tmp_path)), "--wurzel", str(wurzel)], ausgabe=zeilen.append, **GUT) == 1
    quelle = (pe.EINHEITEN / name).as_posix()
    assert zeilen == [f"!!! {name} weicht vom Repo ab -- installiert ist eine andere Fassung.", f"    Ansehen:    diff -u {ort} {quelle}",
                      f"    Übernehmen: {befehl.format(quelle=quelle)}", ALLES_GLEICH[0],
                      f"Dateien: {len(DATEIEN)} im Repo, mindestens eine weicht ab oder eine authorized_keys ist da -- nichts installiert.", AGE_GUT,
                      ORDNER_GUT]
    assert _stand_tief(wurzel) == vorher


def test_datei_fehlt_oder_nicht_lesbar(tmp_path):
    wurzel = _wurzel(tmp_path, ohne=("backup.sh", "fail2ban.local"))
    pe._auf_dem_server(wurzel, "/etc/fail2ban/fail2ban.local").mkdir()          # ein Ordner statt der Datei: nicht lesbar
    zeilen = []
    assert pe.main(["--ziel", str(_installiert(tmp_path)), "--wurzel", str(wurzel)], ausgabe=zeilen.append, **GUT) == 1
    assert zeilen[0] == "!!! backup.sh ist nicht installiert (/home/tobias/backup.sh fehlt) -- Einrichtung in den Server-Schritten."
    assert zeilen[1].startswith("!!! fail2ban.local: /etc/fail2ban/fail2ban.local nicht lesbar (")
    assert zeilen[1].endswith(f"). Prüfen mit: sudo cmp /etc/fail2ban/fail2ban.local {(pe.EINHEITEN / 'fail2ban.local').as_posix()}")


@pytest.mark.parametrize("ort", ["/home/nasbackup/.ssh/authorized_keys", "/home/nasbackup/.ssh/authorized_keys2"])
def test_authorized_keys_bei_nasbackup(tmp_path, ort):
    """Seit 1.11.93 beiseite nach /home/tobias/nasbackup-<Name>.vor-<VERSION> (install -o tobias wie jede Sicherung), erst danach rm -- nie mehr /root."""
    wurzel = _wurzel(tmp_path, schluessel=(ort,))
    zeilen = []
    assert pe.main(["--ziel", str(_installiert(tmp_path)), "--wurzel", str(wurzel)], ausgabe=zeilen.append, **GUT) == 1
    name = ort.rsplit("/", 1)[1]
    assert zeilen[:2] == [f"!!! {ort} ist da -- nasbackup meldet sich nur mit Passwort an (N-1b), ein Schlüssel wäre ein zweiter Weg.",
                          f"    Ansehen und entfernen: sudo ls -la {ort} && sudo install -m 644 -o tobias -g tobias {ort} "
                          f"/home/tobias/nasbackup-{name}.vor-{VERSION} && sudo rm {ort}   (dann prüfen, woher er kam)"]
    assert "/root" not in "\n".join(zeilen)
    assert (wurzel / "home" / "nasbackup" / ".ssh" / Path(ort).name).exists()     # nichts entfernt


def test_ohne_wurzel_prueft_unter_der_wurzel_des_systems():
    """Auf dem Server ruft update.sh das Skript ohne --wurzel auf -- dann gilt „/“."""
    assert pe._auf_dem_server(Path("/"), "/etc/fail2ban/fail2ban.local") == Path("/etc/fail2ban/fail2ban.local")


def _stand_tief(ordner: Path) -> dict[str, bytes]:
    return {p.relative_to(ordner).as_posix(): p.read_bytes() for p in sorted(ordner.rglob("*")) if p.is_file()}
