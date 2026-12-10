"""Klicktest: die Schutz-Kopfzeilen im echten Browser (1.11.86, Befund Schutz-Kopfzeilen, Antworten des Betriebs vom 10.12.2026).

    Satz            Chrome erhält an der Seite „Start“ den vollen Satz (X-Frame-Options, nosniff, Referrer-Policy same-origin, Permissions-Policy,
                    COOP, CORP, CSP mit frame-ancestors, object-src, base-uri, form-action) und Cache-Control no-store -- je genau einmal
    Origin          gemessen an den Kopfzeilen, wie Chrome sie sendet (Network.requestWillBeSentExtraInfo): ein POST per fetch, per XMLHttpRequest und
                    als klassisches Formular, je einmal unter Referrer-Policy same-origin (Kopfzeile der Seite) und unter no-referrer (meta auf derselben
                    Seite). Erwartet nach dem Fetch-Standard: same-origin -> immer der eigene Ursprung; no-referrer -> fetch und XHR (Modus cors) der
                    eigene Ursprung, das Formular (Navigation) „Origin: null“. Sec-Fetch-Site ist in allen Fällen same-origin -- Chrome selbst kommt
                    deshalb immer durch die Schranke (kein 403).
    Ohne Fetch-     derselbe POST noch einmal ohne Sec-Fetch-Site (wie ein Browser ohne Fetch Metadata, etwa Safari vor 16.4), mit dem gemessenen Origin
    Metadata        und der Sitzung: der eigene Ursprung kommt durch, „null“ lehnt ursprung_passt() ab (403) -- darum same-origin statt no-referrer
                    (Antwort 1 des Betriebs: „mit no-referrer kollidiert der Formular-POST mit der Prüfung fremder Ursprung“).
    PDF im Tab      „PDF-Vorschau“ im Angebot (window.open, echter Mausklick): ein neuer Tab mit application/pdf, window.opener bleibt (COOP same-origin
                    auf beiden Seiten)
    CSP             keine Verletzung der CSP auf Start, Angebot, Kundenakte, Einstellungen, Suche (Formular abgeschickt)
    Konsole         seit 1.11.89: über alle diese Seiten keine Meldung von Chrome zur Permissions-Policy (Log.entryAdded -- dort, nicht in
                    console.error, meldet Chrome „Error with Permissions-Policy header: Unrecognized feature: …“ für ein Merkmal, das er nicht kennt;
                    der Chrome des Betriebs tat es für interest-cohort, Chrome 158 headless nicht, wohl aber für ein erfundenes); dass Meldungen
                    ankommen, prüft eine eigene Zeile (die 404/403 der Probe-Anfragen)

Ziel der POSTs ist eine Adresse ohne Endpunkt (/api/probe-ursprung): an der Schranke vorbei heißt 404, abgelehnt 403 -- nichts wird geschrieben.
Feste Uhr 10:00.

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_schutzkoepfe.py [--app-port N] [--cdp-port N]
        [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]

Optionen, Ablauf, Rückgabecode und Regeln (isolierte Wegwerf-Datenbank, Prozesse nur über die eigene PID beenden): siehe
scripts/cdp_klicktest.py. Dauer unter einer Minute.
"""

import asyncio
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import Tab, klicktest_main  # noqa: E402

SOLL = {
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    # seit 1.11.89 ohne interest-cohort (Chrome: „Unrecognized feature“)
    "permissions-policy": "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), payment=(), usb=()",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "content-security-policy": "frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
    "cache-control": "no-store",
}
PROBE = "/api/probe-ursprung"
CSP_SAMMLER = ("window.__dkCsp=[];document.addEventListener('securitypolicyviolation',"
               "e=>window.__dkCsp.push(e.violatedDirective+' '+e.blockedURI+' '+(e.sourceFile||'')));")


def befuellen(db, k):
    from decimal import Decimal

    from app.crm import ensure_customer_profile
    from app.labor_rate import load_labor_rate_settings
    from app.models import AppUser, Customer, Project, Quote, QuoteItem
    from app.project_pipeline_columns import default_pipeline_column_id

    load_labor_rate_settings(db)  # siehe klicktest_vertragsgrundlage.py: Singleton vorab anlegen
    bea = AppUser(username="bea", display_name="Bea Büro", role="buero_finanzen", password_hash=k.passwort())
    kunde = Customer(name="Gerda Muster", last_name="Muster", first_name="Gerda", city="Musterstadt", is_consumer=True)
    db.add_all([bea, kunde]); db.flush()
    ensure_customer_profile(db, kunde, category="Privatkunde")
    projekt = Project(project_number="P-KT-1", name="Dach", customer_id=kunde.id, pipeline_column_id=default_pipeline_column_id(db))
    db.add(projekt); db.flush()
    angebot = Quote(quote_number="A-KT-1", project_id=projekt.id, title="Dachsanierung", vat_rate=Decimal("19"))
    db.add(angebot); db.flush()
    db.add(QuoteItem(quote_id=angebot.id, position_number="1", short_text="Eindecken", quantity=Decimal("10"), unit="m²",
                     unit_price=Decimal("50")))
    db.commit()
    return {"kunde": kunde.id, "angebot": angebot.id, "cookies": k.cookies(bea)}


def _probe(tab, fall: str) -> dict | None:
    """Die (letzte) Anfrage an die Probe-Adresse für diesen Fall aus dem Netzprotokoll."""
    treffer = [e for e in tab.netz.verlauf if (e.get("url") or "").endswith(f"{PROBE}?fall={fall}") and e.get("methode") == "POST"]
    return treffer[-1] if treffer else None


async def _bis_gesendet(tab, fall: str, sekunden: float = 15) -> dict | None:
    ende = time.monotonic() + sekunden
    while time.monotonic() < ende:
        e = _probe(tab, fall)
        if e and e.get("kopf_gesendet") is not None and e.get("status"):
            return e
        await tab.nachlesen()
        await asyncio.sleep(0.05)
    return _probe(tab, fall)


async def _posts(tab, art: str) -> dict:
    """fetch, XHR und Formular an die Probe-Adresse; je Fall (Origin, Sec-Fetch-Site, Status)."""
    ergebnis = {}
    for weg in ("fetch", "xhr"):
        fall = f"{weg}-{art}"
        skript = (f"fetch('{PROBE}?fall={fall}',{{method:'POST',body:'x'}}).then(r=>r.text().then(()=>r.status))" if weg == "fetch" else
                  f"new Promise(f=>{{const x=new XMLHttpRequest();x.open('POST','{PROBE}?fall={fall}');x.onloadend=()=>f(x.status);x.send('x')}})")
        await tab.js(skript)
        e = await _bis_gesendet(tab, fall)
        ergebnis[weg] = _kurz(e)
    fall = f"formular-{art}"
    await tab.js(f"(()=>{{const f=document.createElement('form');f.method='post';f.action='{PROBE}?fall={fall}';"
                 "const i=document.createElement('input');i.name='x';i.value='1';f.append(i);document.body.append(f);f.submit()})()")
    e = await _bis_gesendet(tab, fall)
    ergebnis["formular"] = _kurz(e)
    return ergebnis


def _kurz(e: dict | None):
    if not e:
        return None
    k = e.get("kopf_gesendet") or {}
    return [k.get("origin"), k.get("sec-fetch-site"), e.get("status")]


def _ohne_fetch_metadata(base: str, cookies: dict, origin: str | None) -> tuple[int, str]:
    """Derselbe POST ohne Sec-Fetch-Site (Browser ohne Fetch Metadata) mit dem gemessenen Origin und der Sitzung."""
    kopf = {"Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items()), "Content-Type": "text/plain"}
    if origin is not None:
        kopf["Origin"] = origin
    anfrage = urllib.request.Request(base + PROBE + "?fall=ohne", data=b"x", method="POST", headers=kopf)
    try:
        with urllib.request.urlopen(anfrage, timeout=10) as antwort:
            return antwort.status, antwort.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as fehler:
        return fehler.code, fehler.read().decode("utf-8", "replace")


async def _echt_klicken(tab, selektor: str) -> None:
    """Ein echter Mausklick mit Nutzeraktivierung -- window.open() im Klick braucht sie (wie scripts/klicktest_portal_bereiche.py)."""
    x, y = await tab.js(f"(()=>{{const e=document.querySelector({json.dumps(selektor)});e.scrollIntoView({{block:'center'}});"
                        "const b=e.getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2]})()")
    await tab.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y, button="none")
    await tab.cmd("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
    await tab.cmd("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=1)


def _seiten(tab) -> list[dict]:
    return [z for z in json.load(urllib.request.urlopen(f"http://127.0.0.1:{tab.cdp_port}/json/list")) if z["type"] == "page"]


async def _im_tab(tab, ziel: dict, ausdruck: str, bedingung: str):
    import websockets
    async with websockets.connect(ziel["webSocketDebuggerUrl"], max_size=64_000_000) as ws:
        anderer = Tab(ws, tab.base, tab.shots, tab.cdp_port)
        await anderer.cmd("Runtime.enable")
        if not await anderer.warten(bedingung, 20):
            return None
        return await anderer.js(ausdruck)


async def pruefen(tab, seed, p):
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source=CSP_SAMMLER)
    await tab.cmd("Log.enable")   # seit 1.11.89: Meldungen von Chrome selbst (tab.browser_meldungen), etwa zu einer Kopfzeile
    await tab.anmelden(seed["cookies"])
    eigen = tab.base

    # 1. Der Satz an der Seite „Start“, wie Chrome ihn erhält (je Kopfzeile genau einmal -- CDP fügt doppelte mit Zeilenumbruch zusammen)
    marke = len(tab.netz.verlauf)
    p.pruefe("Start geladen", await tab.oeffnen("/", "document.readyState==='complete'"), True)
    await tab.warte_auf_ruhe()
    dokument = next((e for e in tab.netz.verlauf[marke:] if e.get("art") == "Document" and (e.get("url") or "").rstrip("/") == eigen), None)
    erhalten = (dokument or {}).get("kopf_erhalten") or {}
    p.pruefe("Start: der volle Satz, je einmal", {k: erhalten.get(k) for k in SOLL}, SOLL)

    # 2. Origin unter same-origin (Kopfzeile der Seite)
    p.pruefe("Referrer-Policy der Seite", await tab.js("fetch('/api/auth/status').then(r=>r.text().then(()=>r.headers.get('referrer-policy')))"), "same-origin")
    gleich = await _posts(tab, "same-origin")
    p.pruefe("same-origin: fetch, XHR, Formular senden den eigenen Ursprung, Sec-Fetch-Site same-origin, 404 (nicht abgelehnt)",
             gleich, {"fetch": [eigen, "same-origin", 404], "xhr": [eigen, "same-origin", 404], "formular": [eigen, "same-origin", 404]})

    # 3. Origin unter no-referrer (meta auf derselben Seite, wie es die Kopfzeile täte)
    p.pruefe("wieder auf Start", await tab.oeffnen("/", "document.readyState==='complete'"), True)
    await tab.js("(()=>{const m=document.createElement('meta');m.name='referrer';m.content='no-referrer';document.head.append(m)})()")
    keiner = await _posts(tab, "no-referrer")
    p.pruefe("no-referrer: fetch und XHR den eigenen Ursprung, das Formular „null“; Chrome kommt über Sec-Fetch-Site durch",
             keiner, {"fetch": [eigen, "same-origin", 404], "xhr": [eigen, "same-origin", 404], "formular": ["null", "same-origin", 404]})

    # 4. Ohne Sec-Fetch-Site: der gemessene Origin entscheidet
    for name, gemessen in (("same-origin, Formular", (gleich.get("formular") or [None])[0]), ("no-referrer, fetch", (keiner.get("fetch") or [None])[0]),
                           ("no-referrer, Formular", (keiner.get("formular") or [None])[0])):
        status, text = _ohne_fetch_metadata(eigen, seed["cookies"], gemessen)
        soll = 403 if gemessen == "null" else 404
        p.pruefe(f"ohne Sec-Fetch-Site, {name} (Origin {gemessen}): {soll}", status, soll)
        if soll == 403:
            p.pruefe(f"ohne Sec-Fetch-Site, {name}: abgelehnt als fremder Ursprung", "fremden Seite abgelehnt" in text, True)

    # 5. PDF im neuen Tab (window.open aus dem Klick), COOP lässt den Opener
    p.pruefe("Angebot geladen", await tab.oeffnen(f"/quotes/{seed['angebot']}/edit", "!!document.querySelector('[data-klick=\"pdf-vorschau\"]')"), True)
    await tab.warte_auf_ruhe()
    vorher = {z["id"] for z in _seiten(tab)}
    await _echt_klicken(tab, '[data-klick="pdf-vorschau"]')
    ende, neu = time.monotonic() + 20, []
    while time.monotonic() < ende and not neu:
        neu = [z for z in _seiten(tab) if z["id"] not in vorher]
        await asyncio.sleep(0.2)
    p.pruefe("PDF-Vorschau: ein neuer Tab", len(neu), 1)
    if neu:
        try:
            ergebnis = await _im_tab(tab, neu[0], "[document.contentType, window.opener!==null, location.pathname]",
                                     "document.contentType==='application/pdf'")
            p.pruefe("PDF-Vorschau: Chrome zeigt das PDF, der Opener bleibt (COOP same-origin)", ergebnis,
                     ["application/pdf", True, f"/api/quotes/{seed['angebot']}/pdf"])
        finally:
            urllib.request.urlopen(f"http://127.0.0.1:{tab.cdp_port}/json/close/{neu[0]['id']}").read()

    # 6. Keine Verletzung der CSP auf den Seiten (die Zusätze ändern dort nichts)
    seiten = {"Start": ("/", "document.readyState==='complete'"),
              "Angebot": (f"/quotes/{seed['angebot']}/edit", "!!document.querySelector('[data-klick=\"pdf-vorschau\"]')"),
              "Kundenakte": (f"/customers/{seed['kunde']}", "typeof customer!=='undefined'&&!!customer"),
              "Einstellungen": ("/settings", "document.readyState==='complete'"),
              "Suche": ("/suche?q=Muster", "!!document.getElementById('searchForm')")}
    verletzt = {}
    for name, (pfad, bereit) in seiten.items():
        await tab.oeffnen(pfad, bereit)
        await tab.warte_auf_ruhe()
        if name == "Suche":
            await tab.js("document.getElementById('searchInput').value='Gerda';document.getElementById('searchForm').requestSubmit()")
            await tab.warte_auf_ruhe()
        verletzt[name] = await tab.js("window.__dkCsp")
    p.pruefe("keine Verletzung der CSP", verletzt, {name: [] for name in seiten})
    p.pruefe("kein Fehler im Skript der Seiten", tab.fehler, [])
    # seit 1.11.89: der Chrome des Betriebs meldete „Error with Permissions-Policy header: Unrecognized feature: 'interest-cohort'“ (10.12.2026)
    meldungen = [m for m in tab.browser_meldungen if "Permissions-Policy" in m.get("text", "")]
    for m in meldungen[:3]:
        print(f"    Chrome ({m.get('level')}, {m.get('url', '-')}): {m.get('text')}", flush=True)
    p.pruefe("Chrome meldet nichts zur Permissions-Policy", [m.get("text") for m in meldungen], [])
    arten = sorted({f"{m.get('source')}/{m.get('level')}" for m in tab.browser_meldungen})
    print(f"    Meldungen von Chrome: {len(tab.browser_meldungen)} ({', '.join(arten)})", flush=True)
    # dass Meldungen ankommen: die 404 und 403 der Probe-Anfragen (Abschnitte 2 bis 4) meldet Chrome als „Failed to load resource“
    p.pruefe("Chrome hat gemeldet (die Probe-Anfragen -- Log.enable wirkt)",
             any(m.get("source") == "network" and "/api/probe-ursprung" in (m.get("url") or "") for m in tab.browser_meldungen), True)
    await tab.oeffnen("/", "document.readyState==='complete'")
    await tab.bild("start_mit_satz")


if __name__ == "__main__":
    sys.exit(klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr="10:00"))
