"""Klicktest: Warnungen zu den Zertifikaten auf „Start“ (1.11.85; Archiv „Zertifikate“).

Die Instanz liest den Status des Prüfers aus einem Ordner des Klicktests (DK_ZERTIFIKATE_STATUS); die Uhr steht auf dem 21.12.2026, 11:00 Uhr (Berlin).
Die Namen unter example.test sind erfunden.

    Status fehlt       der Hinweis nennt, dass die Prüfung nicht eingerichtet ist
    alles in Ordnung   Admin mit E-Mail auf der Mitarbeiterkarte: kein Hinweis
    Warnungen          Kette eines Zertifikats für zwei Namen (eine Zeile), weniger als ein Viertel der Laufzeit, certbot an zwei Prüftagen gescheitert:
                       je Grund eine Zeile, als Text (kein Markup)
    412 px, dunkel     der Hinweis läuft nicht über
    Büro – Finanzen    kein Hinweis und keine Anfrage an /api/betrieb/zertifikate

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_zertifikate_hinweis.py [--app-port N] [--cdp-port N]
        [--arbeitsordner PFAD] [--chrome PFAD] [--offen-lassen]

Optionen, Ablauf, Rückgabecode und Regeln (isolierte Wegwerf-Datenbank, Prozesse nur über die eigene PID beenden): siehe
scripts/cdp_klicktest.py. Dauer unter einer Minute.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_klicktest import klicktest_main  # noqa: E402

ORDNER: Path | None = None        # Ordner des Status, angelegt erst beim Start (nicht beim Import)
UHR = "2026-12-21 11:00"          # Berlin; in UTC 10:00
HINWEIS = "document.getElementById('zertifikateHinweis')"
SICHTBAR = f"(()=>{{const h={HINWEIS};return !!h&&getComputedStyle(h).display!=='none'&&h.offsetParent!==null}})()"
ZEILEN = "[...document.querySelectorAll('#zertifikateListe li')].map(li=>li.textContent)"
GELADEN = "document.getElementById('widgets')&&document.getElementById('widgets').children.length>0"
FP = {"app": "a" * 64, "haupt": "b" * 64, "kunde": "c" * 64, "web": "d" * 64}


def _name(name: str, fp: str, ab: str = "2026-11-21T05:00:00Z", bis: str = "2027-02-19T05:00:00Z", fehler=None, code=None) -> dict:
    return {"name": name, "fehler": fehler, "code": code, "gueltig_ab": ab, "gueltig_bis": bis, "fingerabdruck": fp}


def _status(namen: list[dict] | None = None, **certbot) -> dict:
    c = {"timer_aktiviert": "enabled", "timer_zustand": "active", "ergebnis": "success", "letzter_lauf": "2026-12-21T03:12:00Z", "gescheitert_tage": 0,
         "gescheitert_am": None, "fehler": None}
    c.update(certbot)
    namen = namen or [_name("app.example.test", FP["app"]), _name("example.test", FP["haupt"]), _name("www.example.test", FP["haupt"]),
                      _name("kunde.example.test", FP["kunde"]), _name("web.example.test", FP["web"])]
    return {"fassung": 1, "zeit": "2026-12-21T05:20:31Z", "adresse": "127.0.0.1:443", "namen": namen, "certbot": c}


def _schreiben(daten: dict) -> None:
    """Der Ordner des Status (DK_ZERTIFIKATE_STATUS) entsteht erst hier -- bis dahin fehlt der Status."""
    (ORDNER / "status").mkdir(parents=True, exist_ok=True)
    (ORDNER / "status" / "status.json").write_text(json.dumps(daten), encoding="ascii")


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
    return {"anna": k.cookies(anna), "bea": k.cookies(bea)}


async def pruefen(tab, seed, p):
    await tab.anmelden(seed["anna"])
    p.pruefe("Status fehlt: Start geladen", await tab.oeffnen("/", GELADEN), True)
    await tab.warte_auf_ruhe()
    p.pruefe("Status fehlt: Hinweis sichtbar", await tab.js(SICHTBAR), True)
    p.pruefe("Status fehlt: eine Zeile", await tab.js(ZEILEN), [
        "Der Status der Prüfung der Zertifikate fehlt oder ist nicht lesbar – die Prüfung ist nicht vollständig eingerichtet (Server-Schritte "
        "Zertifikate)."])

    _schreiben(_status())
    p.pruefe("alles gut: Start geladen", await tab.oeffnen("/?neu=1", GELADEN), True)
    await tab.warte_auf_ruhe()
    p.pruefe("alles gut: kein Hinweis", await tab.js(SICHTBAR), False)

    _schreiben(_status([_name("app.example.test", FP["app"]), _name("example.test", FP["haupt"], fehler="kette", code=20),
                        _name("www.example.test", FP["haupt"], fehler="kette", code=20), _name("kunde.example.test", FP["kunde"]),
                        _name("web.example.test", FP["web"], ab="2026-10-02T12:00:00Z", bis="2026-12-31T12:00:00Z")],
                       ergebnis="exit-code", gescheitert_tage=2, gescheitert_am="2026-12-21"))
    await tab.js("localStorage.setItem('erp_theme','light')")
    p.pruefe("Warnungen: Start geladen", await tab.oeffnen("/?neu=2", GELADEN), True)
    await tab.warte_auf_ruhe()
    p.pruefe("Warnungen: Hinweis sichtbar", await tab.js(SICHTBAR), True)
    p.pruefe("Warnungen: je Grund eine Zeile", await tab.js(ZEILEN), [
        "Das Zertifikat für example.test und www.example.test gilt nicht – die Kette ist unvollständig oder der Aussteller unbekannt.",
        "Das Zertifikat für web.example.test läuft am 31.12.2026 ab (noch 10 Tage) – weniger als ein Viertel seiner Laufzeit von 90 Tagen; certbot hätte "
        "es bei einem Drittel erneuern sollen.",
        "certbot ist an 2 Prüftagen in Folge gescheitert (letzter Lauf 21.12.2026, 04:12 Uhr, Ergebnis exit-code) – der Grund steht im Journal des "
        "Servers.",
    ])
    p.pruefe("Warnungen: nur Text, kein Markup in der Liste", await tab.js("document.querySelectorAll('#zertifikateListe li *').length"), 0)
    p.pruefe("Warnungen: Überschrift", await tab.js(f"{HINWEIS}.querySelector('strong').textContent"), "Zertifikate")
    await tab.bild("zertifikate_hinweis_hell")

    await tab.js("localStorage.setItem('erp_theme','dark')")
    await tab.fenster(412, 900, mobil=True)
    p.pruefe("412 px dunkel: Start geladen", await tab.oeffnen("/?neu=3", GELADEN), True)
    await tab.warte_auf_ruhe()
    p.pruefe("412 px dunkel: Hinweis sichtbar", await tab.js(SICHTBAR), True)
    p.pruefe("412 px dunkel: nichts läuft über", await tab.ueberlauf(), [])
    await tab.bild("zertifikate_hinweis_412_dunkel")
    await tab.fenster(1440, 900)
    await tab.js("localStorage.setItem('erp_theme','light')")

    await tab.anmelden(seed["bea"])
    marke = len(tab.netz.verlauf)
    p.pruefe("Büro – Finanzen: Start geladen", await tab.oeffnen("/?neu=4", GELADEN), True)
    await tab.warte_auf_ruhe()
    p.pruefe("Büro – Finanzen: kein Hinweis", await tab.js(SICHTBAR), False)
    p.pruefe("Büro – Finanzen: keine Anfrage an die Schnittstelle", tab.netz.suche(r"/api/betrieb/zertifikate$", "GET", ab=marke), [])
    p.pruefe("keine JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    ORDNER = Path(tempfile.mkdtemp(prefix="erp-kt-zertifikate-"))
    try:
        rc = klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr=UHR, umgebung={"DK_ZERTIFIKATE_STATUS": str(ORDNER / "status")})
    finally:
        shutil.rmtree(ORDNER, ignore_errors=True)
    sys.exit(rc)
