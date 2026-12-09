"""Version 1.11.85 (Zertifikate, Antworten des Betriebs vom 09.12.2026): die Warnungen zu den Zertifikaten im ERP -- app/zertifikate.py liest den Status
des Prüfers (scripts/server/dk_zertifikate_pruefen.py, test_v872) ohne Datenbank und bewertet ihn: weniger als ein Viertel der Laufzeit (Antwort a),
abgelaufen, gilt nicht, nicht erreichbar, certbot.timer läuft nicht, certbot an zwei Prüftagen in Folge gescheitert (Antwort c), Prüfung zu alt.
GET /api/betrieb/zertifikate nur für den Admin, Hinweis „Zertifikate“ auf „Start“, Mail an die Admins über scripts/sicherung_melden.py (Antwort b).
Namen unter example.test sind erfunden; die Namen des Betriebs nur, wo der Prüfer sie fest hat.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app import berlin_time
from app import zertifikate as zt
from app.email_dispatch import DISPATCH_TYPES, INTERNE_MAILS, OHNE_FIRMENANGABEN
from app.email_sending import update_smtp_settings
from app.models import AppUser, EmailDispatch, Employee, EmployeeProfile
from app.routers.betrieb import router as betrieb_router

ROOT = Path(__file__).resolve().parents[1]
JETZT = datetime(2026, 12, 21, 10, 0, 0)          # naives UTC, 11:00 Uhr in Berlin
TAG = timedelta(days=1)
FP = {n: f"{i:x}" * 64 for i, n in enumerate(("app", "haupt", "kunde", "web"), start=10)}   # erfundene Fingerabdrücke, je Zertifikat einer

_spec = importlib.util.spec_from_file_location("dk_zertifikate_pruefen_v873", ROOT / "scripts" / "server" / "dk_zertifikate_pruefen.py")
pruefer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pruefer)


def _z(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _name(name, fp, ab, bis, fehler=None, code=None):
    return {"name": name, "fehler": fehler, "code": code, "gueltig_ab": None if ab is None else _z(ab), "gueltig_bis": None if bis is None else _z(bis),
            "fingerabdruck": fp}


def _certbot(**mehr):
    daten = {"timer_aktiviert": "enabled", "timer_zustand": "active", "ergebnis": "success", "letzter_lauf": _z(JETZT - timedelta(hours=7)),
             "gescheitert_tage": 0, "gescheitert_am": None, "fehler": None}
    daten.update(mehr)
    return daten


def _status(namen=None, certbot=None, zeit=JETZT - timedelta(hours=4, minutes=40)):
    """Alles in Ordnung: vier Zertifikate mit 90 Tagen Laufzeit, je 60 Tage übrig; dachkonzepte.gmbh und www teilen sich eines."""
    if namen is None:
        ab, bis = JETZT - 30 * TAG, JETZT + 60 * TAG
        namen = [_name("app.example.test", FP["app"], ab, bis), _name("example.test", FP["haupt"], ab, bis),
                 _name("www.example.test", FP["haupt"], ab, bis), _name("kunde.example.test", FP["kunde"], ab, bis),
                 _name("web.example.test", FP["web"], ab, bis)]
    return {"fassung": 1, "zeit": _z(zeit), "adresse": "127.0.0.1:443", "namen": namen, "certbot": certbot or _certbot()}


def _schreiben(basis: Path, daten) -> None:
    basis.mkdir(parents=True, exist_ok=True)
    (basis / "status.json").write_bytes((daten if isinstance(daten, str) else json.dumps(daten)).encode("utf-8"))


@pytest.fixture
def basis(tmp_path):
    b = tmp_path / "dk-zertifikate"
    _schreiben(b, _status())
    return b


def _gruende(b, jetzt=JETZT):
    return [(g.art, g.text) for g in zt.gruende(jetzt, b)]


def _arten(b, jetzt=JETZT):
    return [g.art for g in zt.gruende(jetzt, b)]


# --- 1. Ordner und Status ------------------------------------------------------------------------------------------------------------------------

def test_ordner(monkeypatch, tmp_path):
    monkeypatch.setenv("DK_ZERTIFIKATE_STATUS", str(tmp_path))
    assert zt.ordner() == tmp_path
    monkeypatch.delenv("DK_ZERTIFIKATE_STATUS")
    monkeypatch.setenv("ERP_ENV", "test")
    assert zt.ordner() is None and zt.gruende(JETZT) == []
    monkeypatch.setenv("ERP_ENV", "production")
    assert zt.ordner() == Path("/var/lib/dk-zertifikate")


def test_alles_in_ordnung(basis):
    assert _gruende(basis) == []


def test_status_fehlt(tmp_path):
    assert _gruende(tmp_path / "leer") == [("status", "Der Status der Prüfung der Zertifikate fehlt oder ist nicht lesbar – die Prüfung ist nicht "
                                                      "vollständig eingerichtet (Server-Schritte Zertifikate).")]


def _kaputt(**aenderung):
    daten = _status()
    for schluessel, wert in aenderung.items():
        ziel, _, feld = schluessel.partition("__")
        if feld:
            if ziel == "certbot":
                daten["certbot"][feld] = wert
            else:
                daten["namen"][0][feld] = wert
        else:
            daten[ziel] = wert
    return daten


@pytest.mark.parametrize("daten", [
    "kein json", '{"fassung": 1, "zeit": "\u00e4"}', "[]", json.dumps({**_status(), "fassung": 2}),
    _kaputt(zeit="2026-12-21 10:00"), _kaputt(zeit="2026-13-21T10:00:00Z"), _kaputt(namen=[]), _kaputt(namen="x"),
    _kaputt(namen=[_name("a.example.test", None, None, None, "verbindung")] * 2),
    _kaputt(namen__fehler="unbekannt"), _kaputt(namen__fingerabdruck=None), _kaputt(namen__code=True), _kaputt(namen__code=-1), _kaputt(namen__gueltig_ab=None),
    _kaputt(namen__gueltig_bis=_z(JETZT - 40 * TAG)), _kaputt(namen__fingerabdruck="ABC"), _kaputt(namen__name="App.Example.test"),
    _kaputt(namen__name="x" * 30 + ".example.test"), _kaputt(namen__name="localhost"), _kaputt(adresse="127.0.0.1:443; rm"),
    _kaputt(certbot=None), _kaputt(certbot__fehler="anders"), _kaputt(certbot__gescheitert_tage=-1), _kaputt(certbot__gescheitert_tage="2"),
    _kaputt(certbot__gescheitert_am="gestern"), _kaputt(certbot__ergebnis="Exit Code"), _kaputt(certbot__letzter_lauf="gestern"),
])
def test_status_kaputt(basis, daten):
    _schreiben(basis, daten)
    assert _arten(basis) == ["status"]


def test_status_zu_gross(basis):
    _schreiben(basis, json.dumps(_status()) + " " * 70000)
    assert _arten(basis) == ["status"]


def test_pruefung_zu_alt(basis):
    _schreiben(basis, _status(zeit=JETZT - timedelta(hours=26)))
    assert _arten(basis) == []
    _schreiben(basis, _status(zeit=JETZT - timedelta(hours=26, seconds=1)))
    assert _gruende(basis) == [("pruefung-alt", "Die Prüfung der Zertifikate ist seit über 26 Stunden nicht gelaufen (zuletzt 20.12.2026, 08:59 Uhr).")]


# --- 2. Ablauf: ein Viertel der Laufzeit (Antwort a) ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("laufzeit", [90, 64, 45])
def test_grenze_ein_viertel_der_laufzeit(basis, laufzeit):
    """Bei 90, 64 und 45 Tagen Laufzeit: der Hinweis kommt erst unter einem Viertel (22,5 / 16 / 11,25 Tage), nicht schon beim Drittel, bei dem certbot
    4.0.0 erneuert."""
    viertel = timedelta(days=laufzeit) / 4
    for rest, erwartet in [(viertel, []), (viertel - timedelta(seconds=1), ["ablauf-app.example.test"]), (timedelta(days=laufzeit) / 3, [])]:
        bis = JETZT + rest
        _schreiben(basis, _status(namen=[_name("app.example.test", FP["app"], bis - timedelta(days=laufzeit), bis)]))
        assert _arten(basis) == erwartet, (laufzeit, rest)


def test_ablauf_text_und_zwei_namen_ein_zertifikat(basis):
    bis = datetime(2027, 1, 19, 20, 53, 15)
    namen = [_name("app.example.test", FP["app"], JETZT - 30 * TAG, JETZT + 60 * TAG),
             _name("example.test", FP["haupt"], bis - timedelta(days=90), bis), _name("www.example.test", FP["haupt"], bis - timedelta(days=90), bis)]
    def am(jetzt):
        _schreiben(basis, _status(namen=namen, zeit=jetzt - timedelta(hours=1)))      # die Prüfung lief vor einer Stunde
        return _gruende(basis, jetzt)

    assert am(datetime(2027, 1, 2, 10, 0)) == [
        ("ablauf-example.test", "Das Zertifikat für example.test und www.example.test läuft am 19.01.2027 ab (noch 17 Tage) – weniger als ein Viertel "
                                "seiner Laufzeit von 90 Tagen; certbot hätte es bei einem Drittel erneuern sollen.")]
    assert am(datetime(2027, 1, 18, 21, 0)) == [
        ("ablauf-example.test", "Das Zertifikat für example.test und www.example.test läuft am 19.01.2027 ab (noch unter einem Tag) – weniger als ein "
                                "Viertel seiner Laufzeit von 90 Tagen; certbot hätte es bei einem Drittel erneuern sollen.")]
    assert "(noch 1 Tag)" in am(datetime(2027, 1, 18, 20, 0))[0][1]


def test_abgelaufen(basis):
    bis = JETZT - timedelta(hours=1)
    _schreiben(basis, _status(namen=[_name("web.example.test", FP["web"], bis - 90 * TAG, bis, "abgelaufen", 10),
                                     _name("app.example.test", FP["app"], JETZT - 89 * TAG, JETZT)]))
    assert _gruende(basis) == [
        ("abgelaufen-web.example.test", "Das Zertifikat für web.example.test ist am 21.12.2026 abgelaufen – Browser warnen vor der Seite."),
        ("abgelaufen-app.example.test", "Das Zertifikat für app.example.test ist am 21.12.2026 abgelaufen – Browser warnen vor der Seite.")]
    _schreiben(basis, _status(namen=[_name("web.example.test", None, None, None, "abgelaufen", 10)]))
    assert _gruende(basis) == [("abgelaufen-web.example.test", "Das Zertifikat für web.example.test ist abgelaufen – Browser warnen vor der Seite.")]


# --- 3. gilt nicht, nicht erreichbar -------------------------------------------------------------------------------------------------------------

def test_gilt_nicht_und_nicht_erreichbar(basis):
    ab, bis = JETZT - 10 * TAG, JETZT + 80 * TAG
    _schreiben(basis, _status(namen=[
        _name("app.example.test", FP["app"], ab, bis, "name", 62), _name("example.test", FP["haupt"], ab, bis, "kette", 20),
        _name("www.example.test", FP["haupt"], ab, bis, "kette", 20), _name("kunde.example.test", FP["kunde"], ab, bis, "pruefung", 85),
        _name("web.example.test", FP["web"], JETZT + TAG, JETZT + 91 * TAG, "noch-nicht-gueltig", 9),
        _name("a.example.test", None, None, None, "verbindung"), _name("b.example.test", None, None, None, "verbindung"),
        _name("c.example.test", None, None, None, "handshake"), _name("d.example.test", None, None, None, "zertifikat")]))
    assert _gruende(basis) == [
        ("ungueltig-app.example.test", "Das Zertifikat für app.example.test passt nicht zum Namen – nginx liefert für diesen Namen ein anderes Zertifikat aus."),
        ("ungueltig-example.test", "Das Zertifikat für example.test und www.example.test gilt nicht – die Kette ist unvollständig oder der Aussteller "
                                   "unbekannt."),
        ("ungueltig-kunde.example.test", "Das Zertifikat für kunde.example.test gilt nicht (Prüfung gescheitert, Code 85)."),
        ("ungueltig-web.example.test", "Das Zertifikat für web.example.test gilt erst ab 22.12.2026."),
        ("ungueltig-a.example.test", "a.example.test und b.example.test: keine Verbindung zu nginx über 127.0.0.1:443."),
        ("ungueltig-c.example.test", "c.example.test: kein TLS-Handshake über 127.0.0.1:443 möglich."),
        ("ungueltig-d.example.test", "d.example.test: das ausgelieferte Zertifikat ist nicht lesbar.")]


def test_gilt_nicht_und_laeuft_ab(basis):
    bis = JETZT + 5 * TAG
    _schreiben(basis, _status(namen=[_name("app.example.test", FP["app"], bis - 90 * TAG, bis, "kette", 20)]))
    assert _arten(basis) == ["ablauf-app.example.test", "ungueltig-app.example.test"]


def test_fehler_wie_der_pruefer():
    assert tuple(zt.FEHLER) == pruefer.FEHLER


def test_status_des_echten_pruefers(tmp_path):
    """Was der Prüfer schreibt, liest das ERP: niemand lauscht, systemctl fehlt -- zwei Gründe, kein „Status kaputt“."""
    import socket
    frei = socket.create_server(("127.0.0.1", 0))
    port = frei.getsockname()[1]
    frei.close()
    status = tmp_path / "status.json"
    assert pruefer.main(status=str(status), uhr=lambda: JETZT.replace(tzinfo=timezone.utc).timestamp(), adresse="127.0.0.1", port=port,
                        namen=("app.example.test", "www.example.test"), systemctl=(str(tmp_path / "fehlt"),)) == 0
    assert _gruende(tmp_path) == [
        ("ungueltig-app.example.test", f"app.example.test und www.example.test: keine Verbindung zu nginx über 127.0.0.1:{port}."),
        ("certbot-unlesbar", "Der Stand von certbot war bei der letzten Prüfung nicht lesbar (systemctl) – ob certbot.timer läuft, ist unbekannt.")]


# --- 4. certbot ---------------------------------------------------------------------------------------------------------------------------------

def test_certbot_timer(basis):
    _schreiben(basis, _status(certbot=_certbot(timer_aktiviert="disabled", timer_zustand="inactive")))
    assert _gruende(basis) == [("certbot-timer", "certbot.timer läuft nicht (aktiviert: disabled, Zustand: inactive) – ohne ihn erneuert certbot die "
                                                 "Zertifikate nicht.")]
    _schreiben(basis, _status(certbot=_certbot(timer_aktiviert="", timer_zustand="active")))
    assert _gruende(basis) == [("certbot-timer", "certbot.timer läuft nicht (aktiviert: unbekannt, Zustand: active) – ohne ihn erneuert certbot die "
                                                 "Zertifikate nicht.")]


def test_certbot_erst_ab_zwei_pruefungstagen(basis):
    """Antwort c: ein gescheiterter Prüftag löst nichts aus, zwei in Folge schon."""
    _schreiben(basis, _status(certbot=_certbot(ergebnis="exit-code", gescheitert_tage=1, gescheitert_am="2026-12-21")))
    assert _arten(basis) == []
    _schreiben(basis, _status(certbot=_certbot(ergebnis="exit-code", gescheitert_tage=2, gescheitert_am="2026-12-21")))
    assert _gruende(basis) == [("certbot-gescheitert", "certbot ist an 2 Prüftagen in Folge gescheitert (letzter Lauf 21.12.2026, 04:00 Uhr, Ergebnis "
                                                       "exit-code) – der Grund steht im Journal des Servers.")]
    _schreiben(basis, _status(certbot=_certbot(ergebnis="exit-code", letzter_lauf=None, gescheitert_tage=3, gescheitert_am="2026-12-21")))
    assert _gruende(basis)[0][1] == ("certbot ist an 3 Prüftagen in Folge gescheitert (Ergebnis exit-code) – der Grund steht im Journal des Servers.")


def test_certbot_unlesbar(basis):
    _schreiben(basis, _status(certbot={"timer_aktiviert": None, "timer_zustand": None, "ergebnis": None, "letzter_lauf": None, "gescheitert_tage": 2,
                                       "gescheitert_am": "2026-12-20", "fehler": "systemctl"}))
    assert _arten(basis) == ["certbot-unlesbar"]


def test_texte_ohne_pfade(basis):
    _schreiben(basis, _status(namen=[_name("app.example.test", FP["app"], JETZT - 89 * TAG, JETZT + TAG, "kette", 20)],
                              certbot=_certbot(timer_zustand="failed", ergebnis="exit-code", gescheitert_tage=4, gescheitert_am="2026-12-21")))
    texte = [t for _, t in _gruende(basis)]
    assert len(texte) == 4 and not [t for t in texte if "/etc/" in t or "/var/" in t or "letsencrypt" in t]


# --- 5. „Start“, Mail ----------------------------------------------------------------------------------------------------------------------------

def _admin(db, mail: str | None = "admin@example.invalid") -> AppUser:
    ma = Employee(first_name="Ada", last_name="Admin", active=True)
    db.add(ma)
    db.flush()
    if mail is not None:
        db.add(EmployeeProfile(employee_id=ma.id, email=mail))
    konto = AppUser(username=f"konto{ma.id}", password_hash="x", display_name="Ada", employee_id=ma.id, role="admin", active=True)
    db.add(konto)
    db.commit()
    return konto


def test_gruende_mit_mail(db_session, basis):
    eingerichtet, liste = zt.gruende_mit_mail(db_session, JETZT, basis)
    assert eingerichtet and [(g.art, g.text) for g in liste] == [
        ("mail-adresse", "Für die Mail zu den Zertifikaten fehlt eine Adresse: kein aktives Admin-Konto hat eine E-Mail auf seiner Mitarbeiterkarte.")]
    _admin(db_session)
    assert zt.gruende_mit_mail(db_session, JETZT, basis) == (True, [])
    db_session.add(EmailDispatch(dispatch_key="zertifikate:x:20261221", message_ref="m", status="fehlgeschlagen", channel="smtp",
                                 document_type="zertifikate", to_recipients="a@example.invalid", subject="x", created_at=JETZT, created_by_name="System"))
    db_session.add(EmailDispatch(dispatch_key="sicherung:x:20261221", message_ref="n", status="gesendet", channel="smtp", document_type="sicherung",
                                 to_recipients="a@example.invalid", subject="x", created_at=JETZT + timedelta(seconds=1), created_by_name="System"))
    db_session.commit()
    assert [(g.art, g.text) for g in zt.gruende_mit_mail(db_session, JETZT, basis)[1]] == [
        ("mail-gescheitert", "Die letzte Mail zu den Zertifikaten ist gescheitert – Einzelheiten im Versandprotokoll.")]


def test_gruende_mit_mail_ohne_pruefung(db_session, monkeypatch):
    monkeypatch.delenv("DK_ZERTIFIKATE_STATUS", raising=False)
    monkeypatch.setenv("ERP_ENV", "test")
    assert zt.gruende_mit_mail(db_session, JETZT) == (False, [])


@pytest.fixture
def mailserver(db_session):
    update_smtp_settings(db_session, host="smtp.example.invalid", port=587, username="erp@example.invalid", encryption="starttls",
                         sender_email="erp@example.invalid", sender_name="ERP", password="geheim123")
    with patch("app.email_dispatch.send_message") as gesendet:
        yield gesendet


def test_melden_je_grund_einmal_am_tag(db_session, basis, mailserver):
    _admin(db_session)
    _schreiben(basis, _status(namen=[_name("web.example.test", FP["web"], JETZT - 80 * TAG, JETZT + 10 * TAG)],
                              certbot=_certbot(ergebnis="exit-code", gescheitert_tage=2, gescheitert_am="2026-12-21")))
    assert zt.melden(db_session, JETZT, basis) == {"gruende": 2, "gesendet": 2, "schon": 0, "fehler": 0, "ohne_adresse": False}
    assert zt.melden(db_session, JETZT, basis) == {"gruende": 2, "gesendet": 0, "schon": 2, "fehler": 0, "ohne_adresse": False}
    assert mailserver.call_count == 2
    eintraege = db_session.scalars(select(EmailDispatch).order_by(EmailDispatch.id)).all()
    assert [e.document_type for e in eintraege] == ["zertifikate", "zertifikate"] and all(e.document_id is None for e in eintraege)
    assert [e.dispatch_key for e in eintraege] == [f"zertifikate:{g}:{berlin_time.berlin_today():%Y%m%d}"   # der Tag des Versands in Berlin
                                                   for g in ("ablauf-web.example.test", "certbot-gescheitert")]
    assert all(e.subject == "ERP: Warnung zu den Zertifikaten" and e.to_recipients == "admin@example.invalid" for e in eintraege)


def test_mailtext_genau(db_session, basis, mailserver):
    _admin(db_session)
    _schreiben(basis, _status(certbot=_certbot(timer_aktiviert="disabled", timer_zustand="inactive")))
    zt.melden(db_session, JETZT, basis)
    assert mailserver.call_args.kwargs["body_text"] == (
        "Hallo,\n\nim ERP gibt es eine Warnung zu den Zertifikaten:\n\n"
        "certbot.timer läuft nicht (aktiviert: disabled, Zustand: inactive) – ohne ihn erneuert certbot die Zertifikate nicht.\n\n"
        "Einzelheiten auf „Start“ (nach der Anmeldung als Admin): im ERP unter „Start“\n\n"
        "Diese Nachricht wurde automatisch vom ERP versendet -- je Grund höchstens eine am Tag, solange das Problem besteht.")
    assert "Geschäftsführer" not in mailserver.call_args.kwargs["body_text"]              # Mail an Mitarbeiter: ohne Firmenangaben


def test_melden_ohne_grund_ohne_adresse_und_nach_gescheitertem_versand(db_session, basis, mailserver):
    assert zt.melden(db_session, JETZT, basis) == {"gruende": 0, "gesendet": 0, "schon": 0, "fehler": 0, "ohne_adresse": False}
    _schreiben(basis, _status(certbot=_certbot(timer_zustand="inactive")))
    assert zt.melden(db_session, JETZT, basis) == {"gruende": 1, "gesendet": 0, "schon": 0, "fehler": 0, "ohne_adresse": True}
    _admin(db_session)
    mailserver.side_effect = OSError("Server weg")
    assert zt.melden(db_session, JETZT, basis)["fehler"] == 1
    mailserver.side_effect = None
    assert zt.melden(db_session, JETZT, basis) == {"gruende": 1, "gesendet": 0, "schon": 1, "fehler": 0, "ohne_adresse": False}
    assert [g.art for g in zt.gruende_mit_mail(db_session, JETZT, basis)[1]] == ["certbot-timer", "mail-gescheitert"]


def test_versandart():
    assert DISPATCH_TYPES["zertifikate"] == "Warnung zu den Zertifikaten"
    assert "zertifikate" in OHNE_FIRMENANGABEN and "zertifikate" in INTERNE_MAILS


def test_schnittstelle(threaded_db_session, router_test_client, basis, monkeypatch):
    monkeypatch.setattr(berlin_time, "_utc_now", lambda: JETZT.replace(tzinfo=timezone.utc))
    monkeypatch.setenv("DK_ZERTIFIKATE_STATUS", str(basis))
    _admin(threaded_db_session)
    _schreiben(basis, _status(certbot=_certbot(timer_zustand="inactive")))
    client = router_test_client(threaded_db_session, betrieb_router)
    antwort = client.get("/api/betrieb/zertifikate")
    assert antwort.status_code == 200
    assert antwort.json() == {"eingerichtet": True, "gruende": [{"art": "certbot-timer", "text": zt.gruende(JETZT, basis)[0].text}]}
    for rolle in ("buero_finanzen", "buero_auftrag", "field"):
        assert router_test_client(threaded_db_session, betrieb_router, role=rolle).get("/api/betrieb/zertifikate").status_code == 403, rolle


def test_startseite_zeigt_nur_dem_admin_und_nur_als_text():
    text = (ROOT / "app" / "templates" / "dashboard.html").read_text(encoding="utf-8")
    assert 'id="zertifikateHinweis"' in text and 'id="zertifikateListe"' in text and "<strong>Zertifikate</strong>" in text
    funktion = text[text.index("async function zertifikateHinweis()"):]
    funktion = funktion[:funktion.index("\n}\n")]
    assert "if(authStatus.user.role!=='admin')return;" in funktion and funktion.index("role!=='admin'") < funktion.index("api('/api/betrieb/zertifikate')")
    zeigen = text[text.index("function zertifikateZeigen("):]
    zeigen = zeigen[:zeigen.index("\n}\n")]
    assert "textContent=g.text" in zeigen and "innerHTML" not in zeigen
    assert "await zertifikateHinweis();" in text


def test_melden_ruft_beide(monkeypatch):
    """scripts/sicherung_melden.py (erp-sicherung.timer, stündlich) meldet Sicherung und Zertifikate; eine gescheiterte Mail bei einem von beiden heißt
    Rückgabe 1."""
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        spec = importlib.util.spec_from_file_location("sicherung_melden_v873", ROOT / "scripts" / "sicherung_melden.py")
        skript = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(skript)
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    aufrufe = []

    class Sitzung:
        def close(self):
            aufrufe.append("close")

    leer = {"gruende": 0, "gesendet": 0, "schon": 0, "fehler": 0, "ohne_adresse": False}
    import app.database
    import app.logging_config
    from app import sicherung
    monkeypatch.setattr(app.database, "SessionLocal", Sitzung)
    monkeypatch.setattr(app.logging_config, "configure_logging", lambda: None)
    monkeypatch.setattr(sicherung, "melden", lambda db: aufrufe.append("sicherung") or dict(leer))
    for fehler_z, erwartet in [(0, 0), (1, 1)]:
        monkeypatch.setattr(zt, "melden", lambda db, f=fehler_z: aufrufe.append("zertifikate") or {**leer, "fehler": f})
        aufrufe.clear()
        assert skript.main() == erwartet and aufrufe == ["sicherung", "zertifikate", "close"]
