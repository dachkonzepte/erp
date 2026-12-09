"""Version 1.11.82 (Rückmeldung des Betriebs zu N-3c, 08./09.12.2026): pruefe_einheiten.py meldet, wenn nasbackup auf /home/tobias nicht genau --x hat
(Anlass: für den Assistenten von UGOS bekam nasbackup vorübergehend r-x -- sonst lässt sich /home/tobias in der Ordnerauswahl nicht aufklappen).

    Format       rechte_des_benutzers(): Inhalt von system.posix_acl_access -> die Rechte des benannten Eintrags user:<uid>; ohne ACL oder ohne Eintrag
                 None; ein unbekanntes Format oder zwei Einträge für dieselbe uid ValueError; Einträge anderer Benutzer und die übrigen Arten zählen nicht
    Lesen        _zugriffs_acl(): os.getxattr auf system.posix_acl_access ohne Verknüpfungen zu folgen; ohne erweiterte ACL (ENODATA) oder ohne ACL im
                 Dateisystem None, jeder andere Fehler geht weiter; _uid(): pwd, unbekannt None
    Prüfen       home_pruefen(): genau --x kein Befund; mehr, weniger, kein Eintrag, unbekanntes Format, Lesefehler, Benutzer fehlt -- je eine Zeile, mit dem
                 Befehl zum Zurückstellen (setfacl -m u:nasbackup:--x /home/tobias, als tobias) bzw. zum Ansehen; liest nur /home/tobias; schreibt nichts;
                 ohne Linux None
    main()       Befund -> Rückgabe 1, Zeile und Zusammenfassung „Home: …“ zwischen age und Ordner; ohne Linux keine Zeile „Home“
"""

from __future__ import annotations

import errno
import hashlib
import importlib.util
import stat
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("pruefe_einheiten_v870", ROOT / "scripts" / "pruefe_einheiten.py")
pe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pe)

USER_OBJ, USER, GROUP_OBJ, MASK, OTHER = 0x01, 0x02, 0x04, 0x10, 0x20
ALLE = 0xFFFFFFFF     # ID der Einträge ohne Benutzer (ACL_UNDEFINED_ID)
NASBACKUP = 1001      # erfunden
ANDERER = 1002        # erfunden


def _acl(*eintraege: tuple[int, int, int], fassung: int = 2) -> bytes:
    """Inhalt von system.posix_acl_access wie der Kernel ihn liefert."""
    return fassung.to_bytes(4, "little") + b"".join(a.to_bytes(2, "little") + r.to_bytes(2, "little") + i.to_bytes(4, "little") for a, r, i in eintraege)


def _home(nasbackup: int | None, *, maske: int = 5) -> bytes:
    """Wie getfacl -p /home/tobias am Server: user::rwx, user:nasbackup:<rechte>, group::r-x, mask, other::---."""
    benannt = () if nasbackup is None else ((USER, nasbackup, NASBACKUP),)
    return _acl((USER_OBJ, 7, ALLE), *benannt, (GROUP_OBJ, 5, ALLE), (MASK, maske, ALLE), (OTHER, 0, ALLE))


ZURUECK = "zurückstellen: setfacl -m u:nasbackup:--x /home/tobias"
PRUEFEN = "prüfen mit: getfacl -p /home/tobias"


# --- 1. Format --------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("roh, erwartet", [
    (_home(1), 1),                                                                      # wie eingerichtet (N-1b)
    (_home(5), 5),                                                                      # nach dem UGOS-Assistenten stehen geblieben
    (_home(7), 7),
    (_home(0), 0),
    (_home(1, maske=0), 1),                                                             # der Eintrag zählt, nicht die Maske
    (_home(None), None),                                                                # kein Eintrag für nasbackup
    (None, None),                                                                       # keine erweiterte ACL
    (_acl((USER_OBJ, 7, ALLE), (USER, 5, ANDERER), (GROUP_OBJ, 5, ALLE), (MASK, 5, ALLE), (OTHER, 0, ALLE)), None),   # nur ein anderer Benutzer
    (_acl((USER_OBJ, 7, ALLE), (USER, 1, NASBACKUP), (USER, 5, ANDERER), (MASK, 5, ALLE), (OTHER, 5, ALLE)), 1),      # nur der eigene Eintrag zählt
    (_acl((USER_OBJ, 1, NASBACKUP), (GROUP_OBJ, 5, NASBACKUP), (OTHER, 5, NASBACKUP)), None),                         # andere Arten zählen nicht
])
def test_format(roh, erwartet):
    assert pe.rechte_des_benutzers(roh, NASBACKUP) == erwartet


@pytest.mark.parametrize("roh", [
    _home(1)[:-1],                                                                      # abgeschnitten
    _acl((USER, 1, NASBACKUP), fassung=1),                                              # andere Fassung
    b"",
    b"\x02\x00\x00",
    _acl((USER_OBJ, 7, ALLE), (USER, 1, NASBACKUP), (USER, 5, NASBACKUP), (OTHER, 0, ALLE)),   # zwei Einträge für nasbackup
])
def test_format_unbekannt(roh):
    with pytest.raises(ValueError):
        pe.rechte_des_benutzers(roh, NASBACKUP)


def test_standard_acl_unveraendert_ueber_das_gemeinsame_zerlegen():
    """Die Standard-ACL von backups (1.11.78) liest seit 1.11.82 über dasselbe Zerlegen -- dieselben Antworten."""
    assert pe.andere_in_standard_acl(_acl((USER_OBJ, 7, ALLE), (OTHER, 5, ALLE))) == 5
    assert pe.andere_in_standard_acl(_acl((USER_OBJ, 7, ALLE), (GROUP_OBJ, 5, ALLE))) is None
    assert pe.andere_in_standard_acl(b"\x02\x00\x00") is None


# --- 2. Lesen -----------------------------------------------------------------------------------------------------------------------------------------

def test_lesen_ohne_erweiterte_acl_oder_ohne_acl_im_dateisystem(tmp_path, monkeypatch):
    aufrufe = []

    def fehlt(pfad, name, *, follow_symlinks=True):
        aufrufe.append((pfad, name, follow_symlinks))
        raise OSError(errno.ENODATA, "No data available")
    monkeypatch.setattr(pe.os, "getxattr", fehlt, raising=False)
    assert pe._zugriffs_acl(tmp_path) is None
    assert aufrufe == [(tmp_path, "system.posix_acl_access", False)]       # die Zugriffs-ACL, folgt keiner Verknüpfung
    monkeypatch.setattr(pe.os, "getxattr", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.ENOTSUP, "Operation not supported")), raising=False)
    assert pe._zugriffs_acl(tmp_path) is None
    monkeypatch.setattr(pe.os, "getxattr", lambda *a, **k: _home(1), raising=False)
    assert pe._zugriffs_acl(tmp_path) == _home(1)


def test_lesen_anderer_fehler_geht_weiter(tmp_path, monkeypatch):
    monkeypatch.setattr(pe.os, "getxattr", lambda *a, **k: (_ for _ in ()).throw(PermissionError(errno.EACCES, "Permission denied")), raising=False)
    with pytest.raises(PermissionError):
        pe._zugriffs_acl(tmp_path)


def test_uid_aus_pwd(monkeypatch):
    def getpwnam(name):
        if name == "nasbackup":
            return types.SimpleNamespace(pw_uid=NASBACKUP)
        raise KeyError(name)
    monkeypatch.setitem(sys.modules, "pwd", types.SimpleNamespace(getpwnam=getpwnam))
    assert pe._uid("nasbackup") == NASBACKUP
    assert pe._uid("gibt-es-nicht") is None


# --- 3. home_pruefen() --------------------------------------------------------------------------------------------------------------------------------

def _welt(tmp_path: Path) -> Path:
    wurzel = tmp_path / "wurzel"
    (pe._auf_dem_server(wurzel, pe.SICHERUNGEN)).mkdir(parents=True)
    return wurzel


def _stand(ordner: Path) -> dict[str, bytes | None]:
    return {p.relative_to(ordner).as_posix(): (p.read_bytes() if p.is_file() else None) for p in sorted(ordner.rglob("*"))}


def _fehler(art):
    def wirft(pfad):
        raise art(errno.EACCES, "Permission denied")
    return wirft


@pytest.mark.parametrize("acl, erwartet", [
    (lambda p: _home(1), []),
    (lambda p: _home(1, maske=7), []),
    (lambda p: _home(5), [f"!!! /home/tobias: nasbackup hat r-x statt --x -- mehr als die Abholung braucht (nach dem UGOS-Assistenten zurückstellen); "
                          f"{ZURUECK}"]),
    (lambda p: _home(7), [f"!!! /home/tobias: nasbackup hat rwx statt --x -- mehr als die Abholung braucht (nach dem UGOS-Assistenten zurückstellen); "
                          f"{ZURUECK}"]),
    (lambda p: _home(2), [f"!!! /home/tobias: nasbackup hat -w- statt --x -- mehr als die Abholung braucht (nach dem UGOS-Assistenten zurückstellen); "
                          f"{ZURUECK}"]),
    (lambda p: _home(0), [f"!!! /home/tobias: nasbackup hat --- statt --x -- so kommt die Abholung nicht bis backups; {ZURUECK}"]),
    (lambda p: _home(None), ["!!! /home/tobias: kein Eintrag für nasbackup in der ACL -- eingerichtet ist --x (N-1b), ohne kommt die Abholung nicht bis "
                             "backups; setzen: setfacl -m u:nasbackup:--x /home/tobias"]),
    (lambda p: None, ["!!! /home/tobias: kein Eintrag für nasbackup in der ACL -- eingerichtet ist --x (N-1b), ohne kommt die Abholung nicht bis "
                      "backups; setzen: setfacl -m u:nasbackup:--x /home/tobias"]),
    (lambda p: b"kaputt!!", [f"!!! /home/tobias: ACL in unbekanntem Format -- {PRUEFEN}"]),
    (lambda p: _acl((USER, 1, NASBACKUP), (USER, 5, NASBACKUP)), [f"!!! /home/tobias: mehr als ein Eintrag für denselben Benutzer -- {PRUEFEN}"]),
    (_fehler(PermissionError), [f"!!! /home/tobias: ACL nicht lesbar (PermissionError) -- {PRUEFEN}"]),
])
def test_home_pruefen(tmp_path, acl, erwartet):
    wurzel = _welt(tmp_path)
    gelesen = []

    def lesen(pfad):
        gelesen.append(pfad)
        return acl(pfad)
    vorher = _stand(wurzel)
    assert pe.home_pruefen(wurzel, acl=lesen, uid=NASBACKUP) == erwartet
    assert gelesen == [pe._auf_dem_server(wurzel, "/home/tobias")]                     # nur /home/tobias, genau einmal
    assert _stand(wurzel) == vorher                                                     # nichts geschrieben


def test_benutzer_fehlt(tmp_path, monkeypatch):
    monkeypatch.setattr(pe, "_uid", lambda name: None)
    gelesen = []
    assert pe.home_pruefen(_welt(tmp_path), acl=lambda p: gelesen.append(p)) == ["!!! Benutzer nasbackup fehlt -- die ACL von /home/tobias nicht geprüft."]
    assert gelesen == []


def test_uid_des_benutzers_nasbackup(tmp_path, monkeypatch):
    """Ohne eingespeiste uid fragt home_pruefen() pwd nach genau „nasbackup“ -- ein Eintrag für eine andere uid zählt nicht."""
    gefragt, wurzel = [], _welt(tmp_path)
    monkeypatch.setattr(pe, "_uid", lambda name: gefragt.append(name) or NASBACKUP)
    assert pe.home_pruefen(wurzel, acl=lambda p: _home(1)) == []
    assert gefragt == ["nasbackup"]
    monkeypatch.setattr(pe, "_uid", lambda name: ANDERER)
    assert pe.home_pruefen(wurzel, acl=lambda p: _home(1))[0].startswith("!!! /home/tobias: kein Eintrag für nasbackup")


@pytest.mark.skipif(sys.platform != "win32", reason="prüft den Weg ohne Linux")
def test_ohne_linux_nicht_geprueft(tmp_path):
    assert pe.home_pruefen(_welt(tmp_path)) is None


# --- 4. main() --------------------------------------------------------------------------------------------------------------------------------------

def _modus(pfad: Path) -> int:
    return stat.S_IFDIR | 0o750 if pfad.is_dir() else stat.S_IFREG | 0o640


def _alles_installiert(tmp_path: Path) -> tuple[Path, Path, dict]:
    wurzel = _welt(tmp_path)
    pe._auf_dem_server(wurzel, pe.DATENORDNER).mkdir(parents=True)
    for name, ort, _ in pe.DATEIEN:
        ziel = pe._auf_dem_server(wurzel, ort)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_bytes((pe.EINHEITEN / name).read_bytes())
    age = pe._auf_dem_server(wurzel, pe.AGE)
    age.parent.mkdir(parents=True)
    age.write_bytes(b"attrappe")
    system = tmp_path / "system"
    system.mkdir()
    for einheit in pe.einheiten():
        (system / einheit.name).write_bytes(einheit.read_bytes())
    gemeinsam = {"modus": _modus, "darf": lambda p: True, "standard_acl": lambda p: None,
                 "age_erwartet": ("1.4.0", hashlib.sha256(b"attrappe").hexdigest()), "nasbackup_uid": NASBACKUP}
    return wurzel, system, gemeinsam


def test_main_mit_befund_und_zusammenfassung(tmp_path):
    wurzel, system, gemeinsam = _alles_installiert(tmp_path)
    zeilen = []
    assert pe.main(["--ziel", str(system), "--wurzel", str(wurzel)], ausgabe=zeilen.append, home_acl=lambda p: _home(5), **gemeinsam) == 1
    assert zeilen[0].startswith("!!! /home/tobias: nasbackup hat r-x statt --x")
    assert zeilen[-3:] == ["age: /usr/local/bin/age mit der Prüfsumme aus dem Repo (1.4.0).", "Home: Befund an der ACL von /home/tobias -- nichts geändert.",
                           "Ordner: in erp-data jeder Ordner beschreibbar, nichts für andere; backups 0750, Standard-ACL ohne andere."]
    zeilen.clear()
    assert pe.main(["--ziel", str(system), "--wurzel", str(wurzel)], ausgabe=zeilen.append, home_acl=lambda p: _home(1), **gemeinsam) == 0
    assert not any(z.startswith("!!!") for z in zeilen)
    assert zeilen[-2:] == ["Home: nasbackup auf /home/tobias nur --x.",
                           "Ordner: in erp-data jeder Ordner beschreibbar, nichts für andere; backups 0750, Standard-ACL ohne andere."]


@pytest.mark.skipif(sys.platform != "win32", reason="prüft den Weg ohne Linux")
def test_main_ohne_linux_ohne_zeile_home(tmp_path):
    wurzel, system, gemeinsam = _alles_installiert(tmp_path)
    del gemeinsam["nasbackup_uid"]
    zeilen = []
    assert pe.main(["--ziel", str(system), "--wurzel", str(wurzel)], ausgabe=zeilen.append, **gemeinsam) == 0
    assert not any(z.startswith("Home:") or "/home/tobias:" in z for z in zeilen)
