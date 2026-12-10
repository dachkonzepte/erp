"""Gemeinsames Werkzeug für die CDP-Klicktests unter scripts/klicktest_*.py (seit 1.8.11).

Ein Klicktest prüft eine Seite so, wie ein Nutzer sie sieht: ein headless Chrome lädt die echte
Seite aus einer laufenden ERP-Instanz, führt ihr JavaScript aus und liest das Ergebnis aus dem
DOM. Gesteuert wird Chrome über das Chrome DevTools Protocol (CDP), ohne Playwright oder npm;
es reichen die Projekt-venv (Paket `websockets` kommt mit uvicorn[standard]) und ein
installiertes Chrome.

AUFRUF (aus dem Projektordner, in der Projekt-venv):

    .venv\\Scripts\\python.exe scripts\\klicktest_<name>.py [Optionen]

    --app-port N        Port der ERP-Instanz (Vorgabe 0 = freien Port wählen; seit 1.9.85 bei einem fremden Server dort ein neuer)
    --cdp-port N        Port für das DevTools-Protokoll (Vorgabe 0 = Chrome wählt ihn selbst, seit 1.9.85)
    --arbeitsordner P   Ordner für Datenbank, Daten, Chrome-Profil, Logs und Screenshots
                        (Vorgabe: neuer Ordner unter %TEMP%\\erp-klicktests\\erp-klicktest-*). Muss leer sein
                        oder fehlen. Seit 1.9.185: ein Name ohne Pfad landet unter %TEMP%\\erp-klicktests
                        (ERP_KLICKTEST_ORDNER), ein Ordner direkt unter einem Laufwerk (C:\\kt_x) wird abgelehnt.
    --chrome P          Pfad zu chrome.exe (Vorgabe: $CHROME, sonst die üblichen
                        Installationsorte von Chrome und Edge)
    --offen-lassen      Instanz und Chrome nach den Prüfungen weiterlaufen lassen (z. B. um im
                        eigenen Browser nachzusehen); die PIDs stehen in <arbeitsordner>\\pids.txt
                        und werden über `taskkill /PID <pid> /T /F` beendet, nicht über den Namen
    --wanduhr HH:MM     Instanz so starten, als wäre es heute HH:MM (Europe/Berlin) -- Gegenprobe für
                        Prüfungen, die von der Tageszeit abhängen. Ein Skript mit fester Uhr
                        (klicktest_main(..., uhr="10:00")) bleibt bei seiner Uhr.
    --zeitlimit SEK     nach SEK Sekunden abbrechen: eigene Prozesse (Befüllen, Instanz, Chrome) über ihre PID
                        beenden, Rückgabecode 3. Ohne Angabe kein Limit -- außer in einer Gegenprobe.

GEGENPROBE (seit 1.8.108): steht der Marker GEGENPROBE irgendwo unter app/ (Regel 24, eine Gegenprobe läuft), bricht
jeder Klicktest nach höchstens 2 min ab (ZEITLIMIT_GEGENPROBE, --zeitlimit kann es nur verkürzen) -- ein ausgehebelter
Schutz lässt eine Seite sonst oft im Kreis laufen oder auf eine Antwort warten, die nie kommt (am 14.10.2026 hing so
eine Gegenprobe über /login?next=…). Rückgabecode 3, die letzte Zeile nennt Grund und Fundstelle des Markers.

GLEICHZEITIG (seit 1.8.108): `scripts/klicktest_alle.py --gleichzeitig 4` lässt mehrere Klicktests zugleich laufen.
Ein Klicktest, dessen Prüfung an einer Zeitspanne hängt (ein Fenster, in dem etwas NICHT geschehen darf, wie
`warten("false", 1.0, melden=False)`; ein Zeitlimit über `window.__dkZeitlimit`; gedrosseltes Netz), setzt auf
Modulebene `ALLEIN = "<Grund>"` -- er läuft dann allein, unter Last würde er schwächer oder rot.
`tests/test_v413_testlauf_parallel.py` verlangt das für jedes solche Skript.

FESTE UHR (seit 1.8.36): `klicktest_main(befuellen, pruefen, uhr="10:00")` lässt die Uhr der Instanz
(app.berlin_time._utc_now, beim Befüllen und im Server) heute ab 10:00 Europe/Berlin laufen, egal
wann der Test startet. Pflicht für jeden Klicktest, der als Monteur /mobil öffnet: ab
MobileSettings.shift_end_time (Vorgabe 19:00) meldet /api/field-view/today ab, eine 403-Prüfung
danach sähe abends 401. Gespeicherte Zeitstempel (datetime.utcnow()) und die Uhr des Browsers
laufen weiter mit der echten Zeit -- seit 1.8.111 lässt sich der Browser mitnehmen: befuellen() gibt
`k.uhr_versatz_ms()` in den Seed, pruefen() ruft vor dem ersten Laden `tab.browser_uhr(versatz)`;
die Uhr des Browsers läuft dann um denselben Versatz weiter (Date und Date.now()).

STEHENDE UHR (seit 1.8.126): `klicktest_main(..., uhr="2026-10-14 10:00")` -- die Uhr der Instanz steht an diesem Tag auf dieser
Uhrzeit (Befüllen und Server), `tab.browser_uhr_fest(seed["uhr_ms"])` mit `k.uhr_ms()` aus befuellen() hält auch den Browser an.
Für Bilder, die an jedem Tag gleich sein sollen (scripts/bildgrundlage.py); gespeicherte Zeitstempel (datetime.utcnow()) setzt das
Befüllen dort selbst fest. Seit 1.9.209 stellt `await tab.uhr_stellen(ms)` die stehende Uhr weiter, in Instanz und Browser -- für zwei
Schritte, die nicht in dieselbe Sekunde fallen dürfen (berlin_now() ist sekundengenau), statt auf die echte Uhr zu warten.

Rückgabecode: 0 = alle Prüfungen wie erwartet, 1 = mindestens eine Abweichung,
2 = Instanz oder Chrome ließ sich nicht starten, 3 = Zeitlimit (--zeitlimit oder Gegenprobe).

CHROME ANTWORTET NICHT (seit 1.11.48): bleibt ein Befehl an Chrome 60 s ohne Antwort (CMD_SEKUNDEN, ab dem Senden), endet der Klicktest
sofort mit der Zeile „XX  Chrome antwortet nicht: <Befehl> ohne Antwort nach 60 s (Ausdruck: …), Seite …“ und dem Netzprotokoll darunter,
Rückgabecode 1 -- statt bis zum Zeitlimit von klicktest_alle.py (15 min) zu hängen. klicktest_alle.py wiederholt einen solchen Lauf nicht.

WAS PASSIERT:

1. Der Arbeitsordner bekommt eine Wegwerf-SQLite (`erp.db`), einen eigenen `ERP_DATA_DIR`, einen
   zufälligen `ERP_SECRET_KEY` und die Markierung `.klicktest`. Nie die echte Datenbank
   (Regel 16): Das Befüllen bricht ab, wenn `DATABASE_URL` nicht in einen so markierten Ordner
   zeigt.
2. Das Klicktest-Skript wird in dieser Umgebung noch einmal mit `--nur-befuellen` aufgerufen.
   Das legt über `app.main` alle Tabellen an (`create_all()`, ERP_ENV=development), ruft die
   `befuellen(db, k)`-Funktion des Skripts auf und schreibt deren Ergebnis nach `seed.json`.
3. uvicorn startet auf `--app-port`, Chrome headless mit eigenem `--user-data-dir` im
   Arbeitsordner auf `--cdp-port`. Seit 1.9.85 erst bereit, wenn sich beide als die eigenen
   ausweisen (ERP: Kennung an /health; Chrome: DevToolsActivePort im eigenen Profil).
4. Die `pruefen(tab, seed, p)`-Funktion des Skripts läuft. Screenshots landen unter
   `<arbeitsordner>\\shots`, Server-Logs unter `server.out.log`/`server.err.log`.
5. Chrome und uvicorn werden über ihre eigene PID beendet (Regel 12: nie über den
   Prozessnamen, Tobias arbeitet parallel im eigenen Chrome).

EIN NEUES KLICKTEST-SKRIPT schreibt zwei Funktionen und übergibt sie `klicktest_main()`,
Vorlage: `scripts/klicktest_dashboard_monatswechsel.py` (kurz, festgehaltene Browser-Uhr) oder
`scripts/klicktest_zeitbuchungen_liste.py` (mehrere Seiten und Rollen):

    def befuellen(db, k):                 # läuft in der isolierten Umgebung
        from app.models import ...        # app erst hier importieren
        ...
        return {"cookies": {"buero": k.cookies(user)}, ...}   # landet als seed im Test

    async def pruefen(tab, seed, p):
        await tab.anmelden(seed["cookies"]["buero"])
        await tab.oeffnen("/pfad", "document.querySelector('#fertig')")
        p.pruefe("Bezeichnung", await tab.js("..."), "erwartet")
        p.pruefe("JS-Fehler", tab.fehler, [])

Zwei Fallen aus früheren Runden, hier bereits abgefangen: `Runtime.evaluate` liefert bei einem
JS-Fehler ohne Prüfung von `exceptionDetails` ein leeres Ergebnis statt eines Fehlers
(`Tab.js()` sammelt ihn in `tab.fehler`); und Seiten laden ihre Daten per fetch() nach, erst
eine Bereitschaftsbedingung (`Tab.oeffnen(pfad, bedingung)`) sagt, wann geprüft werden darf.

Eine dritte (seit 1.8.94): nach einer Aktion, die speichert und neu lädt, belegen weder ein Statustext (oft vor dem
Neuladen gesetzt) noch eine feste Pause, dass die Anzeige neu ist. Dafür
`await tab.warte_auf_neu_geladene_liste("…click()", "#liste")` -- wartet, bis keine Anfrage der Seite mehr läuft und die
Liste neu gezeichnet ist; ohne Aktion direkt nach `oeffnen()`, bevor geprüft wird, dass etwas NICHT erscheint.

ANTWORT ZURÜCKHALTEN (seit 1.8.95): `await tab.zurueckhalten(r"/api/task-columns$", "GET")` hält die nächste passende Antwort
zurück (der Server hat sie schon bearbeitet, die Seite bekommt sie erst bei `await tab.freigeben()`), mit `art="anfrage"` geht
die Anfrage erst dann hinaus. `warte_bis_gehalten()`, `gehalten()`, `warte_auf_ruhe()` (Ruhe außer den zurückgehaltenen) --
für Prüfungen, dass eine spät ankommende, ältere Antwort nichts überschreibt (Baustein _speichern.html); Vorlage
`scripts/klicktest_veraltete_antworten.py`.

NETZWERKPROTOKOLL (seit 1.8.97): jeder Tab zeichnet die Network-Ereignisse des Browsers je Anfrage auf (`tab.netz`, Klasse
Netzprotokoll): Adresse, Methode, Art, Start, gesendet (der Browser meldet requestWillBeSentExtraInfo: die Kopfzeilen gehen auf die
Leitung), Antwort-Kopf, fertig oder fehlgeschlagen (errorText). Scheitert etwas -- eine Prüfung (Pruefungen.pruefe), eine Seite wird
nicht bereit (oeffnen), ein Warte-Helfer bricht ab (warte_auf_neu_geladene_liste, warte_bis_gehalten, warte_auf_ruhe,
warte_bis_im_netz_angehalten, warten nach Ablauf der Zeit), der Lauf endet nicht wie erwartet --, druckt das Werkzeug die offenen
Anfragen, je eine Zeile:

        GET /api/customers/3/documents [Fetch]  seit 10:31:02.417 (12,3 s)  gesendet: nein  Antwort-Kopf: nein

dazu die fehlgeschlagenen mit errorText, die beim letzten Wechsel des Dokuments offen gebliebenen und den Anfragenzähler der Seite
(ANFRAGEN_ZAEHLER), wenn er von den offenen Fetch/XHR abweicht. Eine unveränderte Meldung kommt nur einmal. Die Ereignisse kommen
nur an, solange Tab.cmd() liest -- vor dem Drucken liest das Werkzeug deshalb nach (nicht in pruefe(), das synchron ist: dort steht
der Stand des letzten Lesens, meist der Prüfung selbst). Eine gewollte Pause ohne Meldung: `warten("false", 0.8, melden=False)`.
Im Klicktest selbst: `await tab.nachlesen()`, dann `tab.netz.suche(r"/api/auth/logout$", "POST")` -- die Einträge (dict) mit
gesendet()/antwort_kopf(), "fertig", "fehler", "ts_start"/"ts_antwort" (Zeitstempel des Browsers, vergleichbar).

IM NETZ ANHALTEN (seit 1.8.97): `await tab.im_netz_anhalten("*/api/auth/logout")` hält passende Anfragen an, BEVOR sie gesendet
werden (CDP Fetch, Stufe Request) -- der Server hat sie noch nicht, anders als bei zurueckhalten(); das Netzwerkprotokoll zeigt sie
offen, nicht gesendet, "im Netz angehalten". `warte_bis_im_netz_angehalten()`, `im_netz_fortsetzen()`. Vorlage
`scripts/klicktest_anmelden.py`.

VERBINDUNGSPROTOKOLL (seit 1.8.115): uvicorn läuft mit --log-level trace und schreibt je Instanz `verbindungen.log` in den
Arbeitsordner -- jede Verbindung (made/lost) und jede ASGI-Nachricht (Start, Antwort-Kopf, Körper ohne Inhalt, Abbruch, Ende), mit
Zeitstempel. Das Netzprotokoll gleicht jede gemeldete Anfrage damit ab und schreibt eine Zeile dazu:

          Server: [41] angekommen +0,0 s, Antwort-Kopf 200 +0,2 s, fertig +0,2 s

oder "Server: nicht angekommen", "noch ohne Antwort-Kopf", "Browser hat abgebrochen", "Verbindung beendet". So sagt ein Bericht, ob
eine hängende Anfrage den Server je erreicht hat, und wo sie steht. Am Ende eines nicht erfolgreichen Laufs nennt das Werkzeug den Pfad.

AUSGANG (seit 1.8.115): eine Anfrage, die einmal als offen gemeldet wurde, bekommt ihren Ausgang nachgetragen, sobald der Browser ihn
meldet -- "fertig, Status 200 nach 61,2 s" oder "fehlgeschlagen: net::ERR_ABORTED (abgebrochen) nach 3,1 s" (Network.loadingFailed) --
in der nächsten Meldung und am Ende jedes Laufs (auch eines erfolgreichen); eine bis zum Ende offene heißt dort "noch offen".
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import http.client
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARKER = ".klicktest"
# Seit 1.9.185 (L1a-Korrekturen, Punkt 6, Vorgabe Tobias): alle Ordner der Klicktests unter einem eigenen Ordner, den man als Ganzes oder je Lauf
# wieder löschen kann -- nie direkt unter einem Laufwerk (bis 1.9.184 lagen Läufe unter C:\kt_…, Löschen direkt unter C:\ lehnt die
# Sicherheitsprüfung ab). Kurz genug für die Ablage einer Instanz (MAX_PATH 260, Fallstrick „--ausgabe im Scratchpad“). ERP_KLICKTEST_ORDNER
# ändert ihn.
KLICKTEST_ORDNER = Path(os.environ.get("ERP_KLICKTEST_ORDNER") or Path(tempfile.gettempdir()) / "erp-klicktests")


def klicktest_ordner(pfad: Path | None, praefix: str) -> Path:
    """Der Ordner eines Laufs (seit 1.9.185): ohne Angabe ein neuer unter KLICKTEST_ORDNER, ein Name ohne Pfad dort, sonst der Pfad selbst --
    aber nie direkt unter einem Laufwerk."""
    if pfad is None:
        KLICKTEST_ORDNER.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=praefix, dir=KLICKTEST_ORDNER)).resolve()
    if not pfad.is_absolute() and len(pfad.parts) == 1:
        return (KLICKTEST_ORDNER / pfad).resolve()
    voll = pfad.resolve()
    if voll.parent == Path(voll.anchor):
        raise SystemExit(f"{voll} liegt direkt unter {voll.anchor} -- ein Ordner dort lässt sich nicht wieder löschen. Einen Namen ohne Pfad "
                         f"angeben (landet unter {KLICKTEST_ORDNER}) oder einen Unterordner.")
    return voll
GEGENPROBE_MARKER = "GEGENPROBE"  # Regel 24, wie tests/test_v357_gegenprobe_marker.py
ZEITLIMIT_GEGENPROBE = 120  # Sekunden, seit 1.8.108
CODE_ZEITLIMIT = 3
# Seit 1.11.48 (Vorgabe des Betriebs vom 28.11.2026): höchstens so lange wartet Tab.cmd() auf die Antwort von Chrome auf einen Befehl -- gezählt ab dem
# Senden, Ereignisse dazwischen verlängern nicht. Bis dahin wartete es ohne Grenze: im Endlauf auf dc8dfadb (27.11.2026) hing klicktest_kontakt_vermerken
# 15 min bis zum Zeitlimit von klicktest_alle.py, weil Chrome auf einen Befehl nicht mehr antwortete. Kein Befehl der Klicktests braucht so lange (das
# Warten auf einen Zustand -- warten(), oeffnen() -- besteht aus vielen kurzen Befehlen).
CMD_SEKUNDEN = 60
CHROME_STUMM = "Chrome antwortet nicht"  # Anfang der Meldung (klicktest_alle.py wiederholt einen solchen Lauf nicht)


class ChromeAntwortetNicht(Exception):
    """Seit 1.11.48: ein Befehl an Chrome blieb CMD_SEKUNDEN ohne Antwort. Danach geht kein Befehl dieses Tabs mehr hinaus (jeder weitere endet sofort
    mit derselben Meldung), der Klicktest endet mit Rückgabecode 1. Bewusst keine Unterklasse von RuntimeError: warten() und oeffnen() fangen
    RuntimeError (Navigation noch nicht fertig) und warteten sonst weiter."""
CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Befüllen: läuft im Kindprozess mit der isolierten Umgebung
# ---------------------------------------------------------------------------

def besetzung_wie_migration(db) -> None:
    """Seit 1.9.233 (Stufe 6, R3a, Punkt 2): Einsätze, die Testdaten direkt anlegen (wie ein Bestand von vor 1.9.233: Kolonnen-Zuweisung mit
    Schnappschuss, Einzelzuweisung an der AV), bekommen die Besetzung, die die Migration e4b1c9d27a35 ihnen gäbe -- erst die Personen des
    Schnappschusses, dann die Einzelzuweisungen der AV, jede einmal. Seit 1.9.234 ebenso die Geräte des Schnappschusses für alle Tage (Migration
    f2c8d4a61e93). Nur Einsätze ohne Besetzung; flusht, committet nicht. Dieselbe Regel wie tests/besetzung.py::wie_migration()."""
    from sqlalchemy import select

    from app.models import (PlanningSlot, PlanningSlotEmployee, PlanningSlotResource, WorkPreparationEmployee, WorkPreparationTeamEmployee,
                            WorkPreparationTeamResource)
    db.flush()
    for slot in db.scalars(select(PlanningSlot)).all():
        if db.scalar(select(PlanningSlotEmployee.id).where(PlanningSlotEmployee.slot_id == slot.id).limit(1)) is not None:
            continue
        ids = []
        if slot.team_assignment_id is not None:
            ids += list(db.scalars(select(WorkPreparationTeamEmployee.employee_id)
                                   .where(WorkPreparationTeamEmployee.assignment_id == slot.team_assignment_id).order_by(WorkPreparationTeamEmployee.id)))
        ids += list(db.scalars(select(WorkPreparationEmployee.employee_id)
                               .where(WorkPreparationEmployee.preparation_id == slot.preparation_id).order_by(WorkPreparationEmployee.id)))
        gesehen = []
        for eid in ids:
            if eid not in gesehen:
                gesehen.append(eid)
                db.add(PlanningSlotEmployee(slot_id=slot.id, employee_id=eid))
        if slot.team_assignment_id is not None and db.scalar(select(PlanningSlotResource.id).where(PlanningSlotResource.slot_id == slot.id).limit(1)) is None:
            geraete = []
            for rid in db.scalars(select(WorkPreparationTeamResource.resource_id)
                                  .where(WorkPreparationTeamResource.assignment_id == slot.team_assignment_id).order_by(WorkPreparationTeamResource.id)):
                if rid is not None and rid not in geraete:
                    geraete.append(rid)
                    db.add(PlanningSlotResource(slot_id=slot.id, resource_id=rid))
    db.flush()


class Werkzeug:
    """Wird an befuellen(db, k) übergeben."""

    def __init__(self, db=None):
        self.db = db

    def cookies(self, user) -> dict:
        """Anmelde-Cookie für einen gespeicherten AppUser, ohne Login über die Oberfläche: seit 1.8.98 eine Sitzung auf dem Server
        (app/sitzungen.py), mit bestätigtem zweitem Faktor, damit auch ein Admin ohne zweiten Faktor durchkommt. Jeder Aufruf ist
        eine eigene Sitzung (wie zwei Geräte)."""
        from app import sitzungen
        from app.auth import COOKIE_NAME
        self.db.flush()
        return {COOKIE_NAME: sitzungen.neue_sitzung(self.db, user, zweiter_faktor=True)}

    def passwort(self, text: str = "x-Passwort-123") -> str:
        from app.auth import hash_password
        return hash_password(text)

    def uhr_versatz_ms(self) -> int:
        """Seit 1.8.111: um wie viele Millisekunden die Uhr der Instanz (FESTE UHR) der echten vorausgeht -- für
        Tab.browser_uhr(), damit der Browser dieselbe Zeit sieht. Ohne feste Uhr 0."""
        from app import berlin_time
        return int(round((berlin_time._utc_now().timestamp() - time.time()) * 1000))

    def uhr_ms(self) -> int:
        """Seit 1.8.126: der Zeitpunkt der Uhr der Instanz in Millisekunden seit 1970 (UTC) -- mit einer stehenden Uhr
        (klicktest_main(..., uhr="JJJJ-MM-TT HH:MM")) für Tab.browser_uhr_fest()."""
        from app import berlin_time
        return int(round(berlin_time._utc_now().timestamp() * 1000))


def _befuellen_im_kindprozess(befuellen, ziel: Path) -> None:
    url = os.environ.get("DATABASE_URL", "")
    db_file = Path(url.removeprefix("sqlite:///")) if url.startswith("sqlite:///") else None
    if db_file is None or not (db_file.parent / MARKER).exists():
        raise SystemExit(f"Abbruch (Regel 16): DATABASE_URL zeigt nicht in einen Klicktest-Arbeitsordner: {url!r}")
    sys.path.insert(0, str(ROOT))
    _uhr_einsetzen()
    import app.main  # noqa: F401 -- create_all() auf der Wegwerf-Datenbank
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        seed = befuellen(db, Werkzeug(db))
        db.commit()
    finally:
        db.close()
    ziel.write_text(json.dumps(seed, default=str, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------------------
# CDP
# ---------------------------------------------------------------------------

# Seit 1.8.94: zählt die Anfragen der Seite (fetch und XMLHttpRequest) für Tab.warte_auf_neu_geladene_liste() -- in jedes neu
# geladene Dokument eingesetzt (_lauf()). ruhigSeit: Zeitpunkt (performance.now()), an dem zuletzt eine Anfrage fertig wurde.
ANFRAGEN_ZAEHLER = """(()=>{if(window.__dkAnfragen)return;
const z=window.__dkAnfragen={gestartet:0,offen:0,ruhigSeit:performance.now()};
const fertig=()=>{z.offen--;z.ruhigSeit=performance.now()};
const f=window.fetch;
window.fetch=function(...a){z.gestartet++;z.offen++;let p;try{p=f.apply(this,a)}catch(e){fertig();throw e}p.then(fertig,fertig);return p};
const s=XMLHttpRequest.prototype.send;
XMLHttpRequest.prototype.send=function(...a){z.gestartet++;z.offen++;this.addEventListener('loadend',fertig,{once:true});return s.apply(this,a)};
})()"""


# Seit 1.8.95: hält gezielt eine Antwort (oder eine Anfrage) der Seite zurück -- für Klicktests, die zeigen, dass eine spät
# ankommende, ältere Antwort nichts überschreibt (_speichern.html). In jedes Dokument VOR dem Anfragenzähler eingesetzt (_lauf()),
# damit der Zähler eine zurückgehaltene Antwort als unterwegs zählt. Regel: {muster (RegExp-Quelltext auf die URL), methode,
# anzahl, art}; art "antwort": die Anfrage geht sofort hinaus, der Server bearbeitet sie, die Seite bekommt die Antwort erst bei
# freigeben(); art "anfrage": die Anfrage geht erst bei freigeben() hinaus. gehalten: je Fall {url, methode, art, beantwortet}.
# Seit 1.8.111: versetzte, weiterlaufende Uhr des Browsers (Tab.browser_uhr()) -- new Date() ohne Argument und Date.now() um %d ms.
# Seit 1.9.242 (Nachtrag) gilt das zuletzt eingesetzte Skript: jeder Tab bekommt beim Anlegen den Versatz in ganzen Tagen
# (_browser_tage()), ein Klicktest mit Tab.browser_uhr(k.uhr_versatz_ms()) setzt danach den vollen Versatz -- bis dahin gewann das erste.
BROWSER_UHR = """(()=>{const V=%d;if(window.__dkUhrVersatz!==undefined){window.__dkUhrVersatz=V;return}window.__dkUhrVersatz=V;const Echt=Date;
globalThis.Date=class extends Echt{constructor(...a){super(...(a.length?a:[Echt.now()+window.__dkUhrVersatz]))}static now(){return Echt.now()+window.__dkUhrVersatz}};})();"""
# Seit 1.8.126: stehende Uhr des Browsers (Tab.browser_uhr_fest()) -- new Date() ohne Argument und Date.now() immer derselbe Zeitpunkt.
# Seit 1.9.209 aus window.__dkUhrFest gelesen: Tab.uhr_stellen() stellt sie im geladenen Dokument weiter.
BROWSER_UHR_FEST = """(()=>{if(window.__dkUhrFest!==undefined)return;const T=%d;window.__dkUhrFest=T;const Echt=Date;
globalThis.Date=class extends Echt{constructor(...a){super(...(a.length?a:[window.__dkUhrFest]))}static now(){return window.__dkUhrFest}};})();"""

ANTWORT_RUECKHALT = """(()=>{if(window.__dkRueckhalt)return;
const R=window.__dkRueckhalt={regeln:[],gehalten:[],freigegeben:0};
const f=window.fetch;
window.fetch=function(input,init){
  const url=typeof input==='string'?input:((input&&input.url)||String(input));
  const methode=String((init&&init.method)||(input&&input.method)||'GET').toUpperCase();
  const r=R.regeln.find(x=>x.anzahl>0&&new RegExp(x.muster).test(url)&&(!x.methode||x.methode===methode));
  if(!r)return f.apply(this,arguments);
  r.anzahl--;
  const self=this,args=arguments,fall={url,methode,art:r.art,beantwortet:false};
  return new Promise((ok,fehler)=>{
    if(r.art==='anfrage'){fall.los=()=>{const p=f.apply(self,args);p.then(()=>{fall.beantwortet=true},()=>{fall.beantwortet=true});p.then(ok,fehler)}}
    else{const p=f.apply(self,args);p.then(()=>{fall.beantwortet=true},()=>{fall.beantwortet=true});fall.los=()=>p.then(ok,fehler)}
    R.gehalten.push(fall);
  });
};
R.freigeben=()=>{const fall=R.gehalten.shift();if(!fall)return false;R.freigegeben++;fall.los();return true};
R.stand=()=>R.gehalten.map(x=>({url:x.url,methode:x.methode,art:x.art,beantwortet:x.beantwortet}));
})()"""


def neu_geladen_bedingung(vorher: int | None, mit_liste: bool, ruhe: float) -> str:
    """JS-Bedingung für Tab.warte_auf_neu_geladene_liste() (seit 1.8.94): seit dem Stand vorher (None: ohne Aktion) mindestens
    eine Anfrage gestartet, keine mehr unterwegs, seit ruhe Sekunden keine fertig geworden; mit_liste: keins der vorher
    gemerkten Listenelemente hängt noch im Dokument. tests/test_v397_klicktest_helfer.py führt sie in node aus."""
    teile = ["!!z"]
    if vorher is not None:
        teile.append(f"z.gestartet>{int(vorher)}")
    teile += ["z.offen===0", f"performance.now()-z.ruhigSeit>={int(ruhe * 1000)}"]
    if mit_liste:
        teile.append("(window.__dkAlteListe||[]).every(n=>!n.isConnected)")
    return "(()=>{const z=window.__dkAnfragen;return " + "&&".join(teile) + "})()"


# ---------------------------------------------------------------------------
# Netzwerkprotokoll (seit 1.8.97)
# ---------------------------------------------------------------------------

NETZ_EREIGNISSE = frozenset({
    "Network.requestWillBeSent", "Network.requestWillBeSentExtraInfo", "Network.responseReceived",
    "Network.responseReceivedExtraInfo", "Network.requestServedFromCache", "Network.loadingFinished", "Network.loadingFailed",
    "Fetch.requestPaused", "Page.frameNavigated",
})
NETZ_ZEILEN = 8  # höchstens so viele Anfragen je Abschnitt eines Berichts, der Rest als "… und N weitere"

# Stand des Anfragenzählers der Seite (ANFRAGEN_ZAEHLER) samt zurückgehaltener Antworten (ANTWORT_RUECKHALT), für den Bericht.
SEITE_STAND = ("(()=>{const z=window.__dkAnfragen,R=window.__dkRueckhalt;"
               "return z?{offen:z.offen,gestartet:z.gestartet,gehalten:R?R.gehalten.length:0}:null})()")


def _uhrzeit(wall: float | None) -> str:
    if wall is None:
        return "?"
    return time.strftime("%H:%M:%S", time.localtime(wall)) + f".{int(round((wall % 1) * 1000)) % 1000:03d}"


def _sekunden(wert: float) -> str:
    return f"{max(wert, 0):.1f}".replace(".", ",") + " s"


def _beendet(e: dict) -> bool:
    return e["fertig"] or e["fehler"] is not None


def gesendet(e: dict) -> bool:
    """Ob die Anfrage (in ihrem letzten Schritt, nach einer Weiterleitung der neue) auf die Leitung gegangen ist: der Browser hat
    requestWillBeSentExtraInfo gemeldet oder einen Antwort-Kopf. Aus dem Cache: nein."""
    if e["cache"]:
        return False
    schritte = max(e["schritte"], 1)
    return e["gesendet_n"] >= schritte or e["kopf_n"] >= schritte or e["antwort"]


def antwort_kopf(e: dict) -> bool:
    return e["antwort"] or e["kopf_n"] >= max(e["schritte"], 1)


class Netzprotokoll:
    """Seit 1.8.97: die Network-Ereignisse eines Tabs je Anfrage (requestId). Tab.cmd() reicht jedes Ereignis aus NETZ_EREIGNISSE an
    ereignis() weiter -- ein Ereignis kommt also nur an, solange cmd() liest.

    Gesendet (Festlegung 1.8.97): für die Anfrage kam requestWillBeSentExtraInfo (oder schon ein Antwort-Kopf). Chrome meldet es
    aus dem Netzwerkdienst mit den Kopfzeilen, wie sie auf die Leitung gehen (ohne es zeigen die DevTools "Provisional headers"),
    je Schritt einer Weiterleitung einmal, in beliebiger Reihenfolge zu requestWillBeSent. requestWillBeSent allein heißt nur "die
    Seite will senden": es kommt auch für eine Anfrage, die auf eine freie Verbindung wartet (höchstens sechs je Server), die im
    Netz angehalten ist (Tab.im_netz_anhalten()) oder die der Browser vor dem Senden abbricht. Aus dem Cache bedient: nicht gesendet.

    Wechselt das Hauptdokument (Page.frameNavigated ohne parentId, neuer loaderId), gehören die offenen und fehlgeschlagenen
    Anfragen des alten Dokuments bis zum nächsten Wechsel zu "beim Wechsel offen" bzw. "fehlgeschlagen" -- ein Browser meldet für
    eine Anfrage, die mit ihrem Dokument verschwindet, nicht immer ein Ende. Danach erscheinen sie nicht mehr; verlauf behält alles."""

    def __init__(self, basis: str = "", verbindungen: Path | None = None):
        self.basis = basis.rstrip("/")
        self.verbindungen = verbindungen  # seit 1.8.115: Verbindungsprotokoll des Servers (uvicorn trace), siehe server_stand()
        self._spur: tuple | None = None  # (Dateigröße, Aufgaben, verlorene Verbindungen) des letzten Lesens
        self.verlauf: list[dict] = []           # jede Anfrage, in der Reihenfolge ihres ersten Ereignisses
        self._nach_id: dict[str, dict] = {}
        self._aktuell: dict[str, dict] = {}     # Anfragen des aktuellen Hauptdokuments
        self._alt: list[dict] = []              # beim letzten Wechsel offene oder fehlgeschlagene des alten Dokuments
        self.dokument: str | None = None        # loaderId des Hauptdokuments
        self.wechsel: dict | None = None        # letzter Wechsel: {"url", "zeit"}
        self.angehalten: dict[str, str] = {}    # Fetch-requestId -> requestId der im Netz angehaltenen Anfragen
        self._gemeldet: tuple | None = None

    def _eintrag(self, rid: str, jetzt: float) -> dict:
        e = self._nach_id.get(rid)
        if e is None:
            e = {"id": rid, "url": None, "methode": None, "art": None, "loader": None, "start": None, "ts_start": None,
                 "erstes": jetzt, "schritte": 0, "gesendet_n": 0, "gesendet_um": None, "kopf_n": 0, "antwort": False,
                 "status": None, "ts_antwort": None, "cache": False, "fertig": False, "fehler": None, "abgebrochen": False,
                 "ts_ende": None, "angehalten": False, "gemeldet_offen": False, "ausgang_gemeldet": False,
                 # seit 1.11.86: die Kopfzeilen, wie sie auf die Leitung gingen bzw. kamen (ExtraInfo, je Schritt der letzte)
                 "kopf_gesendet": None, "kopf_erhalten": None}
            self._nach_id[rid] = e
            self._aktuell[rid] = e
            self.verlauf.append(e)
        return e

    def ereignis(self, methode: str, params: dict, jetzt: float | None = None) -> None:
        jetzt = time.time() if jetzt is None else jetzt
        if methode == "Page.frameNavigated":
            self._dokumentwechsel(params.get("frame") or {}, jetzt)
            return
        if methode == "Fetch.requestPaused":
            rid = params.get("networkId") or params["requestId"]
            e = self._eintrag(rid, jetzt)
            anfrage = params.get("request") or {}
            e["url"] = e["url"] or anfrage.get("url")
            e["methode"] = e["methode"] or anfrage.get("method")
            e["start"] = e["start"] or jetzt
            e["angehalten"] = True
            self.angehalten[params["requestId"]] = rid
            return
        rid = params.get("requestId")
        if rid is None:
            return
        e = self._eintrag(rid, jetzt)
        if methode == "Network.requestWillBeSent":
            anfrage = params.get("request") or {}
            e["schritte"] += 1
            e["url"], e["methode"] = anfrage.get("url"), anfrage.get("method")
            e["art"] = params.get("type") or e["art"]
            e["loader"] = params.get("loaderId") or e["loader"]
            if e["start"] is None or e["ts_start"] is None:
                e["start"] = params.get("wallTime") or e["start"] or jetzt
                e["ts_start"] = params.get("timestamp")
            if self.dokument is not None and e["loader"] == self.dokument and rid not in self._aktuell:
                self._aktuell[rid] = e
        elif methode == "Network.requestWillBeSentExtraInfo":
            e["gesendet_n"] += 1
            e["gesendet_um"] = jetzt
            e["kopf_gesendet"] = {k.lower(): v for k, v in (params.get("headers") or {}).items()}
        elif methode == "Network.responseReceivedExtraInfo":
            e["kopf_n"] += 1
            e["status"] = e["status"] or params.get("statusCode")
            e["kopf_erhalten"] = {k.lower(): v for k, v in (params.get("headers") or {}).items()}
        elif methode == "Network.responseReceived":
            antwort = params.get("response") or {}
            e["antwort"] = True
            e["status"] = antwort.get("status", e["status"])
            e["ts_antwort"] = params.get("timestamp")
            if antwort.get("fromDiskCache") or antwort.get("fromPrefetchCache") or antwort.get("fromServiceWorker"):
                e["cache"] = True
        elif methode == "Network.requestServedFromCache":
            e["cache"] = True
        elif methode == "Network.loadingFinished":
            e["fertig"], e["ts_ende"] = True, params.get("timestamp")
        elif methode == "Network.loadingFailed":
            e["fehler"] = params.get("errorText") or params.get("blockedReason") or "?"
            e["abgebrochen"] = bool(params.get("canceled"))
            e["ts_ende"] = params.get("timestamp")
        if _beendet(e) and e["angehalten"]:
            self.fortgesetzt(next((f for f, r in self.angehalten.items() if r == rid), None), rid)

    def _dokumentwechsel(self, rahmen: dict, jetzt: float) -> None:
        neu = rahmen.get("loaderId")
        if rahmen.get("parentId") or not neu or neu == self.dokument:
            return
        bleibt, alt = {}, []
        for rid, e in self._aktuell.items():
            if e["loader"] == neu:
                bleibt[rid] = e
            elif e["url"] is not None and (not _beendet(e) or e["fehler"] is not None):
                alt.append(e)
        self.dokument, self._aktuell, self._alt = neu, bleibt, alt
        self.wechsel = {"url": rahmen.get("url"), "zeit": jetzt}

    def fortgesetzt(self, fetch_id: str | None, rid: str | None = None) -> None:
        """Eine im Netz angehaltene Anfrage geht weiter (oder ist beendet)."""
        rid = self.angehalten.pop(fetch_id, None) if fetch_id is not None else rid
        if rid is not None and rid in self._nach_id:
            self._nach_id[rid]["angehalten"] = False

    # -- Abfragen -------------------------------------------------------------

    def suche(self, muster: str, methode: str | None = None, *, ab: int = 0) -> list[dict]:
        """Einträge aus dem Verlauf (ab Index ab, z. B. len(netz.verlauf) vor einer Aktion), deren URL auf den regulären Ausdruck
        muster passt und deren Methode methode ist (None: jede)."""
        return [e for e in self.verlauf[ab:] if e["url"] and re.search(muster, e["url"])
                and (methode is None or e["methode"] == methode.upper())]

    def offen(self) -> list[dict]:
        return [e for e in self._aktuell.values() if e["url"] is not None and not _beendet(e)]

    def beim_wechsel_offen(self) -> list[dict]:
        return [e for e in self._alt if not _beendet(e)]

    def fehlgeschlagen(self) -> list[dict]:
        return [e for e in (*self._aktuell.values(), *self._alt) if e["fehler"] is not None]

    def ausgaenge(self) -> list[dict]:
        """Seit 1.8.115: zuvor als offen gemeldete Anfragen, deren Ausgang der Browser inzwischen gemeldet hat (fertig oder
        loadingFailed) und der noch nicht berichtet ist."""
        return [e for e in self.verlauf if e["gemeldet_offen"] and _beendet(e) and not e["ausgang_gemeldet"]]

    def noch_offen_gemeldet(self) -> list[dict]:
        """Seit 1.8.115: als offen gemeldet und bis jetzt ohne Ausgang."""
        return [e for e in self.verlauf if e["gemeldet_offen"] and not _beendet(e)]

    # -- Bericht --------------------------------------------------------------

    def _adresse(self, url: str | None) -> str:
        if not url:
            return "?"
        if self.basis and url.startswith(self.basis + "/"):
            url = url[len(self.basis):]
        return url if len(url) <= 90 else url[:89] + "…"

    def _was(self, e: dict) -> str:
        return f"{e['methode'] or '?'} {self._adresse(e['url'])}" + (f" [{e['art']}]" if e["art"] else "")

    def _zeile(self, e: dict, jetzt: float, fehlgeschlagen: bool) -> str:
        if fehlgeschlagen:
            wann = f"{_uhrzeit(e['start'])}  {e['fehler']}" + (" (abgebrochen)" if e["abgebrochen"] else "")
        else:
            wann = f"seit {_uhrzeit(e['start'])} ({_sekunden(jetzt - (e['start'] or jetzt))})"
        zeile = (f"      {self._was(e)}  {wann}  gesendet: {'ja' if gesendet(e) else ('nein (Cache)' if e['cache'] else 'nein')}"
                 f"  Antwort-Kopf: {'ja' if antwort_kopf(e) else 'nein'}")
        return zeile + ("  im Netz angehalten" if e["angehalten"] else "")

    def _dauer(self, e: dict, jetzt: float) -> float:
        if e["ts_start"] is not None and e["ts_ende"] is not None:
            return e["ts_ende"] - e["ts_start"]
        return jetzt - (e["start"] or jetzt)

    def _ausgang_zeile(self, e: dict, jetzt: float) -> str:
        """Seit 1.8.115: der Ausgang einer zuvor als offen gemeldeten Anfrage."""
        if not _beendet(e):
            wie = "noch offen"
        elif e["fehler"] is not None:
            wie = f"fehlgeschlagen: {e['fehler']}" + (" (abgebrochen)" if e["abgebrochen"] else "")
        else:
            wie = "fertig" + (f", Status {e['status']}" if e["status"] else "")
        return f"      {self._was(e)}  seit {_uhrzeit(e['start'])}  -> {wie} nach {_sekunden(self._dauer(e, jetzt))}"

    def _liste(self, eintraege: list[dict], jetzt: float, fehlgeschlagen: bool = False, *, ausgang: bool = False) -> list[str]:
        zeilen = []
        for e in eintraege[:NETZ_ZEILEN]:
            zeilen.append(self._ausgang_zeile(e, jetzt) if ausgang else self._zeile(e, jetzt, fehlgeschlagen))
            stand = self.server_stand(e)
            if stand:
                zeilen.append(f"          {stand}")
        if len(eintraege) > NETZ_ZEILEN:
            zeilen.append(f"      … und {len(eintraege) - NETZ_ZEILEN} weitere")
        return zeilen

    # -- Verbindungsprotokoll des Servers (seit 1.8.115) ----------------------------------------------------------------

    def server_stand(self, e: dict) -> str | None:
        """Wo die Anfrage auf dem Server steht, laut Verbindungsprotokoll (uvicorn trace, verbindungen.log): die erste ASGI-Aufgabe mit
        derselben Methode und demselben Pfad, die frühestens 0,25 s vor dem Start im Browser begann (dieselbe Uhr; der Server sieht
        eine Anfrage nach dem Browser) und vor dem Start der nächsten gleichen Anfrage im Browser -- sonst nähme eine nie gesendete
        Anfrage die ihrer Nachfolgerin (im Klicktest so gefunden). None ohne Protokoll."""
        if self.verbindungen is None or not e.get("url") or not e.get("methode"):
            return None
        try:
            groesse = self.verbindungen.stat().st_size
            if self._spur is None or self._spur[0] != groesse:  # nur neu lesen, wenn die Datei gewachsen ist
                self._spur = (groesse, *verbindungsprotokoll_lesen(self.verbindungen))
        except OSError:
            return None
        aufgaben, verloren = self._spur[1], self._spur[2]
        pfad = urllib.parse.urlsplit(e["url"]).path
        start = e["start"] or 0
        spaeter = [n["start"] for n in self.verlauf if n is not e and n["methode"] == e["methode"] and n["url"]
                   and urllib.parse.urlsplit(n["url"]).path == pfad and (n["start"] or 0) > start]
        bis = min(spaeter) - 0.25 if spaeter else float("inf")
        passend = [a for a in aufgaben if a["methode"] == e["methode"] and a["pfad"] == pfad and start - 0.25 <= a["start"] < bis]
        if not passend:
            return "Server: nicht angekommen (keine passende Anfrage im Verbindungsprotokoll)"
        a = min(passend, key=lambda x: x["start"])

        def rel(t: float) -> str:
            return _sekunden(t - start)

        teile = [f"Server: [{a['nr']}] angekommen +{rel(a['start'])}"]
        if a["kopf"] is not None:
            teile.append(f"Antwort-Kopf {a['status']} +{rel(a['kopf'])}")
        else:
            teile.append("noch ohne Antwort-Kopf")
        if a["koerper_fertig"] is not None:
            teile.append(f"Körper gesendet +{rel(a['koerper_fertig'])}")
        if a["abbruch"] is not None:
            teile.append(f"Browser hat abgebrochen +{rel(a['abbruch'])}")
        if a["ende"] is not None:
            teile.append(("Ausnahme" if a["ausnahme"] else "fertig") + f" +{rel(a['ende'])}")
        weg = verloren.get(a["client"])
        if weg is not None and weg >= a["start"] and (a["ende"] is None or weg < a["ende"]):  # vor dem Ende der Antwort
            teile.append(f"Verbindung beendet +{rel(weg)}")
        return ", ".join(teile)

    def _seite_weicht_ab(self, seite: dict | None) -> str | None:
        if not seite:
            return None
        im_netz = sum(1 for e in self.offen() if e["art"] in ("Fetch", "XHR"))
        if seite.get("offen") == im_netz:
            return None
        gehalten = seite.get("gehalten") or 0
        return (f"    Seite: Anfragenzähler offen {seite.get('offen')}" + (f", davon zurückgehalten {gehalten}" if gehalten else "")
                + f" -- im Netz offen (Fetch/XHR): {im_netz}")

    def bericht(self, jetzt: float | None = None, seite: dict | None = None) -> list[str]:
        """Zeilen: offene Anfragen des aktuellen Dokuments, die beim letzten Wechsel offen gebliebenen, die fehlgeschlagenen (beider
        Dokumente) mit errorText; dazu der Anfragenzähler der Seite (seite: SEITE_STAND), wenn er abweicht."""
        jetzt = time.time() if jetzt is None else jetzt
        offen, alt, fehl = self.offen(), self.beim_wechsel_offen(), self.fehlgeschlagen()
        zeilen = [f"    Netzwerk: {len(offen)} offen" if offen else "    Netzwerk: keine offenen Anfragen"]
        zeilen += self._liste(offen, jetzt)
        if alt:
            zeilen.append(f"    Netzwerk: beim Wechsel auf {self._adresse((self.wechsel or {}).get('url'))} offen geblieben: {len(alt)}")
            zeilen += self._liste(alt, jetzt)
        if fehl:
            zeilen.append(f"    Netzwerk: fehlgeschlagen: {len(fehl)}")
            zeilen += self._liste(fehl, jetzt, fehlgeschlagen=True)
        zeilen += self.ausgang_bericht(jetzt, noch_offen=False)
        for e in (*offen, *alt):
            e["gemeldet_offen"] = True
        abweichung = self._seite_weicht_ab(seite)
        return zeilen + ([abweichung] if abweichung else [])

    def ausgang_bericht(self, jetzt: float | None = None, *, noch_offen: bool = True) -> list[str]:
        """Seit 1.8.115: der Ausgang der zuvor als offen gemeldeten Anfragen, die seither fertig wurden oder scheiterten (jede einmal);
        mit noch_offen=True (Ende des Laufs) dazu die bis jetzt offenen."""
        jetzt = time.time() if jetzt is None else jetzt
        fertig = self.ausgaenge()
        offen = self.noch_offen_gemeldet() if noch_offen else []
        zeilen = []
        if fertig:
            zeilen.append(f"    Netzwerk: Ausgang zuvor als offen gemeldeter Anfragen: {len(fertig)}")
            zeilen += self._liste(fertig, jetzt, ausgang=True)
        if offen:
            zeilen.append(f"    Netzwerk: zuvor als offen gemeldet, noch ohne Ausgang: {len(offen)}")
            zeilen += self._liste(offen, jetzt, ausgang=True)
        for e in fertig:
            e["ausgang_gemeldet"] = True
        return zeilen

    def melden(self, jetzt: float | None = None, seite: dict | None = None, *, immer: bool = False) -> list[str]:
        """Wie bericht(); hat sich seit der letzten Meldung nichts geändert (dieselben Anfragen im selben Zustand), nur eine Zeile
        -- ein Klicktest, dessen Seite nicht lädt, scheitert oft an vielen Prüfungen nacheinander."""
        offen, alt, fehl = self.offen(), self.beim_wechsel_offen(), self.fehlgeschlagen()
        schluessel = (tuple((e["id"], gesendet(e), antwort_kopf(e), e["fehler"], e["angehalten"]) for e in (*offen, *alt, *fehl)),
                      self._seite_weicht_ab(seite), tuple(e["id"] for e in self.ausgaenge()))
        if not immer and schluessel == self._gemeldet:
            return [f"    Netzwerk: unverändert seit der letzten Meldung ({len(offen)} offen"
                    + (f", {len(alt)} beim Wechsel offen geblieben" if alt else "")
                    + (f", {len(fehl)} fehlgeschlagen" if fehl else "") + ")"]
        self._gemeldet = schluessel
        return self.bericht(jetzt, seite)


# ---------------------------------------------------------------------------
# Verbindungsprotokoll des Servers (seit 1.8.115)
# ---------------------------------------------------------------------------

VERBINDUNGEN_DATEI = "verbindungen.log"
_ZEILE = re.compile(r"^(\d+\.\d+) \S+ \S+ (.*)$")
_ASGI = re.compile(r"^(?:(\S+:\d+) - )?ASGI \[(\d+)\] (Started scope=|Send |Receive |Completed|Raised exception)(.*)$")
_VERLOREN = re.compile(r"^(\S+:\d+) - HTTP connection lost$")


def log_konfiguration(datei: Path) -> dict:
    """Seit 1.8.115: Logging der Klicktest-Instanz -- die Spur von uvicorn (Verbindungen, ASGI-Nachrichten, trace) in datei, mit
    Zeitstempel in Sekunden seit 1970 (der Abgleich mit dem Browser rechnet damit); Meldungen ab INFO wie bisher auf stderr
    (server.err.log), das Zugriffsprotokoll auf stdout (server.out.log). Die App selbst protokolliert weiter in data/erp.log."""
    return {
        "version": 1, "disable_existing_loggers": False,
        "formatters": {"spur": {"format": "%(created).3f %(levelname)s %(name)s %(message)s"},
                       "kurz": {"format": "%(levelname)s:     %(message)s"}},
        "handlers": {
            "verbindungen": {"class": "logging.FileHandler", "filename": str(datei), "encoding": "utf-8", "formatter": "spur",
                             "level": 5},
            "stderr": {"class": "logging.StreamHandler", "stream": "ext://sys.stderr", "formatter": "kurz", "level": "INFO"},
            "stdout": {"class": "logging.StreamHandler", "stream": "ext://sys.stdout", "formatter": "kurz", "level": "INFO"},
        },
        "loggers": {
            "uvicorn": {"handlers": ["stderr"], "level": "INFO", "propagate": False},
            "uvicorn.error": {"handlers": ["verbindungen", "stderr"], "level": 5, "propagate": False},
            "uvicorn.asgi": {"handlers": ["verbindungen"], "level": 5, "propagate": False},
            "uvicorn.access": {"handlers": ["verbindungen", "stdout"], "level": "INFO", "propagate": False},
        },
    }


def verbindungsprotokoll_lesen(datei: Path) -> tuple[list[dict], dict[str, float]]:
    """Die ASGI-Aufgaben aus dem Verbindungsprotokoll (je: nr, client, methode, pfad, start, kopf, status, koerper_fertig, abbruch,
    ende, ausnahme -- Zeiten in Sekunden seit 1970) und je Client-Adresse die Zeit, zu der die Verbindung endete."""
    aufgaben: dict[int, dict] = {}
    verloren: dict[str, float] = {}
    with open(datei, encoding="utf-8", errors="replace") as f:
        for zeile in f:
            m = _ZEILE.match(zeile.rstrip("\n"))
            if not m:
                continue
            zeit, text = float(m.group(1)), m.group(2)
            v = _VERLOREN.match(text)
            if v:
                verloren[v.group(1)] = zeit
                continue
            a = _ASGI.match(text)
            if not a:
                continue
            client, nr, art, rest = a.group(1), int(a.group(2)), a.group(3), a.group(4)
            if art == "Started scope=":
                methode = re.search(r"'method': '([A-Z]+)'", rest)
                pfad = re.search(r"'path': '([^']*)'", rest)
                aufgaben[nr] = {"nr": nr, "client": client, "methode": methode.group(1) if methode else None,
                                "pfad": pfad.group(1) if pfad else None, "start": zeit, "kopf": None, "status": None,
                                "koerper_fertig": None, "abbruch": None, "ende": None, "ausnahme": False}
                continue
            eintrag = aufgaben.get(nr)
            if eintrag is None:
                continue
            if art == "Send " and "'http.response.start'" in rest:
                status = re.search(r"'status': (\d+)", rest)
                eintrag["kopf"], eintrag["status"] = zeit, int(status.group(1)) if status else None
            elif art == "Send " and "'http.response.body'" in rest and "'more_body': True" not in rest:
                eintrag["koerper_fertig"] = zeit
            elif art == "Receive " and "'http.disconnect'" in rest:
                eintrag["abbruch"] = eintrag["abbruch"] or zeit
            elif art in ("Completed", "Raised exception"):
                eintrag["ende"], eintrag["ausnahme"] = zeit, art == "Raised exception"
    return list(aufgaben.values()), verloren


# Seit 1.9.138 (Stufe 5, R4, Punkt 1): was über die Breite des Geräts ragt -- die Seite selbst und jedes sichtbare Element, das nicht in einem
# rollenden oder abschneidenden Behälter steht. Gegen die feste Breite gemessen: innerWidth wächst in der Mobil-Emulation mit dem Inhalt, die Prüfung
# scrollWidth<=innerWidth war dort immer wahr (Fund 1.9.137). Jede Zeile nennt das Element, damit ein roter Lauf sagt, was zu beheben ist.
UEBERLAUF = r"""(b=>{
const aus=[];
const sw=document.documentElement.scrollWidth;
if(sw>b)aus.push(`Seite ${sw} px breit`);
const gefasst=e=>{for(let a=e.parentElement;a&&a!==document.body&&a!==document.documentElement;a=a.parentElement)if(getComputedStyle(a).overflowX!=='visible')return true;return false};
const name=e=>e.tagName.toLowerCase()+(e.id?'#'+e.id:'')+(typeof e.className==='string'&&e.className.trim()?'.'+e.className.trim().split(/\s+/)[0]:'');
for(const e of document.querySelectorAll('body *')){
  const s=getComputedStyle(e);
  if(s.display==='none'||s.visibility==='hidden')continue;
  const r=e.getBoundingClientRect();
  if(r.width===0||r.height===0||r.right+scrollX<=b+0.5||gefasst(e))continue;
  aus.push(`${name(e)} bis ${Math.round(r.right+scrollX)} px`);
  if(aus.length>=6)break;
}
return aus})"""
# Was gewollt rollt, ragt nicht über den Bildschirm, ist aber nicht ganz zu sehen -- nennt das Protokoll (kein Fehler, Bericht R4).
ROLLT_IM_RAHMEN = r"""[...document.querySelectorAll('body *')].filter(e=>{const s=getComputedStyle(e);
return s.display!=='none'&&s.visibility!=='hidden'&&['auto','scroll'].includes(s.overflowX)&&e.clientWidth>0&&e.scrollWidth>e.clientWidth+1})
.map(e=>`${e.tagName.toLowerCase()}${e.id?'#'+e.id:''}${typeof e.className==='string'&&e.className.trim()?'.'+e.className.trim().split(/\s+/)[0]:''} ${e.clientWidth} von ${e.scrollWidth} px`)"""


class Tab:
    """Eine Browser-Seite. fehler sammelt JS-Ausnahmen und console.error seit dem letzten oeffnen(); netz (seit 1.8.97) zeichnet
    die Netzwerk-Ereignisse auf (Netzprotokoll); downloads (seit 1.8.101) die Downloads, die der Tab beginnt (Page.downloadWillBegin --
    wohin sie gehen, legt ein Klicktest mit Page.setDownloadBehavior fest); browser_meldungen (seit 1.11.89) die Meldungen von Chrome selbst
    (Log.entryAdded, nur nach Log.enable -- etwa „Error with Permissions-Policy header“, die nicht über console.error kommen)."""

    def __init__(self, ws, base_url: str, shots: Path, cdp_port: int | None = None, verbindungen: Path | None = None):
        self.ws, self.base, self.shots = ws, base_url, shots
        self.cdp_port = cdp_port  # seit 1.8.103, für zweiter_tab()
        self.verbindungen = verbindungen  # seit 1.8.115, Verbindungsprotokoll des Servers
        self.n = 0
        self.fehler: list[str] = []
        self.browser_meldungen: list[dict] = []  # seit 1.11.89: Log.entryAdded (nur nach Log.enable) -- Meldungen von Chrome selbst, etwa zu Kopfzeilen
        self.nicht_geladen: list[str] = []
        self.netz = Netzprotokoll(base_url, verbindungen)
        self.downloads: list[dict] = []  # seit 1.8.101: jeder Download, den der Tab beginnt ({"url", "name"})
        self.wachhund: "Wachhund | None" = None  # seit 1.8.126 (klicktest_main(..., zeitlimit_je_schritt=True))
        self.silbentrennung = False  # seit 1.9.258: Trenndaten im Profil (klicktest_main(..., silbentrennung=True))
        self.geraet_breite: int | None = None  # seit 1.9.138: die Breite aus fenster(), für ueberlauf()
        self._uhr_skript: str | None = None  # seit 1.9.209: Kennung des Skripts der stehenden Browser-Uhr (browser_uhr_fest(), uhr_stellen())
        self.seite: str | None = None  # seit 1.11.48: der zuletzt mit oeffnen() geladene Pfad (für die Meldung „Chrome antwortet nicht“)
        self.stumm: str | None = None  # seit 1.11.48: die Meldung, sobald ein Befehl CMD_SEKUNDEN ohne Antwort blieb

    async def cmd(self, method: str, **params):
        """Ein Befehl an Chrome; liest bis zur Antwort alle Ereignisse mit (Netzprotokoll, Fehler, Downloads, Dialoge). Seit 1.11.48 höchstens
        CMD_SEKUNDEN ab dem Senden, sonst ChromeAntwortetNicht mit Befehl, Ausdruck und Seite -- und jeder weitere Befehl dieses Tabs gleich danach."""
        if self.stumm is not None:
            raise ChromeAntwortetNicht(self.stumm)
        self.n += 1
        my = self.n
        await self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        ende = time.monotonic() + CMD_SEKUNDEN
        while True:
            try:
                roh = await asyncio.wait_for(self.ws.recv(), max(0.0, ende - time.monotonic()))
            except TimeoutError:
                self._verstummt(method, params)
                raise ChromeAntwortetNicht(self.stumm) from None
            msg = json.loads(roh)
            if msg.get("method") in NETZ_EREIGNISSE:
                self.netz.ereignis(msg["method"], msg.get("params") or {})
            if msg.get("method") == "Runtime.exceptionThrown":
                d = msg["params"]["exceptionDetails"]
                self.fehler.append((d.get("exception", {}).get("description") or d.get("text", "?"))[:300])
            if msg.get("method") == "Runtime.consoleAPICalled" and msg["params"]["type"] == "error":
                self.fehler.append(" ".join(str(a.get("value", a.get("description", ""))) for a in msg["params"]["args"])[:300])
            if msg.get("method") == "Log.entryAdded":
                self.browser_meldungen.append(dict(msg["params"].get("entry") or {}))
            if msg.get("method") == "Page.downloadWillBegin":
                self.downloads.append({"url": msg["params"].get("url"), "name": msg["params"].get("suggestedFilename")})
            if msg.get("method") == "Page.javascriptDialogOpening":
                await self._dialog(msg.get("params") or {})
            if msg.get("id") == my:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg["result"]

    def _verstummt(self, method: str, params: dict) -> None:
        """Seit 1.11.48: hält die Meldung fest und druckt sie als Abweichung („XX“), darunter das Netzprotokoll (welche Anfragen der Seite offen waren)."""
        ausdruck = " ".join(str(params.get("expression", "")).split())[:100]
        self.stumm = (f"{CHROME_STUMM}: {method} ohne Antwort nach {CMD_SEKUNDEN:g} s"
                      + (f" (Ausdruck: {ausdruck})" if ausdruck else "") + f", Seite {self.seite or '-'} -- der Klicktest endet hier")
        self.nicht_geladen.append(self.stumm)
        print(f"XX  {self.stumm}", flush=True)
        for zeile in self.netz.melden(immer=True):
            print(zeile, flush=True)

    async def _dialog(self, params: dict) -> None:
        """Seit 1.8.98: ein Dialog des Browsers (vor allem "Seite verlassen?" der Warnung beim Verlassen) hielt jeden weiteren
        CDP-Befehl an -- der Klicktest hing bis zum Zeitlimit von klicktest_alle.py (15 min). Jetzt: melden (die Prüfung zählt als
        nicht wie erwartet, samt Netzprotokoll: welches Speichern noch lief), den Dialog annehmen und weitermachen. alert()/confirm()
        leiten die Klicktests in der Seite um; ein echter Dialog ist deshalb immer ein Befund."""
        art = params.get("type", "?")
        self.nicht_geladen.append(f"Dialog {art} ({(params.get('message') or '')[:60]!r}) auf {params.get('url', '?')}")
        print(f"XX  Dialog des Browsers ({art}) auf {params.get('url', '?')} -- angenommen, der Test läuft weiter", flush=True)
        for zeile in self.netz.melden(immer=True):
            print(zeile, flush=True)
        self.n += 1
        await self.ws.send(json.dumps({"id": self.n, "method": "Page.handleJavaScriptDialog", "params": {"accept": True}}))

    async def js(self, expr: str):
        """Wertet expr in der Seite aus (Promises werden abgewartet). Ein Fehler landet in
        self.fehler und ergibt None -- ohne die Prüfung von exceptionDetails sähe er wie ein
        leeres, aber erfolgreiches Ergebnis aus."""
        res = await self.cmd("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in res:
            d = res["exceptionDetails"]
            self.fehler.append((d.get("exception", {}).get("description") or d.get("text", "?"))[:300])
            return None
        return res["result"].get("value")

    @contextlib.asynccontextmanager
    async def zweiter_tab(self):
        """Seit 1.8.103: ein weiterer Tab desselben Browsers (dieselben Cookies) -- z. B. "in einem neuen Tab anmelden", während die
        Seite dieses Tabs offen bleibt. Wird am Ende geschlossen; Ereignisse dieses Tabs liest erst sein nächster Befehl."""
        import websockets

        anfrage = urllib.request.Request(f"http://127.0.0.1:{self.cdp_port}/json/new?about:blank", method="PUT")
        ziel = json.load(urllib.request.urlopen(anfrage))
        try:
            async with websockets.connect(ziel["webSocketDebuggerUrl"], max_size=64_000_000) as ws:
                tab = Tab(ws, self.base, self.shots, self.cdp_port, self.verbindungen)
                for domain in ("Page", "Runtime", "Network"):
                    await tab.cmd(f"{domain}.enable")
                await _browser_tage(tab)  # seit 1.9.242 (Nachtrag)
                await tab.fenster(1400, 1000)
                yield tab
        finally:
            urllib.request.urlopen(f"http://127.0.0.1:{self.cdp_port}/json/close/{ziel['id']}").read()

    async def anmelden(self, cookies: dict) -> None:
        await self.cmd("Network.clearBrowserCookies")
        for name, value in cookies.items():
            await self.cmd("Network.setCookie", name=name, value=value, url=self.base)

    async def browser_uhr(self, versatz_ms: int) -> None:
        """Seit 1.8.111: die Uhr des Browsers um versatz_ms versetzen (sie läuft weiter) -- für jedes danach geladene Dokument. Mit
        Werkzeug.uhr_versatz_ms() aus befuellen() sieht der Browser die Zeit der Instanz (FESTE UHR oben)."""
        await self.cmd("Page.addScriptToEvaluateOnNewDocument", source=BROWSER_UHR % int(versatz_ms))

    async def browser_uhr_fest(self, zeitpunkt_ms: int) -> None:
        """Seit 1.8.126: die Uhr des Browsers steht auf zeitpunkt_ms (Millisekunden seit 1970, UTC) -- für jedes danach geladene
        Dokument; mit Werkzeug.uhr_ms() aus befuellen() derselbe Zeitpunkt wie die stehende Uhr der Instanz (STEHENDE UHR oben)."""
        self._uhr_skript = (await self.cmd("Page.addScriptToEvaluateOnNewDocument", source=BROWSER_UHR_FEST % int(zeitpunkt_ms)))["identifier"]

    async def uhr_stellen(self, zeitpunkt_ms: int) -> None:
        """Seit 1.9.209: die stehende Uhr (klicktest_main(…, uhr="JJJJ-MM-TT HH:MM")) auf zeitpunkt_ms stellen (Millisekunden seit 1970, UTC)
        -- in der Instanz (Datei der stehenden Uhr im Arbeitsordner, app.berlin_time._utc_now liest sie bei jedem Aufruf) und im Browser (das
        geladene Dokument sofort, jedes danach geladene über ein neues Skript statt des alten). Statt einer Wartezeit auf die echte Uhr, wenn zwei
        Schritte nicht in dieselbe Sekunde fallen dürfen (berlin_now() ist sekundengenau) -- die Zeiten bleiben auf genau einem Wert."""
        from datetime import datetime, timezone

        if _STEHENDE_UHR_DATEI is None:
            raise RuntimeError('uhr_stellen() nur mit stehender Uhr: klicktest_main(…, uhr="JJJJ-MM-TT HH:MM")')
        neu = _STEHENDE_UHR_DATEI.with_name(_STEHENDE_UHR_DATEI.name + ".neu")
        neu.write_text(datetime.fromtimestamp(zeitpunkt_ms / 1000, timezone.utc).isoformat(), encoding="utf-8")
        os.replace(neu, _STEHENDE_UHR_DATEI)
        if self._uhr_skript is not None:
            await self.cmd("Page.removeScriptToEvaluateOnNewDocument", identifier=self._uhr_skript)
        self._uhr_skript = (await self.cmd("Page.addScriptToEvaluateOnNewDocument", source=BROWSER_UHR_FEST % int(zeitpunkt_ms)))["identifier"]
        await self.js(f"window.__dkUhrFest={int(zeitpunkt_ms)};true")

    async def fenster(self, breite: int, hoehe: int, mobil: bool = False) -> None:
        self.geraet_breite = breite
        await self.cmd("Emulation.setDeviceMetricsOverride", width=breite, height=hoehe,
                       deviceScaleFactor=2 if mobil else 1, mobile=mobil)

    async def ueberlauf(self, breite: int | None = None) -> list[str]:
        """Seit 1.9.138: was über die Gerätebreite ragt (leer = passt); ohne Angabe die Breite aus fenster()."""
        b = breite or self.geraet_breite
        if not b:
            raise ValueError("ueberlauf(): erst tab.fenster() oder die Breite angeben")
        rollt = await self.js(ROLLT_IM_RAHMEN)
        if rollt:
            print(f"    rollt im Rahmen: {rollt}")
        return await self.js(f"({UEBERLAUF})({int(b)})")

    async def bild_ganz(self, name: str, *, hoechstens: int = 6000) -> Path:
        """Seit 1.9.138: die ganze Seite als PNG, über das Fenster hinaus."""
        m = await self.cmd("Page.getLayoutMetrics")
        groesse = m.get("cssContentSize") or m["contentSize"]
        data = (await self.cmd("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                               clip={"x": 0, "y": 0, "width": int(groesse["width"]), "height": int(min(groesse["height"], hoechstens)), "scale": 1}))["data"]
        ziel = self.ablage(f"{name}.png")
        ziel.write_bytes(base64.b64decode(data))
        return ziel

    async def oeffnen(self, pfad: str, bereit: str, timeout: float = 30) -> bool:
        """Lädt pfad und wartet, bis der JS-Ausdruck bereit wahr ist (Seiten laden ihre Daten per
        fetch() nach). Setzt self.fehler zurück."""
        self.fehler = []
        self.seite = pfad
        await self.cmd("Page.navigate", url=self.base + pfad)
        ende = time.monotonic() + timeout
        while time.monotonic() < ende:
            await asyncio.sleep(0.1)
            try:
                if await self.js(f"(()=>{{try{{return !!({bereit})}}catch(e){{return false}}}})()"):
                    await asyncio.sleep(0.3)
                    return True
            except RuntimeError:
                pass  # Navigation noch nicht fertig
        self.nicht_geladen.append(pfad)
        print(f"XX  {pfad}: Seite nicht bereit ({bereit[:80]})")
        await self.netz_melden()
        return False

    async def nachlesen(self) -> dict | None:
        """Seit 1.8.97: holt die inzwischen eingetroffenen Ereignisse ab -- sie kommen nur an, solange cmd() liest -- über einen
        günstigen Befehl nach einer kurzen Pause (Ereignisse aus dem Netzwerkdienst können der Antwort der Seite nachlaufen).
        Rückgabe: Stand des Anfragenzählers der Seite (SEITE_STAND) oder None. Füllt nie self.fehler."""
        await asyncio.sleep(0.2)
        try:
            res = await self.cmd("Runtime.evaluate", expression=SEITE_STAND, returnByValue=True)
        except Exception:  # Seite mitten im Wechsel, Verbindung weg: dann bleibt der Stand des letzten Lesens
            return None
        if "exceptionDetails" in res:
            return None
        return (res.get("result") or {}).get("value")

    async def netz_melden(self, anlass: str | None = None, *, immer: bool = False) -> list[str]:
        """Seit 1.8.97: liest nach und druckt die offenen Anfragen (Netzprotokoll.melden()); anlass als eigene Zeile davor."""
        seite = await self.nachlesen()
        zeilen = ([anlass] if anlass else []) + self.netz.melden(seite=seite, immer=immer)
        print("\n".join(zeilen), flush=True)
        return zeilen

    async def im_netz_anhalten(self, muster: str) -> None:
        """Seit 1.8.97: hält jede Anfrage, deren URL auf das Muster passt (CDP-Muster mit * und ?, z. B. "*/api/auth/logout"), im
        Netz an, bevor sie gesendet wird (Fetch-Domäne, Stufe "Request"), bis im_netz_fortsetzen(). Anders als zurueckhalten()
        (in der Seite, der Server hat die Anfrage schon) hat der Server sie dann noch nicht. Eine angehaltene Anfrage, deren
        Dokument verschwindet, bricht der Browser ab."""
        await self.cmd("Fetch.enable", patterns=[{"urlPattern": muster, "requestStage": "Request"}])

    async def warte_bis_im_netz_angehalten(self, anzahl: int = 1, *, timeout: float = 15) -> bool:
        ende = time.monotonic() + timeout
        while time.monotonic() < ende:
            if len(self.netz.angehalten) >= anzahl:
                return True
            await asyncio.sleep(0.05)
            try:
                await self.cmd("Runtime.evaluate", expression="0")  # liest die Ereignisse ab
            except RuntimeError:
                pass
        self.nicht_geladen.append(f"nicht im Netz angehalten: {anzahl}")
        await self.netz_melden(f"XX  nicht im Netz angehalten ({anzahl})")
        return False

    async def im_netz_fortsetzen(self) -> int:
        """Setzt die im Netz angehaltenen Anfragen fort und hält nichts mehr an; Rückgabe: wie viele weitergingen (eine, die der
        Browser inzwischen abgebrochen hat, nicht)."""
        weiter = 0
        for fetch_id in list(self.netz.angehalten):
            try:
                await self.cmd("Fetch.continueRequest", requestId=fetch_id)
                weiter += 1
            except RuntimeError:
                pass  # schon abgebrochen (Dokument gewechselt)
            self.netz.fortgesetzt(fetch_id)
        await self.cmd("Fetch.disable")
        return weiter

    async def warte_auf_neu_geladene_liste(self, aktion: str | None = None, liste: str | None = None, *, timeout: float = 15,
                                           ruhe: float = 0.3) -> bool:
        """Seit 1.8.94: löst die JS-Aktion aus (z. B. einen Klick) und wartet, bis die Seite danach neu geladen hat -- erst dann
        stimmt, was sie nach einem Speichern oder Buchen per fetch nachlädt und neu zeichnet (Liste, Kennzeichen, Hinweis).
        Ein Statustext ist dafür kein Beleg: viele Seiten setzen ihn vor dem Neuladen ("3 Entwürfe angelegt.", dann
        `await reload()`), und eine sofortige Änderung (Kachel markiert) belegt nur die eine Antwort, nicht eine zweite, die
        noch unterwegs ist.

        Neu geladen heißt: seit der Aktion mindestens eine Anfrage der Seite gestartet (fetch oder XMLHttpRequest, gezählt
        von ANFRAGEN_ZAEHLER), keine mehr unterwegs und `ruhe` Sekunden keine neue -- so liegen auch Ketten wie Speichern ->
        reload() und deren Zeichnen dahinter. Mit `liste` (CSS-Selektor) zusätzlich: keins der Elemente, die vor der Aktion
        darin standen, hängt noch im Dokument (die Liste ist neu gezeichnet). Ohne `aktion` (nach `oeffnen()`): nur warten, bis
        die Seite nichts mehr nachlädt -- vor einer Prüfung, dass etwas NICHT erscheint. Eine Anfrage, die die Seite erst nach
        der Ruhezeit startet (entprellte Eingabe), ist nicht erfasst. Zeitüberschreitung: Meldung und False, der Test zählt
        dann als nicht wie erwartet (nicht_geladen)."""
        vorher = await self.js(
            "(()=>{const z=window.__dkAnfragen;"
            + (f"window.__dkAlteListe=[...document.querySelectorAll({json.dumps(liste)})].flatMap(l=>[...l.children]);"
               if liste else "")
            + "return z?z.gestartet:null})()")
        if vorher is None:
            self.nicht_geladen.append(f"Anfragenzähler fehlt ({liste or aktion or 'Seite'})")
            print("XX  Anfragenzähler fehlt -- Seite nicht über oeffnen() geladen?")
            await self.netz_melden()
            return False
        if aktion is not None:
            await self.js(aktion)
        if await self.warten(neu_geladen_bedingung(vorher if aktion is not None else None, liste is not None, ruhe), timeout,
                             melden=False):
            return True
        stand = await self.js("JSON.stringify(window.__dkAnfragen)")
        self.nicht_geladen.append(f"nicht neu geladen: {liste or aktion or 'Seite'}")
        print(f"XX  nicht neu geladen ({liste or aktion or 'Seite'}), Anfragen {stand}")
        await self.netz_melden()
        return False

    async def zurueckhalten(self, muster: str, methode: str | None = None, *, anzahl: int = 1, art: str = "antwort") -> None:
        """Seit 1.8.95: hält die nächsten `anzahl` Anfragen des geladenen Dokuments zurück, deren URL auf `muster` passt
        (regulärer Ausdruck, z. B. r"/api/task-columns$") und deren Methode `methode` ist (None: jede). art "antwort": die Anfrage
        geht sofort hinaus und der Server bearbeitet sie, die Seite bekommt die Antwort erst bei freigeben() -- eine spät
        ankommende Antwort; art "anfrage": sie geht erst bei freigeben() hinaus (ANTWORT_RUECKHALT)."""
        regel = {"muster": muster, "methode": methode.upper() if methode else None, "anzahl": anzahl, "art": art}
        await self.js(f"window.__dkRueckhalt.regeln.push({json.dumps(regel)})")

    async def gehalten(self) -> list:
        """Die zurückgehaltenen Fälle: [{url, methode, art, beantwortet}] (beantwortet: der Server hat geantwortet)."""
        return await self.js("window.__dkRueckhalt.stand()") or []

    async def warte_bis_gehalten(self, anzahl: int = 1, *, beantwortet: bool = True, timeout: float = 15) -> bool:
        """Wartet, bis `anzahl` Fälle zurückgehalten sind (mit beantwortet: und der Server auf sie geantwortet hat)."""
        teil = "s.slice(0,%d).every(x=>x.beantwortet)" % anzahl if beantwortet else "true"
        if await self.warten(f"(()=>{{const s=window.__dkRueckhalt.stand();return s.length>={anzahl}&&{teil}}})()", timeout,
                             melden=False):
            return True
        self.nicht_geladen.append(f"nicht zurückgehalten: {anzahl} Fall/Fälle")
        print(f"XX  nicht zurückgehalten ({anzahl}), Stand {await self.gehalten()}")
        await self.netz_melden()
        return False

    async def freigeben(self) -> bool:
        """Gibt den ältesten zurückgehaltenen Fall frei (Antwort an die Seite bzw. Anfrage hinaus)."""
        return bool(await self.js("window.__dkRueckhalt.freigeben()"))

    async def warte_auf_ruhe(self, *, ruhe: float = 0.3, timeout: float = 15) -> bool:
        """Wartet, bis außer den zurückgehaltenen Fällen keine Anfrage der Seite mehr unterwegs ist und `ruhe` Sekunden nichts
        fertig wurde (der Anfragenzähler zählt eine zurückgehaltene Antwort als unterwegs)."""
        bedingung = ("(()=>{const z=window.__dkAnfragen,R=window.__dkRueckhalt;return !!z&&z.offen===R.gehalten.length"
                     f"&&performance.now()-z.ruhigSeit>={int(ruhe * 1000)}}})()")
        if await self.warten(bedingung, timeout, melden=False):
            return True
        self.nicht_geladen.append("keine Ruhe außer den zurückgehaltenen")
        print(f"XX  keine Ruhe, Anfragen {await self.js('JSON.stringify(window.__dkAnfragen)')}, gehalten {await self.gehalten()}")
        await self.netz_melden()
        return False

    async def ziehen(self, x: float, y: float, dx: float, dy: float, *, schritte: int = 8, loslassen: bool = True) -> None:
        """Seit 1.9.249: eine Ziehbewegung mit der Maus -- drücken bei (x, y), in `schritte` Bewegungen mit gedrückter Taste um (dx, dy), loslassen
        (oder nicht, z. B. für Escape mitten im Ziehen). Für Balken der Plantafel u. ä.; zum Zeichnen auf einer Fläche gilt strich() (Ruhe, Lage,
        Tinte) -- test_v490 lässt Bewegungen mit gedrückter Taste nur hier und dort zu."""
        await self.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y, button="none")
        await self.cmd("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
        for i in range(1, schritte + 1):
            await self.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=x + dx * i / schritte, y=y + dy * i / schritte, button="left", buttons=1)
        if loslassen:
            await self.cmd("Input.dispatchMouseEvent", type="mouseReleased", x=x + dx, y=y + dy, button="left", buttons=0, clickCount=1)

    async def ruhig_im_bild(self, element: str, *, timeout: float = 10) -> list | None:
        """Seit 1.9.64: rückt das Element (JS-Ausdruck) in die Mitte und wartet, bis es ruhig liegt -- kein Speichern der Seite mehr
        unterwegs (warte_auf_ruhe(): manche Seiten zeichnen danach neu) und zweimal hintereinander dieselbe Lage (100 ms Abstand).
        Rückgabe [links, oben, breite, höhe] oder None (dann nicht wie erwartet, nicht_geladen). Ersetzt die feste Pause von 0,2 s vor
        dem Messen (Endlauf der R3-Nachrunde: unter Last ging in klicktest_unterzeichner ein Strich verloren)."""
        await self.warte_auf_ruhe()
        await self.js(f"(e=>{{if(e)e.scrollIntoView({{block:'center'}});return true}})({element})")
        messen = f"(()=>{{const e={element};if(!e)return null;const r=e.getBoundingClientRect();return [r.left,r.top,r.width,r.height]}})()"
        ende, vorher = time.monotonic() + timeout, None
        while time.monotonic() < ende:
            jetzt = await self.js(messen)
            if jetzt and jetzt == vorher and jetzt[2] > 0 and jetzt[3] > 0:
                return jetzt
            vorher = jetzt
            await asyncio.sleep(0.1)
        self.nicht_geladen.append(f"keine ruhige Lage: {element[:60]}")
        await self.netz_melden(f"XX  nach {timeout:g} s keine ruhige Lage: {element[:80]}")
        return None

    async def strich(self, flaeche: str, *, schritte: int = 12, weite: float = 15, hub: float = 12) -> bool:
        """Seit 1.9.64: ein Strich mit echten Mausereignissen (daraus macht Chrome Zeigerereignisse) über die Zeichenfläche (canvas,
        JS-Ausdruck) -- erst wenn sie ruhig liegt (ruhig_im_bild()), danach geprüft: auf der Fläche ist Tinte (deckende dunkle Pixel).
        Ohne Tinte "XX" und False, der Lauf ist nicht wie erwartet (nicht_geladen) -- statt still eine leere Unterschrift zu senden."""
        r = await self.ruhig_im_bild(flaeche)
        if r is None:
            return False
        x0, y0 = r[0] + 20, r[1] + r[3] / 2
        await self.cmd("Input.dispatchMouseEvent", type="mousePressed", x=x0, y=y0, button="left", buttons=1, clickCount=1)
        for i in range(1, schritte):
            await self.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + i * weite, y=y0 + (hub if i % 2 else -hub),
                           button="left", buttons=1)
        await self.cmd("Input.dispatchMouseEvent", type="mouseReleased", x=x0 + schritte * weite, y=y0, button="left", buttons=0,
                       clickCount=1)
        tinte = await self.js(f"(()=>{{const c={flaeche};if(!c||!c.getContext)return 0;const d=c.getContext('2d').getImageData(0,0,c.width,"
                              "c.height).data;let n=0;for(let i=0;i<d.length;i+=4){if(d[i+3]>200&&d[i]<128)n++}return n})()")
        if not tinte:
            self.nicht_geladen.append(f"kein Strich auf {flaeche[:60]}")
            print(f"XX  kein Strich auf der Zeichenfläche: {flaeche[:80]}")
            return False
        return True

    async def warten(self, bedingung: str, timeout: float = 15, *, melden: bool = True) -> bool:
        """Wartet, bis der JS-Ausdruck wahr ist. Läuft die Zeit ab, druckt es seit 1.8.97 die offenen Anfragen (mit "--", denn ein
        Ablauf ist nicht immer ein Fehler -- meist scheitert danach die Prüfung); melden=False für eine gewollte Pause. Seit 1.8.97
        übersteht es wie oeffnen() eine Navigation (Ausführungskontext gerade weg)."""
        ende = time.monotonic() + timeout
        while time.monotonic() < ende:
            try:
                if await self.js(f"(()=>{{try{{return !!({bedingung})}}catch(e){{return false}}}})()"):
                    return True
            except RuntimeError:
                pass  # Navigation noch nicht fertig
            await asyncio.sleep(0.1)
        if melden:
            await self.netz_melden(f"--  warten: nach {timeout:g} s nicht erfüllt: {bedingung[:80]}")
        return False

    def ablage(self, name: str) -> Path:
        """Seit 1.9.363: der Pfad einer Datei im Bilderordner -- der Ordner wird direkt davor angelegt. Ein Aufräumen leerer Ordner unter %TEMP%
        (Windows, Speicheroptimierung) löschte im Endlauf von V2c den noch leeren Ordner „shots“ laufender Klicktests, vier endeten mit
        FileNotFoundError beim ersten Bild. Jede Datei in den Bilderordner nur über ablage()."""
        self.shots.mkdir(parents=True, exist_ok=True)
        return self.shots / name

    async def bild(self, name: str) -> Path:
        data = (await self.cmd("Page.captureScreenshot", format="png"))["data"]
        ziel = self.ablage(f"{name}.png")
        ziel.write_bytes(base64.b64decode(data))
        return ziel


class Pruefungen:
    def __init__(self):
        self.ergebnisse: list[bool] = []
        # Seit 1.8.97: das Netzprotokoll des Tabs (von _lauf() gesetzt) -- eine Abweichung druckt die offenen Anfragen. pruefe() ist
        # synchron und liest nicht nach: es druckt den Stand des letzten Lesens (meist der Prüfung selbst, z. B. await tab.js(…)).
        self.netz: Netzprotokoll | None = None

    def pruefe(self, name: str, ist, soll) -> bool:
        ok = ist == soll
        self.ergebnisse.append(ok)
        print(f"{'OK ' if ok else 'XX '} {name}: {ist!r}" + ("" if ok else f"   (erwartet {soll!r})"))
        if not ok and self.netz is not None:
            print("\n".join(self.netz.melden()), flush=True)
        return ok


# ---------------------------------------------------------------------------
# Prozesse
# ---------------------------------------------------------------------------

UNTERSTE_PORTNUMMER = 20000  # darunter liegen übliche Dienste


def _kurzlebige_ports() -> tuple[int, int]:
    """Der Bereich, aus dem das Betriebssystem die Quellports ausgehender Verbindungen nimmt (seit 1.8.125) -- Windows: netsh int ipv4
    show dynamicport tcp, Linux: /proc/sys/net/ipv4/ip_local_port_range; sonst die Vorgabe von Windows, 49152–65535."""
    try:
        if os.name == "nt":
            aus = subprocess.run(["netsh", "int", "ipv4", "show", "dynamicport", "tcp"], capture_output=True, text=True,
                                 timeout=10).stdout
            start, anzahl = (int(z) for z in re.findall(r":\s*(\d+)", aus)[:2])
            return start, start + anzahl - 1
        start, ende = (int(z) for z in Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split()[:2])
        return start, ende
    except Exception:
        return 49152, 65535


def _bindbar(adresse: str, port: int) -> bool:
    """Seit 1.8.126: lässt sich der Port an diese Adresse binden? Nein bei belegt (10048) und reserviert (10013) -- jedes OSError."""
    with socket.socket() as s:
        try:
            s.bind((adresse, port))
        except OSError:
            return False
        return True


def _freier_port() -> int:
    """Ein freier Port außerhalb der kurzlebigen Ports (seit 1.8.125). Bis 1.8.124 wählte das Betriebssystem (Port 0) einen aus genau
    dem Bereich, aus dem es auch die Quellports ausgehender Verbindungen nimmt: fragte _warte_auf() den Port ab, bevor die ERP-Instanz
    bzw. Chrome dort lauschte, konnte die Verbindung zufällig denselben Port als Quellport bekommen und sich mit sich selbst verbinden --
    die eigene Anfrage kam als Antwort zurück (http.client.BadStatusLine: GET /json/version HTTP/1.1, klicktest_mahnen_endrechnung am
    17.10.2026). Außerhalb des Bereichs ist das ausgeschlossen.

    Vor der Rückgabe probeweise gebunden, auf 127.0.0.1 und (seit 1.8.126) auf 0.0.0.0: scheitert eins, ist der Port belegt (WinError
    10048) oder von Windows reserviert (10013, netsh int ipv4 show excludedportrange tcp). Nur 127.0.0.1 reichte nicht -- lauscht ein
    anderer Prozess an 0.0.0.0, gelingt das Binden an 127.0.0.1 unter Windows trotzdem (nachgestellt am 17.10.2026). Zwischen Prüfung
    und Start der Instanz kann ein anderer Prozess den Port noch nehmen; das fängt die Prüfung nicht ab."""
    start, ende = _kurzlebige_ports()
    kandidaten = [p for p in range(UNTERSTE_PORTNUMMER, 65536) if not start <= p <= ende]
    for _ in range(200 if kandidaten else 0):
        port = kandidaten[secrets.randbelow(len(kandidaten))]
        if all(_bindbar(adresse, port) for adresse in ("127.0.0.1", "0.0.0.0")):
            return port
    print(f"Kein freier Port außerhalb der kurzlebigen Ports ({start}–{ende}) -- das Betriebssystem wählt.", flush=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _chrome_pfad(angegeben: str | None) -> str:
    for kandidat in (angegeben, os.environ.get("CHROME"), *CHROME_CANDIDATES):
        if kandidat and Path(kandidat).exists():
            return kandidat
    found = shutil.which("chrome") or shutil.which("google-chrome") or shutil.which("msedge")
    if found:
        return found
    raise SystemExit("Kein Chrome gefunden -- Pfad mit --chrome oder $CHROME angeben.")


def _warte_auf(url: str, timeout: float) -> bool:
    """True, sobald unter url ein HTTP-Server antwortet (der Status ist egal). Seit 1.8.125 heißt auch eine Antwort, die kein HTTP ist
    (http.client.HTTPException, etwa BadStatusLine bei einem Selbstanschluss, siehe _freier_port()), "noch nicht bereit" -- bis 1.8.124
    brach der Klicktest daran ab."""
    ende = time.monotonic() + timeout
    while time.monotonic() < ende:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return True
        except urllib.error.HTTPError:
            return True  # der Server antwortet, der Status ist hier egal
        except (urllib.error.URLError, ConnectionError, OSError, http.client.HTTPException):
            time.sleep(0.3)
    return False


# Seit 1.9.85 (Befund vom 24.10.2026, Port-Wettlauf): zwischen _freier_port() und dem Start kann ein anderer Prozess -- meist ein
# gleichzeitig startender Klicktest -- den Port nehmen. _warte_auf() nahm jede HTTP-Antwort als „bereit“, auch die eines fremden Servers.
# Jetzt bekommt jede ERP-Instanz eine Kennung (Umgebung ERP_INSTANZ, /health nennt sie); bereit ist sie erst, wenn sie die nennt und
# ihr eigener Prozess noch läuft -- sonst wird sie beendet und mit einem neuen Port gestartet (höchstens START_VERSUCHE-mal; mit fest
# vorgegebenem --app-port kein neuer Versuch). Chrome wählt seinen Port selbst (--remote-debugging-port=0) und nennt ihn in der Datei
# DevToolsActivePort seines eigenen Profils, sobald er lauscht -- dort gibt es keinen Wettlauf mehr (mit --cdp-port wie bisher).
INSTANZ_ENV = "ERP_INSTANZ"
START_VERSUCHE = 3
_GRUENDE = {"beendet": "nicht gebunden (eigener Prozess beendet)", "zeitlimit": "ohne eigene Antwort (dort antwortet ein anderer)"}


def _eigene_instanz_bereit(proc, url: str, kennung: str, timeout: float) -> str:
    """"bereit", sobald unter url (/health) die eigene ERP-Instanz mit ihrer Kennung antwortet; "beendet", sobald der eigene Prozess
    nicht mehr läuft (der Port war belegt, uvicorn beendet sich); sonst nach timeout "zeitlimit". Eine Antwort ohne die Kennung (ein
    fremder Server unter demselben Port) zählt nicht."""
    ende = time.monotonic() + timeout
    while time.monotonic() < ende:
        if proc.poll() is not None:
            return "beendet"
        try:
            with urllib.request.urlopen(url, timeout=2) as antwort:
                if json.loads(antwort.read().decode("utf-8") or "{}").get("instanz") == kennung:
                    return "bereit"
        except (urllib.error.URLError, ConnectionError, OSError, http.client.HTTPException, ValueError, AttributeError):
            pass
        time.sleep(0.3)
    return "zeitlimit"


def _chrome_port(proc, profil: Path, timeout: float) -> int | None:
    """Der Port, den Chrome mit --remote-debugging-port=0 selbst gewählt hat: aus DevToolsActivePort im eigenen Profil (Port und Pfad
    des Browsers, geschrieben, sobald er lauscht), bestätigt über /json/version (derselbe Pfad). None, wenn der eigene Prozess endet
    oder nach timeout. Mit einem fest vorgegebenen Port schreibt Chrome die Datei nicht, und eine Kennung in der Startseite taugt
    nicht (headless=new zeigt zuerst chrome://newtab/) -- beides nachgestellt am 26.10.2026."""
    datei = profil / "DevToolsActivePort"
    ende = time.monotonic() + timeout
    while time.monotonic() < ende:
        if proc.poll() is not None:
            return None
        try:
            zeilen = datei.read_text(encoding="utf-8").split()
            if len(zeilen) >= 2 and zeilen[0].isdigit():
                with urllib.request.urlopen(f"http://127.0.0.1:{zeilen[0]}/json/version", timeout=2) as antwort:
                    if str(json.loads(antwort.read().decode("utf-8") or "{}").get("webSocketDebuggerUrl", "")).endswith(zeilen[1]):
                        return int(zeilen[0])
        except (urllib.error.URLError, ConnectionError, OSError, http.client.HTTPException, ValueError, AttributeError):
            pass
        time.sleep(0.3)
    return None


def _mit_eigenem_port(starten, bereit, *, erster_port: int, fest: bool, name: str, versuche: int = START_VERSUCHE):
    """Startet starten(port, kennung) und wartet mit bereit(proc, port, kennung); (proc, port) der ersten eigenen Antwort. Sonst wird
    der Prozess über seine PID beendet (Regel 12) und auf einem neuen Port neu gestartet -- nicht mit fest vorgegebenem Port
    (--app-port). None, wenn kein Versuch bereit wurde."""
    port = erster_port
    for versuch in range(1, versuche + 1):
        kennung = secrets.token_hex(8)
        proc = starten(port, kennung)
        stand = bereit(proc, port, kennung)
        if stand == "bereit":
            return proc, port
        beenden(proc.pid)
        if fest or versuch == versuche:
            print(f"{name}: Port {port} {_GRUENDE.get(stand, stand)} -- aufgegeben nach {versuch} Versuch(en).", flush=True)
            return None
        neu = _freier_port()
        print(f"{name}: Port {port} {_GRUENDE.get(stand, stand)} -- neuer Versuch auf Port {neu}.", flush=True)
        port = neu
    return None


TASKKILL_SEKUNDEN = 30  # seit 1.8.111


def _taskkill(pid: int) -> list[str]:
    return ["taskkill", "/PID", str(pid), "/T", "/F"]


def beenden(pid: int) -> None:
    """Beendet genau diesen Prozess samt eigener Kindprozesse, über die PID (Regel 12).

    Seit 1.8.111 (Vorgabe "Vor dem Abnahmetest" Punkt 7, Nebenbefund 4 aus 1.8.108) mit Zeitlimit: taskkill lief mit
    capture_output ohne Grenze -- in einer Überlast-Probe hing ein Klicktest nach "42 von 42" darin. Jetzt ohne Ausgabe (DEVNULL) und
    nach TASKKILL_SEKUNDEN abgebrochen; dann eine Hinweiszeile mit der PID, der Klicktest endet trotzdem."""
    if os.name == "nt":
        try:
            subprocess.run(_taskkill(pid), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=TASKKILL_SEKUNDEN)
        except subprocess.TimeoutExpired:
            print(f"Hinweis: taskkill für PID {pid} nach {TASKKILL_SEKUNDEN} s abgebrochen -- der Prozess läuft womöglich noch "
                  f"(prüfen über die PID, Regel 12).", flush=True)
    else:
        try:
            os.kill(pid, 15)
        except ProcessLookupError:
            pass


def gegenprobe_im_code(root: Path = ROOT) -> str | None:
    """Erste Fundstelle "<datei>:<zeile>" des Markers GEGENPROBE unter root/app (alle Textdateien, wie test_v357), sonst None."""
    for path in sorted((root / "app").rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if GEGENPROBE_MARKER in text:
            nummer = next(n for n, zeile in enumerate(text.splitlines(), start=1) if GEGENPROBE_MARKER in zeile)
            return f"{path.relative_to(root).as_posix()}:{nummer}"
    return None


class Wachhund:
    """Seit 1.8.108: bricht den Klicktest nach `sekunden` ab -- auch wenn der Lauf in einem CDP-Befehl, im Befüllen oder beim
    Warten auf die Instanz hängt. Beendet die eigenen Kindprozesse (über ihre PID, Regel 12) und den Prozess mit CODE_ZEITLIMIT.
    Ein Thread, kein asyncio: hängt die Ereignisschleife, läuft er trotzdem."""

    def __init__(self, sekunden: float, grund: str, je_schritt: bool = False):
        self.sekunden, self.grund = sekunden, grund
        self.je_schritt = je_schritt  # seit 1.8.126: das Limit gilt je Schritt, neu_starten() setzt es zurück
        self.kinder: list[subprocess.Popen] = []
        self._timer = threading.Timer(sekunden, self._abbrechen)
        self._timer.daemon = True

    def starten(self) -> None:
        self._timer.start()

    def neu_starten(self) -> None:
        """Seit 1.8.126: nur mit je_schritt -- das Limit beginnt neu (ein Werkzeug mit vielen kurzen Schritten wie
        scripts/bildgrundlage.py: höchstens `sekunden` je Schritt statt für den ganzen Lauf)."""
        if not self.je_schritt:
            return
        self._timer.cancel()
        self._timer = threading.Timer(self.sekunden, self._abbrechen)
        self._timer.daemon = True
        self._timer.start()

    def anhalten(self) -> None:
        """Hält ihn an; ist er schon abgelaufen, wartet es auf ihn -- er beendet den Prozess."""
        self._timer.cancel()
        if self._timer.is_alive():
            self._timer.join()

    def _abbrechen(self) -> None:
        print(f"\nABBRUCH: Zeitlimit {int(self.sekunden)} s erreicht ({self.grund}). Eigene Prozesse werden beendet.", flush=True)
        for proc in reversed(self.kinder):
            if proc.poll() is None:
                beenden(proc.pid)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(CODE_ZEITLIMIT)


UHR_ENV = "KLICKTEST_UHR"
# Seit 1.9.209: bei stehender Uhr die Datei, in die Tab.uhr_stellen() den neuen Zeitpunkt schreibt (im Arbeitsordner) -- die Instanz liest sie
# bei jedem Blick auf die Uhr; fehlt sie, steht die Uhr auf dem Zeitpunkt aus KLICKTEST_UHR.
UHR_DATEI_ENV = "KLICKTEST_UHR_DATEI"
_STEHENDE_UHR_DATEI: Path | None = None
# Seit 1.9.242 (Nachtrag): um wie viele ganze Tage die laufende Uhr der Instanz verschoben ist (an einem Tag ohne Arbeit auf den nächsten
# Arbeitstag, _uhr_marke()) -- jeder Tab bekommt diesen Versatz (_browser_tage()), sonst sähe die Seite den echten Tag und die Instanz einen
# anderen. An einem Arbeitstag und bei stehender Uhr 0: dort ändert sich nichts.
_BROWSER_TAGE_MS = 0
# Seit 1.9.258: ob Chrome im Klicktest deutsch trennt -- headless trennt nur mit den Trenndaten (Komponente „hyphen-data“), die ein frisches Profil nicht
# hat; klicktest_main(silbentrennung=True) legt die des installierten Chrome dieses Rechners in das eigene Profil (trenndaten_einlegen()).
_SILBENTRENNUNG = False
TRENNDATEN = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data" / "hyphen-data"


def trenndaten_einlegen(profil: Path, quelle: Path | None = None) -> bool:
    """Kopiert die Trenndaten (hyphen-data) des installierten Chrome in das Profil des Klicktests -- nur lesend aus dem Ordner des Nutzers, nichts an seiner
    Sitzung (Regel 12). Ohne Trenndaten False: Chrome trennt dann nicht, der Klicktest sagt es (Tab.silbentrennung)."""
    quelle = quelle or TRENNDATEN
    if not quelle.is_dir() or not any(quelle.iterdir()):
        return False
    shutil.copytree(quelle, profil / "hyphen-data", dirs_exist_ok=True)
    return True


def _uhr_marke(uhrzeit: str) -> str:
    """Startpunkt der Uhr für die Kindprozesse: heute (Europe/Berlin) um uhrzeit, in UTC, dazu die
    echte Zeit dieses Augenblicks. Befüllen und Server rechnen von derselben Marke weiter -- die Uhr
    läuft in beiden gleich und springt zwischen ihnen nicht zurück. Seit 1.8.126 auch "JJJJ-MM-TT HH:MM": eine STEHENDE Uhr an
    diesem Tag (Marke "…|fest") -- für Bilder, die an jedem Tag gleich sein sollen (scripts/bildgrundlage.py)."""
    from datetime import date, datetime, time as uhr, timezone
    from zoneinfo import ZoneInfo

    berlin = ZoneInfo("Europe/Berlin")
    echt = time.time()
    if " " in uhrzeit.strip():
        tag_text, uhr_text = uhrzeit.split()
        start = datetime.combine(date.fromisoformat(tag_text), uhr.fromisoformat(uhr_text), tzinfo=berlin).astimezone(timezone.utc)
        return f"{start.isoformat()}|fest"
    # seit 1.9.242: an einem Tag ohne Arbeit der nächste Arbeitstag („Heute“ zeigt den Einsatz nur an Arbeitstagen); ERP_KLICKTEST_HEUTE
    # (JJJJ-MM-TT) stellt einen anderen Lauftag nach -- nur für die Gegenprobe
    heute = _arbeitstag_ab(date.fromisoformat(os.environ["ERP_KLICKTEST_HEUTE"]) if os.environ.get("ERP_KLICKTEST_HEUTE")
                           else datetime.fromtimestamp(echt, berlin).date())
    start = datetime.combine(heute, uhr.fromisoformat(uhrzeit), tzinfo=berlin).astimezone(timezone.utc)
    return f"{start.isoformat()}|{echt}"


def _tage_versatz_ms(marke: str) -> int:
    """Seit 1.9.242 (Nachtrag): aus der Marke von _uhr_marke() der Versatz der laufenden Uhr in ganzen Tagen (Millisekunden) -- der Tag
    des Starts gegen den echten Tag in Europe/Berlin; bei stehender Uhr ("…|fest") 0."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    start, _, echt = marke.partition("|")
    if echt == "fest":
        return 0
    berlin = ZoneInfo("Europe/Berlin")
    tage = (datetime.fromisoformat(start).astimezone(berlin).date() - datetime.fromtimestamp(float(echt), berlin).date()).days
    return tage * 86_400_000


async def _browser_tage(tab: "Tab") -> None:
    """Seit 1.9.242 (Nachtrag): ist die laufende Uhr der Instanz auf einen anderen Tag verschoben, geht der Browser dieses Tabs um dieselben
    ganzen Tage mit (Tab.browser_uhr(), die Uhrzeit bleibt die echte). Jede Stelle, die einen Tab anlegt, ruft das auf."""
    if _BROWSER_TAGE_MS:
        await tab.browser_uhr(_BROWSER_TAGE_MS)


def _arbeitstag_ab(tag):
    """Wie tests/uhr.py::arbeitstag_ab() (seit 1.9.242): Montag bis Freitag, kein gesetzlicher Feiertag in NRW, sonst der nächste solche Tag."""
    from datetime import timedelta
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app.planning import automatic_public_holidays
    while tag.weekday() >= 5 or tag in automatic_public_holidays("NW", [tag.year]):
        tag += timedelta(days=1)
    return tag


def _uhr_einsetzen() -> None:
    """Im Kindprozess, vor dem Import von app.main: die eine Uhr der App (app.berlin_time._utc_now)
    auf die Marke aus KLICKTEST_UHR setzen. Ohne die Variable bleibt die echte Uhr. Seit 1.8.126 mit "…|fest" eine stehende Uhr."""
    marke = os.environ.get(UHR_ENV)
    if not marke:
        return
    from datetime import datetime, timedelta

    start_text, echt_text = marke.split("|")
    start = datetime.fromisoformat(start_text)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app import berlin_time

    if echt_text == "fest":
        datei = os.environ.get(UHR_DATEI_ENV)
        if not datei:
            berlin_time._utc_now = lambda: start
            return
        pfad = Path(datei)

        def _gestellt():  # seit 1.9.209: Tab.uhr_stellen() stellt die stehende Uhr weiter
            try:
                return datetime.fromisoformat(pfad.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                return start

        berlin_time._utc_now = _gestellt
        return
    echt = float(echt_text)
    berlin_time._utc_now = lambda: start + timedelta(seconds=time.time() - echt)


ANZEIGE_ENV = "KLICKTEST_ANZEIGE"


def _anzeige_einsetzen() -> None:
    """Seit 1.8.126: im Server, nach der Uhr -- mit KLICKTEST_ANZEIGE (JSON {"version": …, "changelog": Pfad}) zeigt die Instanz
    eine feste Versionsnummer (Seitenleiste) und einen festen Changelog. Beide ändern sich mit jedem Commit (Regel 8); ohne das
    wiche in einem Bildvergleich über zwei Commits jedes Bild ab (scripts/bildgrundlage.py)."""
    roh = os.environ.get(ANZEIGE_ENV)
    if not roh:
        return
    anzeige = json.loads(roh)
    import app.main  # noqa: F401 -- dieselben Module, die uvicorn danach lädt
    from app import changelog
    from app.routers import pages

    if anzeige.get("version"):
        pages.templates.env.globals["app_version"] = anzeige["version"]
    if anzeige.get("changelog"):
        changelog.CHANGELOG_PATH = Path(anzeige["changelog"])


def _server_mit_uhr(host: str, port: int, log_config: str) -> None:
    """uvicorn im selben Prozess wie die gesetzte Uhr -- `python -m uvicorn` hätte sie nicht. Seit 1.8.115 mit der Spur (trace)."""
    _uhr_einsetzen()
    _anzeige_einsetzen()
    import uvicorn

    uvicorn.run("app.main:app", host=host, port=port, log_config=log_config, log_level="trace")


def _isolierte_umgebung(ordner: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("ERP_") and k != "DATABASE_URL"}
    env.update({
        "DATABASE_URL": "sqlite:///" + (ordner / "erp.db").as_posix(),
        "ERP_DATA_DIR": str(ordner / "data"),
        "ERP_SECRET_KEY": secrets.token_urlsafe(32),
        "ERP_ENV": "development",
        "ERP_TEST_FREMDSCHLUESSEL": "1",  # seit 1.9.363: die Instanz prüft Fremdschlüssel wie PostgreSQL (app/database.py::fremdschluessel_pruefen())
        "ERP_TEST_JOURNAL_SPEICHER": "1",  # seit 1.11.47: kein <db>-journal, das der Virenscanner beim Löschen offen hält (app/database.py::journal_im_speicher())
        "PYTHONIOENCODING": "utf-8",
    })
    return env


# ---------------------------------------------------------------------------
# Einstieg
# ---------------------------------------------------------------------------

def klicktest_main(befuellen, pruefen, *, beschreibung: str = "", uhr: str | None = None, zeitlimit_je_schritt: bool = False,
                   umgebung: dict | None = None, chrome_argumente: list[str] | None = None, silbentrennung: bool = False) -> int:
    """uhr: "HH:MM" -- die Instanz läuft heute ab dieser Uhrzeit (Europe/Berlin), siehe FESTE UHR oben; seit 1.8.126 auch
    "JJJJ-MM-TT HH:MM" -- eine stehende Uhr an diesem Tag. zeitlimit_je_schritt (seit 1.8.126): das Zeitlimit (--zeitlimit, Gegenprobe)
    gilt je Schritt, pruefen() setzt es mit tab.wachhund.neu_starten() zurück. umgebung (seit 1.8.126): weitere Variablen für Befüllen
    und Instanz. chrome_argumente (seit 1.8.126): weitere Schalter für Chrome (scripts/bildgrundlage.py: --disable-lcd-text). silbentrennung
    (seit 1.9.258): Trenndaten des installierten Chrome ins Profil (trenndaten_einlegen()), Tab.silbentrennung sagt, ob es sie gab."""
    parser = argparse.ArgumentParser(description=(beschreibung or "").strip().splitlines()[0] if beschreibung else None)
    parser.add_argument("--app-port", type=int, default=0)
    parser.add_argument("--cdp-port", type=int, default=0)
    parser.add_argument("--arbeitsordner", type=Path)
    parser.add_argument("--chrome")
    parser.add_argument("--offen-lassen", action="store_true")
    parser.add_argument("--wanduhr", metavar="HH:MM")
    parser.add_argument("--zeitlimit", type=float, metavar="SEK")
    parser.add_argument("--nur-befuellen", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.nur_befuellen:
        _befuellen_im_kindprozess(befuellen, args.nur_befuellen)
        return 0

    # Seit 1.8.108: Zeitlimit -- in einer Gegenprobe immer höchstens 2 min
    gegenprobe = gegenprobe_im_code()
    grenzen = [(args.zeitlimit, "--zeitlimit")] if args.zeitlimit else []
    if gegenprobe:
        grenzen.append((ZEITLIMIT_GEGENPROBE, f"Gegenprobe läuft, Marker {GEGENPROBE_MARKER} in {gegenprobe}"))
    wachhund = Wachhund(*min(grenzen)) if grenzen else None
    if wachhund:
        wachhund.je_schritt = zeitlimit_je_schritt
        print(f"Zeitlimit {int(wachhund.sekunden)} s{' je Schritt' if zeitlimit_je_schritt else ''} ({wachhund.grund})", flush=True)
        wachhund.starten()
    try:
        return _ablauf(befuellen, pruefen, args, uhr, wachhund, umgebung, chrome_argumente, silbentrennung)
    finally:
        if wachhund:  # ist er abgelaufen, endet der Prozess hier mit CODE_ZEITLIMIT -- auch wenn der Ablauf schon zurückkam,
            wachhund.anhalten()  # weil das Beenden seiner Kindprozesse ihn weiterlaufen ließ ("Befüllen fehlgeschlagen.")


def _ablauf(befuellen, pruefen, args, uhr: str | None, wachhund: "Wachhund | None", umgebung: dict | None = None,
            chrome_argumente: list[str] | None = None, silbentrennung: bool = False) -> int:
    ordner = klicktest_ordner(args.arbeitsordner, "erp-klicktest-")  # seit 1.9.185 nie direkt unter einem Laufwerk
    if ordner.exists() and any(ordner.iterdir()):
        raise SystemExit(f"Arbeitsordner ist nicht leer: {ordner}")
    for sub in ("data", "shots", "chrome-profile"):
        (ordner / sub).mkdir(parents=True, exist_ok=True)
    (ordner / MARKER).write_text("Wegwerf-Instanz eines Klicktests, darf gelöscht werden.\n", encoding="utf-8")
    app_port = args.app_port or _freier_port()
    cdp_port = args.cdp_port  # seit 1.9.85 sonst von Chrome gewählt (_chrome_port())
    env = _isolierte_umgebung(ordner)
    env.update(umgebung or {})
    uhrzeit = uhr or args.wanduhr
    if uhrzeit:
        env[UHR_ENV] = _uhr_marke(uhrzeit)
        global _BROWSER_TAGE_MS
        _BROWSER_TAGE_MS = _tage_versatz_ms(env[UHR_ENV])  # seit 1.9.242 (Nachtrag)
        if _BROWSER_TAGE_MS:
            print(f"Tag ohne Arbeit: Instanz und Browser {_BROWSER_TAGE_MS // 86_400_000} Tag(e) weiter (nächster Arbeitstag)")
    stehend = bool(uhrzeit) and " " in uhrzeit.strip()
    if stehend:  # seit 1.9.209: Tab.uhr_stellen() schreibt hierher, die Instanz liest von hier
        global _STEHENDE_UHR_DATEI
        _STEHENDE_UHR_DATEI = ordner / "uhr.txt"
        env[UHR_DATEI_ENV] = str(_STEHENDE_UHR_DATEI)
    print(f"Arbeitsordner {ordner}\nERP http://127.0.0.1:{app_port}  CDP {cdp_port or 'wählt Chrome'}"
          + (f"\nUhr der Instanz: {'steht auf' if stehend else 'heute ab'} {uhrzeit} (Europe/Berlin)" if uhrzeit else ""),
          flush=True)

    skript = Path(sys.argv[0]).resolve()
    seed_datei = ordner / "seed.json"
    befuellen_proc = subprocess.Popen([sys.executable, str(skript), "--nur-befuellen", str(seed_datei)], env=env, cwd=ROOT)
    if wachhund:
        wachhund.kinder.append(befuellen_proc)
    if befuellen_proc.wait() != 0 or not seed_datei.exists():
        print("Befüllen fehlgeschlagen.")
        return 2
    seed = json.loads(seed_datei.read_text(encoding="utf-8"))

    server = chrome = None
    verbindungen = ordner / VERBINDUNGEN_DATEI
    log_config = ordner / "uvicorn-log.json"
    log_config.write_text(json.dumps(log_konfiguration(verbindungen), indent=1), encoding="utf-8")
    try:
        def server_starten(port: int, kennung: str) -> subprocess.Popen:
            # Seit 1.8.115 mit --log-level trace: Verbindungsprotokoll je Instanz in verbindungen.log (siehe oben). Seit 1.9.85 mit
            # Kennung (/health), die Logs angehängt (ein zweiter Versuch schreibt hinter den ersten).
            env[INSTANZ_ENV] = kennung
            befehl = ([sys.executable, str(Path(__file__).resolve()), "--server-mit-uhr", "127.0.0.1", str(port), str(log_config)]
                      if uhrzeit else
                      [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port),
                       "--log-config", str(log_config), "--log-level", "trace"])
            with open(ordner / "server.out.log", "ab") as out, open(ordner / "server.err.log", "ab") as err:
                proc = subprocess.Popen(befehl, env=env, cwd=ROOT, stdout=out, stderr=err)
            if wachhund:
                wachhund.kinder.append(proc)
            return proc

        gestartet = _mit_eigenem_port(server_starten,
                                      lambda proc, port, kennung: _eigene_instanz_bereit(proc, f"http://127.0.0.1:{port}/health", kennung, 60),
                                      erster_port=app_port, fest=bool(args.app_port), name="ERP-Instanz")
        if gestartet is None:
            print(f"ERP-Instanz antwortet nicht, siehe {ordner / 'server.err.log'}")
            return 2
        server, app_port = gestartet

        if silbentrennung:  # seit 1.9.258
            global _SILBENTRENNUNG
            _SILBENTRENNUNG = trenndaten_einlegen(ordner / "chrome-profile")
            print("Silbentrennung: " + ("Trenndaten des installierten Chrome im Profil" if _SILBENTRENNUNG
                                        else f"keine Trenndaten unter {TRENNDATEN} -- Chrome trennt nicht"), flush=True)
        # Seit 1.9.85: ohne --cdp-port wählt Chrome den Port selbst (0) und nennt ihn in DevToolsActivePort (_chrome_port())
        chrome = subprocess.Popen([_chrome_pfad(args.chrome), "--headless=new", f"--remote-debugging-port={args.cdp_port or 0}",
                                   f"--user-data-dir={ordner / 'chrome-profile'}", "--no-first-run",
                                   "--no-default-browser-check", "--disable-extensions", *(chrome_argumente or []),
                                   "about:blank"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if wachhund:
            wachhund.kinder.append(chrome)
        if args.cdp_port:
            cdp_port = args.cdp_port if _warte_auf(f"http://127.0.0.1:{args.cdp_port}/json/version", 30) and chrome.poll() is None else None
        else:
            cdp_port = _chrome_port(chrome, ordner / "chrome-profile", 30)
        if cdp_port is None:
            print("Chrome antwortet nicht auf dem CDP-Port.")
            return 2
        print(f"Chrome CDP {cdp_port}", flush=True)
        (ordner / "pids.txt").write_text(f"server={server.pid} chrome={chrome.pid}\n", encoding="utf-8")
        try:
            ok = asyncio.run(_lauf(pruefen, seed, cdp_port, f"http://127.0.0.1:{app_port}", ordner / "shots", verbindungen, wachhund))
        except ChromeAntwortetNicht as exc:  # seit 1.11.48: die Meldung statt eines Tracebacks; nicht wie erwartet (1)
            print(f"Klicktest abgebrochen ({CHROME_STUMM}, siehe die Zeile XX oben) -- nicht wie erwartet.", flush=True)
            ok = False
        if not ok:
            print(f"Verbindungsprotokoll des Servers (uvicorn trace): {verbindungen}", flush=True)
        return 0 if ok else 1
    finally:
        if wachhund:
            wachhund.anhalten()
        if args.offen_lassen:
            print(f"Läuft weiter: {(ordner / 'pids.txt').read_text(encoding='utf-8').strip()}  "
                  "(beenden mit taskkill /PID <pid> /T /F)")
        else:
            for proc in (chrome, server):
                if proc is not None:
                    beenden(proc.pid)


async def _lauf(pruefen, seed, cdp_port: int, base_url: str, shots: Path, verbindungen: Path | None = None,
                wachhund: "Wachhund | None" = None) -> bool:
    import websockets

    ziele = json.load(urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/list"))
    seite = next(t for t in ziele if t["type"] == "page")
    p = Pruefungen()
    async with websockets.connect(seite["webSocketDebuggerUrl"], max_size=64_000_000) as ws:
        tab = Tab(ws, base_url, shots, cdp_port, verbindungen)
        tab.wachhund = wachhund  # seit 1.8.126, für zeitlimit_je_schritt
        tab.silbentrennung = _SILBENTRENNUNG  # seit 1.9.258
        p.netz = tab.netz  # seit 1.8.97
        for domain in ("Page", "Runtime", "Network"):
            await tab.cmd(f"{domain}.enable")
        await _browser_tage(tab)  # seit 1.9.242 (Nachtrag)
        await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source=ANTWORT_RUECKHALT)  # seit 1.8.95, vor dem Zähler
        await tab.cmd("Page.addScriptToEvaluateOnNewDocument", source=ANFRAGEN_ZAEHLER)  # seit 1.8.94
        await tab.fenster(1400, 1000)
        ok = await _pruefen_und_melden(pruefen, tab, seed, p)
    print(f"{p.ergebnisse.count(True)} von {len(p.ergebnisse)} Prüfungen wie erwartet"
          + ("" if not tab.nicht_geladen else f", nicht geladen: {tab.nicht_geladen}") + f". Screenshots: {shots}")
    return ok


async def _pruefen_und_melden(pruefen, tab: Tab, seed, p: Pruefungen) -> bool:
    """Seit 1.8.97: führt pruefen() aus; endet der Lauf nicht wie erwartet (eine Abweichung, eine Seite nicht geladen oder eine
    Ausnahme), druckt es danach das Netzprotokoll -- auch ohne Änderung seit der letzten Meldung. Eine Ausnahme geht danach weiter."""
    fehler = None
    try:
        await pruefen(tab, seed, p)
    except Exception as exc:
        fehler = exc
    ok = fehler is None and all(p.ergebnisse) and not tab.nicht_geladen
    if not ok:
        try:
            await asyncio.wait_for(tab.netz_melden("--  Netzwerk am Ende des Laufs (nicht wie erwartet):", immer=True), 15)
        except Exception as exc:
            print(f"--  Netzprotokoll am Ende nicht lesbar ({type(exc).__name__})", flush=True)
    # Seit 1.8.115: der Ausgang jeder zuvor als offen gemeldeten Anfrage, auch nach einem erfolgreichen Lauf.
    try:
        await asyncio.wait_for(tab.nachlesen(), 15)
    except Exception:
        pass
    ausgang = tab.netz.ausgang_bericht()
    if ausgang:
        print("\n".join(["--  Netzwerk: Ausgang der als offen gemeldeten Anfragen am Ende des Laufs:", *ausgang]), flush=True)
    if fehler is not None:
        raise fehler
    return ok


if __name__ == "__main__" and len(sys.argv) == 5 and sys.argv[1] == "--server-mit-uhr":
    _server_mit_uhr(sys.argv[2], int(sys.argv[3]), sys.argv[4])
