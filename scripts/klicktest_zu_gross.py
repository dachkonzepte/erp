"""Klicktest: Hochladen über 25 MB -- eine verständliche Meldung (1.11.90, Antwort 2 des Betriebs vom 10.12.2026).

Vor dem ERP steht nginx mit „client_max_body_size 25M“ (scripts/server/nginx-erp.conf): eine größere Anfrage beantwortet nginx selbst mit 413 und
einer HTML-Seite, das ERP sieht sie nie. Bis 1.11.89 zeigten die Seiten dann „Fehler 413“ (fehlerText() kennt für eine Antwort ohne JSON nur den
Status). Seit 1.11.90 prüft der Baustein app/templates/_speichern.html die Größe vor dem Senden (DK_HOCHLADEN_GRENZE = die Grenze von nginx) und
setzt eine 413 ohne JSON in dieselbe Meldung um.

    Zu groß         je Seite eine Datei über 25 MB gewählt und hochgeladen: die Meldung nennt Name, Größe und Grenze, keine Anfrage geht hinaus
                    (Netzprotokoll), die Liste der Dokumente bleibt leer
    413 von nginx   je Seite eine kleine Datei, die Antwort im Browser ersetzt durch die 413 von nginx (HTML, Fetch.fulfillRequest): die Meldung
                    „zu groß zum Hochladen (höchstens 25 MB)“ statt „Fehler 413“
    Seiten          Kundenakte (Dokumente), Akte (Dateien), Objekt (Dokumente) als Büro, Objekt in /mobil als Monteurin (412 px)

Feste Uhr 10:00 (Monteurin in /mobil). alert() wird mitgeschrieben.

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_zu_gross.py [--app-port N] [--cdp-port N]
        [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]

Optionen, Ablauf, Rückgabecode und Regeln (isolierte Wegwerf-Datenbank, Prozesse nur über die eigene PID beenden): siehe
scripts/cdp_klicktest.py. Dauer unter einer Minute.
"""

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import klicktest_main  # noqa: E402

GRENZE = 25 * 1024 * 1024          # client_max_body_size 25M in scripts/server/nginx-erp.conf
GROSS = GRENZE + 1024 * 1024        # 26 MB
NGINX_413 = (b"<html>\r\n<head><title>413 Request Entity Too Large</title></head>\r\n<body>\r\n<center><h1>413 Request Entity Too Large</h1></center>"
             b"\r\n<hr><center>nginx</center>\r\n</body>\r\n</html>\r\n")
DIALOGE = "window.__alerts=[];window.alert=m=>{window.__alerts.push(String(m))};"


def befuellen(db, k):
    from app.models import AppUser, Customer, Employee, Project, Property
    from app.project_pipeline_columns import default_pipeline_column_id

    mia = Employee(first_name="Mia", last_name="Monteurin")
    db.add(mia); db.flush()
    bea = AppUser(username="bea", display_name="Bea Büro", role="buero_auftrag", password_hash=k.passwort())
    monteurin = AppUser(username="mia", display_name="Mia", role="field", employee_id=mia.id, password_hash=k.passwort())
    kunde = Customer(name="Gerda Muster", first_name="Gerda", last_name="Muster", city="Uebach")
    db.add_all([bea, monteurin, kunde]); db.flush()
    projekt = Project(project_number="P-GROSS", name="Dach Groß", customer_id=kunde.id, pipeline_column_id=default_pipeline_column_id(db))
    objekt = Property(customer_id=kunde.id, name="Halle Groß", city="Uebach")
    db.add_all([projekt, objekt]); db.flush()
    return {"kunde": kunde.id, "projekt": projekt.id, "objekt": objekt.id, "buero": k.cookies(bea), "monteurin": k.cookies(monteurin)}


async def _datei_waehlen(tab, selektor: str, pfad: Path) -> None:
    wurzel = (await tab.cmd("DOM.getDocument"))["root"]["nodeId"]
    knoten = (await tab.cmd("DOM.querySelector", nodeId=wurzel, selector=selektor))["nodeId"]
    await tab.cmd("DOM.setFileInputFiles", files=[str(pfad)], nodeId=knoten)


async def _nginx_413(tab, muster: str, start: str) -> bool:
    """Hält die nächste Anfrage auf muster im Netz an und beantwortet sie wie nginx bei einer zu großen Anfrage (413, HTML)."""
    await tab.im_netz_anhalten(muster)
    await tab.js(start)
    if not await tab.warte_bis_im_netz_angehalten(1):
        return False
    for fetch_id in list(tab.netz.angehalten):
        await tab.cmd("Fetch.fulfillRequest", requestId=fetch_id, responseCode=413, responsePhrase="Request Entity Too Large",
                      responseHeaders=[{"name": "Content-Type", "value": "text/html"}, {"name": "Server", "value": "nginx"}],
                      body=base64.b64encode(NGINX_413).decode())
        tab.netz.fortgesetzt(fetch_id)
    await tab.cmd("Fetch.disable")
    return True


async def _seite(tab, p, titel: str, *, oeffnen: tuple, datei_feld: str, waehlen_danach: str, start: str, status: str, muster: str,
                 api: str, gross: Path, klein: Path) -> None:
    await tab.oeffnen(*oeffnen)
    await tab.warte_auf_ruhe()
    # 1. über 25 MB: keine Anfrage, Meldung mit Name und Größe
    await _datei_waehlen(tab, datei_feld, gross)
    if waehlen_danach:
        await tab.js(waehlen_danach)
    marke = len(tab.netz.verlauf)
    await tab.js(start)
    fertig = await tab.warten(f"/zu groß|Fehler|hochgeladen|Hochgeladen/i.test(document.querySelector({status!r}).textContent)", 30)
    await tab.warte_auf_ruhe()
    text = await tab.js(f"document.querySelector({status!r}).textContent")
    p.pruefe(f"{titel}: über 25 MB -- Meldung", [fertig, "„gross.pdf“ ist zu groß zum Hochladen (26,0 MB, höchstens 25 MB)." in (text or "")],
             [True, True])
    print(f"    Meldung: {text}", flush=True)
    p.pruefe(f"{titel}: über 25 MB -- keine Anfrage hinaus", len(tab.netz.suche(muster, "POST", ab=marke)), 0)
    await tab.bild(titel.lower().replace(" ", "_").replace("/", "") + "_zu_gross")
    # 2. kleine Datei, die Antwort ersetzt durch die 413 von nginx
    await _datei_waehlen(tab, datei_feld, klein)
    if waehlen_danach:
        await tab.js(waehlen_danach)
    marke = len(tab.netz.verlauf)
    p.pruefe(f"{titel}: 413 von nginx nachgestellt", await _nginx_413(tab, "*" + api, start), True)
    fertig = await tab.warten(f"/zu groß|Fehler|hochgeladen|Hochgeladen/i.test(document.querySelector({status!r}).textContent)", 30)
    await tab.warte_auf_ruhe()
    text = await tab.js(f"document.querySelector({status!r}).textContent")
    p.pruefe(f"{titel}: 413 von nginx -- Meldung", [fertig, "Zu groß zum Hochladen (höchstens 25 MB)." in (text or ""), "413" in (text or "")],
             [True, True, False])
    print(f"    Meldung: {text}", flush=True)
    p.pruefe(f"{titel}: 413 von nginx -- die Anfrage ging hinaus", [e["status"] for e in tab.netz.suche(muster, "POST", ab=marke)], [413])


async def pruefen(tab, seed, p):
    await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source=DIALOGE)
    gross = tab.shots.parent / "gross.pdf"
    with open(gross, "wb") as f:
        f.truncate(GROSS)
    klein = tab.shots.parent / "klein.pdf"
    klein.write_bytes(b"%PDF-1.4\n%%EOF\n")
    kid, pid, oid = seed["kunde"], seed["projekt"], seed["objekt"]

    await tab.anmelden(seed["buero"])
    await _seite(tab, p, "Kundenakte", oeffnen=(f"/customers/{kid}#dokumente", "typeof customer!=='undefined'&&!!customer"),
                 datei_feld="#docFiles", waehlen_danach="showSelectedDocs(); true", start="void uploadDocuments(); true",
                 status="#docUploadStatus", muster=rf"/api/customers/{kid}/documents$", api=f"/api/customers/{kid}/documents",
                 gross=gross, klein=klein)
    await _seite(tab, p, "Akte", oeffnen=(f"/projects/{pid}#dateien", "typeof projectId!=='undefined'&&document.readyState==='complete'"),
                 datei_feld="#files", waehlen_danach="showSelected(); true", start="void uploadFiles(); true",
                 status="#uploadStatus", muster=rf"/api/projects/{pid}/documents$", api=f"/api/projects/{pid}/documents",
                 gross=gross, klein=klein)
    await _seite(tab, p, "Objekt", oeffnen=(f"/properties/{oid}", "typeof propertyId!=='undefined'&&document.readyState==='complete'"),
                 datei_feld="#propertyDocFile", waehlen_danach="", start="void uploadPropertyDocument(); true",
                 status="#propertyDocUploadStatus", muster=rf"/api/properties/{oid}/documents$", api=f"/api/properties/{oid}/documents",
                 gross=gross, klein=klein)
    leer = await tab.js(f"Promise.all([fetch('/api/customers/{kid}/documents'),fetch('/api/projects/{pid}/documents'),"
                        f"fetch('/api/properties/{oid}/documents')].map(x=>x.then(r=>r.json()).then(d=>d.length)))")
    p.pruefe("nichts gespeichert (Kunde, Projekt, Objekt)", leer, [0, 0, 0])

    await tab.anmelden(seed["monteurin"])
    await tab.fenster(412, 915, mobil=True)
    await _seite(tab, p, "Mobil Objekt", oeffnen=(f"/mobil/objekt/{oid}", "document.readyState==='complete'&&!!document.getElementById('uploadForm')"),
                 datei_feld="#uploadFile", waehlen_danach="", start="document.getElementById('uploadForm').requestSubmit(); true",
                 status="#uploadStatus", muster=rf"/api/field-view/properties/{oid}/documents$",
                 api=f"/api/field-view/properties/{oid}/documents", gross=gross, klein=klein)
    await tab.cmd("Emulation.clearDeviceMetricsOverride")
    p.pruefe("kein alert()", await tab.js("window.__alerts"), [])
    p.pruefe("JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    sys.exit(klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr="10:00"))
