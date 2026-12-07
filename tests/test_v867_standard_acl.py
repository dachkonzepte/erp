"""Version 1.11.78 (Einspielen von N-3a, Betreiberangabe 07.12.2026): pruefe_einheiten.py prüft auch die Standard-ACL von /home/tobias/backups -- keine Rechte
für andere (Anlass: dort stand default:other::r-x, der Betrieb hat sie mit setfacl -d -m g::r-x,o::---,m::r-x entzogen; eine Standard-ACL gilt für jede neu
angelegte Datei statt der umask).

    Format       andere_in_standard_acl(): Inhalt von system.posix_acl_default (Kopf 4 Bytes, Fassung 2; je Eintrag 8 Bytes: Art, Rechte, ID, little-endian)
                 -> Rechte für andere; jedes andere Format None
    Lesen        _standard_acl(): os.getxattr ohne Verknüpfungen zu folgen; keine Standard-ACL (ENODATA) oder kein ACL im Dateisystem -> None, jeder
                 andere Fehler geht weiter
    Ordner       ordner_pruefen(): Rechte für andere in der Standard-ACL von backups, ein unbekanntes Format, ein Lesefehler -- je eine Zeile mit dem Befehl
                 zum Ansehen bzw. Beheben; keine Standard-ACL ist kein Befund; nichts geschrieben; die Zusammenfassung nennt die Standard-ACL
"""

from __future__ import annotations

import errno
import hashlib
import importlib.util
import stat
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("pruefe_einheiten_v867", ROOT / "scripts" / "pruefe_einheiten.py")
pe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pe)

USER_OBJ, USER, GROUP_OBJ, MASK, OTHER = 0x01, 0x02, 0x04, 0x10, 0x20


def _acl(*eintraege: tuple[int, int, int], fassung: int = 2) -> bytes:
    """Inhalt von system.posix_acl_default wie der Kernel ihn liefert."""
    return fassung.to_bytes(4, "little") + b"".join(a.to_bytes(2, "little") + r.to_bytes(2, "little") + i.to_bytes(4, "little") for a, r, i in eintraege)


ALLE = 0xFFFFFFFF   # ID der Einträge ohne Benutzer (ACL_UNDEFINED_ID)
NASBACKUP = 1001    # erfunden


def _wie_am_server(andere: int) -> bytes:
    """Wie getfacl -d /home/tobias/backups am Server: user::rwx, user:nasbackup:r-x, group::r-x, mask::r-x, other::<andere>."""
    return _acl((USER_OBJ, 7, ALLE), (USER, 5, NASBACKUP), (GROUP_OBJ, 5, ALLE), (MASK, 5, ALLE), (OTHER, andere, ALLE))


VORHER = _wie_am_server(5)    # default:other::r-x (vor der Abweichung des Betriebs)
NACHHER = _wie_am_server(0)   # default:other::---


# --- 1. Format --------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("roh, erwartet", [
    (NACHHER, 0),
    (VORHER, 5),
    (_wie_am_server(7), 7),
    (_wie_am_server(4), 4),
    (_acl((USER_OBJ, 7, ALLE), (GROUP_OBJ, 0, ALLE), (OTHER, 0, ALLE)), 0),                # ohne Maske und benannte Einträge
    (_wie_am_server(0)[:-1], None),                                                          # abgeschnitten
    (_acl((OTHER, 0, ALLE), fassung=1), None),                                               # andere Fassung
    (_acl((USER_OBJ, 7, ALLE), (GROUP_OBJ, 5, ALLE)), None),                                 # kein Eintrag für andere
    (_acl((OTHER, 0, ALLE), (OTHER, 5, ALLE)), None),                                        # zwei Einträge für andere
    (b"", None),
    (b"\x02\x00\x00", None),
])
def test_format(roh, erwartet):
    assert pe.andere_in_standard_acl(roh) == erwartet


# --- 2. Lesen -----------------------------------------------------------------------------------------------------------------------------------------

def test_lesen_ohne_standard_acl_oder_ohne_acl_im_dateisystem(tmp_path, monkeypatch):
    aufrufe = []

    def fehlt(pfad, name, *, follow_symlinks=True):
        aufrufe.append((pfad, name, follow_symlinks))
        raise OSError(errno.ENODATA, "No data available")
    monkeypatch.setattr(pe.os, "getxattr", fehlt, raising=False)
    assert pe._standard_acl(tmp_path) is None
    assert aufrufe == [(tmp_path, "system.posix_acl_default", False)]       # folgt keiner Verknüpfung
    monkeypatch.setattr(pe.os, "getxattr", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.ENOTSUP, "Operation not supported")), raising=False)
    assert pe._standard_acl(tmp_path) is None
    monkeypatch.setattr(pe.os, "getxattr", lambda *a, **k: NACHHER, raising=False)
    assert pe._standard_acl(tmp_path) == NACHHER


def test_lesen_anderer_fehler_geht_weiter(tmp_path, monkeypatch):
    monkeypatch.setattr(pe.os, "getxattr", lambda *a, **k: (_ for _ in ()).throw(PermissionError(errno.EACCES, "Permission denied")), raising=False)
    with pytest.raises(PermissionError):
        pe._standard_acl(tmp_path)


# --- 3. ordner_pruefen() ------------------------------------------------------------------------------------------------------------------------------

def _welt(tmp_path: Path) -> Path:
    wurzel = tmp_path / "wurzel"
    (pe._auf_dem_server(wurzel, pe.DATENORDNER) / "project_files").mkdir(parents=True)
    pe._auf_dem_server(wurzel, pe.SICHERUNGEN).mkdir(parents=True)
    return wurzel


def _modus(pfad: Path) -> int:
    return stat.S_IFDIR | 0o750 if pfad.is_dir() else stat.S_IFREG | 0o640


def _stand(ordner: Path) -> dict[str, bytes | None]:
    return {p.relative_to(ordner).as_posix(): (p.read_bytes() if p.is_file() else None) for p in sorted(ordner.rglob("*"))}


BEHEBEN = "beheben: setfacl -d -m o::--- /home/tobias/backups"


def _fehler(art):
    def wirft(pfad):
        raise art(errno.EACCES, "Permission denied")
    return wirft


@pytest.mark.parametrize("acl, erwartet", [
    (lambda p: None, []),                                                                   # keine Standard-ACL -- kein Befund
    (lambda p: NACHHER, []),
    (lambda p: VORHER, [f"!!! /home/tobias/backups: die Standard-ACL gibt anderen r-x -- jede dort neu angelegte Datei bekäme diese Rechte; {BEHEBEN}"]),
    (lambda p: _wie_am_server(6), [f"!!! /home/tobias/backups: die Standard-ACL gibt anderen rw- -- jede dort neu angelegte Datei bekäme diese Rechte; "
                                   f"{BEHEBEN}"]),
    (lambda p: _wie_am_server(1), [f"!!! /home/tobias/backups: die Standard-ACL gibt anderen --x -- jede dort neu angelegte Datei bekäme diese Rechte; "
                                   f"{BEHEBEN}"]),
    (lambda p: b"kaputt!!", ["!!! /home/tobias/backups: Standard-ACL in unbekanntem Format -- prüfen mit: getfacl -d /home/tobias/backups"]),
    (_fehler(PermissionError), ["!!! /home/tobias/backups: Standard-ACL nicht lesbar (PermissionError) -- prüfen mit: getfacl -d /home/tobias/backups"]),
])
def test_ordner_pruefen(tmp_path, acl, erwartet):
    wurzel = _welt(tmp_path)
    gelesen = []

    def standard_acl(pfad):
        gelesen.append(pfad)
        return acl(pfad)
    vorher = _stand(wurzel)
    assert pe.ordner_pruefen(wurzel, modus=_modus, darf=lambda p: True, standard_acl=standard_acl) == erwartet
    assert gelesen == [pe._auf_dem_server(wurzel, pe.SICHERUNGEN)]                         # nur backups, genau einmal
    assert _stand(wurzel) == vorher                                                         # nichts geschrieben


def test_ohne_backups_keine_acl_gelesen(tmp_path):
    wurzel = _welt(tmp_path)
    pe._auf_dem_server(wurzel, pe.SICHERUNGEN).rmdir()
    gelesen = []
    zeilen = pe.ordner_pruefen(wurzel, modus=_modus, darf=lambda p: True, standard_acl=lambda p: gelesen.append(p))
    assert zeilen == ["!!! /home/tobias/backups fehlt -- nicht geprüft."] and gelesen == []


def test_main_mit_befund_und_zusammenfassung(tmp_path):
    wurzel = _welt(tmp_path)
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
    gemeinsam = {"modus": _modus, "darf": lambda p: True, "age_erwartet": ("1.4.0", hashlib.sha256(b"attrappe").hexdigest())}
    zeilen = []
    assert pe.main(["--ziel", str(system), "--wurzel", str(wurzel)], ausgabe=zeilen.append, standard_acl=lambda p: VORHER, **gemeinsam) == 1
    assert zeilen[0].startswith("!!! /home/tobias/backups: die Standard-ACL gibt anderen r-x")
    assert zeilen[-1] == "Ordner: mindestens ein Befund an erp-data oder backups -- nichts geändert."
    zeilen.clear()
    assert pe.main(["--ziel", str(system), "--wurzel", str(wurzel)], ausgabe=zeilen.append, standard_acl=lambda p: NACHHER, **gemeinsam) == 0
    assert zeilen[-1] == "Ordner: in erp-data jeder Ordner beschreibbar, nichts für andere; backups 0750, Standard-ACL ohne andere."
