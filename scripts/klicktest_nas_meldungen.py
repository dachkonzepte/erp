"""Klicktest: wöchentlicher Hinweis „Meldungen des NAS ansehen“ auf „Start“ (1.11.81, NAS-Sicherung N-3c, NAS-7; Archiv „NAS-Sicherung“).

Die Instanz liest die Statusdateien aus einem Ordner des Klicktests (DK_SICHERUNG_STATUS, alles in Ordnung); die Uhr steht auf Montag, 07.12.2026,
09:00 Uhr (Berlin) und wird nur über tab.uhr_stellen() weitergestellt.

    Montag              Admin: Hinweis mit Text vom Server, „Erledigt“ -> weg, auch nach dem Neuladen, Eintrag in der Historie
    Rest der Woche      Samstag: kein Hinweis (die Woche ist erledigt)
    nächster Montag     der Hinweis ist wieder da
    Seite von letzter   Seite am 14.12. geladen, Uhr auf den 21.12., „Erledigt“: Meldung „Diese Woche ist vorbei …“, der Hinweis zeigt die neue Woche; dann
    Woche               „Erledigt“ für sie
    Büro – Finanzen     kein Hinweis und keine Anfrage an /api/betrieb/sicherung
    412 px, dunkel      der Hinweis läuft nicht über

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_nas_meldungen.py [--app-port N] [--cdp-port N]
        [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]

Optionen, Ablauf, Rückgabecode und Regeln (isolierte Wegwerf-Datenbank, Prozesse nur über die eigene PID beenden): siehe
scripts/cdp_klicktest.py. Dauer unter einer Minute.
"""

import json
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import klicktest_main  # noqa: E402

ORDNER: Path | None = None        # Ordner der Statusdateien, angelegt erst beim Start (nicht beim Import)
UHR = "2026-12-07 09:00"          # Montag, Berlin; in UTC 08:00
HINWEIS = "document.getElementById('nasMeldungen')"
SICHTBAR = f"(()=>{{const h={HINWEIS};return !!h&&getComputedStyle(h).display!=='none'&&h.offsetParent!==null}})()"
TEXT = "document.getElementById('nasMeldungenText').textContent"
MELDUNG = "document.getElementById('nasMeldungenMeldung').textContent"
KNOPF = "document.querySelector('#nasMeldungen [data-klick=\"nas-meldungen-erledigt\"]')"
GELADEN = "document.getElementById('widgets')&&document.getElementById('widgets').children.length>0"
ERWARTET_TEXT = ("Einmal je Woche in UGOS nachsehen: die Benachrichtigungen, Speicher und Laufwerke, in „Sync & Backup“ die Aufgabe „Imagesicherung“ und "
                 "die Schnappschüsse. Danach „Erledigt“ – der Hinweis kommt am nächsten Montag wieder.")


def _z(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def alles_gut(jetzt_utc: datetime) -> None:
    """Statusdateien ohne Grund für eine Warnung, passend zur Uhr (Sicherung 02:00 UTC desselben Tags, Abholung 04:30, Prüfung vor 5 Minuten)."""
    tag = jetzt_utc.replace(hour=0, minute=0, second=0)
    st = tag.strftime("%Y%m%d") + "-020000"

    def lauf(beginn, ende, stempel=None):
        d = {"beginn": _z(beginn), "ende": _z(ende)}
        if stempel:
            d["stempel"] = stempel
        return d

    sicherung = {"fassung": 1, "letzte": {**lauf(tag + timedelta(hours=2), tag + timedelta(hours=2, minutes=4), st), "rc": 0, "art": "zeitplan"},
                 "gelungen": lauf(tag + timedelta(hours=2), tag + timedelta(hours=2, minutes=4), st),
                 "zeitplan": lauf(tag + timedelta(hours=2), tag + timedelta(hours=2, minutes=4), st)}
    abholung = {"fassung": 1, "letzte": {**lauf(tag + timedelta(hours=4, minutes=30), tag + timedelta(hours=4, minutes=31)), "rc": 0},
                "gelungen": lauf(tag + timedelta(hours=4, minutes=30), tag + timedelta(hours=4, minutes=31))}
    pruefung = {"fassung": 1, "zeit": _z(jetzt_utc - timedelta(minutes=5)), "letzte_anmeldung": _z(tag + timedelta(hours=4, minutes=30)),
                "fehlversuche": 0, "letzter_fehlversuch": None, "gesperrt": False, "gesperrt_bis": None, "ablehnungen": 0, "letzte_ablehnung": None,
                "fehler": []}
    for teil, daten in (("sicherung", sicherung), ("abholung", abholung), ("pruefung", pruefung)):
        (ORDNER / teil).mkdir(parents=True, exist_ok=True)
        (ORDNER / teil / "status.json").write_text(json.dumps(daten), encoding="ascii")


def befuellen(db, k):
    from app.models import AppUser, Employee, EmployeeProfile

    ma = Employee(first_name="Anna", last_name="Admin", active=True)
    db.add(ma); db.flush()
    db.add(EmployeeProfile(employee_id=ma.id, email="anna@example.invalid"))
    anna = AppUser(username="anna", display_name="Anna Admin", role="admin", password_hash=k.passwort(), employee_id=ma.id)
    mb = Employee(first_name="Bea", last_name="Büro", active=True)
    db.add(mb); db.flush()
    bea = AppUser(username="bea", display_name="Bea Büro", role="buero_finanzen", password_hash=k.passwort(), employee_id=mb.id)
    db.add_all([anna, bea]); db.flush()
    return {"anna": k.cookies(anna), "bea": k.cookies(bea), "uhr_ms": k.uhr_ms()}


async def _start(tab, p, was: str, adresse: str) -> None:
    p.pruefe(f"{was}: Start geladen", await tab.oeffnen(adresse, GELADEN), True)
    await tab.warte_auf_ruhe()


async def pruefen(tab, seed, p):
    montag_ms = seed["uhr_ms"]
    tag_ms = 86_400_000

    async def uhr(ms):
        await tab.uhr_stellen(ms)
        alles_gut(datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None))

    await uhr(montag_ms)
    await tab.anmelden(seed["anna"])
    await _start(tab, p, "Montag", "/")
    await tab.js("localStorage.setItem('erp_theme','light')")       # erst mit einer Seite des ERP gibt es dessen localStorage
    await _start(tab, p, "Montag hell", "/?hell=1")
    p.pruefe("Montag: Hinweis sichtbar", await tab.js(SICHTBAR), True)
    p.pruefe("Montag: Text vom Server", await tab.js(TEXT), ERWARTET_TEXT)
    p.pruefe("Montag: keine Warnung der Sicherung", await tab.js("document.getElementById('sicherungHinweis').classList.contains('hidden')"), True)
    p.pruefe("Montag: nur Text, kein Markup im Text", await tab.js("document.querySelectorAll('#nasMeldungenText *').length"), 0)
    await tab.bild("nas_meldungen_hell")
    marke = len(tab.netz.verlauf)
    await tab.js(f"{KNOPF}.click();true")
    await tab.warte_auf_ruhe()
    p.pruefe("Montag: „Erledigt“ ging als POST hinaus", len(tab.netz.suche(r"/api/betrieb/nas-meldungen/erledigt$", "POST", ab=marke)), 1)
    p.pruefe("Montag: nach „Erledigt“ weg", await tab.js(SICHTBAR), False)
    p.pruefe("Montag: keine Meldung", await tab.js(MELDUNG), "")
    await _start(tab, p, "Montag neu geladen", "/?neu=1")
    p.pruefe("Montag neu geladen: weg", await tab.js(SICHTBAR), False)
    historie = await tab.js("api('/api/audit-logs?entity_type=NAS-Meldungen').then(r=>(r.items||r).map(z=>[z.action,z.entity_label,z.actor_name]))")
    p.pruefe("Historie: ein Eintrag mit Woche und Konto", historie, [["nachgesehen und erledigt", "Woche ab 07.12.2026", "Anna Admin"]])

    await uhr(montag_ms + 5 * tag_ms)                                # Samstag, 12.12.
    await _start(tab, p, "Samstag", "/?neu=2")
    p.pruefe("Samstag: kein Hinweis (Woche erledigt)", await tab.js(SICHTBAR), False)

    await uhr(montag_ms + 7 * tag_ms)                                # Montag, 14.12.
    await _start(tab, p, "nächster Montag", "/?neu=3")
    p.pruefe("nächster Montag: Hinweis wieder da", await tab.js(SICHTBAR), True)

    await uhr(montag_ms + 14 * tag_ms)                               # Montag, 21.12. -- die Seite zeigt noch den 14.12.
    await tab.js(f"{KNOPF}.click();true")
    await tab.warte_auf_ruhe()
    p.pruefe("Seite von letzter Woche: Meldung", await tab.js(MELDUNG), "Diese Woche ist vorbei – der Hinweis gilt jetzt der neuen Woche.")
    p.pruefe("Seite von letzter Woche: Hinweis zeigt die neue Woche", await tab.js(SICHTBAR), True)
    await tab.js(f"{KNOPF}.click();true")
    await tab.warte_auf_ruhe()
    p.pruefe("neue Woche: erledigt", await tab.js(SICHTBAR), False)
    historie = await tab.js("api('/api/audit-logs?entity_type=NAS-Meldungen').then(r=>(r.items||r).map(z=>z.entity_label))")
    p.pruefe("Historie: die Wochen 07.12. und 21.12., nicht 14.12.", sorted(historie), ["Woche ab 07.12.2026", "Woche ab 21.12.2026"])

    await uhr(montag_ms + 21 * tag_ms)                               # Montag, 28.12.
    await tab.js("localStorage.setItem('erp_theme','dark')")
    await tab.fenster(412, 900, mobil=True)
    await _start(tab, p, "412 px dunkel", "/?neu=4")
    p.pruefe("412 px dunkel: Hinweis sichtbar", await tab.js(SICHTBAR), True)
    p.pruefe("412 px dunkel: nichts läuft über", await tab.ueberlauf(), [])
    await tab.bild("nas_meldungen_412_dunkel")
    await tab.fenster(1440, 900)
    await tab.js("localStorage.setItem('erp_theme','light')")

    await tab.anmelden(seed["bea"])
    marke = len(tab.netz.verlauf)
    await _start(tab, p, "Büro – Finanzen", "/?neu=5")
    p.pruefe("Büro – Finanzen: kein Hinweis", await tab.js(SICHTBAR), False)
    p.pruefe("Büro – Finanzen: keine Anfrage an die Schnittstelle", tab.netz.suche(r"/api/betrieb/", None, ab=marke), [])
    p.pruefe("keine JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    ORDNER = Path(tempfile.mkdtemp(prefix="erp-kt-nas-meldungen-"))
    try:
        rc = klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr=UHR, umgebung={"DK_SICHERUNG_STATUS": str(ORDNER)})
    finally:
        shutil.rmtree(ORDNER, ignore_errors=True)
    sys.exit(rc)
