"""Version 1.11.87 -- die nginx-Datei des ERP im Repo, die Seiten von nginx selbst mit dem Satz (Befund Schutz-Kopfzeilen, Antwort 3 des Betriebs vom
10.12.2026).

    Datei       scripts/server/nginx-erp.conf ist die Datei vom Server (/etc/nginx/sites-available/erp, Kopie vom 10.12.2026) mit Kopf und einem Block:
                Name, Größe der Anfrage, Weiterleitung an 127.0.0.1:8000 mit Zeitlimit 120 s, die Zeilen von certbot, je server{} ein listen über IPv4
    502/504     error_page auf einen internen Ort mit der festen Seite scripts/server/erp-wartung.html (/etc/nginx/dk-erp/wartung.html); proxy_intercept_errors
                nicht an (Antworten des ERP gehen unverändert durch)
    http2       seit 1.11.96 (Antwort 3 des Betriebs vom 10.12.2026): der Block für 443 mit „http2 on;“ wie nginx-kunde.conf, kein „listen … http2“, der
                Block für 80 ohne
    Satz        dort jede Kopfzeile mit „always“, genau der Satz der App (tests/test_v874_schutzkoepfe.py::SOLL) mit no-store und HSTS, die CSP eigen (mit der
                Prüfsumme des Stils); sonst nirgends ein add_header -- App und nginx schickten sonst zwei Zeilen
    Seite       kein Skript, nichts von außen, kein Link, genau ein <style>, hell und dunkel, die Bildmarke der Leiste
    Vergleich   scripts/pruefe_einheiten.py vergleicht beide Dateien an ihrem Ort (DATEIEN), update.sh ruft es auf (tests/test_v819_einheiten_vergleichen.py)
"""

import base64
import hashlib
import re
from pathlib import Path

from tests.test_v874_schutzkoepfe import SOLL

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "scripts" / "server"
SEITE = (SERVER / "erp-wartung.html").read_bytes().decode("utf-8").replace("\r\n", "\n")
CONF = (SERVER / "nginx-erp.conf").read_bytes().decode("utf-8").replace("\r\n", "\n")
ZEILEN = [z.split("#")[0].strip() for z in CONF.splitlines() if z.split("#")[0].strip()]


def _ort() -> list[str]:
    anfang = ZEILEN.index("location = /_wartung.html {")
    return ZEILEN[anfang + 1:ZEILEN.index("}", anfang)]


def _kopfzeilen(zeilen: list[str]) -> dict[str, str]:
    """add_header-Zeilen als {Name klein: Wert ohne Anführungszeichen}; jede muss mit „always;“ enden."""
    werte = {}
    for z in zeilen:
        if not z.startswith("add_header "):
            continue
        treffer = re.fullmatch(r'add_header (\S+) ("[^"]*"|\S+) always;', z)
        assert treffer, f"ohne always oder unlesbar: {z}"
        name, wert = treffer.group(1).lower(), treffer.group(2).strip('"')
        assert name not in werte, f"doppelt: {name}"
        werte[name] = wert
    return werte


def test_seite_ohne_skript_und_ohne_fremdes():
    klein = SEITE.lower()
    assert SEITE.startswith("<!DOCTYPE html>") and "<script" not in klein and not re.search(r"\son[a-z]+\s*=", klein)
    assert "src=" not in klein and "href=" not in klein and "url(" not in klein and "@import" not in klein and "<link" not in klein
    assert klein.count("<style>") == 1 and ' style="' not in klein
    assert "<h1>Gleich wieder da</h1>" in SEITE and "<title>DACHKONZEPTE ERP – Gleich wieder da</title>" in SEITE
    assert "prefers-color-scheme: dark" in SEITE


def test_dieselbe_bildmarke_wie_die_leiste():
    marke = (ROOT / "app" / "templates" / "_bildmarke.html").read_text(encoding="utf-8")
    svg = re.search(r"<svg .*?</svg>", marke, re.S).group(0)
    assert svg in SEITE


def test_nginx_zeigt_sie_bei_502_und_504():
    assert "error_page 502 504 /_wartung.html;" in ZEILEN
    assert _ort()[:4] == ["internal;", "alias /etc/nginx/dk-erp/wartung.html;", "default_type text/html;", "charset utf-8;"]
    assert not any(z.startswith(("proxy_intercept_errors", "proxy_hide_header", "more_set_headers")) for z in ZEILEN)


def test_am_ort_der_satz_der_app_mit_always():
    kopf = _kopfzeilen(_ort())
    stil = re.search(r"<style>(.*?)</style>", SEITE, re.S).group(1)
    pruefsumme = base64.b64encode(hashlib.sha256(stil.encode("utf-8")).digest()).decode()
    assert kopf.pop("content-security-policy") == (f"default-src 'none'; style-src 'sha256-{pruefsumme}'; base-uri 'none'; form-action 'none'; "
                                                   "frame-ancestors 'none'")
    assert kopf == {**SOLL, "cache-control": "no-store", "strict-transport-security": "max-age=31536000"}


def test_sonst_kein_add_header():
    """Nur am Ort der Seite: ein add_header in server{} oder location / ginge zusätzlich zu dem der App hinaus (zwei Zeilen), und eines in einer location
    nähme dort alle geerbten weg."""
    ort = set(_ort())
    assert [z for z in ZEILEN if z.startswith("add_header") and z not in ort] == []
    assert sum(z.startswith("add_header") for z in ZEILEN) == len(SOLL) + 3


def test_die_zeilen_vom_server():
    """Was der Server am 10.12.2026 hatte, steht unverändert drin (Kopie des Betriebs; „managed by Certbot“ schrieb certbot)."""
    assert ZEILEN.count("server_name app.dachkonzepte.gmbh;") == 2          # je server{} einmal (443 und 80)
    for zeile in ("client_max_body_size 25M;", "proxy_pass http://127.0.0.1:8000;", "proxy_set_header Host $host;",
                  "proxy_set_header X-Real-IP $remote_addr;", "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
                  "proxy_set_header X-Forwarded-Proto $scheme;", "proxy_read_timeout 120s;",
                  "ssl_certificate /etc/letsencrypt/live/app.dachkonzepte.gmbh/fullchain.pem;",
                  "ssl_certificate_key /etc/letsencrypt/live/app.dachkonzepte.gmbh/privkey.pem;", "include /etc/letsencrypt/options-ssl-nginx.conf;",
                  "ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;", "return 301 https://$host$request_uri;", "return 404;"):
        assert ZEILEN.count(zeile) == 1, zeile


def test_je_block_ein_listen_ueber_ipv4():
    """Wie nginx-kunde.conf (tests/test_v815_nginx_nur_ipv4.py): der Server lauscht nur über IPv4, es gibt keine AAAA-Einträge."""
    bloecke = re.split(r"(?m)^server \{", CONF)[1:]
    assert len(bloecke) == 2
    listen = [[z.split("#")[0].strip() for z in b.splitlines() if z.split("#")[0].strip().startswith("listen")] for b in bloecke]
    assert listen == [["listen 443 ssl;"], ["listen 80;"]]
    assert not [z for z in ZEILEN if "[::" in z or "ipv6only" in z]


def test_http2_mit_eigener_anweisung_wie_das_portal():
    """Seit 1.11.96: „http2 on;“ im Block für 443, wie im Block des Portals (nginx-kunde.conf, seit 1.11.40) -- nie als Parameter von listen (veraltet
    seit nginx 1.25.1, warnt bei nginx -t), nicht im Block für 80 (dort nur die Weiterleitung, ohne TLS kein HTTP/2 im Browser)."""
    bloecke = re.split(r"(?m)^server \{", CONF)[1:]
    http2 = [[z.split("#")[0].strip() for z in b.splitlines() if z.split("#")[0].strip().startswith("http2")] for b in bloecke]
    assert http2 == [["http2 on;"], []]
    assert not [z for z in ZEILEN if z.startswith("listen") and "http2" in z]
    kunde = (SERVER / "nginx-kunde.conf").read_bytes().decode("utf-8").replace("\r\n", "\n")
    assert [z.split("#")[0].strip() for z in kunde.splitlines() if z.split("#")[0].strip().startswith("http2")] == ["http2 on;"]


def test_der_vergleich_kennt_beide():
    from tests.test_v819_einheiten_vergleichen import pe
    orte = {name: ort for name, ort, _ in pe.DATEIEN}
    assert orte["erp-wartung.html"] == "/etc/nginx/dk-erp/wartung.html"
    assert orte["nginx-erp.conf"] == "/etc/nginx/sites-available/erp"
    befehl = {name: b for name, _, b in pe.DATEIEN}["nginx-erp.conf"]
    assert "sudo nginx -t && sudo systemctl reload nginx && sleep 2" in befehl  # Betreibervorgabe 28.11.2026
    # die Seite zuerst: lädt nginx die neue Datei, muss die Seite schon da sein
    namen = [name for name, _, _ in pe.DATEIEN]
    assert namen.index("erp-wartung.html") < namen.index("nginx-erp.conf")
