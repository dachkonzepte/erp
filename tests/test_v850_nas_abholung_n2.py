"""Version 1.11.60 (NAS-Sicherung, Runde N-2, Teil 1): der ForceCommand des Kontos nasbackup (scripts/server/dk_nas_abholung.py) beschränkt die Pfade
(NAS-16), startet rsync mit --confine-root, lässt die Ordnerauswahl nur mit einer Freigabe von root zu und schreibt nach jeder Abholung den Status; der
Match-Block für sshd (scripts/server/sshd-nasbackup.conf) lässt für nasbackup keinen Schlüssel mehr zu.

Grundlage (Angaben des Betriebs vom 01.12.2026, Server-Schritte N-1b): „Passwort bestätigen“ und „Jetzt sichern“ listen zuerst „/“ (-sde.LsfxCIvu
--list-only, Pfad „/“), dann die Übertragung (-svtre.iLsfxCIvu, keine Optionen, Pfad /home/tobias/backups/); die Ordnerauswahl listet /, /home//,
/home/tobias//, /dev/, /dev/hugepages/. Auf dem Server läuft rsync 3.5.2 (Protokoll 33). Die Ende-zu-Ende-Prüfungen nutzen den Harness und das nachgebaute
rsync aus tests/test_v849_nas_abholung.py.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest

from tests import test_v849_nas_abholung as v849

ROOT = Path(__file__).resolve().parents[1]
m = v849.m
SKRIPT = v849.SKRIPT
SSHD = v849.SSHD
UEBERTRAGUNG = v849.UEBERTRAGUNG
AUSWAHL = v849.AUSWAHL
_geschuetzt = v849._geschuetzt
umgebung = v849.umgebung            # Fixture
QUELLE = b"/home/tobias/backups"


def _keine_freigabe():
    raise AssertionError("freigabe() darf hier nicht gefragt werden")


def _art(block, optionen, pfade, freigabe=_keine_freigabe):
    return m.art_bestimmen(block, optionen, pfade, freigabe)


def _abgelehnt(block, optionen, pfade, freigabe=lambda: False):
    with pytest.raises(m.Abgelehnt) as fehler:
        m.art_bestimmen(block, optionen, pfade, freigabe)
    return fehler.value.grund


# --- 1. Art und Pfade (NAS-16) -----------------------------------------------------------------------------------------------------------------------

def test_konstanten():
    assert m.QUELLE == "/home/tobias/backups"
    assert m.STATUS == "/var/lib/dk-sicherung/abholung/status.json"
    assert m.FREIGABE == "/etc/dk-sicherung/ordnerauswahl-bis"
    assert m.FREIGABE_MAX == 3600


@pytest.mark.parametrize("block, optionen, pfade, art", [
    ("-svtre.iLsfxCIvu", [], [b"/home/tobias/backups/"], "abholung"),            # so holt UGOS ab (geplanter Lauf, „Jetzt sichern“)
    ("-svtre.iLsfxCIvu", [], [b"/home/tobias/backups"], "abholung"),
    ("-svtre.iLsfxCIvu", [], [b"/home/tobias/backups/db_x.sql", b"/home/tobias/backups/data_x.tar.gz"], "abholung"),
    ("-svtrze.iLsfxCIvu", ["--timeout=600"], [b"/home/tobias/backups/*"], "abholung"),
    ("-sde.LsfxCIvu", ["--list-only"], [b"/"], "auflistung"),                   # so prüfen „Passwort bestätigen“ und „Jetzt sichern“
    ("-se.LsfxCIvu", ["--list-only"], [b"/"], "auflistung"),
    ("-svtre.iLsfxCIvu", ["--list-only"], [b"/home/tobias/backups/"], "auflistung"),
    ("-svtrne.iLsfxCIvu", [], [b"/home/tobias/backups/"], "auflistung"),        # Probe ohne Übertragung (n) ist keine Abholung
])
def test_art(block, optionen, pfade, art):
    assert _art(block, optionen, pfade) == art


@pytest.mark.parametrize("block, optionen, pfade, grund", [
    ("-svtre.iLsfxCIvu", [], [b"/"], "ausserhalb"),
    ("-svtre.iLsfxCIvu", [], [b"/home/"], "ausserhalb"),
    ("-svtre.iLsfxCIvu", [], [b"/home/tobias/"], "ausserhalb"),
    ("-svtre.iLsfxCIvu", [], [b"/home/tobias/backupsX"], "ausserhalb"),         # gleicher Anfang, anderer Ordner
    ("-svtre.iLsfxCIvu", [], [b"/home/tobias/backups-unfertig/"], "ausserhalb"),
    ("-svtre.iLsfxCIvu", [], [b"/home/tobias//backups/"], "ausserhalb"),
    ("-svtre.iLsfxCIvu", [], [b"/home/tobias/./backups/"], "ausserhalb"),
    ("-svtre.iLsfxCIvu", [], [b"home/tobias/backups"], "ausserhalb"),           # relativ hieße unter /home/nasbackup
    ("-svtre.iLsfxCIvu", [], [b"."], "ausserhalb"),
    ("-svtre.iLsfxCIvu", [], [b"/home/tobias/backups/", b"/etc/"], "ausserhalb"),
    ("-svtre.iLsfxCIvu", ["--list-only"], [b"/"], "ausserhalb"),                  # rekursiv von „/“ nie
    ("-svte.iLsfxCIvu", [], [b"/home/tobias/backups/db_x.sql"], "ohne-r"),       # ohne „r“ nur Auflistungen
    ("-sde.LsfxCIvu", [], [b"/"], "ohne-r"),
    ("-sde.LsfxCIvu", ["--list-only"], [b"/home//"], "ausserhalb"),             # Ordnerauswahl ohne Freigabe
    ("-sde.LsfxCIvu", ["--list-only"], [b"/home/tobias//"], "ausserhalb"),
    ("-sde.LsfxCIvu", ["--list-only"], [b"/home/tobias/backups/"], "ausserhalb"),
    ("-sde.LsfxCIvu", ["--list-only"], [b"/", b"/"], "ausserhalb"),
    ("-sde.LsfxCIvu", ["--list-only"], [b"/", b"/etc/"], "ausserhalb"),
])
def test_abgelehnt(block, optionen, pfade, grund):
    assert _abgelehnt(block, optionen, pfade) == grund


@pytest.mark.parametrize("pfade", [[b"/home//"], [b"/home/tobias//"], [b"/dev/"], [b"/dev/hugepages/"], [b"/etc/", b"/srv/"]])
def test_ordnerauswahl_mit_freigabe(pfade):
    assert _art("-sde.LsfxCIvu", ["--list-only"], pfade, lambda: True) == "auswahl"


def test_freigabe_hebt_nur_die_grenze_der_auflistung_auf():
    """Rekursiv, ohne --list-only oder relativ bleibt auch mit Freigabe abgelehnt."""
    assert _abgelehnt("-svtre.iLsfxCIvu", [], [b"/home/"], lambda: True) == "ausserhalb"
    assert _abgelehnt("-svtre.iLsfxCIvu", ["--list-only"], [b"/etc/"], lambda: True) == "ausserhalb"
    assert _abgelehnt("-sde.LsfxCIvu", [], [b"/home//"], lambda: True) == "ohne-r"
    assert _abgelehnt("-sde.LsfxCIvu", ["--list-only"], [b"home"], lambda: True) == "ausserhalb"
    assert _abgelehnt("-sde.LsfxCIvu", ["--list-only"], [b"/etc/", b"x"], lambda: True) == "ausserhalb"


def test_freigabe_nur_gefragt_wenn_es_darauf_ankommt():
    """Abholung und Auflistung von „/“ lesen /etc/dk-sicherung nie."""
    _art("-svtre.iLsfxCIvu", [], [b"/home/tobias/backups/"])
    _art("-sde.LsfxCIvu", ["--list-only"], [b"/"])
    with pytest.raises(m.Abgelehnt):
        _art("-svtre.iLsfxCIvu", [], [b"/etc/"])


@pytest.mark.parametrize("option", [b"--confine-root=/", b"--confine-root=/home", b"--confine-root", b"--insecure-links", b"--nice=local:10",
                                    b"--nice=local:-5", b"--no-nice"])
def test_grenze_nicht_vom_client_aufhebbar(option):
    """--confine-root=/ hieße „keine Grenze“, --insecure-links schließt sie aus; --nice (3.5.2) gehört nicht in die Liste."""
    with pytest.raises(m.Abgelehnt) as fehler:
        m.argumente_pruefen([b"rsync", option, b".", b"/home/tobias/backups/"])
    assert fehler.value.grund == "option"


# --- 2. Freigabe der Ordnerauswahl -------------------------------------------------------------------------------------------------------------------

def _stat(mode, uid=0):
    return os.stat_result((mode, 1, 1, 1, uid, 0, 10, 0, 0, 0))


@pytest.mark.parametrize("mode, uid, erwartet", [
    (0o100644, 0, True), (0o100600, 0, True), (0o100444, 0, True),
    (0o100644, 1000, False), (0o100664, 0, False), (0o100646, 0, False), (0o100666, 0, False),
    (0o040755, 0, False), (0o120777, 0, False), (0o010644, 0, False),
])
def test_vertrauenswuerdig(mode, uid, erwartet):
    assert m.vertrauenswuerdig(_stat(mode, uid)) is erwartet


@pytest.fixture
def ohne_eigentuemer(monkeypatch):
    """Unter Windows gibt es weder Eigentümer noch Rechte wie unter Linux -- geprüft wird hier der Inhalt; vertrauenswuerdig() prüft der Test darüber."""
    monkeypatch.setattr(m, "vertrauenswuerdig", lambda st: stat.S_ISREG(st.st_mode))


@pytest.mark.parametrize("inhalt, versatz, erwartet", [
    (None, 0, (False, None)),
    ("{jetzt+600}", 0, (True, None)),
    ("{jetzt+600}\n", 0, (True, None)),
    ("{jetzt+3600}", 0, (True, None)),
    ("{jetzt+3601}", 0, (False, "zu-weit")),
    ("{jetzt}", 0, (False, "abgelaufen")),
    ("{jetzt-1}", 0, (False, "abgelaufen")),
    ("abc", 0, (False, "inhalt")),
    ("", 0, (False, "inhalt")),
    ("1234567890123", 0, (False, "inhalt")),
    ("-5", 0, (False, "inhalt")),
    ("{jetzt+600} {jetzt+600}", 0, (False, "inhalt")),
])
def test_freigabe_pruefen(tmp_path, ohne_eigentuemer, inhalt, versatz, erwartet):
    jetzt = 1_790_000_000
    datei = tmp_path / "ordnerauswahl-bis"
    if inhalt is not None:
        text = (inhalt.replace("{jetzt+600}", str(jetzt + 600)).replace("{jetzt+3600}", str(jetzt + 3600))
                .replace("{jetzt+3601}", str(jetzt + 3601)).replace("{jetzt-1}", str(jetzt - 1)).replace("{jetzt}", str(jetzt)))
        datei.write_text(text, encoding="ascii")
    assert m.freigabe_pruefen(str(datei), jetzt + versatz) == erwartet


def test_freigabe_nur_von_root(tmp_path, monkeypatch):
    datei = tmp_path / "ordnerauswahl-bis"
    datei.write_text(str(int(time.time()) + 600), encoding="ascii")
    monkeypatch.setattr(m, "vertrauenswuerdig", lambda st: False)
    assert m.freigabe_pruefen(str(datei), time.time()) == (False, "nicht-von-root")


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symbolische Links nur unter Linux geprüft")
def test_freigabe_kein_symbolischer_link(tmp_path, ohne_eigentuemer):
    ziel = tmp_path / "ziel"
    ziel.write_text(str(int(time.time()) + 600), encoding="ascii")
    (tmp_path / "link").symlink_to(ziel)
    assert m.freigabe_pruefen(str(tmp_path / "link"), time.time()) == (False, "nicht-lesbar")


# --- 3. Status der Abholung --------------------------------------------------------------------------------------------------------------------------

T0 = 1_796_185_200  # 2026-12-02T04:20:00Z


def test_status_neu_gelungen():
    s = m.status_neu(None, T0, T0 + 75, 0)
    assert s == {"fassung": 1, "letzte": {"beginn": "2026-12-02T04:20:00Z", "ende": "2026-12-02T04:21:15Z", "rc": 0},
                 "gelungen": {"beginn": "2026-12-02T04:20:00Z", "ende": "2026-12-02T04:21:15Z"}}


def test_status_neu_mit_fehler_behaelt_die_letzte_gelungene():
    alt = m.status_neu(None, T0, T0 + 75, 0)
    s = m.status_neu(alt, T0 + 86400, T0 + 86410, 23)
    assert s["letzte"] == {"beginn": "2026-12-03T04:20:00Z", "ende": "2026-12-03T04:20:10Z", "rc": 23}
    assert s["gelungen"] == alt["gelungen"]


@pytest.mark.parametrize("alt", [None, [], "x", {}, {"gelungen": None}, {"gelungen": {"beginn": "gestern", "ende": "heute"}},
                                 {"gelungen": {"beginn": "2026-12-02T04:20:00Z"}}, {"gelungen": {"beginn": 1, "ende": 2}},
                                 {"gelungen": {"beginn": "2026-12-02T04:20:00Z", "ende": "2026-12-02T04:21:15Z\n"}}])
def test_status_neu_unlesbarer_alter_status(alt):
    assert m.status_neu(alt, T0, T0 + 1, 12)["gelungen"] is None


def test_status_nur_zeiten_und_rueckgabe():
    """V8: keine Adresse, kein Pfad, kein Inhalt -- nur Zeiten und Rückgabe."""
    s = m.status_neu(None, T0, T0 + 1, 0)
    assert set(s) == {"fassung", "letzte", "gelungen"}
    assert set(s["letzte"]) == {"beginn", "ende", "rc"} and set(s["gelungen"]) == {"beginn", "ende"}


def test_status_schreiben(tmp_path, monkeypatch):
    pfad = tmp_path / "status.json"
    ersetzt = []
    echt = os.replace
    monkeypatch.setattr(m.os, "replace", lambda a, b: (ersetzt.append((a, b)), echt(a, b))[1])
    m.status_schreiben(str(pfad), T0, T0 + 75, 0)
    m.status_schreiben(str(pfad), T0 + 86400, T0 + 86410, 23)
    s = json.loads(pfad.read_text(encoding="ascii"))
    assert s["letzte"]["rc"] == 23 and s["gelungen"] == {"beginn": "2026-12-02T04:20:00Z", "ende": "2026-12-02T04:21:15Z"}
    assert len(ersetzt) == 2 and all(b == str(pfad) and a != b and Path(a).parent == tmp_path for a, b in ersetzt)   # atomar: neu, dann umbenannt
    assert sorted(p.name for p in tmp_path.iterdir()) == [".sperre", "status.json"]
    assert pfad.read_bytes().isascii() and pfad.read_bytes().endswith(b"}\n")


def test_status_schreiben_ohne_ordner(tmp_path):
    with pytest.raises(OSError):
        m.status_schreiben(str(tmp_path / "fehlt" / "status.json"), T0, T0 + 1, 0)


# --- 4. Ende zu Ende ---------------------------------------------------------------------------------------------------------------------------------

def _status(ordner):
    datei = ordner / "status" / "status.json"
    return json.loads(datei.read_text(encoding="ascii")) if datei.exists() else None


def _aufruf_argv(ordner):
    return json.loads((ordner / "rsync" / "aufruf.json").read_text(encoding="utf-8"))["argv"]


def test_abholung_mit_confine_root_und_status(umgebung):
    aus = v849._laufen(umgebung, UEBERTRAGUNG, _geschuetzt(b".", b"/home/tobias/backups/"))
    assert aus.returncode == 0, aus.stderr
    assert _aufruf_argv(umgebung) == ["--server", "--sender", "--confine-root=/home/tobias/backups", "-svtre.iLsfxCIvu"]
    s = _status(umgebung)
    assert s["letzte"]["rc"] == 0 and s["gelungen"]["ende"] == s["letzte"]["ende"]
    zeilen = v849._journal(umgebung)
    assert len(zeilen) == 2 and " art=abholung " in zeilen[0]


def test_abholung_mit_fehler_status_mit_rueckgabe(umgebung):
    v849._laufen(umgebung, UEBERTRAGUNG, _geschuetzt(b".", b"/home/tobias/backups/"))
    gelungen = _status(umgebung)["gelungen"]
    (umgebung / "rsync" / "rc.txt").write_text("23", encoding="utf-8")
    aus = v849._laufen(umgebung, UEBERTRAGUNG, _geschuetzt(b".", b"/home/tobias/backups/"))
    assert aus.returncode == 23
    s = _status(umgebung)
    assert s["letzte"]["rc"] == 23 and s["gelungen"] == gelungen


def test_auflistung_schreibt_keinen_status(umgebung):
    aus = v849._laufen(umgebung, AUSWAHL, _geschuetzt(b"--list-only", b".", b"/"))
    assert aus.returncode == 0, aus.stderr
    assert _status(umgebung) is None
    assert _aufruf_argv(umgebung) == ["--server", "--sender", "--confine-root=/home/tobias/backups", "-sde.LsfxCIvu"]
    assert " art=auflistung " in v849._journal(umgebung)[0]


def test_status_nicht_schreibbar_aendert_die_rueckgabe_nicht(umgebung):
    aus = v849._laufen(umgebung, UEBERTRAGUNG, _geschuetzt(b".", b"/home/tobias/backups/"),
                       mehr={"DK_TEST_STATUS": str(umgebung / "fehlt" / "status.json")})
    assert aus.returncode == 0
    zeilen = v849._journal(umgebung)
    assert zeilen[-1].startswith("status ") and " fehler=" in zeilen[-1]


def test_rsync_startet_nicht_abholung_mit_fehler(umgebung):
    aus = v849._laufen(umgebung, UEBERTRAGUNG, _geschuetzt(b".", b"/home/tobias/backups/"), mit_rsync=False)
    assert aus.returncode == 1
    assert _status(umgebung)["letzte"]["rc"] == 1 and _status(umgebung)["gelungen"] is None


@pytest.mark.parametrize("pfad", [b"/home/", b"/etc/", b"/home/tobias/backupsX"])
def test_abholung_ausserhalb_abgelehnt_ohne_rsync(umgebung, pfad):
    aus = v849._laufen(umgebung, UEBERTRAGUNG, _geschuetzt(b".", pfad))
    assert aus.returncode == 1 and aus.stderr == b"abgelehnt\n"
    assert not (umgebung / "rsync" / "aufruf.json").exists() and _status(umgebung) is None
    zeilen = v849._journal(umgebung)
    assert len(zeilen) == 1 and " grund=ausserhalb wert=" in zeilen[0]


def test_ordnerauswahl_mit_und_ohne_freigabe(umgebung):
    eingabe = _geschuetzt(b"--list-only", b".", b"/home//")
    aus = v849._laufen(umgebung, AUSWAHL, eingabe)
    assert aus.returncode == 1 and " grund=ausserhalb" in v849._journal(umgebung)[-1]

    (umgebung / "freigabe").write_text(str(int(time.time()) + 900), encoding="ascii")
    aus = v849._laufen(umgebung, AUSWAHL, eingabe)
    assert aus.returncode == 0, aus.stderr
    assert " art=auswahl " in v849._journal(umgebung)[-2] and _status(umgebung) is None

    (umgebung / "freigabe").write_text(str(int(time.time()) - 5), encoding="ascii")
    aus = v849._laufen(umgebung, AUSWAHL, eingabe)
    assert aus.returncode == 1
    assert " gilt-nicht=abgelaufen" in v849._journal(umgebung)[-2] and " grund=ausserhalb" in v849._journal(umgebung)[-1]


# --- 5. sshd ohne Schlüssel --------------------------------------------------------------------------------------------------------------------------

def test_sshd_ohne_schluessel():
    zeilen = v849._sshd_zeilen()
    assert zeilen[0] == "Match User nasbackup"
    assert "PubkeyAuthentication no" in zeilen and "AuthorizedKeysFile none" in zeilen
    assert not [z for z in zeilen[1:] if z.lower().startswith("match")]          # alles im Block für nasbackup


def test_skript_ohne_testschalter():
    """Was der Harness unter Windows ersetzt (Rechte, SYSTEMROOT), steht im Skript nicht als Schalter."""
    text = SKRIPT.read_text(encoding="utf-8")
    assert "DK_TEST" not in text and "environ.get(\"DK_" not in text
