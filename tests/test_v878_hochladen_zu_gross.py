"""Version 1.11.90 -- Hochladen über 25 MB: eine verständliche Meldung (Antwort 2 des Betriebs vom 10.12.2026: „Bitte prüfen, ob das ERP bei einem
Upload über 25 MB eine verständliche Meldung zeigt.“).

Vor dem ERP steht nginx mit client_max_body_size 25M (scripts/server/nginx-erp.conf). Eine größere Anfrage beantwortet nginx selbst mit 413 und einer
HTML-Seite -- oder die Verbindung bricht ab, bevor der Browser die Antwort liest. Bis 1.11.89 zeigten die Seiten dann „Fehler 413“ (fehlerText() kennt
für eine Antwort ohne JSON nur den Status) bzw. „Failed to fetch“. Seit 1.11.90 prüft der Baustein app/templates/_speichern.html jedes Hochladen vor dem
Senden und setzt eine 413 ohne JSON in eine Meldung um:

    Grenze        DK_HOCHLADEN_GRENZE im Baustein = client_max_body_size der nginx-Datei des ERP, die Meldung nennt dieselbe Zahl
    vor dem Senden über der Grenze geht nichts hinaus; die Seite bekommt eine 413 mit der Meldung als detail -- eine Datei: Name, Größe (aufgerundet auf
                  eine Stelle), Grenze; mehrere: die zu großen mit Größe; zusammen zu groß: die Summe; FormData, Blob und Binärdaten; genau an der
                  Grenze geht es hinaus; im FormData zählt je Eintrag ein Rahmen von 512 Bytes mit (knapp unter der Grenze: „zusammen“)
    von nginx     eine 413 mit HTML wird „Zu groß zum Hochladen (höchstens 25 MB).“; eine 413 des ERP (JSON) bleibt, wie sie ist
    gelesen       Speichern über den Baustein: die Seite zeigt den Text über fehlerText() wie jede Ablehnung

Im echten Browser: scripts/klicktest_zu_gross.py (Kundenakte, Akte, Objekt, Objekt in /mobil)."""

import json
import re
from pathlib import Path

import pytest

from tests.test_v314_dashboard_month_berlin import NODE
from tests.test_v398_speichern_baustein import BAUSTEIN, _ablauf
from tests.test_v404_hochladen_zeitlimit import XHR

nur_mit_node = pytest.mark.skipif(NODE is None, reason="node nicht installiert")
ROOT = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024
GRENZE = 25 * MIB
RAHMEN = 512  # je Eintrag im FormData, wie der Baustein schätzt


def _antwort(r: str = "r") -> str:
    return f"{r}.then(async a=>'antwort '+a.status+' '+a.headers.get('content-type')+' '+JSON.stringify(await a.json()))"


def test_grenze_wie_nginx():
    conf = (ROOT / "scripts" / "server" / "nginx-erp.conf").read_text(encoding="utf-8")
    [wert] = re.findall(r"^\s*client_max_body_size\s+(\d+)M;", conf, flags=re.M)
    js = BAUSTEIN.read_text(encoding="utf-8")
    [a, b, c] = re.search(r"^var DK_HOCHLADEN_GRENZE = (\d+) \* (\d+) \* (\d+);$", js, flags=re.M).groups()
    assert int(a) * int(b) * int(c) == int(wert) * MIB == GRENZE
    assert re.search(r"^var DK_HOCHLADEN_GRENZE_TEXT = '(\d+) MB';$", js, flags=re.M).group(1) == wert


def _mb(n: int) -> str:
    zehntel = -(-n * 10 // MIB)
    return f"{zehntel // 10},{zehntel % 10}"


@nur_mit_node
def test_eine_datei_ueber_der_grenze_geht_nicht_hinaus():
    log = _ablauf(f"""
        const f=new FormData(); f.append('file',new File([new Uint8Array({GRENZE + MIB})],'gross.pdf')); f.append('category','Sonstiges');
        log.push(await {_antwort("speichern('dokumente',()=>fetch('/api/x',{method:'POST',body:f}))")});
        log.push('xhr '+XHRS.length);
    """, vorspann=XHR)
    assert log == ['antwort 413 application/json {"detail":"„gross.pdf“ ist zu groß zum Hochladen (26,0 MB, höchstens 25 MB)."}', "xhr 0"]


@nur_mit_node
def test_genau_an_der_grenze_geht_es_hinaus_ein_byte_darueber_nicht():
    """Ein Blob als Body (ohne Rahmen von multipart): genau 25 MiB geht hinaus, ein Byte mehr nicht -- und heißt 25,1 MB, nie 25,0."""
    log = _ablauf(f"""
        const a=speichern('a',()=>fetch('/api/a',{{method:'POST',body:new Blob([new Uint8Array({GRENZE})])}})).then(r=>r.status);
        await ruhe(); await hochgeladen(0); await antworteXhr(0,200,'{{}}'); log.push('genau: '+(await a));
        log.push(await {_antwort(f"speichern('b',()=>fetch('/api/b',{{method:'POST',body:new Blob([new Uint8Array({GRENZE + 1})])}}))")});
        log.push(await {_antwort(f"speichern('c',()=>fetch('/api/c',{{method:'POST',body:new Uint8Array({GRENZE + 1})}}))")});
        log.push('xhr '+XHRS.length);
    """, vorspann=XHR)
    assert log == ["xhr gesendet POST /api/a", "übertragen /api/a", "genau: 200",
                   'antwort 413 application/json {"detail":"„Datei“ ist zu groß zum Hochladen (25,1 MB, höchstens 25 MB)."}',
                   'antwort 413 application/json {"detail":"Zu groß zum Hochladen: zusammen 25,1 MB, höchstens 25 MB auf einmal."}', "xhr 1"]


@nur_mit_node
def test_mehrere_dateien():
    """Zwei zu große Dateien: beide mit Größe; zwei kleine, zusammen zu groß: die Summe samt Rahmen (nach oben geschätzt)."""
    zusammen = 2 * (13 * MIB + RAHMEN + len("file") + len("a.jpg")) + RAHMEN + len("notiz") + len("x")
    log = _ablauf(f"""
        const g=new FormData(); g.append('file',new File([new Uint8Array({GRENZE + 3 * MIB})],'a.pdf'));
        g.append('file',new File([new Uint8Array({GRENZE + 5})],'b.pdf'));
        log.push(await {_antwort("speichern('g',()=>fetch('/api/g',{method:'POST',body:g}))")});
        const z=new FormData(); for(const n of ['a.jpg','a.jpg']) z.append('file',new File([new Uint8Array({13 * MIB})],n)); z.append('notiz','x');
        log.push(await {_antwort("speichern('z',()=>fetch('/api/z',{method:'POST',body:z}))")});
        log.push('xhr '+XHRS.length);
    """, vorspann=XHR)
    assert log == [
        'antwort 413 application/json {"detail":"Zu groß zum Hochladen (höchstens 25 MB auf einmal): „a.pdf“ (28,0 MB), „b.pdf“ (25,1 MB)."}',
        'antwort 413 application/json ' + json.dumps({"detail": f"Zu groß zum Hochladen: zusammen {_mb(zusammen)} MB, höchstens 25 MB auf einmal."},
                                                     ensure_ascii=False, separators=(",", ":")),
        "xhr 0"]
    assert _mb(zusammen) == "26,1"


@nur_mit_node
def test_knapp_unter_der_grenze_zaehlt_der_rahmen():
    """Nach oben geschätzt: eine Datei 100 Bytes unter der Grenze geht im FormData nicht hinaus -- mit dem Rahmen von multipart läge die Anfrage über
    der Grenze, nginx nähme sie auch nicht (sein Zähler sieht den ganzen Body). Als Blob ohne Rahmen geht dieselbe Größe hinaus."""
    groesse = GRENZE - 100
    zusammen = groesse + RAHMEN + len("file") + len("k.pdf")
    log = _ablauf(f"""
        const f=new FormData(); f.append('file',new File([new Uint8Array({groesse})],'k.pdf'));
        log.push(await {_antwort("speichern('f',()=>fetch('/api/f',{method:'POST',body:f}))")});
        const b=speichern('b',()=>fetch('/api/b',{{method:'POST',body:new Blob([new Uint8Array({groesse})])}})).then(r=>r.status);
        await ruhe(); await hochgeladen(0); await antworteXhr(0,200,'{{}}'); log.push('blob: '+(await b));
    """, vorspann=XHR)
    assert log == [
        'antwort 413 application/json ' + json.dumps({"detail": f"Zu groß zum Hochladen: zusammen {_mb(zusammen)} MB, höchstens 25 MB auf einmal."},
                                                     ensure_ascii=False, separators=(",", ":")),
        "xhr gesendet POST /api/b", "übertragen /api/b", "blob: 200"]
    assert _mb(zusammen) == "25,1"


@nur_mit_node
def test_eine_413_von_nginx_wird_lesbar_eine_des_erp_bleibt():
    log = _ablauf(f"""
        const f=()=>{{const d=new FormData(); d.append('file',new File(['x'],'klein.pdf')); return d}};
        const a=speichern('a',()=>fetch('/api/a',{{method:'POST',body:f()}})).then(async r=>r.status+' '+JSON.stringify(await r.json()));
        await ruhe(); XHRS[0].getAllResponseHeaders=()=>'content-type: text/html\\r\\nserver: nginx\\r\\n';
        await hochgeladen(0); await antworteXhr(0,413,'<html><head><title>413 Request Entity Too Large</title></head></html>');
        log.push('nginx: '+(await a));
        const b=speichern('b',()=>fetch('/api/b',{{method:'POST',body:f()}})).then(async r=>r.status+' '+JSON.stringify(await r.json()));
        await ruhe(); await hochgeladen(1); await antworteXhr(1,413,'{{"detail":"Die Belege sind zusammen größer als 25 MB."}}');
        log.push('erp: '+(await b));
    """, vorspann=XHR)
    assert log == ["xhr gesendet POST /api/a", "übertragen /api/a", 'nginx: 413 {"detail":"Zu groß zum Hochladen (höchstens 25 MB)."}',
                   "xhr gesendet POST /api/b", "übertragen /api/b", 'erp: 413 {"detail":"Die Belege sind zusammen größer als 25 MB."}']


@nur_mit_node
def test_die_seite_zeigt_den_text_ueber_fehlertext():
    """Wie eine Seite liest (api() wirft mit fehlerText()): die Meldung steht im Fehler, keine Zahl 413."""
    fehlertext = re.search(r"<script>(.*?)</script>", (ROOT / "app" / "templates" / "_fehlertext.html").read_text(encoding="utf-8"), flags=re.S).group(1)
    log = _ablauf(f"""
        {fehlertext}
        async function api(u,o){{const r=await fetch(u,o);if(!r.ok){{const d=await r.json().catch(()=>null);throw new Error(fehlerText(d,r.status,{{}}))}}return r.json()}}
        const f=new FormData(); f.append('file',new File([new Uint8Array({GRENZE + MIB})],'Dach Süd.pdf'));
        try{{await speichern('dokumente',()=>api('/api/x',{{method:'POST',body:f}}));log.push('gespeichert')}}catch(e){{log.push('Fehler: '+e.message)}}
    """, vorspann=XHR)
    assert log == ["Fehler: „Dach Süd.pdf“ ist zu groß zum Hochladen (26,0 MB, höchstens 25 MB)."]
