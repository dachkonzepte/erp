"""Version 1.11.75 (N-3a, Bauplan N-3 Abschnitt 2, Vorgabe des Betriebs vom 04.12.2026): Rechte in erp-data und im Ordner der Sicherungen.

    Ablage        abgelegte Dateien (Versand, Abnahme) schreibgeschützt nur für Besitzer und Gruppe (0440), bis 1.11.74 0444
    Wächter       kein Recht für andere in einem Modus unter app/ (S_I…OTH, Zahl mit Bits für andere an chmod/open/mkdir); jede Einheit mit User=
                  hat eine UMask ohne Rechte für andere; die Ergänzung zu erp.service mit UMask=0027 liegt im Repo und steht in DATEIEN
    Ordner        pruefe_einheiten.ordner_pruefen(): Ordner in erp-data, in die der Benutzer nicht schreiben oder nicht hinein kann (Schreibprobe über
                  access(2), nichts geschrieben); Einträge mit Rechten für andere; backups nicht genau 0750; als root ohne Aussage; unter Windows ohne
                  eingespeiste Rechte nicht geprüft. Die Rechte speisen die Tests ein (modus, darf, gehen) -- unter Windows gäbe es sie nicht.
"""

import ast
import hashlib
import importlib.util
import os
import stat
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _modul(name: str, pfad: Path):
    spec = importlib.util.spec_from_file_location(name, pfad)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


pe = _modul("pruefe_einheiten_v864", ROOT / "scripts" / "pruefe_einheiten.py")


# --- Ablage: 0440 -----------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def chmods(monkeypatch):
    gesehen = []
    echt = os.chmod

    def aufzeichnen(pfad, modus, *a, **k):
        gesehen.append(modus)
        return echt(pfad, modus, *a, **k)

    monkeypatch.setattr(os, "chmod", aufzeichnen)
    return gesehen


def test_ablage_des_versands_nur_besitzer_und_gruppe(db_session, tmp_path, monkeypatch, chmods):
    import app.sent_documents as sd
    monkeypatch.setattr(sd, "SENT_DOCUMENT_ROOT", tmp_path)
    doc = sd.store_sent_document(db_session, document_type="rechnung", document_id=1, document_number="R-1", filename="R-1.pdf",
                                 content=b"%PDF-1.4 Probe", user_id=None, user_name="Test")
    assert chmods == [stat.S_IREAD | stat.S_IRGRP] == [0o440]
    assert sd.read_sent_document(doc) == b"%PDF-1.4 Probe"


def test_ablage_der_abnahme_nur_besitzer_und_gruppe(tmp_path, monkeypatch, chmods):
    import app.acceptances as ac
    monkeypatch.setattr(ac, "ACCEPTANCE_FILE_ROOT", tmp_path)
    gespeichert = ac._write_file(b"%PDF-1.4 Beleg", "application/pdf", "maengel")
    assert chmods == [0o440] and (tmp_path / gespeichert).read_bytes() == b"%PDF-1.4 Beleg"


OTH = {"S_IROTH", "S_IWOTH", "S_IXOTH", "S_IRWXO"}
MIT_MODUS = {"chmod": 1, "lchmod": 1, "fchmod": 1, "open": 2, "mkdir": 1, "makedirs": 1}


def _verstoesse(baum: ast.AST) -> list[str]:
    funde = []
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Attribute) and knoten.attr in OTH or isinstance(knoten, ast.Name) and knoten.id in OTH:
            funde.append(f"{knoten.lineno}: {getattr(knoten, 'attr', None) or knoten.id}")
        if isinstance(knoten, ast.Call):
            name = knoten.func.attr if isinstance(knoten.func, ast.Attribute) else getattr(knoten.func, "id", "")
            if name not in MIT_MODUS:
                continue
            ausdruecke = [k.value for k in knoten.keywords if k.arg == "mode"]
            if isinstance(knoten.func, ast.Attribute) and isinstance(knoten.func.value, ast.Name) and knoten.func.value.id == "os":
                ausdruecke += knoten.args[MIT_MODUS[name]:MIT_MODUS[name] + 1]      # os.chmod(pfad, modus), os.open(pfad, flags, modus)
            elif name in ("chmod", "mkdir"):
                ausdruecke += knoten.args[:1]                                       # Path.chmod(modus), Path.mkdir(modus)
            for a in ausdruecke:
                for z in ast.walk(a):
                    if isinstance(z, ast.Constant) and isinstance(z.value, int) and not isinstance(z.value, bool) and z.value & 0o007:
                        funde.append(f"{knoten.lineno}: {name}(… {z.value:#o} …)")
    return funde


def test_kein_recht_fuer_andere_unter_app():
    funde = {p.relative_to(ROOT).as_posix(): f for p in sorted((ROOT / "app").rglob("*.py"))
             if (f := _verstoesse(ast.parse(p.read_text(encoding="utf-8"))))}
    assert funde == {}


@pytest.mark.parametrize("quelle, erwartet", [
    ("os.chmod(p, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)", 1),
    ("os.chmod(p, 0o644)", 1),
    ("os.open(p, os.O_CREAT, 0o664)", 1),
    ("Path(p).mkdir(0o755, parents=True)", 1),
    ("os.makedirs(p, mode=0o777)", 1),
    ("os.chmod(p, 0o640)", 0),
    ("os.open(p, os.O_WRONLY | os.O_CREAT, 0o640)", 0),
    ("Path(p).mkdir(parents=True, exist_ok=True)", 0),
])
def test_waechter_erkennt(quelle, erwartet):
    assert len(_verstoesse(ast.parse(quelle))) == erwartet


# --- Einheiten: UMask -------------------------------------------------------------------------------------------------------------------------------

def _wert(text: str, schluessel: str) -> str | None:
    werte = [z.split("=", 1)[1].strip() for z in text.splitlines() if z.strip().startswith(schluessel + "=")]
    assert len(werte) <= 1
    return werte[0] if werte else None


def test_jede_einheit_mit_benutzer_hat_eine_umask_ohne_rechte_fuer_andere():
    gesehen = {}
    for einheit in sorted((ROOT / "scripts" / "server").glob("*.service")):
        text = einheit.read_text(encoding="utf-8")
        if _wert(text, "User") is None:
            continue                                                        # root (dk-sicherung-pruefen setzt seine Datei selbst auf 0644)
        umask = _wert(text, "UMask")
        gesehen[einheit.name] = umask
        assert umask is not None and int(umask, 8) & 0o007 == 0o007, (einheit.name, umask)
    assert gesehen == {"erp-portal.service": "0077", "erp-portalpost.service": "0027", "erp-sicherung.service": "0027",
                       "erp-webanfragen.service": "0027",
                       "dk-zertifikate-pruefen.service": "0027"}   # seit 1.11.84 (dkzert; die Statusdatei setzt das Skript selbst auf 0644)


def test_ergaenzung_zu_erp_service():
    datei = ROOT / "scripts" / "server" / "erp.service.d" / "umask.conf"
    zeilen = [z for z in datei.read_text(encoding="utf-8").splitlines() if z.strip() and not z.startswith("#")]
    assert zeilen == ["[Service]", "UMask=0027"]
    assert ("erp.service.d/umask.conf", "/etc/systemd/system/erp.service.d/umask.conf",
            "sudo install -D -m 644 -o root -g root {quelle} {ziel} && sudo systemctl daemon-reload && sudo systemctl restart erp") in pe.DATEIEN
    assert datei not in pe.einheiten()                                       # keine eigene Einheit, eine Ergänzung


# --- Ordner: Schreibprobe, Rechte für andere, backups ----------------------------------------------------------------------------------------------

def _welt(tmp_path: Path) -> Path:
    wurzel = tmp_path / "wurzel"
    for rel in ("project_files/7", "sent_documents/2026/12", "acceptance_documents/maengel/2026/12"):
        (pe._auf_dem_server(wurzel, pe.DATENORDNER) / rel).mkdir(parents=True)
    (pe._auf_dem_server(wurzel, pe.DATENORDNER) / "project_files" / "7" / "plan.pdf").write_bytes(b"%PDF")
    (pe._auf_dem_server(wurzel, pe.DATENORDNER) / "sent_documents" / "2026" / "12" / "r.pdf").write_bytes(b"%PDF")
    pe._auf_dem_server(wurzel, pe.SICHERUNGEN).mkdir(parents=True)
    return wurzel


def _rechte(*, anders: dict[str, int] | None = None, backups: int = 0o750):
    """Modus je Pfad: Ordner 750, Dateien 640, backups wie angegeben; `anders` nach Namensende."""
    anders = anders or {}

    def modus(pfad: Path) -> int:
        p = pfad.as_posix()
        for ende, m in anders.items():
            if p.endswith(ende):
                return m
        if p.endswith("/backups"):
            return stat.S_IFDIR | backups
        return stat.S_IFDIR | 0o750 if pfad.is_dir() else stat.S_IFREG | 0o640
    return modus


def _alles(ordner: Path) -> dict[str, bytes | None]:
    return {p.relative_to(ordner).as_posix(): (p.read_bytes() if p.is_file() else None) for p in sorted(ordner.rglob("*"))}


def test_alles_gut(tmp_path):
    wurzel = _welt(tmp_path)
    vorher = _alles(wurzel)
    assert pe.ordner_pruefen(wurzel, modus=_rechte(), darf=lambda p: True) == []
    assert _alles(wurzel) == vorher


def test_ordner_ohne_schreibrecht(tmp_path):
    wurzel = _welt(tmp_path)
    zeilen = pe.ordner_pruefen(wurzel, modus=_rechte(), darf=lambda p: not p.as_posix().endswith(("project_files", "2026/12")))
    assert zeilen == [
        "!!! erp-data: in 3 Ordner(n) kann der Benutzer nicht schreiben -- Hochladen dorthin scheitert (500):",
        "    /home/tobias/erp-data/acceptance_documents/maengel/2026/12",
        "    /home/tobias/erp-data/project_files",
        "    /home/tobias/erp-data/sent_documents/2026/12",
        "    Beheben je Ordner: sudo chown tobias:tobias ORDNER && sudo chmod u+rwx ORDNER",
    ]


def test_der_datenordner_selbst_und_nicht_lesbare(tmp_path):
    wurzel = _welt(tmp_path)
    daten = pe._auf_dem_server(wurzel, pe.DATENORDNER)

    def gehen(top, onerror, followlinks):
        onerror(PermissionError(13, "Keine Berechtigung", str(Path(top) / "gesperrt")))
        yield from os.walk(top, followlinks=followlinks)

    zeilen = pe.ordner_pruefen(wurzel, modus=_rechte(), darf=lambda p: p != daten, gehen=gehen)
    assert zeilen == [
        "!!! erp-data: in 2 Ordner(n) kann der Benutzer nicht schreiben -- Hochladen dorthin scheitert (500):",
        "    /home/tobias/erp-data",
        "    /home/tobias/erp-data/gesperrt   (nicht lesbar: PermissionError)",
        "    Beheben je Ordner: sudo chown tobias:tobias ORDNER && sudo chmod u+rwx ORDNER",
    ]


def test_hoechstens_zwanzig_ordner_genannt(tmp_path):
    wurzel = _welt(tmp_path)
    for i in range(25):
        (pe._auf_dem_server(wurzel, pe.DATENORDNER) / "project_files" / f"{i:03d}").mkdir()
    zeilen = pe.ordner_pruefen(wurzel, modus=_rechte(), darf=lambda p: "project_files/" not in p.as_posix())
    assert zeilen[0].startswith("!!! erp-data: in 26 Ordner(n)") and len(zeilen) == 1 + 20 + 1 + 1
    assert zeilen[-2:] == ["    … und 6 weitere", "    Beheben je Ordner: sudo chown tobias:tobias ORDNER && sudo chmod u+rwx ORDNER"]


def test_eintraege_fuer_andere_ohne_verknuepfungen(tmp_path):
    wurzel = _welt(tmp_path)
    zeilen = pe.ordner_pruefen(wurzel, darf=lambda p: True, modus=_rechte(anders={
        "plan.pdf": stat.S_IFREG | 0o644,                     # Datei für andere lesbar
        "sent_documents/2026/12/r.pdf": stat.S_IFREG | 0o444,  # Ablage wie bis 1.11.74
        "project_files/7": stat.S_IFDIR | 0o755,               # Ordner
        "acceptance_documents": stat.S_IFLNK | 0o777,          # eine Verknüpfung zählt nicht
    }))
    assert zeilen == ["!!! erp-data: 3 Einträge mit Rechten für andere -- beheben: chmod -R o-rwx /home/tobias/erp-data"]


@pytest.mark.parametrize("modus", [0o775, 0o755, 0o700, 0o770])
def test_backups_genau_0750(tmp_path, modus):
    zeilen = pe.ordner_pruefen(_welt(tmp_path), modus=_rechte(backups=modus), darf=lambda p: True)
    assert zeilen == [f"!!! /home/tobias/backups hat {modus:04o} statt 0750 -- beheben: chmod 750 /home/tobias/backups   (die ACL für nasbackup bleibt "
                      "wirksam, ihre Maske wird r-x; danach die Abholung prüfen)"]


def test_ordner_fehlen(tmp_path):
    wurzel = tmp_path / "leer"
    wurzel.mkdir()
    assert pe.ordner_pruefen(wurzel, modus=_rechte(), darf=lambda p: True) == [
        "!!! /home/tobias/erp-data fehlt oder ist kein Ordner -- nicht geprüft.", "!!! /home/tobias/backups fehlt -- nicht geprüft."]


def test_als_root_ohne_aussage(tmp_path, monkeypatch):
    monkeypatch.setattr(pe, "_als_root", lambda: True)
    zeilen = pe.ordner_pruefen(_welt(tmp_path), modus=_rechte(), darf=None)
    assert zeilen == ["!!! Schreibprobe in erp-data als root ohne Aussage -- bitte als tobias aufrufen (wie update.sh)."]


@pytest.mark.skipif(os.name == "posix", reason="nur unter Windows: dort gibt es die Rechte nicht")
def test_ohne_linux_nicht_geprueft(tmp_path):
    assert pe.ordner_pruefen(_welt(tmp_path)) is None


def test_main_meldet_befund_mit_rueckgabe_1(tmp_path):
    wurzel = _welt(tmp_path)
    for name, ort, _ in pe.DATEIEN:
        ziel = pe._auf_dem_server(wurzel, ort)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_bytes((pe.EINHEITEN / name).read_bytes())
    system = tmp_path / "system"
    system.mkdir()
    for einheit in pe.einheiten():
        (system / einheit.name).write_bytes(einheit.read_bytes())
    age = pe._auf_dem_server(wurzel, pe.AGE)                       # seit 1.11.77: age mit eingespeister Prüfsumme (wie test_v819)
    age.parent.mkdir(parents=True, exist_ok=True)
    age.write_bytes(b"attrappe")
    soll = {"age_erwartet": ("1.4.0", hashlib.sha256(b"attrappe").hexdigest())}
    zeilen = []
    assert pe.main(["--ziel", str(system), "--wurzel", str(wurzel)], ausgabe=zeilen.append, modus=_rechte(backups=0o775), darf=lambda p: True,
                   **soll) == 1
    assert zeilen[0].startswith("!!! /home/tobias/backups hat 0775 statt 0750")
    assert zeilen[-1] == "Ordner: mindestens ein Befund an erp-data oder backups -- nichts geändert."
    zeilen.clear()
    assert pe.main(["--ziel", str(system), "--wurzel", str(wurzel)], ausgabe=zeilen.append, modus=_rechte(), darf=lambda p: True, **soll) == 0
    assert zeilen[-1] == "Ordner: in erp-data jeder Ordner beschreibbar, nichts für andere; backups 0750, Standard-ACL ohne andere."
