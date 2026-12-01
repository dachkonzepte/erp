"""Klicktest: Warnungen der NAS-Sicherung auf „Start“ (1.11.62, NAS-Sicherung N-2; Archiv „NAS-Sicherung“).

Die Instanz liest die Statusdateien aus einem Ordner des Klicktests (DK_SICHERUNG_STATUS); die Uhr steht auf dem 02.12.2026, 11:00 Uhr (Berlin).

    alles in Ordnung   Admin mit E-Mail auf der Mitarbeiterkarte: kein Hinweis
    Warnungen          Abholung seit zwei Tagen nicht, Adresse gesperrt, Fehlversuche: der Hinweis nennt jeden Grund als eigene Zeile, als Text (kein Markup)
    Büro – Finanzen    kein Hinweis und keine Anfrage an /api/betrieb/sicherung
    412 px, dunkel     der Hinweis läuft nicht über

AUFRUF (aus dem Projektordner):

    .venv\\Scripts\\python.exe scripts\\klicktest_sicherung_hinweis.py [--app-port N] [--cdp-port N]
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

ORDNER: Path | None = None        # Ordner der Statusdateien, angelegt erst beim Start (nicht beim Import)
UHR = "2026-12-02 11:00"          # Berlin; in UTC 10:00
HINWEIS = "document.getElementById('sicherungHinweis')"
SICHTBAR = f"(()=>{{const h={HINWEIS};return !!h&&getComputedStyle(h).display!=='none'&&h.offsetParent!==null}})()"
ZEILEN = "[...document.querySelectorAll('#sicherungListe li')].map(li=>li.textContent)"
GELADEN = "document.getElementById('widgets')&&document.getElementById('widgets').children.length>0"


def _schreiben(teil: str, daten: dict) -> None:
    (ORDNER / teil).mkdir(parents=True, exist_ok=True)
    (ORDNER / teil / "status.json").write_text(json.dumps(daten), encoding="ascii")


def _lauf(beginn: str, ende: str, rc: int = 0, gelungen: tuple[str, str] | None = None) -> dict:
    g = (beginn, ende) if rc == 0 else gelungen
    return {"fassung": 1, "letzte": {"beginn": beginn, "ende": ende, "rc": rc}, "gelungen": None if g is None else {"beginn": g[0], "ende": g[1]}}


def _pruefung(**mehr) -> dict:
    daten = {"fassung": 1, "zeit": "2026-12-02T09:05:00Z", "letzte_anmeldung": "2026-12-02T04:30:00Z", "fehlversuche": 0, "letzter_fehlversuch": None,
             "gesperrt": False, "gesperrt_bis": None, "ablehnungen": 0, "letzte_ablehnung": None, "fehler": []}
    daten.update(mehr)
    return daten


def alles_gut() -> None:
    sicherung = _lauf("2026-12-02T02:00:01Z", "2026-12-02T02:04:10Z")
    sicherung["letzte"]["art"] = "zeitplan"                         # seit 1.11.64: Art der Sicherung, die nächtliche aus dem Zeitplan
    sicherung["zeitplan"] = dict(sicherung["gelungen"])
    _schreiben("sicherung", sicherung)
    _schreiben("abholung", _lauf("2026-12-02T04:30:02Z", "2026-12-02T04:31:40Z"))
    _schreiben("pruefung", _pruefung())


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
    alles_gut()
    await tab.anmelden(seed["anna"])
    p.pruefe("alles gut: Start geladen", await tab.oeffnen("/", GELADEN), True)
    await tab.warte_auf_ruhe()
    p.pruefe("alles gut: kein Hinweis", await tab.js(SICHTBAR), False)

    _schreiben("abholung", _lauf("2026-11-30T04:30:02Z", "2026-11-30T04:31:40Z"))
    _schreiben("pruefung", _pruefung(fehlversuche=6, letzter_fehlversuch="2026-12-02T08:58:00Z", gesperrt=True, gesperrt_bis="2026-12-02T11:00:00Z"))
    await tab.js("localStorage.setItem('erp_theme','light')")
    p.pruefe("Warnungen: Start geladen", await tab.oeffnen("/?neu=1", GELADEN), True)
    await tab.warte_auf_ruhe()
    p.pruefe("Warnungen: Hinweis sichtbar", await tab.js(SICHTBAR), True)
    p.pruefe("Warnungen: je Grund eine Zeile", await tab.js(ZEILEN), [
        "Seit über 26 Stunden hat das NAS keine Sicherung abgeholt (zuletzt 30.11.2026, 05:31 Uhr).",
        "6 Fehlversuche mit dem Passwort von nasbackup seit der letzten Anmeldung (zuletzt 02.12.2026, 09:58 Uhr).",
        "Die Adresse des NAS ist in fail2ban gesperrt bis 02.12.2026, 12:00 Uhr – damit auch SSH aus dem Büro. Entsperren über die Konsole im IONOS "
        "Cloud Panel (Archiv „NAS-Sicherung“, Abschnitt „Entsperren“).",
    ])
    p.pruefe("Warnungen: nur Text, kein Markup in der Liste", await tab.js("document.querySelectorAll('#sicherungListe li *').length"), 0)
    await tab.bild("sicherung_hinweis_hell")

    await tab.js("localStorage.setItem('erp_theme','dark')")
    await tab.fenster(412, 900, mobil=True)
    p.pruefe("412 px dunkel: Start geladen", await tab.oeffnen("/?neu=2", GELADEN), True)
    await tab.warte_auf_ruhe()
    p.pruefe("412 px dunkel: Hinweis sichtbar", await tab.js(SICHTBAR), True)
    p.pruefe("412 px dunkel: nichts läuft über", await tab.ueberlauf(), [])
    await tab.bild("sicherung_hinweis_412_dunkel")
    await tab.fenster(1440, 900)
    await tab.js("localStorage.setItem('erp_theme','light')")

    await tab.anmelden(seed["bea"])
    marke = len(tab.netz.verlauf)
    p.pruefe("Büro – Finanzen: Start geladen", await tab.oeffnen("/?neu=3", GELADEN), True)
    await tab.warte_auf_ruhe()
    p.pruefe("Büro – Finanzen: kein Hinweis", await tab.js(SICHTBAR), False)
    p.pruefe("Büro – Finanzen: keine Anfrage an die Schnittstelle", tab.netz.suche(r"/api/betrieb/sicherung$", "GET", ab=marke), [])
    p.pruefe("keine JS-Fehler", tab.fehler, [])


if __name__ == "__main__":
    ORDNER = Path(tempfile.mkdtemp(prefix="erp-kt-sicherung-"))
    try:
        rc = klicktest_main(befuellen, pruefen, beschreibung=__doc__, uhr=UHR, umgebung={"DK_SICHERUNG_STATUS": str(ORDNER)})
    finally:
        shutil.rmtree(ORDNER, ignore_errors=True)
    sys.exit(rc)
