"""Version 1.11.84 (Zertifikate, Auftrag des Betriebs vom 09.12.2026): die Prüfung der TLS-Zertifikate auf dem Server
(scripts/server/dk_zertifikate_pruefen.py mit dk-zertifikate-pruefen.service/.timer).

Der Prüfer liest keine Datei unter /etc/letsencrypt, sondern das ausgelieferte Zertifikat: je Name ein TLS-Handshake an 127.0.0.1:443 mit SNI. Hier gegen
einen TLS-Server des Tests auf 127.0.0.1 mit SNI und Zertifikaten einer Test-CA (Namen unter example.test, erfunden); certbot über ein nachgebautes
systemctl. Den echten Server, systemctl und die Rechte prüfen die Server-Schritte Zertifikate.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import random
import socket
import ssl
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "scripts" / "server"
PRUEFER = SERVER / "dk_zertifikate_pruefen.py"

_spec = importlib.util.spec_from_file_location("dk_zertifikate_pruefen_im_test", PRUEFER)
z = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(z)

JETZT = datetime.now(timezone.utc).replace(microsecond=0)
TAG = timedelta(days=1)


# --- Test-CA, Zertifikate und ein TLS-Server mit SNI ---------------------------------------------------------------------------------------------

def _name(text: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


def _ca(name: str):
    """Eine CA mit den Erweiterungen, die Python seit 3.13 streng verlangt (VERIFY_X509_STRICT in create_default_context) -- wie echte."""
    schluessel = ec.generate_private_key(ec.SECP256R1())
    zert = (x509.CertificateBuilder().subject_name(_name(name)).issuer_name(_name(name)).public_key(schluessel.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(JETZT - 400 * TAG).not_valid_after(JETZT + 4000 * TAG)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False, data_encipherment=False,
                                         key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(schluessel.public_key()), critical=False)
            .sign(schluessel, hashes.SHA256()))
    return schluessel, zert


def _blatt(ca, namen, ab, bis, *, rsa_schluessel=False):
    """Ein Zertifikat für die Namen wie von Let's Encrypt: SAN, Schlüsselkennungen, Verwendung serverAuth."""
    ca_schluessel, ca_zert = ca
    schluessel = rsa.generate_private_key(public_exponent=65537, key_size=2048) if rsa_schluessel else ec.generate_private_key(ec.SECP256R1())
    zert = (x509.CertificateBuilder().subject_name(_name(namen[0])).issuer_name(ca_zert.subject).public_key(schluessel.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(ab).not_valid_after(bis)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in namen]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=rsa_schluessel, data_encipherment=False,
                                         key_agreement=False, key_cert_sign=False, crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(schluessel.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_schluessel.public_key()), critical=False)
            .sign(ca_schluessel, hashes.SHA256()))
    return schluessel, zert


def _ablegen(ordner: Path, name: str, schluessel, zert) -> tuple[str, str]:
    kette, datei = ordner / f"{name}.crt", ordner / f"{name}.key"
    kette.write_bytes(zert.public_bytes(serialization.Encoding.PEM))
    datei.write_bytes(schluessel.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return str(kette), str(datei)


class TlsServer:
    """Ein TLS-Server auf 127.0.0.1 mit einem Zertifikat je SNI-Name (sonst dem ersten), nacheinander je Verbindung ein Handshake."""

    def __init__(self, zertifikate: dict[str, tuple[str, str]], standard: str):
        def kontext(paar):
            k = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            k.load_cert_chain(*paar)
            return k

        self.kontexte = {name: kontext(paar) for name, paar in zertifikate.items()}
        self.standard = self.kontexte[standard]
        self.standard.sni_callback = lambda tls, name, _k: setattr(tls, "context", self.kontexte.get(name, self.standard)) or None
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.halt = False
        self.faden = threading.Thread(target=self._dienen, daemon=True)
        self.faden.start()

    def _dienen(self):
        while not self.halt:
            try:
                verbindung, _ = self.sock.accept()
            except (TimeoutError, OSError):
                continue
            verbindung.settimeout(5)
            try:
                with self.standard.wrap_socket(verbindung, server_side=True) as tls:
                    tls.recv(1)
            except (ssl.SSLError, OSError):
                pass
            finally:
                verbindung.close()

    def schliessen(self):
        self.halt = True
        self.faden.join(5)
        self.sock.close()


class KeinTls:
    """Antwortet auf jede Verbindung mit HTTP statt TLS."""

    def __init__(self):
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.halt = False
        self.faden = threading.Thread(target=self._dienen, daemon=True)
        self.faden.start()

    def _dienen(self):
        while not self.halt:
            try:
                verbindung, _ = self.sock.accept()
            except (TimeoutError, OSError):
                continue
            verbindung.settimeout(5)
            try:
                verbindung.recv(4096)                        # erst das ClientHello lesen -- sonst endet die Verbindung mit RST statt mit dieser Antwort
                verbindung.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
                verbindung.shutdown(socket.SHUT_WR)
                while verbindung.recv(4096):
                    pass
            except OSError:
                pass
            finally:
                verbindung.close()

    def schliessen(self):
        self.halt = True
        self.faden.join(5)
        self.sock.close()


@pytest.fixture(scope="module")
def welt(tmp_path_factory):
    ordner = tmp_path_factory.mktemp("zertifikate")
    ca, fremde_ca = _ca("Test-CA"), _ca("Fremde CA")
    (ordner / "ca.pem").write_bytes(ca[1].public_bytes(serialization.Encoding.PEM))
    blaetter = {
        "app.example.test": _blatt(ca, ["app.example.test"], JETZT - 10 * TAG, JETZT + 80 * TAG),
        "example.test": _blatt(ca, ["example.test", "www.example.test"], JETZT - 70 * TAG, JETZT + 20 * TAG),
        "alt.example.test": _blatt(ca, ["alt.example.test"], JETZT - 100 * TAG, JETZT - 10 * TAG),
        "frueh.example.test": _blatt(ca, ["frueh.example.test"], JETZT + 10 * TAG, JETZT + 100 * TAG),
        "kunde.example.test": _blatt(ca, ["anders.example.test"], JETZT - 10 * TAG, JETZT + 80 * TAG),     # passt nicht zum Namen
        "fremd.example.test": _blatt(fremde_ca, ["fremd.example.test"], JETZT - 10 * TAG, JETZT + 80 * TAG),  # Aussteller unbekannt
        "rsa.example.test": _blatt(ca, ["rsa.example.test"], JETZT - 10 * TAG, JETZT + 80 * TAG, rsa_schluessel=True),
    }
    dateien = {name: _ablegen(ordner, name, *paar) for name, paar in blaetter.items()}
    dateien["www.example.test"] = dateien["example.test"]
    server, kein_tls = TlsServer(dateien, "app.example.test"), KeinTls()
    frei = socket.create_server(("127.0.0.1", 0))
    leer = frei.getsockname()[1]
    frei.close()                                               # dort lauscht niemand
    yield {"cafile": str(ordner / "ca.pem"), "port": server.port, "kein_tls": kein_tls.port, "leer": leer,
           "der": {name: paar[1].public_bytes(serialization.Encoding.DER) for name, paar in blaetter.items()}, "blaetter": blaetter}
    server.schliessen()
    kein_tls.schliessen()


def _pruefen(welt, name, port=None):
    return z.name_pruefen(name, "127.0.0.1", port or welt["port"], cafile=welt["cafile"])


def _zeit(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- 1. je Name ----------------------------------------------------------------------------------------------------------------------------------

def test_gilt(welt):
    der = welt["der"]["app.example.test"]
    assert _pruefen(welt, "app.example.test") == {
        "name": "app.example.test", "fehler": None, "code": None, "gueltig_ab": _zeit(JETZT - 10 * TAG), "gueltig_bis": _zeit(JETZT + 80 * TAG),
        "fingerabdruck": hashlib.sha256(der).hexdigest()}


def test_zwei_namen_ein_zertifikat(welt):
    """dachkonzepte.gmbh und www teilen sich ein Zertifikat: derselbe Fingerabdruck -- so fasst das ERP sie zusammen."""
    a, b = _pruefen(welt, "example.test"), _pruefen(welt, "www.example.test")
    assert a["fehler"] is b["fehler"] is None and a["fingerabdruck"] == b["fingerabdruck"] == hashlib.sha256(welt["der"]["example.test"]).hexdigest()


def test_rsa(welt):
    e = _pruefen(welt, "rsa.example.test")
    assert e["fehler"] is None and e["fingerabdruck"] == hashlib.sha256(welt["der"]["rsa.example.test"]).hexdigest()


@pytest.mark.parametrize("name, fehler, code", [
    ("alt.example.test", "abgelaufen", 10),
    ("frueh.example.test", "noch-nicht-gueltig", 9),
    ("kunde.example.test", "name", 62),
    ("fremd.example.test", "kette", 20),
])
def test_gilt_nicht_mit_daten(welt, name, fehler, code):
    """Gilt das Zertifikat nicht, stehen Fehler und Code da -- und die Daten trotzdem (zweiter Handshake ohne Prüfung)."""
    e = _pruefen(welt, name)
    zert = welt["blaetter"][name][1]
    assert (e["fehler"], e["code"]) == (fehler, code)
    assert (e["gueltig_ab"], e["gueltig_bis"]) == (_zeit(zert.not_valid_before_utc), _zeit(zert.not_valid_after_utc))
    assert e["fingerabdruck"] == hashlib.sha256(welt["der"][name]).hexdigest()


def test_niemand_lauscht(welt):
    assert _pruefen(welt, "app.example.test", welt["leer"]) == {"name": "app.example.test", "fehler": "verbindung", "code": None, "gueltig_ab": None,
                                                                "gueltig_bis": None, "fingerabdruck": None}


def test_kein_tls(welt):
    assert _pruefen(welt, "app.example.test", welt["kein_tls"])["fehler"] == "handshake"


def test_fehler_und_codes_fest():
    assert set(z.CODES.values()) <= set(z.FEHLER)
    assert z.FEHLER == ("verbindung", "handshake", "zertifikat", "abgelaufen", "noch-nicht-gueltig", "name", "kette", "pruefung")


# --- 2. Gültigkeit aus den DER-Bytes ------------------------------------------------------------------------------------------------------------

def _seq(*teile: bytes, tag: int = 0x30) -> bytes:
    inhalt = b"".join(teile)
    if len(inhalt) < 0x80:
        return bytes([tag, len(inhalt)]) + inhalt
    laenge = len(inhalt).to_bytes((len(inhalt).bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(laenge)]) + laenge + inhalt


def test_utctime_und_generalizedtime():
    """Bis 2049 UTCTime, ab 2050 GeneralizedTime (RFC 5280) -- beide gelesen."""
    ca = _ca("CA")
    ab, bis = datetime(2049, 12, 31, 23, 59, 59, tzinfo=timezone.utc), datetime(2050, 1, 1, 0, 0, 1, tzinfo=timezone.utc)
    der = _blatt(ca, ["x.example.test"], ab, bis)[1].public_bytes(serialization.Encoding.DER)
    assert z.gueltigkeit(der) == (int(ab.timestamp()), int(bis.timestamp()))
    ab = datetime(1999, 3, 1, 12, 0, 0, tzinfo=timezone.utc)
    der = _blatt(ca, ["x.example.test"], ab, bis)[1].public_bytes(serialization.Encoding.DER)
    assert z.gueltigkeit(der)[0] == int(ab.timestamp())


def test_ohne_versionsfeld():
    """Ein Zertifikat der Fassung 1 hat kein [0] version -- die Gültigkeit steht dann ein Element früher."""
    tbs = _seq(b"\x02\x01\x01", _seq(), _seq(), _seq(_seq(b"261209120000Z", tag=0x17), _seq(b"20270310120000Z", tag=0x18)), _seq())
    der = _seq(tbs, _seq(), b"\x03\x01\x00")
    assert z.gueltigkeit(der) == (int(datetime(2026, 12, 9, 12, tzinfo=timezone.utc).timestamp()), int(datetime(2027, 3, 10, 12, tzinfo=timezone.utc).timestamp()))


@pytest.mark.parametrize("zeit, tag", [(b"261332120000Z", 0x17), (b"2612091200Z", 0x17), (b"261209120000+0100", 0x17), (b"20270230120000Z", 0x18),
                                       (b"261209246000Z", 0x17), (b"2612\xff9120000Z", 0x17)])
def test_falsche_zeiten(zeit, tag):
    tbs = _seq(b"\x02\x01\x01", _seq(), _seq(), _seq(_seq(zeit, tag=tag), _seq(b"270310120000Z", tag=0x17)), _seq())
    with pytest.raises(ValueError):
        z.gueltigkeit(_seq(tbs))


def test_kaputte_bytes_nur_valueerror(welt):
    """Jeder Anfang und zufällig veränderte Bytes eines echten Zertifikats: eine Antwort oder ValueError, nie ein anderer Fehler."""
    der = welt["der"]["app.example.test"]
    for n in range(len(der)):
        with pytest.raises(ValueError):
            z.gueltigkeit(der[:n])
    zufall = random.Random(1184)
    for _ in range(2000):
        kaputt = bytearray(der)
        for _ in range(zufall.randint(1, 4)):
            kaputt[zufall.randrange(len(kaputt))] = zufall.randrange(256)
        try:
            ab, bis = z.gueltigkeit(bytes(kaputt))
        except ValueError:
            continue
        assert isinstance(ab, int) and isinstance(bis, int)


# --- 3. certbot über systemctl -------------------------------------------------------------------------------------------------------------------

AUSGABE_GUT = ("Id=certbot.timer\nUnitFileState=enabled\nActiveState=active\nResult=success\nExecMainExitTimestamp=\n\n"
               "Id=certbot.service\nUnitFileState=static\nActiveState=inactive\nResult=success\nExecMainExitTimestamp=@1765281600\n")


@pytest.fixture
def systemctl(tmp_path):
    """Ein nachgebautes systemctl: gibt den Text aus ausgabe.txt aus und endet mit dem Code aus rc.txt; schreibt seine Argumente nach argv.json."""
    skript = tmp_path / "systemctl.py"
    skript.write_text("import json,sys,pathlib\nh=pathlib.Path(__file__).parent\n(h/'argv.json').write_text(json.dumps(sys.argv[1:]))\n"
                      "sys.stdout.buffer.write((h/'ausgabe.txt').read_bytes())\nsys.exit(int((h/'rc.txt').read_text()))\n", encoding="utf-8")

    def stellen(ausgabe: str = AUSGABE_GUT, rc: int = 0):
        (tmp_path / "ausgabe.txt").write_bytes(ausgabe.encode("utf-8"))
        (tmp_path / "rc.txt").write_text(str(rc), encoding="ascii")
        return (sys.executable, str(skript))

    stellen.argv = lambda: json.loads((tmp_path / "argv.json").read_text(encoding="utf-8"))
    return stellen


def test_certbot_lesen(systemctl):
    befehl = systemctl()
    assert z.certbot_lesen(befehl) == {"timer_aktiviert": "enabled", "timer_zustand": "active", "ergebnis": "success",
                                       "letzter_lauf": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(1765281600))}
    assert systemctl.argv() == ["show", "--timestamp=unix", "--property=Id,UnitFileState,ActiveState,Result,ExecMainExitTimestamp", "certbot.timer",
                                "certbot.service"]


def test_certbot_gescheitert_und_ohne_lauf(systemctl):
    text = AUSGABE_GUT.replace("UnitFileState=enabled", "UnitFileState=disabled").replace("ActiveState=active", "ActiveState=inactive", 1)
    text = text.replace("Result=success\nExecMainExitTimestamp=@1765281600", "Result=exit-code\nExecMainExitTimestamp=")
    assert z.certbot_lesen(systemctl(text)) == {"timer_aktiviert": "disabled", "timer_zustand": "inactive", "ergebnis": "exit-code", "letzter_lauf": None}


def test_certbot_unbekannte_werte_leer(systemctl):
    text = AUSGABE_GUT.replace("UnitFileState=enabled", "UnitFileState=<x>").replace("Result=success\nExecMainExitTimestamp=@", "Result=\nExecMainExitTimestamp=Mo @")
    assert z.certbot_lesen(systemctl(text)) == {"timer_aktiviert": "", "timer_zustand": "active", "ergebnis": "", "letzter_lauf": None}


@pytest.mark.parametrize("ausgabe, rc", [(AUSGABE_GUT, 1), (AUSGABE_GUT.split("\n\n")[0], 0), ("", 0)])
def test_certbot_nicht_lesbar(systemctl, ausgabe, rc):
    with pytest.raises(z.QuelleFehlt):
        z.certbot_lesen(systemctl(ausgabe, rc))


def test_certbot_ohne_systemctl(tmp_path):
    with pytest.raises(z.QuelleFehlt):
        z.certbot_lesen((str(tmp_path / "fehlt"),))


def test_gescheitert_zaehlt_je_pruefungstag():
    """Antwort c) des Betriebs: erst ab zwei Prüftagen in Folge -- ein Tag zählt einmal, ein gelungener Lauf setzt zurück."""
    stand = {}
    folge = []
    for tag, gescheitert in [("2026-12-20", True), ("2026-12-20", True), ("2026-12-21", True), ("2026-12-22", False), ("2026-12-23", True),
                             ("2026-12-27", True)]:
        tage, am = z.gescheitert_zaehlen(stand, gescheitert, tag)
        stand = {"gescheitert_tage": tage, "gescheitert_am": am}
        folge.append((tage, am))
    assert folge == [(1, "2026-12-20"), (1, "2026-12-20"), (2, "2026-12-21"), (0, None), (1, "2026-12-23"), (2, "2026-12-27")]


@pytest.mark.parametrize("alt", [{}, {"gescheitert_tage": "2", "gescheitert_am": "2026-12-20"}, {"gescheitert_tage": True, "gescheitert_am": "2026-12-20"},
                                 {"gescheitert_tage": 3, "gescheitert_am": None}, {"gescheitert_tage": 3, "gescheitert_am": "gestern"},
                                 {"gescheitert_tage": -1, "gescheitert_am": "2026-12-20"}])
def test_unstimmiger_alter_zaehler_beginnt_neu(alt):
    assert z.gescheitert_zaehlen(alt, True, "2026-12-21") == (1, "2026-12-21")


# --- 4. Status und Lauf ----------------------------------------------------------------------------------------------------------------------------

NAMEN = ("app.example.test", "example.test", "www.example.test", "alt.example.test")


def _main(welt, systemctl, status, uhr):
    return z.main(status=str(status), uhr=lambda: uhr, adresse="127.0.0.1", port=welt["port"], namen=NAMEN, cafile=welt["cafile"], systemctl=systemctl)


def test_status_genau_diese_schluessel(welt, systemctl, tmp_path, capsys):
    status = tmp_path / "status.json"
    rc = _main(welt, systemctl(), status, JETZT.timestamp())
    ausgabe = capsys.readouterr().out.splitlines()
    assert rc == 0
    daten = json.loads(status.read_text(encoding="ascii"))
    assert set(daten) == {"fassung", "zeit", "adresse", "namen", "certbot"} and daten["fassung"] == 1 and daten["zeit"] == _zeit(JETZT)
    assert daten["adresse"] == f"127.0.0.1:{welt['port']}"
    assert [e["name"] for e in daten["namen"]] == list(NAMEN)
    assert all(set(e) == {"name", "fehler", "code", "gueltig_ab", "gueltig_bis", "fingerabdruck"} for e in daten["namen"])
    assert daten["certbot"] == {"timer_aktiviert": "enabled", "timer_zustand": "active", "ergebnis": "success",
                                "letzter_lauf": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(1765281600)), "gescheitert_tage": 0, "gescheitert_am": None,
                                "fehler": None}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["argv.json", "ausgabe.txt", "rc.txt", "status.json", "systemctl.py"]  # nichts liegen geblieben
    if os.name == "posix":
        assert status.stat().st_mode & 0o777 == 0o644
    assert ausgabe[0] == f"app.example.test: gültig bis {_zeit(JETZT + 80 * TAG)}, noch 80.0 von 90 Tagen"
    assert ausgabe[3].startswith("alt.example.test: gültig bis") and ausgabe[3].endswith("-- FEHLER abgelaufen (Code 10)")
    assert ausgabe[-1].startswith("certbot: timer enabled/active, letzter Lauf ") and ausgabe[-1].endswith("success, gescheitert an 0 Prüftag(en) in Folge")
    roh = status.read_bytes()
    assert b"PRIVATE" not in roh and b"letsencrypt" not in roh


def test_zaehler_ueber_mehrere_laeufe(welt, systemctl, tmp_path):
    """Der Zähler steht in der eigenen Statusdatei -- ein zweiter Lauf am selben Tag zählt nicht, der am nächsten Tag schon; systemctl unlesbar lässt
    ihn stehen."""
    status = tmp_path / "status.json"
    gescheitert = systemctl(AUSGABE_GUT.replace("Result=success\nExecMainExitTimestamp=@", "Result=exit-code\nExecMainExitTimestamp=@"))
    tag1 = datetime(2026, 12, 20, 5, 20, tzinfo=timezone.utc).timestamp()
    for uhr, befehl, erwartet in [(tag1, gescheitert, (1, "2026-12-20")), (tag1 + 3600, gescheitert, (1, "2026-12-20")),
                                  (tag1 + 86400, (str(tmp_path / "fehlt"),), (1, "2026-12-20")),
                                  (tag1 + 2 * 86400, gescheitert, (2, "2026-12-22"))]:
        assert _main(welt, befehl, status, uhr) == 0
        c = json.loads(status.read_text(encoding="ascii"))["certbot"]
        assert (c["gescheitert_tage"], c["gescheitert_am"]) == erwartet
    assert c["fehler"] is None and c["ergebnis"] == "exit-code"
    _main(welt, (str(tmp_path / "fehlt"),), status, tag1 + 3 * 86400)
    assert json.loads(status.read_text(encoding="ascii"))["certbot"] == {"timer_aktiviert": None, "timer_zustand": None, "ergebnis": None,
                                                                         "letzter_lauf": None, "gescheitert_tage": 2, "gescheitert_am": "2026-12-22",
                                                                         "fehler": "systemctl"}


def test_kaputter_alter_status(welt, systemctl, tmp_path):
    status = tmp_path / "status.json"
    status.write_bytes(b"\xff kein json")
    assert _main(welt, systemctl(), status, JETZT.timestamp()) == 0
    assert json.loads(status.read_text(encoding="ascii"))["certbot"]["gescheitert_tage"] == 0


def test_status_nicht_schreibbar(welt, systemctl, tmp_path):
    rc = _main(welt, systemctl(), tmp_path / "fehlt" / "status.json", JETZT.timestamp())
    assert rc == 1


# --- 5. Aufbau des Skripts und der Einheiten ------------------------------------------------------------------------------------------------------

def test_skript_aufbau():
    text = PRUEFER.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "#!/usr/bin/python3 -I"
    baum = ast.parse(text)
    module = {n.module for n in ast.walk(baum) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(baum) if isinstance(n, ast.Import) for a in n.names}
    assert module <= {"__future__", "calendar", "hashlib", "json", "os", "re", "socket", "ssl", "subprocess", "sys", "time"}
    aufrufe = [n for n in ast.walk(baum) if isinstance(n, ast.Call)]
    assert not [k for n in aufrufe for k in n.keywords if k.arg == "shell"]
    assert not {ast.unparse(n.func) for n in aufrufe} & {"eval", "exec", "os.system", "os.popen", "os.listdir", "os.scandir", "os.walk"}
    # geöffnet wird nur die eigene Statusdatei (lesen) und ihre neue Fassung (schreiben)
    assert sorted(ast.unparse(n.args[0]) for n in aufrufe if ast.unparse(n.func) == "open") == ["neu", "pfad"]
    # „letsencrypt“ nur im Text der Erklärungen (Docstrings), nie als Wert im Code
    erklaerungen = {id(k.body[0].value) for k in ast.walk(baum) if isinstance(k, (ast.Module, ast.FunctionDef, ast.ClassDef)) and k.body
                    and isinstance(k.body[0], ast.Expr) and isinstance(k.body[0].value, ast.Constant)}
    werte = [n.value for n in ast.walk(baum) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in erklaerungen]
    assert werte and not [w for w in werte if "letsencrypt" in w.lower()]
    assert z.INSTALLIERT == "/usr/local/lib/dk-zertifikate/dk_zertifikate_pruefen.py" and z.STATUS == "/var/lib/dk-zertifikate/status.json"
    assert (z.ADRESSE, z.PORT) == ("127.0.0.1", 443)
    assert z.NAMEN == ("app.dachkonzepte.gmbh", "dachkonzepte.gmbh", "www.dachkonzepte.gmbh", "kunde.dachkonzepte.gmbh", "web.dachkonzepte.gmbh")


def _einheit(name):
    zeilen = (SERVER / name).read_text(encoding="utf-8").splitlines()
    return [z_.strip() for z_ in zeilen if z_.strip() and not z_.startswith("#")]


def test_einheit_ohne_rechte_auf_schluessel():
    dienst = _einheit("dk-zertifikate-pruefen.service")
    assert f"ExecStart={z.INSTALLIERT}" in dienst and "Type=oneshot" in dienst
    assert {"User=dkzert", "Group=dkzert", "StateDirectory=dk-zertifikate", "StateDirectoryMode=0755", "UMask=0027",
            "InaccessiblePaths=-/etc/letsencrypt", "ProtectSystem=strict", "ProtectHome=true", "PrivateTmp=true", "PrivateDevices=true",
            "NoNewPrivileges=true", "CapabilityBoundingSet=", "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6", "IPAddressDeny=any",
            "IPAddressAllow=localhost"} <= set(dienst)
    schluessel = {z_.split("=", 1)[0] for z_ in dienst if "=" in z_}
    assert not schluessel & {"DynamicUser", "SupplementaryGroups", "AmbientCapabilities", "ReadWritePaths", "ReadOnlyPaths", "BindPaths",
                             "BindReadOnlyPaths", "Environment", "EnvironmentFile", "PermissionsStartOnly"}
    assert [z_ for z_ in dienst if z_.startswith("User=")] == ["User=dkzert"]


def test_timer_taeglich():
    timer = _einheit("dk-zertifikate-pruefen.timer")
    assert "OnCalendar=*-*-* 05:20:00 UTC" in timer and "Persistent=true" in timer and "WantedBy=timers.target" in timer


def test_in_pruefe_einheiten():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import pruefe_einheiten as pe
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    assert ("dk_zertifikate_pruefen.py", z.INSTALLIERT, pe.ROOT_INSTALL) in pe.DATEIEN
    assert {"dk-zertifikate-pruefen.service", "dk-zertifikate-pruefen.timer"} <= {p.name for p in pe.einheiten()}
