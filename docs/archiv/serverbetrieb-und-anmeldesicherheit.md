# Geheimnisse für den Serverbetrieb, Anmeldesicherheit, Geräte-Vertrauen, Anmeldeschranke für Seiten, PostgreSQL-Migrationsreparatur

Ausgelagert aus CLAUDE.md am 2026-09-28 im Zuge der Aufteilung in eine schlanke
CLAUDE.md plus themensortiertes Archiv (siehe CLAUDE.md, Abschnitt "Modulübersicht",
und `docs/archiv/regel-abgleich.md` für die vollständige Zuordnung). Der Inhalt ist
wortgetreu (per Skript, zeilenweise) aus der vorherigen CLAUDE.md übernommen, keine
Umformulierung. Versionsangaben ("seit 1.x.y") beziehen sich auf den Stand zum
jeweiligen Zeitpunkt der ursprünglichen Aufzeichnung.

---

## Geheimnisse für den Serverbetrieb (`app/paths.py`, seit 1.3.33)

Vorbereitung für den geplanten Umzug auf einen echten Server (das Projekt liegt seit derselben
Sitzung erstmals in einem privaten GitHub-Repository, siehe unten). Ziel: kein Geheimnis liegt
als Datei im Projektordner, der aus Git kommt; `ERP_SECRET_KEY` kommt aus der Umgebung;
`ERP_DATA_DIR` zeigt auf einen Ordner außerhalb des Checkouts, damit ein `git pull` nie Fotos,
Unterschriften oder den Verschlüsselungsschlüssel berührt; die Datenbankverbindung kommt aus
`DATABASE_URL`. Lokal soll ohne gesetzte Variablen weiterhin alles mit den bisherigen
Vorgabewerten funktionieren.

**Bestandsaufnahme vor dem Bauen ergab: das meiste war schon da.** `secret_key()`
(`app/auth.py`) liest `ERP_SECRET_KEY` bereits vorrangig -- ist die Variable gesetzt, wird
`data/.erp_secret` gar nicht erst gelesen oder angelegt. Die Datei wird nur als Rückfall beim
allerersten Start automatisch erzeugt (`secrets.token_hex(32)`). `DATABASE_URL`
(`app/database.py`) funktionierte bereits vollständig über die Umgebungsvariable. **Fehlend war
nur eine Vereinheitlichung**: die sieben unabhängigen Upload-Pfade (Firmenlogo,
Briefpapier-Hintergründe, Kunden-/Projektdateien, Dachflächen-Skizzen,
Einsatzbericht-Fotos/-Unterschriften) kannten `ERP_DATA_DIR` bisher nicht -- jeder hätte auf
einem Server einzeln über seine eigene, spezifischere Variable (`DACHKONZEPTE_LOGO_FILE_ROOT`
usw.) umgelenkt werden müssen.

### `app/paths.py::data_dir()` -- eine Stelle statt neun

Neues, kleines Modul mit einer einzigen Funktion, von `app/auth.py`
(Verschlüsselungsschlüssel), `app/logging_config.py` (Protokoll) und allen sieben
Upload-Modulen (`app/company_logo.py`, `app/customer_documents.py`,
`app/document_layout_background.py`, `app/project_documents.py`, `app/roof_area_sketches.py`,
`app/service_reports.py`, `app/service_report_photos.py`) genutzt:

```python
_PROJECT_ROOT = Path(__file__).resolve().parent.parent

def data_dir() -> Path:
    root = Path(os.getenv("ERP_DATA_DIR", str(_PROJECT_ROOT / "data")))
    root.mkdir(parents=True, exist_ok=True)
    return root
```

Jedes der sieben Upload-Module behält seine eigene, spezifischere Variable als Override erster
Priorität (`Path(os.getenv("DACHKONZEPTE_LOGO_FILE_ROOT", data_dir() / "company_logo"))`) --
`ERP_DATA_DIR` bestimmt nur den gemeinsamen Fallback, falls keine der spezifischeren Variablen
gesetzt ist. Lokal ändert sich dadurch nichts: ohne jede Variable ergibt `data_dir()` exakt
denselben Pfad wie vorher (`<Projektordner>/data`).

**Dabei eine echte, kleine Inkonsistenz behoben.** Die beiden schon vorher bestehenden
`ERP_DATA_DIR`-Leser (`_secret_path()` in `app/auth.py`, `configure_logging()` in
`app/logging_config.py`) lösten ihren Fallback relativ zum AKTUELLEN ARBEITSVERZEICHNIS auf
(`Path("data")`), die sieben Upload-Pfade dagegen relativ zur LAGE DER DATEI SELBST
(`Path(__file__).resolve().parent.parent`). Heute folgenlos, weil jeder bekannte Startweg
(`start_windows.bat` wechselt vorher per `cd /d %~dp0` dorthin, `pytest` liest `pytest.ini` aus
dem Projektordner) das Arbeitsverzeichnis ohnehin auf den Projektordner setzt -- aber eine
tickende Falle für einen künftigen Server-Start mit einem anderen Arbeitsverzeichnis
(systemd-Unit, Docker-`WORKDIR`): der Ordner würde dann STILLSCHWEIGEND woanders landen (er
wird ja automatisch neu angelegt), der Schaden zeigt sich erst später als "die Uploads von
vorher sind weg". `data_dir()` verankert den Fallback jetzt einheitlich dateibasiert -- der
Docstring hält diese Begründung ausdrücklich fest, damit ein künftiger Durchgang sie nicht als
Übervorsicht wieder auf einen arbeitsverzeichnis-relativen Fallback "vereinfacht".

### Warnung statt Blockade bei abweichendem Schlüssel

`data/.erp_secret` entschlüsselt die bereits in der Datenbank gespeicherten SMTP-/
Microsoft-365-Zugangsdaten (`password_encrypted`/`graph_client_secret_encrypted`, siehe
`app/crypto.py`/`app/email_sending.py`). Setzt jemand auf dem Server versehentlich einen
anderen `ERP_SECRET_KEY` als den, mit dem eine übernommene Datenbank verschlüsselt wurde, werden
diese Werte unlesbar -- bisher unbemerkt bis zum nächsten Versandversuch
(`decrypt_secret()` wirft dann erst `ValueError`). Neue Funktion
`warn_if_secret_key_mismatches_file()` (`app/auth.py`, beim Start aus `app/main.py` aufgerufen,
direkt nach `configure_logging()`): loggt eine deutliche Warnung, wenn `ERP_SECRET_KEY` gesetzt
UND `data/.erp_secret` vorhanden UND beide unterschiedlich sind -- **kein Abbruch** (ein
abweichender Schlüssel ist bei einer frischen Testinstallation normal) und **gibt den Schlüssel
selbst nie aus, auch nicht gekürzt**. Ist `ERP_SECRET_KEY` gesetzt, aber es existiert keine
`data/.erp_secret` (frische Installation) oder ist die Variable gar nicht gesetzt, bleibt es
stumm.

**Wie der bestehende Schlüssel sauber auf den Server kommt**: der Inhalt der lokalen
`data/.erp_secret` (`Get-Content data\.erp_secret`) muss unverändert als Wert von
`ERP_SECRET_KEY` in der Serverumgebung landen -- über den Secret-Mechanismus der jeweiligen
Plattform, nie als Datei im Repository (bleibt gitignored) und nie unverschlüsselt durch einen
Chat/eine E-Mail geleitet.

### `.env.example`

Um `ERP_DATA_DIR` (jetzt mit vollständiger Erklärung, was alles darüber verlegt wird) und alle
sieben `DACHKONZEPTE_*_FILE_ROOT`-Variablen ergänzt -- auskommentiert, mit dem Hinweis, dass sie
nur gebraucht werden, wenn ein einzelner Ordner abweichend von `ERP_DATA_DIR` woanders liegen
soll. So sind sie beim Einrichten eines Servers sichtbar, ohne gesetzt werden zu müssen.

### Tests

`tests/test_v111_config_hardening.py`: `data_dir()` liefert denselben Pfad unabhängig vom
Arbeitsverzeichnis (der zentrale Fund dieser Etappe) und respektiert `ERP_DATA_DIR`;
`warn_if_secret_key_mismatches_file()` warnt bei Abweichung, bleibt stumm bei Übereinstimmung/
fehlender Datei/fehlender Variable, und gibt in keinem Fall den Schlüsselwert selbst aus (per
`caplog` geprüft). Zusätzlich manuell gegen die echte `data/.erp_secret` verifiziert (mit einem
bewusst falschen Test-Dummywert, nie dem echten Schlüssel).

## Anmeldesicherheit für den Onlinebetrieb (seit 1.3.34)

Der Server wird demnächst frei aus dem Internet erreichbar sein -- die Anmeldeseite wird ab Tag
eins automatisiert durchprobiert. Bestandsaufnahme vor dem Bauen ergab: Passwort-Hashing
(PBKDF2-HMAC-SHA256, 260.000 Iterationen) war bereits solide, das Anmelde-Cookie bereits
`httponly`+`samesite=lax`+`secure` (über `ERP_COOKIE_SECURE`, bereits der richtige
Mechanismus, keine Änderung nötig; seit 1.8.104 mit `ERP_ENV=production` immer `secure`, ohne Schalter -- siehe
befund-vor-echtbetrieb.md, "Umsetzung 1.8.104") -- die drei tatsächlichen Lücken: eine nur im Arbeitsspeicher
lebende, rein benutzernamen-basierte Anmeldesperre, kein zweiter Faktor, und keine
Selbstbedienung fürs eigene Passwort.

### Persistente, doppelte Anmeldesperre (`app/login_security.py`)

Der bisherige In-Memory-Zähler (`app/auth.py`, bis 1.3.33) zählte pro Prozess -- bei zwei
uvicorn-Workern wären aus fünf zulässigen Fehlversuchen zehn geworden, ein Neustart hätte den
Zähler ohnehin geleert. Neue Tabelle `FailedLoginAttempt` (`bucket`, `occurred_at`) -- bewusst
EINE Zeile je Fehlversuch statt eines Zählers je Schlüssel, damit das gleitende Zeitfenster ("die
letzten N Versuche innerhalb von X Sekunden") exakt wie vorher nachbildbar bleibt. Zwei
unabhängige Sperren GEMEINSAM geprüft (`login_lockout_seconds()`): je Benutzername
(`MAX_ATTEMPTS_PER_USER=5`, 15 Minuten) UND je IP-Adresse (`MAX_ATTEMPTS_PER_IP=20`, 15 Minuten,
höhere Schwelle, damit ein Büro mit mehreren Mitarbeitern hinter derselben Adresse sich nicht
durch normale Tippfehler gegenseitig aussperrt) -- eine reine Benutzernamen-Sperre ließe sich
durch rotierende Benutzernamen umgehen, eine reine IP-Sperre träfe bei wechselnden Adressen nie.
Dasselbe Muster (eigener Bucket-Präfix `twofa_user:`) sichert auch das Erraten von TOTP-/
Wiederherstellungscodes beim Login ab (`two_factor_lockout_seconds()`).

**Aufräumen ohne separaten Job**: `register_failed_attempt()` löscht bei JEDEM neuen Fehlversuch
gleich alle Zeilen, die älter als das größte verwendete Zeitfenster sind (`_RETENTION_SECONDS`)
-- kein Scheduler nötig (passt zum durchgängigen "kein echter Scheduler"-Prinzip dieses
Projekts), die Tabelle bleibt dadurch ungefähr auf die Fehlversuche der letzten Zeitfenster
begrenzt, egal wie viele insgesamt je passiert sind. Erfolg löscht nur die eigene
Benutzernamen-Sperre (`clear_failed_login()`), bewusst NICHT die IP-Sperre -- gelingt zufällig
ein Login von einer Adresse, mit der zuvor viele andere Benutzernamen durchprobiert wurden, soll
das die IP-Sperre nicht aufheben. Die Fehlermeldung ("Benutzername oder Passwort ist falsch")
war bereits vorher für unbekannten Benutzernamen und falsches Passwort identisch -- unverändert,
verrät also weiterhin nicht, ob ein Konto existiert (per Test abgesichert).

**Bewusst NICHT in dieser Version**: Auswertung von `X-Forwarded-For` hinter einem
Reverse-Proxy -- `request.client.host` ist der unmittelbare TCP-Peer. Läuft der Server später
hinter einem Reverse-Proxy, sähen alle Anfragen dieselbe (Proxy-)Adresse, die IP-Sperre würde
dann faktisch alle Nutzer gemeinsam treffen. Bekannter, bewusst offener Punkt für den Moment, in
dem ein Reverse-Proxy tatsächlich eingerichtet wird -- dann braucht es eine per Umgebungsvariable
gesteuerte "vertraue dem Proxy-Header"-Option, nicht blind vertrauen (sonst ließe sich die
Absender-IP durch den Header selbst fälschen).

### Zwei-Faktor-Authentifizierung (TOTP) für Administratoren (`app/two_factor.py`)

Nur für Administratoren -- Monteure melden sich täglich auf dem Fahrzeug-Tablet an, ein zweiter
Faktor bei jeder Anmeldung wäre dort täglicher Aufwand, und ihre Konten haben deutlich weniger
Rechte. Administratoren dagegen kommen an alle Kunden-, Mitarbeiter- und Finanzdaten.
**Verpflichtend**, nicht freiwillig -- freiwilliger zweiter Faktor wird in der Praxis fast nie
aktiviert, genau in dem Moment nicht, in dem es zählt. Bewusst KEINE "Später erinnern"-Option.

**Abhängigkeiten, tatsächlich geprüft** (Metadaten/LICENSE-Dateien der herunterladbaren Pakete
gelesen, nicht aus dem Gedächtnis, Muster wie bei `pypdfium2`): `pyotp` 2.10.0 (**MIT**, keine
eigenen Abhängigkeiten) und `qrcode[pil]` 8.2 (**BSD-3-Clause** -- ein zusätzlicher, irreführender
"Other/Proprietary"-Classifier bezieht sich nur auf eine Namensnennung für portierten JS-Code,
keine zusätzlichen Einschränkungen; zieht `pillow` als Extra, bereits Pflichtabhängigkeit über
ReportLab/Einsatzbericht-Fotos, kein neues Gewicht; unter Windows zusätzlich `colorama`, BSD, war
bereits transitiv installiert). Reine Pip-Pakete ohne Systemabhängigkeit.

**Architektur -- ein zweites, unabhängiges Cookie statt eines erweiterten Anmelde-Cookies**:
`make_cookie()`/`parse_cookie()`/`user_from_request()` (bestehend, `app/auth.py`) bleiben
komplett unverändert. Neu: `dk_erp_otp_ok` (`OTP_COOKIE_NAME`), signiert mit demselben
`secret_key()`, aber einem eigenen HMAC-Namespace-Präfix (`"otp:"`), damit eine signierte
otp-Nutzlast nicht als normales Anmelde-Cookie durchgehen könnte. Belegt, dass FÜR DIESE
SITZUNG bereits ein zweiter Faktor bestätigt wurde -- geprüft gegen das Cookie, nicht gegen
einen Zustand auf dem Benutzerdatensatz selbst (sonst würde eine einzige bestätigte Sitzung
alle Geräte/Sitzungen desselben Administrators mit freischalten).

`app/main.py`s Middleware berechnet `otp_ok` nur für Administratoren (`otp_ok_for_user()`) und
blockiert, falls nicht vorhanden, JEDEN `/api/`-Aufruf außer den in `_TWO_FACTOR_SETUP_PATHS`
gelisteten (`/api/account/2fa/setup/start|confirm`, `/api/account/2fa/verify` -- `/api/auth/*`
ist über die bereits bestehende `_request_requires_login()`-Ausnahme ohnehin immer erreichbar)
mit `401 {"two_factor_pending": true}`. Seiten-Gerüste (`GET` auf nicht-`/api/`-Pfade) bleiben
immer erreichbar -- `_sidebar.html`s bereits auf jeder Seite laufender Status-Abruf leitet bei
`two_factor_required && !otp_ok` selbst auf `/account` weiter, kein globaler
Fetch-Interceptor nötig.

`POST /api/auth/login` prüft weiterhin AUSSCHLIESSLICH Benutzername/Passwort und setzt das
normale Anmelde-Cookie IMMER -- unabhängig davon, ob der zweite Faktor noch fehlt. Jede frische
Passwort-Anmeldung löscht das `dk_erp_otp_ok`-Cookie explizit (nicht nur, wenn keiner konfiguriert
ist) -- "bei jeder weiteren Anmeldung wird nach dem Passwort zusätzlich der Code abgefragt" gilt
damit ausnahmslos, auch wenn eine vorherige Sitzung noch nicht abgelaufen wäre.

**Ablauf, wie vorgegeben**: Ersteinrichtung (`app/templates/account.html`, "Mein Konto") zeigt
einen QR-Code (`POST /api/account/2fa/setup/start` -- erzeugt ein neues, noch UNBESTÄTIGTES
Geheimnis, verschlüsselt abgelegt wie das SMTP-Passwort über `app/crypto.py::encrypt_secret()`,
da der Klartext zur Code-Prüfung wiederherstellbar sein muss), der Administrator bestätigt mit
einem ersten, echten Code (`POST /api/account/2fa/setup/confirm`) -- **erst danach** wird
`AppUser.totp_confirmed_at` gesetzt und sind zehn Wiederherstellungscodes einmalig in der
Antwort enthalten (gehasht gespeichert wie Benutzerpasswörter, `hash_password()`/
`verify_password()`, da sie nie zurückgelesen werden müssen -- nur einmal beim Verbrauch
verglichen; jeder Code funktioniert genau einmal, `used_at` markiert den Verbrauch statt den
Code zu löschen). Bei jeder weiteren Anmeldung: `POST /api/account/2fa/verify` prüft einen
aktuellen TOTP-Code (`pyotp.TOTP(secret).verify(code, valid_window=1)`, ±1 Zeitschritt
Toleranz) ODER einen noch nicht verbrauchten Wiederherstellungscode.

**Frage 1 (aus der Planung): abgebrochene Einrichtung, kein Selbstaussperrungsrisiko --
bestätigt und mit Test abgesichert.** Nichts wird als aktiv markiert, bevor nicht ein echter
Code bestätigt wurde -- schließt ein Administrator das Einrichtungsfenster, ohne zu bestätigen,
bleibt `totp_confirmed_at` `NULL`. Beim nächsten Login beginnt der Ablauf einfach neu:
`setup/start` erzeugt ein NEUES Geheimnis, das das alte, nie bestätigte kommentarlos überschreibt
-- ein Code aus dem abgebrochenen ersten Versuch funktioniert danach nachweislich nicht mehr,
nur einer aus dem tatsächlich genutzten zweiten (`test_abandoned_setup_leaves_no_half_active_state_and_retry_works`,
`tests/test_v250_two_factor_auth.py`). Kein halb aktiver Zustand, keine Aussperrungsfalle.

**Frage 2 (aus der Planung): Notfall bei verlorenem Telefon UND verlorenen
Wiederherstellungscodes.** Zwei gestaffelte Wege:
1. Existiert noch ein ANDERER aktiver Administrator: dieser setzt den zweiten Faktor über die
   Benutzerverwaltung zurück (`POST /api/users/{id}/reset-two-factor`, `app/routers/users.py`,
   `require_admin()`-gated) -- ausschließlich für ANDERE Konten, niemals für das eigene (sonst
   ließe sich die Pflicht zum zweiten Faktor über die eigene Benutzerverwaltung wieder
   abschalten). `users.html` zeigt eine deutliche Warnung, wenn nur EIN aktiver Administrator
   existiert -- dann existiert dieser Weg praktisch nicht.
2. **`scripts/reset_admin_2fa.py`** -- Notfallskript, direkt auf dem Server auszuführen:

   ```
   python scripts/reset_admin_2fa.py <benutzername>
   ```

   Nutzt dieselbe `DATABASE_URL`/`ERP_DATA_DIR`-Konfiguration wie die Anwendung selbst (kein
   zweiter Konfigurationsweg), fragt vor dem Zurücksetzen zur Bestätigung nach erneuter Eingabe
   des Benutzernamens (`--yes` überspringt das für ein automatisiertes Runbook), protokolliert
   die Aktion über den normalen Logger nach `data/erp.log` (auditierbar, wer/wann zurückgesetzt
   hat). Danach: der Benutzer wird beim nächsten Login zur vollständigen Neueinrichtung
   aufgefordert, genau wie beim allerersten Mal. Dieselbe Anleitung steht auch im Kopfkommentar
   des Skripts selbst, damit sie im Ernstfall nicht erst gesucht werden muss.

### Selbstbedienungsseite "Mein Konto" (`GET /account`, `app/routers/account.py`)

Bisher konnte NIEMAND sein eigenes Passwort selbst ändern -- nur ein Administrator konnte das
Passwort eines ANDEREN Kontos setzen (`app/routers/users.py`). Im Onlinebetrieb ein eigenes
Problem: wer sein Passwort geändert haben wollte, musste es dem Administrator sagen, der es dann
kannte. `POST /api/account/change-password` (aktuelles + neues Passwort, jeder angemeldete
Benutzer) behebt das. Auf derselben Seite richten Administratoren zusätzlich den zweiten Faktor
ein (siehe oben) -- bewusst EINE Seite statt zwei, da beides "meine eigenen
Zugangsdaten verwalten" ist. Verlinkt aus `_sidebar.html`s Fußbereich neben "Abmelden".

**Bewusst NICHT gebaut**: ein bereits bestätigter zweiter Faktor lässt sich hier nicht durch
einen neuen ersetzen (z. B. neues Telefon, altes nicht verloren) -- dafür bleibt nur der Weg über
einen anderen Administrator oder das Notfallskript, beide setzen zuerst vollständig zurück.
Erkannte, aber nicht angefragte Lücke -- bei Bedarf nachrüstbar (ein "Neu einrichten"-Knopf, der
wie `setup/start` funktioniert, aber ein bereits bestätigtes Geheimnis überschreiben darf).

### Ein real gefundener Fehler, per Smoke-Test gegen eine echte Serverinstanz entdeckt

`request.state.erp_user` wird von `app/main.py`s Middleware über eine EIGENE, bereits wieder
geschlossene `SessionLocal()`-Instanz geladen -- nicht über die Session, die ein Endpunkt per
`Depends(get_db)` bekommt (das ist grundsätzlich eine ANDERE Session, siehe `require_admin()`/
`user_from_request()`). Die erste Fassung von `app/routers/account.py` mutierte dieses Objekt
direkt (`user.totp_secret_encrypted = ...`, `user.password_hash = ...`) und committete über die
Endpunkt-eigene Session -- die Änderung wurde dadurch STILLSCHWEIGEND NICHT persistiert, ohne
jede Fehlermeldung. Aufgefallen erst bei einem echten Ende-zu-Ende-Smoke-Test gegen eine
isolierte, aber echt laufende Serverinstanz (nicht die reine Testsuite: dort teilten sich
Middleware und Endpunkt in `router_test_client()`/den ersten `TestClient`-Testaufbauten
versehentlich dieselbe Session, was den Fehler verdeckte). Behoben in
`app/routers/account.py::_current_user()`: lädt den Benutzer jetzt IMMER über `db.get()` in der
jeweils richtigen Session neu, statt das über `request.state` hereingereichte Objekt direkt zu
verwenden -- exakt das Muster, das der Rest des Projekts (z. B. `routers/users.py`) an dieser
Stelle bereits einhält (`current` aus `require_admin()` wird dort nur für Vergleiche gelesen, nie
mutiert). Die Testaufbauten in `tests/test_v250_two_factor_auth.py` wurden danach bewusst auf
GETRENNTE Session-Objekte für Middleware und Endpunkte umgestellt (ein gemeinsamer Engine, aber
`sessionmaker()` liefert für jeden Aufruf eine neue Session), damit ein künftiger Rückfall in
dasselbe Muster wieder auffällt, statt von einem zu großzügigen Testaufbau verdeckt zu werden.

### Tests

`tests/test_v108_login_lockout_and_logging.py` (überarbeitet, nicht mehr In-Memory): Benutzername-
UND IP-Sperre einzeln und gemeinsam, automatisches Aufräumen alter Zeilen, identische
Fehlermeldung für unbekannten Benutzernamen/falsches Passwort. `tests/test_v250_two_factor_auth.py`:
`app/two_factor.py` isoliert (Setup/Bestätigung/Verifikation/Wiederherstellungscodes/Reset), die
abgebrochene-Einrichtung-Frage explizit, Admin-setzt-anderen-Admin-zurück-nie-sich-selbst, sowie
eine echte Ende-zu-Ende-Prüfung über einen eigens für den Test aufgebauten `TestClient` mit
echten Cookies (nicht `router_test_client()`, das die Identität komplett fälscht) -- Login ohne
zweiten Faktor wird zur Einrichtung geleitet, Business-Endpunkte bleiben bis dahin gesperrt,
nach Bestätigung frei; ein bereits eingerichteter Administrator muss bei jedem Login erneut den
Code eingeben; Nicht-Administratoren sind nie betroffen; wiederholt falsche Codes lösen die
2FA-eigene Sperre aus. `tests/test_v251_account_self_service.py`: Passwortänderung (inkl. für
normale Benutzer, nicht nur Administratoren), Seiteninhalt/Verdrahtung (Muster
`test_v163_sidebar_login_status.py`), und `scripts/reset_admin_2fa.py`s `main()` direkt gegen
eine isolierte Testdatenbank (niemals die echte `DATABASE_URL`) -- Bestätigung korrekt/falsch/
`--yes`/unbekannter Benutzername.

## Diesem Gerät für 30 Tage vertrauen (seit 1.5.11)

Der zweite Faktor musste bis hierhin bei JEDER Anmeldung erneut eingegeben werden -- auf Wunsch
prüfbar/optional machen, ohne die eigentliche Pflicht (1.3.34) aufzuweichen: das Passwort bleibt
in jedem Fall bei jeder Anmeldung verlangt, nur die Code-Abfrage entfällt auf einem zuvor als
vertraut markierten Gerät für 30 Tage. Auf ausdrückliche Vorgabe erst ein reiner Befund (wie 2FA
und das Anmelde-Cookie heute funktionieren, ALLE Stellen im Code, die den zweiten Faktor oder das
Passwort ändern), dann nach Bestätigung gebaut.

### Befund: fünf Stellen ändern den zweiten Faktor oder das Passwort

Ein projektweiter Grep auf `password_hash\s*=|totp_confirmed_at\s*=|totp_secret_encrypted\s*=`
bestätigte Vollständigkeit über die reine Code-Lektüre hinaus. `two_factor.reset()`
(`app/two_factor.py`) ist eine einzige, gemeinsam genutzte Funktion mit ZWEI unabhängigen
Aufrufern (Admin-Reset eines ANDEREN Kontos, `POST /api/users/{id}/reset-two-factor`, UND das
Notfallskript `scripts/reset_admin_2fa.py`) -- ein einziger Hook dort deckt beide automatisch ab.
Dazu zwei Passwort-Stellen (`POST /api/account/change-password` für die eigene Änderung,
`PUT /api/users/{id}` für ein von einem Administrator für ein ANDERES Konto gesetztes Passwort --
letzteres der beim Befund gefundene, in der ursprünglichen Aufzählung nicht enthaltene fünfte
Fall: ohne ihn bliebe die Lücke, dass ein Admin-Passwortwechsel für einen anderen Nutzer dessen
vertraute Geräte stehen lässt). Der fünfte "Stellen"-Zähler zählt den ausdrücklichen Widerruf
("Alle vertrauten Geräte abmelden") als eigene, dritte Bedingung neben "2FA neu eingerichtet/
zurückgesetzt" und "Passwort geändert" mit -- macht rechnerisch: zwei Aufrufer von `reset()` +
zwei Passwort-Stellen + ein expliziter Widerruf = fünf Stellen insgesamt.

**Ersteinrichtung (`confirm_setup()`) ist bewusst KEINE der fünf Stellen** -- sie kann laut
Betreiberentscheidung ohnehin nur einmal auf einem noch unkonfigurierten Konto laufen
(`is_configured()`-Sperre in `start_two_factor_setup()`/`confirm_two_factor_setup()`); eine
"Neueinrichtung" existiert im Code nur als "erst `reset()`, dann `confirm_setup()` auf dem dann
wieder leeren Konto" -- bereits vollständig durch den `reset()`-Hook abgedeckt, kein eigener
sechster Fall.

### Server-seitig verwaltet, eigenständiges Cookie (`app/device_trust.py`)

Ein Cookie allein würde keinen Widerruf erlauben -- deshalb eine neue Tabelle
(`app/models.py::TrustedDevice`, `user_id`/`token_hash`/`expires_at`, `cascade="all,
delete-orphan"`-Relationship auf `AppUser`, Muster `TwoFactorRecoveryCode`) plus ein
DRITTES, von `dk_erp_auth`/`dk_erp_otp_ok` unabhängiges, signiertes Cookie (`dk_erp_trust`).
Anders als bei den beiden bestehenden Cookies trägt es aber keine HMAC-Signatur über
`secret_key()` -- unnötig, da der Cookie-Wert (Zeilen-ID + ein `secrets.token_urlsafe(32)`-
Geheimnis mit 256 Bit Entropie) selbst schon unforgeable ist: der Server vergleicht das
mitgeschickte Geheimnis gegen den in der Zeile gespeicherten Hash
(`hash_password()`/`verify_password()`, dieselbe Technik wie bei Wiederherstellungscodes --
das Geheimnis wird nie zurückgelesen, nur beim Prüfen verglichen). Migration `0f7bda3397f1`
(neue Tabelle, kein Regel-1-Fall -- keine NOT-NULL-Spalte auf einer bestehenden Tabelle).

`app/device_trust.py::create_trust(db, user)` legt eine neue Zeile an und liefert den fertigen
Cookie-Wert; `check_trust(db, user, cookie_value)` prüft Ablauf UND -- entscheidend für die
Konten-Isolation -- dass die geladene Zeile `user_id == user.id` trägt, bevor der Hash überhaupt
verglichen wird: ein (echtes oder gefälschtes) Cookie, das auf ein fremdes Konto zeigt, scheitert
so unabhängig vom Geheimnis; `revoke_all(db, user)` löscht alle Zeilen eines Kontos (aufgerufen
an allen fünf oben genannten Stellen). Gültigkeit ist FEST 30 Tage ab dem Setzen des Häkchens,
keine gleitende Verlängerung bei jeder erneuten Anmeldung.

### Checkbox nur bei der Routine-Bestätigung, nie bei der Ersteinrichtung

Auf ausdrückliche Betreiberentscheidung: die Checkbox "Diesem Gerät für 30 Tage vertrauen"
erscheint AUSSCHLIESSLICH bei `POST /api/account/2fa/verify` (neues Schema
`TwoFactorVerifyRequest(TwoFactorCodeRequest)` mit zusätzlichem `trust_device: bool = False`) --
niemals bei `POST /api/account/2fa/setup/confirm` (bleibt bei `TwoFactorCodeRequest` ohne dieses
Feld, ein untergeschobenes `trust_device` im JSON-Body wird von Pydantic stillschweigend
ignoriert). Begründung: bei der Ersteinrichtung sieht der Nutzer gerade zum ersten Mal die
Wiederherstellungscodes und baut den Schutz gerade erst auf -- ihn im selben Schritt für 30 Tage
auszusetzen wäre widersprüchlich, und wäre zudem inkonsistent mit der dritten Bedingung oben
(eine Neueinrichtung LÖSCHT alles Vertrauen über den `reset()`-Hook, direkt im selben Schritt
wieder eins zu setzen wäre in sich widersprüchlich). Das Vertrauen greift dadurch erst ab der
nächsten, zweiten Anmeldung.

**Before/after-Reihenfolge geprüft, wie vom Betreiber verlangt**: ein Widerruf darf nie ein im
selben Vorgang neu erzeugtes Vertrauen mittreffen. Bei den beiden Passwort-Stellen ist die
Reihenfolge im Code fest verankert -- erst `db.commit()` für den neuen `password_hash`, dann
erst `device_trust.revoke_all()` --, und da an keiner der beiden Stellen im selben Aufruf ein
neues Vertrauen entstehen kann (keine der beiden Endpunkte kennt `trust_device`), gibt es dort
grundsätzlich nichts, was kollidieren könnte. Bei `confirm_setup()` entsteht aus demselben Grund
(kein Häkchen an dieser Stelle) ebenfalls nie ein neues Vertrauen, das ein `reset()`-Aufruf
versehentlich mitlöschen könnte.

### Login-Integration: das Passwort bleibt unberührt, nur die Code-Abfrage entfällt

`POST /api/auth/login` (`app/routers/auth.py`) prüft weiterhin AUSSCHLIESSLICH Benutzername/
Passwort und setzt das Anmelde-Cookie IMMER. Neu: bei einem Administrator mit bereits
konfiguriertem zweiten Faktor wird zusätzlich ein mitgeschicktes `dk_erp_trust`-Cookie gegen
GENAU dieses Konto geprüft (`device_trust.check_trust()`) -- ist es gültig, wird das
`dk_erp_otp_ok`-Cookie direkt hier gesetzt statt (wie bisher unbedingt) gelöscht, und die
Antwort trägt ein neues `otp_ok`-Feld. `login.html` nutzt dieses Feld, um den bisherigen
Zwischenstopp auf `/account` zu überspringen (`(d.two_factor_required&&!d.otp_ok)?'/account':...`
statt zuvor nur `d.two_factor_required?...`) -- ein vertrautes Gerät landet dadurch direkt am
eigentlichen Ziel, nicht erst auf der Kontoseite.

### "Alle vertrauten Geräte abmelden"

Neuer, für jede angemeldete Person erreichbarer Endpunkt `POST
/api/account/trusted-devices/revoke-all` (Selbstbedienungsmuster wie `change_password()` --
`_current_user()`, keine feste Rollenprüfung, in `ROLE_AUDIT_EXEMPT` einzeln begründet wie
`change-password` direkt daneben) -- ruft `revoke_all()` für das EIGENE Konto auf und löscht das
eigene `dk_erp_trust`-Cookie. Button unter "Mein Konto" im 2FA-Statusbereich, mit `confirm()`
(Regel 4: kein `prompt()`, `confirm()` für eine einfache Ja/Nein-Bestätigung ist etabliert).

### Angriffstest

`tests/test_v292_device_trust.py` (20 Tests): `app/device_trust.py` isoliert (Rundlauf, Ablauf,
Kauderwelsch-/fehlendes Cookie, gefälschtes Geheimnis bei echter Zeilen-ID, Konten-Isolation,
`revoke_all()` trifft nie ein fremdes Konto und löscht mehrere eigene Geräte vollständig). Sowie
eine echte Ende-zu-Ende-Prüfung über einen eigens aufgebauten `TestClient` mit echten Cookies
(Muster `test_v250_two_factor_auth.py`): **jede der fünf Stellen einzeln** -- nach jeder von
ihnen ist ein zuvor vertrautes Gerät nachweislich wertlos, ein Login mit dem alten Cookie liefert
`otp_ok: false`, der Code wird wieder verlangt (zusätzlich zur Verhaltensprüfung auch direkt per
`device_trust.check_trust()` und einer leeren `TrustedDevice`-Abfrage bestätigt). Dazu eine
Gegenprobe (eine Änderung OHNE `new_password` an `PUT /api/users/{id}` lässt das Vertrauen
unangetastet -- die Revokation hängt am Passwort, nicht an jeder Änderung des Datensatzes), ein
gefälschtes/manipuliertes Trust-Cookie wird beim Login abgelehnt, und das Trust-Cookie eines
Kontos gewährt nachweislich nie Zugriff unter einem anderen Konto (inkl. der Umkehrprobe, dass
dasselbe Cookie beim RICHTIGEN Konto weiterhin funktioniert). Die Checkbox erzeugt bei
`confirm_setup()` in keinem Fall ein Vertrauen, selbst wenn das Feld im Request-Body
untergeschoben wird. Volle Suite: 1688 Tests grün.

## Serverseitige Anmeldeschranke für Seiten (seit 1.3.47)

Auf Nutzeranfrage geprüft: was passiert bei Aufruf von `/` ohne Anmeldung, `/` mit
Anmeldung, `/login` bei bestehender Anmeldung -- und ob nach dem Anmelden zur ursprünglich
gewünschten Seite zurückgeführt wird. Befund vor dieser Version: **keine** HTML-Seite prüfte
den Anmeldestatus serverseitig -- jede Seite (auch `/tasks`, `/settings`, `/` selbst) rendere
ihr Gerüst mit Status 200, unabhängig davon, ob jemand angemeldet war. Die einzige
Auswirkung fehlender Anmeldung war rein clientseitig: `_sidebar.html`s
`fetch('/api/auth/status')` zeigte dann nur ein Login-Formular im Fußbereich, der übrige
Seiteninhalt blieb (nutzlos) stehen. `/` mit Anmeldung zeigte bereits korrekt das Dashboard
-- aber nicht durch eine Weiterleitung, sondern weil `/` schon immer direkt `dashboard.html`
rendert (`dashboard_page()`, keine separate `/dashboard`-Route). `/login` bei bestehender
Anmeldung zeigte die Maske unverändert erneut -- `login_page()` prüfte den Anmeldestatus
gar nicht.

**Behoben, zwei Teile:**

1. **`app/main.py::_page_requires_login(has_users, method, path)`** -- bewusst eine neue,
   getrennte Funktion, NICHT in `_request_requires_login()` verschmolzen: eine `/api/`-Anfrage
   soll bei fehlender Anmeldung weiterhin die dortige 401-JSON-Antwort bekommen, nie einen
   Redirect auf eine HTML-Seite (ein API-Client könnte damit nichts anfangen). Greift nur bei
   `GET`, nicht `/api/...`, und lässt `/login` (sonst könnte sich niemand anmelden), `/health`
   (externe Überwachung, bereits zuvor ungated) und `/manifest.json` (reine PWA-Ressource der
   Monteursansicht, ohnehin nur von der bereits angemeldeten Seite `/mobil` aus verlinkt)
   sowie die bereits bestehende Bootstrap-Ausnahme (kein einziger ERP-Benutzer angelegt --
   `/users` muss für die allererste Kontoanlage erreichbar bleiben) unangetastet. In der
   Middleware (`identity_and_audit_middleware`) verdrahtet: ohne angemeldeten Benutzer liefert
   eine sonst betroffene Seite jetzt `302 → /login?next=<Pfad>` statt zu rendern.
2. **`app/routers/pages.py::login_page()`** -- leitet weiter, wenn `request.state.erp_user`
   bereits gesetzt ist: auf `/`, außer ein Administrator hat den zweiten Faktor noch nicht
   bestätigt (`not request.state.otp_ok`), dann auf `/account` -- dort ist ohnehin nichts
   anderes nutzbar (siehe `_blocked_pending_two_factor()`), ein Redirect aufs Dashboard hätte
   dort nur einen weiteren, überflüssigen Zwischenschritt über `_sidebar.html`s eigene
   Weiterleitung erzeugt.

**Rückführung zur ursprünglich gewünschten Seite (`?next=`), auf Nachfrage ergänzt** -- Kosten
waren minimal, da `login.html` einen solchen Parameter bereits liest und honoriert (bisher nur
für die bestehenden Abmelden-Links gebaut, siehe `_sidebar.html`/`_topbar.html`/
`_mobile_header.html`/`vor_ort.html`: `location.href='/login?next='+encodeURIComponent(
location.pathname)`). Der neue Redirect in `identity_and_audit_middleware` hängt dieselbe
Konvention an (`?next=<Pfad>`, ohne Query-String -- exakt wie bei jenen Links) -- keine
Template-Änderung nötig, `login.html`s Anmeldeformular führt danach automatisch zur
ursprünglich gewünschten Seite statt immer zu `/projects` (dem bisherigen Rückfall ohne
`next`, unverändert).

**Fallstrick beim Testen, selbst gefunden**: `tests/test_v218_template_rendering.py`
(`router_test_client()`, injiziert einen fest angemeldeten Admin-Kontext OHNE die produktive
Middleware) rendert JEDE Seiten-Route inkl. `/login` -- die neue `login_page()`-Logik griff
dabei auf `request.state.otp_ok` zu, das dieser Testaufbau nie setzt (nur die echte Middleware
tut das). `AttributeError` statt eines einfachen Testfehlers. Behoben durch
`getattr(request.state, "otp_ok", True)` statt direktem Attributzugriff -- robuster
Rückfallwert, passend zum bereits etablierten Muster in `app/deps.py::require_admin()`
(`getattr(request.state, "erp_user", None)`).

**Isolierter Ende-zu-Ende-Test** (`tests/test_v256_login_wall_for_pages.py`, Muster
`test_v250_two_factor_auth.py::_make_test_app()` -- eigene, throwaway In-Memory-SQLite-Engine,
eigene, aus den echten Funktionen `_page_requires_login()`/`_request_requires_login()`
nachgebaute Middleware, NICHT `router_test_client()`, das für "ohne Anmeldung"-Szenarien
ungeeignet ist): direkte Prüfung der Entscheidungsregel selbst (analog
`test_v106_access_control.py`), sowie über einen echten `TestClient` mit echten Cookies --
unangemeldeter Aufruf einer geschützten Seite liefert `302` mit korrektem `next=`, `/login`
selbst bleibt erreichbar und zeigt die Maske, `/health` bleibt ungated, die Bootstrap-Ausnahme
vor der ersten Kontoanlage greift, eine angemeldete Person erreicht Seiten direkt, `/login`
leitet eine bereits angemeldete Person weiter (auf `/` bzw. `/account` bei ausstehendem
zweitem Faktor). **Bewusst nicht end-to-end mit echtem Browser geprüft** (dieselbe, bereits
mehrfach dokumentierte Werkzeug-Einschränkung dieser Umgebung) -- `login.html`s eigene,
bereits bestehende JS-Auswertung von `next` (unverändert) lässt sich ohne echten Browser
nicht ausführen; die Tests belegen stattdessen den vollständigen SERVERSEITIGEN Anteil des
Rundwegs (korrekter `next`-Wert im Redirect, Zielseite nach der Anmeldung tatsächlich direkt
erreichbar).

### Fehlerbehebung (seit 1.3.48): zwei reale Fehler in der Umleitung, auf dem Produktivserver gefunden

**Fehler 1: `/login` leitete trotz bestehender, vollständiger Anmeldung nicht auf `next`
weiter.** `login_page()` (1.3.47) redirectete eine bereits angemeldete Person mit
bestätigtem zweitem Faktor immer auf `/`, unabhängig von einem mitgegebenen `?next=` --
behoben: liest `next` jetzt über die neue `_safe_next_target()` (siehe unten) und leitet
dorthin weiter, sonst weiterhin aufs Dashboard.

Die konkret gemeldete Beobachtung ("Anmeldemaske erscheint erneut, obwohl die Sitzung
besteht") hatte aber eine ANDERE, eigentliche Ursache, die dieser Fix allein nicht behoben
hätte: `account.html`s Link "← Zur Startseite" trug `onclick="if(document.referrer){
history.back();return false}"` -- während der 1.3.34-Zwei-Faktor-Pflicht zeigte
`document.referrer` dort auf `/login` (die Seite, von der `login.html`s JS nach der
Passwort-Eingabe auf `/account` weiterleitet). Ein Klick sprang deshalb über den
Browser-Verlauf zurück auf genau diese Login-Ansicht -- ggf. direkt aus dem bfcache, **ohne
jede Serveranfrage**, weshalb auch ein korrekt umleitendes `login_page()` das Symptom nicht
verhindert hätte: der Browser fragte den Server gar nicht erst. Behoben durch einen
einfachen `href="/"` ohne den `history.back()`-Zusatz -- "Zur Startseite" meint ein
konkretes Ziel, kein "zurück zur vorigen Seite" wie die sonst im Projekt üblichen
`history.back()`-Links (`users.html`, `master_data_form.html` u. a., dort unverändert
richtig, da deren Vorseite immer eine legitime, bereits angemeldete Seite ist).

**Fehler 2: nach Bestätigung des Codes landete man auf `/account` statt auf dem
eigentlichen Ziel.** `account.html::verifyCode()` (die ROUTINE-Bestätigung -- zweiter Faktor
war schon eingerichtet, nur diese Sitzung musste ihn noch bestätigen) rief nach Erfolg nur
`load()` auf, was lediglich die Kontoseite selbst neu zeichnete (zeigt dann "Passwort
ändern"/Zwei-Faktor-Status). Behoben: leitet jetzt auf `next` bzw. das Dashboard weiter.
**Bewusst unverändert**: die ERSTEINRICHTUNG (`confirmSetup()`/`finishSetup()`) bleibt auf
`/account` -- dort müssen erst die einmalig angezeigten Wiederherstellungscodes gesehen
werden, `/account` ist in diesem Fall das tatsächliche, gewollte Ziel, kein Zwischenschritt.
Damit `next` über den Zwischenschritt `/account` hinweg erhalten bleibt (vorher ging dabei
jede Information über das ursprüngliche Ziel verloren), hängt `login.html` beim Weiterleiten
auf `/account` jetzt `location.search` unverändert an.

**`_safe_next_target()`** (`app/routers/pages.py`, neu): da `login_page()` seit 1.3.48 einen
vom Client mitgegebenen `next`-Wert tatsächlich für einen SERVERSEITIGEN Redirect verwendet
(anders als `app/main.py`s Middleware, die `next` selbst aus dem aufgerufenen Pfad baut und
deshalb nichts validieren muss), wird der Wert vorher geprüft -- akzeptiert nur Werte, die
mit genau einem `/` beginnen, lehnt `//...` (protokoll-relativ) und absolute URLs ab. Ohne
diese Prüfung wäre ein serverseitiger offener Redirect entstanden (`?next=https://
evil.example/...`), eine strengere Gefahrenklasse als die bereits bestehende, rein
clientseitige `next`-Auswertung in `login.html` (dort schon seit früherer Version
ungeprüft, aber dort nur wirksam, wenn die Zielseite selbst dieses JS ausführt -- kein
neuer Fund, unverändert gelassen, siehe „Bekannte, bewusst offene Punkte").

**Geprüft, wie verlangt: `request.state.otp_ok` überall korrekt ausgewertet?** Projektweiter
Grep bestätigt genau drei Lesestellen: `app/main.py` selbst (setzt den Wert), `app/routers/
auth.py::auth_status()` und `app/routers/pages.py::login_page()` -- beide Leser nutzen
bereits `getattr(request.state, "otp_ok", True)` mit sicherem Rückfall (der zweite davon erst
seit 1.3.47, siehe dort für den Fund im Testaufbau, der genau diese Absicherung nötig
machte). Kein weiterer Fund.

**Tests** (`tests/test_v257_login_redirect_fixes.py`): vier Kombinationen (next: ja/nein ×
zweiter Faktor eingerichtet: ja/nein) für `login_page()`s Entscheidung bei bestehender
Anmeldung, sowie der vollständige serverseitige Rundweg für alle drei Anmeldewege (ohne
Zwei-Faktor, über die Ersteinrichtung, über die Routine-Bestätigung) -- jeweils bestätigt,
dass ein nachfolgender Aufruf tatsächlich zum ursprünglichen Ziel führt, nicht zurück nach
`/account`. Dazu `_safe_next_target()` isoliert sowie drei Strukturprüfungen der
Template-Quellen (next-Weitergabe in `login.html`, `verifyCode()` leitet weiter statt
`load()` erneut aufzurufen, der "Zur Startseite"-Link trägt kein `history.back()` mehr) --
die eigentliche JS-Navigation selbst lässt sich ohne echten Browser nicht ausführen
(dieselbe, wiederholt dokumentierte Werkzeug-Einschränkung dieser Umgebung).

## Sitzungen auf dem Server, Weiterleitungsziele, Cache-Verbot (seit 1.8.98)

Was oben über das Anmelde-Cookie steht (Benutzer-ID, Ablauf, HMAC über `secret_key()`; ein zweites Cookie `dk_erp_otp_ok` für den
bestätigten zweiten Faktor) gilt seit 1.8.98 nicht mehr: `dk_erp_auth` trägt den Zufallswert einer Sitzung auf dem Server
(`app/sitzungen.py`, Tabelle `user_sessions`, nur der SHA-256 gespeichert, fest 12 h), der zweite Faktor gilt je Sitzung
(`second_factor_at`). Abmelden beendet die Sitzung; die fünf Stellen, die Passwort oder zweiten Faktor ändern (siehe "Befund: fünf Stellen
ändern den zweiten Faktor oder das Passwort" oben), und das Deaktivieren eines Benutzers beenden zusätzlich zu den vertrauten Geräten alle
Sitzungen des Kontos (der ausdrückliche Widerruf "Alle vertrauten Geräte abmelden" nicht). `_safe_next_target()` ist durch
`app/weiterleitung.py::sicheres_ziel()` ersetzt, im Browser prüft `_weiterleitung.html::sicheresZiel()` dasselbe; die Middleware steht in
`app/anmeldeschranke.py` und setzt `Cache-Control: no-store` an jede Antwort an eine angemeldete Sitzung. Herleitung, Festlegungen und
Tests: `docs/archiv/befund-vor-echtbetrieb.md`, "Umsetzung 1.8.98"; Regel 30.

**Seit 1.8.127 (Redesign Stufe 1)** die einzige Ausnahme vom Cache-Verbot und von der Anmeldepflicht: Design-Dateien unter `/static/`
(`app/design_dateien.py`). Die Schranke lässt eine Anfrage ohne Anmeldung und ohne Datenbank durch, wenn `ist_design_pfad()` sie
annimmt (GET/HEAD, `/static` plus Abschnitte aus `[a-z0-9._-]`, kein `..`, nichts prozentkodiert -- kein Präfixvergleich); eine
Antwort 200 trägt `Cache-Control: public, max-age=31536000, immutable`, jede andere dort `no-store`. Angriffstests über ASGI und gegen
einen echten uvicorn: `docs/archiv/redesign.md`, „Stufe 1: Fundament“; Regel 37.

## PostgreSQL-Umstieg: Migrationskette repariert (seit 1.3.35)

Erste Reparaturrunde vor dem eigentlichen Datenumzug -- Nutzervorgabe: "Wir reparieren zuerst,
bevor irgendetwas umzieht." Datenumzug (eigenes Python-Skript statt pgloader, wie abgestimmt),
Backup-Skript-Umbau und die Abschaltung von `create_all()` im Produktionsbetrieb sind bewusst
NICHT Teil dieser Runde -- alle drei sind erkannt und berichtet, aber eigene, spätere Schritte.

### Der `e057d15af828`-Fund: der Migrations-Workflow-Fallstrick, tatsächlich eingetreten

Die Migration `e057d15af828` ("Rechnungswesen") bestand vollständig aus `pass`/`pass` -- ein
echter No-op, keine invertierte oder unvollständige Logik. Betroffen waren ausgerechnet
`invoices`/`invoice_items`, zwei der zentralsten Tabellen des ganzen Projekts.

**Wie das entstanden ist** -- exakt der Mechanismus, der im Abschnitt "Migrations-Workflow"
unten bereits als allgemeine Warnung beschrieben ist ("Fallstrick, seit 1.2.23 bekannt:
`app/main.py` ruft beim Import `Base.metadata.create_all(bind=engine)` auf"), hier aber der
tatsächliche Beweis, dass er real zugeschlagen hat, nicht nur eine theoretische Gefahr: als das
Rechnungswesen-Feature gebaut wurde, hat irgendein Vorgang (ein Testlauf, ein Serverstart, ein
simpler `import app.main`) `app.main` geladen, BEVOR `alembic revision --autogenerate` für die
neuen `Invoice`/`InvoiceItem`-Modelle lief. `create_all()` legte beide Tabellen dabei bereits
real in der SQLite-Datei an. Als Autogenerate danach lief, verglich es den ORM-Modellstand gegen
die (durch `create_all()` bereits identische) reale Datenbank -- fand keinen Unterschied -- und
erzeugte eine leere Hülle statt der beiden `CREATE TABLE`-Anweisungen.

**Warum das unter SQLite jahrelang unsichtbar blieb**: `create_all()` läuft bei JEDEM Start von
`app/main.py` erneut (dasselbe Sicherheitsnetz, das den Fehler verursacht hat, verdeckte ihn
danach zuverlässig weiter) -- eine lokale, immer schon laufende SQLite-Installation hatte die
Tabellen dadurch bei jedem Start automatisch nachgezogen, unabhängig vom Zustand der
Migrationskette. Erst eine komplett FRISCHE Datenbank, aufgebaut ausschließlich über
`alembic upgrade head` OHNE je einen `create_all()`-Lauf dazwischen, würde diesen Widerspruch
zeigen -- exakt der Fall bei einer neuen PostgreSQL-Installation für den geplanten Serverumzug,
wo bei einer leeren Zieldatenbank kein `create_all()` mehr rettend eingreift. Gefunden per
Skript, das alle `Base.metadata.tables` gegen jeden `create_table(...)`-Aufruf in
`alembic/versions/*.py` abgeglichen hat -- `invoices`/`invoice_items` waren die einzigen beiden
Tabellen im ganzen Projekt ohne eine erzeugende Migration.

**Reparatur, in-place statt angehängt**: da die reale, produktive `dachkonzepte_erp.db` längst
weit über diesem Punkt steht (Head `1b55170709a6`) und Alembic Revisionen ausschließlich über
die `alembic_version`-Tabelle trackt (nie inhaltlich erneut ausführt), ist ein nachträgliches
Befüllen der bereits angewendeten Migration sicher -- verifiziert durch `alembic current`/
`alembic upgrade head` gegen die reale Datei, die dabei unverändert bei ihrem Head-Stand
blieb (kein "Running upgrade"). Die Migration musste dabei den historischen Spaltenstand ZUM
DAMALIGEN ZEITPUNKT DER KETTE abbilden, nicht das heutige Vollschema -- sonst hätten die vier
später folgenden `batch_alter_table('invoices'/'invoice_items', ...)`-Migrationen (`bb175f455b64`,
`3eb9f52b38ab`, `8c0bddc8321c`, `369f94b5d5d3`) versucht, bereits vorhandene Spalten erneut
hinzuzufügen. Rekonstruiert durch Rückrechnen: alle vier Folgemigrationen gelesen, ihre
`add_column`-Aufrufe von `invoices`s heutigem 31-Spalten-Vollschema abgezogen (Ergebnis: 23
historische Spalten -- ohne `tax_key_id`, `tax_notice_text`, `outro_text_2`, `email_sent_at`,
`email_sent_to`, `payment_terms_text_template`, `skonto_percent`, `skonto_days`), gegen
`app/models.py`s eigene "seit 1.0.4x"-datierte Docstring-Kommentare der `Invoice`-Klasse
kreuzgeprüft (deckungsgleich). `invoice_items` bekam dagegen das volle heutige Schema, da KEINE
spätere Migration diese Tabelle je verändert (zweiter Grep bestätigt).

### Die übrigen vier Reparaturpunkte derselben Runde

- **`datetime('now')`** (SQLite-spezifische SQL-Funktion, unter PostgreSQL unbekannt) in
  `257fb2967c93`/`ab5eef23f9ed` durch `sa.text(...).bindparams(now=datetime.utcnow())` ersetzt --
  SQLAlchemy übersetzt den gebundenen Python-`datetime`-Wert dialektkorrekt.
- **Boolean-Literale in rohem SQL** (`1`/`0`, unter PostgreSQL strikt typisiert statt implizit
  nach `boolean` konvertiert wie bei SQLite) in sieben Migrationen (`4609e3fc8976`,
  `06299a5101f5`, `2fffb80e5567`, `0064c87051aa`, `5c8715dba230`) auf gebundene Python-`True`/
  `False`-Parameter bzw. `TRUE`/`FALSE`-SQL-Schlüsselwörter umgestellt (letzteres nur, wo keine
  Bind-Infrastruktur in der jeweiligen Anweisung existierte). **App-seitige
  `Column == True/False`-ORM-Vergleiche blieben ausdrücklich unangetastet** -- die übersetzt
  SQLAlchemy bereits pro Dialekt korrekt, betroffen war ausschließlich rohes `sa.text()`-SQL.
- **`app/audit.py:263`**: `AuditLog.actor_name.contains(actor)` (case-insensitive unter SQLite,
  case-sensitive unter PostgreSQL -- hätte eine Audit-Log-Suche nach Beauftragtem auf Postgres
  unauffindbar strenger gemacht) auf `.ilike(f"%{actor}%")` umgestellt. Projektweite Prüfung auf
  weitere `.contains()`/`.startswith()`-Fälle mit derselben Gefahr: kein zweiter Fund.

### Verifikation -- fester Bezugspunkt für künftige Nachfragen

**Stand: Version 1.3.35, verifiziert am 13.09.2026.** Falls in einem halben Jahr jemand fragt,
ob die Migrationskette tatsächlich vollständig gegen PostgreSQL läuft: ja, ab genau dieser
Version, mit vier konkreten Nachweisen, keiner davon nur behauptet:

1. Eine lokale, portable PostgreSQL-17-Instanz (EnterpriseDB-ZIP-Binaries, kein Admin-Zugriff
   nötig -- `%LOCALAPPDATA%\pgportable`, Port 5433, Datenbank `spielwiese`) wurde geleert und
   `alembic upgrade head` OHNE `DATABASE_URL`-Override auf SQLite ausgeführt -- alle 55
   Migrationen liefen vollständig und fehlerfrei durch, `alembic_version` landete korrekt bei
   `1b55170709a6`, `information_schema.tables` zeigte die erwarteten 122 Tabellen (121
   ORM-Modelle + `alembic_version`).
2. Dieselbe, frisch geleerte SQLite-Datei (kein Bestand, kein `create_all()`-Vorlauf) durchlief
   `alembic upgrade head` ebenfalls vollständig -- keine Regression durch die vier
   dialektneutralen Fixes.
3. Die reale, bereits vollständig migrierte Produktionsdatenbank `dachkonzepte_erp.db` blieb bei
   erneutem `alembic upgrade head` unverändert bei ihrem Head-Stand (kein "Running upgrade") --
   das in-place-Editieren bereits angewendeter Migrationen hat keine Nebenwirkung auf eine
   Installation, die längst darüber hinaus ist.
4. Volle Testsuite `pytest`: 1040/1040 grün.

Sollte diese Prüfung ein weiteres Mal nötig werden (z. B. nach einer künftigen Migration, die
denselben Risikotyp trägt -- ein neues Modell, das versehentlich vor `--autogenerate` per
`create_all()` real angelegt wird), ist die oben beschriebene portable PostgreSQL-Instanz auf
Nutzerwunsch NICHT entfernt worden ("wir brauchen sie noch") -- sie steht für den geplanten
Datenumzug weiterhin bereit, aktuell gestoppt (`pg_ctl stop`), aber mit Daten und Konfiguration
unverändert vorhanden.

### Datenumzugsskript (seit 1.3.36)

Erste Runde des eigentlichen Datenumzugs -- nur das Skript bauen und lokal gegen die portable
PostgreSQL-Instanz ausprobieren; der Umzug auf den Server bleibt ein eigener, späterer Schritt.

**`scripts/migrate_sqlite_to_postgres.py`** -- Notfall-taugliche Aufrufanleitung, direkt
auszuführen (dieselbe Sofort-auffindbar-Anforderung wie bei `reset_admin_2fa.py`, siehe oben):

```
python scripts/migrate_sqlite_to_postgres.py --target-url postgresql+psycopg://user:pass@host:port/dbname
```

Liest standardmäßig die reale `dachkonzepte_erp.db` im Projektordner -- **ausschließlich
lesend**: über SQLites Online-Backup-API in eine temporäre Kopie gesichert (verträgt sich mit
einer parallel laufenden Anwendung), diese zusätzlich per `mode=ro`-URI geöffnet, ein
Schreibversuch würde vom Treiber selbst verweigert, nicht nur vermieden. **Sicherung gegen eine
nicht leere Zieldatenbank** (falsch übergebene Verbindungszeichenfolge, verwechselte
Umgebungsvariable): das Skript verweigert den Dienst, sobald in der Zieldatenbank auch nur eine
Zeile in einer der dem ORM bekannten Tabellen steht -- außer `--force-truncate` wird
ausdrücklich gesetzt, und selbst dann fragt es ohne zusätzliches `--yes` interaktiv nach dem
Datenbanknamen zur Bestätigung (Muster: `reset_admin_2fa.py`). Das Leeren selbst bleibt dabei
strikt auf die Tabellen beschränkt, die `Base.metadata` tatsächlich kennt -- nie ein
pauschales DROP SCHEMA/DATABASE anhand der übergebenen Verbindungszeichenfolge. Ablauf:
`alembic upgrade head` gegen das Ziel, Daten laden (`Base.metadata.sorted_tables`-Reihenfolge),
Fremdschlüssel-Konsistenz der geladenen Daten prüfen, Sequenzen zurücksetzen (jede Tabelle mit
Integer-Primärschlüssel, nicht nur eine vermutete Handvoll), Zeilenzahlen Quelle gegen Ziel
verifizieren, verschlüsselte SMTP-/Microsoft-365-/TOTP-Felder probeweise entschlüsseln (ohne den
Klartext je auszugeben). Dieselbe Anleitung steht auch im Kopfkommentar der Skriptdatei selbst.

**Fund, der über dieses eine Skript hinausgeht -- ein dauerhaftes Prinzip für jedes künftige
Skript gegen PostgreSQL:** der erste Entwurf schaltete für die Dauer des Ladens die
Fremdschlüssel-Trigger auf allen Zieltabellen ab (`ALTER TABLE ... DISABLE TRIGGER ALL`) --
notwendig, weil zwei Tabellen (`quote_sections`/`order_sections`) sich selbst referenzieren
(`parent_id`) und PostgreSQL eine Fremdschlüssel-Bedingung standardmäßig sofort bei jeder
einzelnen Zeile prüft, nicht erst beim Commit. Der erste tatsächliche Testlauf scheiterte damit
sofort: `InsufficientPrivilege: ... ist ein Systemtrigger`. Die internen, eine
Fremdschlüssel-Bedingung durchsetzenden Trigger (`RI_ConstraintTrigger_*`) lassen sich nur von
einem Superuser abschalten -- eine gewöhnliche Anwendungsrolle hat dieses Recht nicht, und genau
eine solche gewöhnliche Rolle ist auf einem gehosteten PostgreSQL-Server (verwaltete Datenbank,
kein eigener Serverzugriff) realistisch alles, was zur Verfügung steht. **Die eigentliche Lehre:
eine Lösung, die Superuser-Rechte voraussetzt, lässt sich lokal (wo die eigene Rolle typischerweise
Eigentümer aller Tabellen ist und mehr darf) erfolgreich testen und scheitert dann erst beim
ersten echten Einsatz auf dem Zielserver -- der schlechteste Zeitpunkt, das zu merken.** Behoben
ohne besondere Rechte: die beiden betroffenen Tabellen werden in mehreren Durchläufen geladen
(erst Zeilen ohne offene Selbstreferenz, dann die, deren Elternzeile bereits geladen ist, beliebig
tief verschachtelbar) -- funktioniert mit jeder Rolle, die schlicht INSERT auf ihre eigenen
Tabellen darf. **Gilt als Grundsatz für jedes künftige Skript, das schreibend gegen eine
PostgreSQL-Datenbank arbeitet**: nichts bauen, das `DISABLE TRIGGER ALL`, `SET
session_replication_role` oder eine vergleichbare, Superuser voraussetzende Abkürzung braucht,
ohne das vorher gegen eine Rolle ohne Superuser-Rechte zu prüfen -- lokal ist die eigene Rolle
fast immer großzügiger berechtigt als später auf dem echten Server.

**Lauf gegen die lokale `spielwiese`-Instanz, Stand 13.09.2026**: 121 Tabellen, 3040 Zeilen,
1,7 Sekunden, 0 Zeilenzahl-Abweichungen, 0 verwaiste Fremdschlüssel. Anschließend die Anwendung
tatsächlich lokal gegen PostgreSQL gestartet (Wegwerf-Testkonto ohne Admin-Rolle, um die
1.3.34-2FA-Pflicht zu umgehen) und geprüft: Kundenliste (162 Kunden), ein Angebot als PDF
(225 KB), ein Einsatzbericht als PDF (2,7 MB inkl. Fotos), das verschlüsselte
Microsoft-365-Client-Secret weiterhin entschlüsselbar. Wichtigster Test: ein neuer Kunde per
`POST /api/customers` angelegt -- id=163, exakt der nächste freie Wert nach dem bisherigen
Maximum 162, bestätigt die zurückgesetzten Sequenzen unter echter Last, nicht nur rechnerisch.
Testkonto/-kunde danach wieder entfernt. **Bewusst NICHT in dieser Runde**: der Umzug auf den
Server selbst -- erst muss der Weg lokal tragen.


## Datenbankverbindungen unter Last (seit 1.8.114)

Vorgabe vom 16.10.2026, Punkt 1: Datenbankverbindungen, Angriffstests unter Last gegen PostgreSQL mit Gegenprobe -- (a) die
Anmeldeschranke liest nicht mehr auf der Event-Loop, ein leerer Pool hält nie den ganzen Prozess an; (b) Dateiantworten geben ihre
Verbindung vor der Übertragung frei, kein „idle in transaction“ während eines Downloads; (c) eine Seitenanfrage braucht nur eine
Verbindung (Jinja-Globals); (d) `pool_pre_ping`, Poolgröße und Zeitlimit passend zu Threadpool und Workern, Werte begründet.

### Befund vor dem Bauen

- **Die Schranke las auf der Event-Loop.** `identitaet_und_audit()` (async) öffnete ihre Sitzung und fragte `app_users` und
  `user_sessions` direkt ab. War der Pool leer, wartete `pool.connect()` bis zum Zeitlimit (Vorgabe von SQLAlchemy: 30 s) -- auf der
  Event-Loop, also für den ganzen Arbeitsprozess: keine Antwort, kein laufender Download, kein `/health`.
- **16 Upload-Endpunkte waren `async def`** (Kundenakte, Projektmappe, Objekt, `/mobil`, Fotos, Logos, Hintergründe, Lieferschein,
  Belege, Adress- und XML-Import): `await file.read()`, danach synchron in die Datenbank -- dieselbe Lage wie die Schranke.
- **`get_db` hielt die Verbindung bis zum letzten Byte.** Eine Abhängigkeit mit `yield` hat in FastAPI den Scope „request“: abgebaut
  wird nach dem Senden der Antwort. Bei einer Datei (Kundenakte, Projektmappe, PDF eines Einsatzberichts mit vielen Fotos) hielt die
  Sitzung ihre Verbindung samt offener Transaktion (das SELECT des Dokuments) für die ganze Übertragung -- in PostgreSQL „idle in
  transaction“. Mit dem Pool von SQLAlchemy (5 + 10) leerten 15 langsame Downloads den Pool eines Prozesses.
- **Jeder Aufruf eines Jinja-Globals öffnete eine Sitzung.** `get_theme()`, `is_module_enabled()` (in der Seitenleiste einmal je
  Modul), `sidebar_logo_url()`, `sidebar_logo_height_px()`, `account_display()` -- eine Seite mit Seitenleiste holte so 37
  Verbindungen nacheinander (`/tasks` 41, `/mobil` 17; gemessen in der Gegenprobe des Zähltests). `/users` hielt dabei schon die eigene (`_require_users_page_access()` mit `get_db`): bei leerem Pool
  wartete die Seite auf sich selbst.
- **Pool ohne Einstellung**: `create_engine()` mit den Vorgaben (5 + 10, 30 s, ohne `pool_pre_ping`) -- nach einem Neustart von
  PostgreSQL scheiterte die erste Anfrage je Verbindung im Pool mit 500.

### Umsetzung 1.8.114

- **Schranke im Threadpool** (`app/anmeldeschranke.py::_lesen()`, über `run_in_threadpool`): Benutzer, Sitzung und für eine Seite die
  Seitendaten in einer Sitzung, danach geschlossen. Wartet sie länger als das Zeitlimit des Pools, antwortet sie 503 mit `Retry-After: 5`
  und „Der Server ist gerade ausgelastet …“ (`ueberlastet()`); dasselbe für jeden Endpunkt über einen Fehler-Handler für
  `sqlalchemy.exc.TimeoutError`, eingebunden in `einbinden()`.
- **Kein Endpunkt mit Datenbank ist async**: die 16 Uploads sind `def` (lesen die Datei mit `file.file.read()` im Threadpool). Die
  403-Seite (`app/main.py`) zeichnet im Threadpool.
- **`Depends(get_db, scope="function")` an allen 701 Stellen** (FastAPI ≥ 0.121, `requirements.txt`): FastAPI schließt die Sitzung,
  sobald der Endpunkt zurück und die Antwort serialisiert ist, vor dem Senden. Für alle Endpunkte, nicht nur Dateien: gemischte Scopes
  ergäben zwei Sitzungen je Anfrage (der Abhängigkeits-Cache von FastAPI unterscheidet nach Scope).
- **Seitendaten** (`app/seitendaten.py`): `laden(db, user)` liest Akzentfarbe, alle Modul-Zustände in einer Abfrage
  (`app/modules.py::stored_module_states()`), Logo der Leiste, seine Höhe und den Kontoknopf -- jeder Teil mit eigenem Rückfallwert und
  `rollback()` nach einem Fehler (sonst lehnte PostgreSQL jede weitere Abfrage derselben Transaktion ab; Vorfall 2 aus
  „Produktivbetrieb“ bleibt abgedeckt). Die Schranke lädt sie für jede GET-Anfrage außerhalb von `/api/` mit (außer `/health`,
  `/manifest.json` und der Umleitung eines Abgemeldeten auf `/login`; seit 1.8.120 nur für Seiten, die gezeichnet werden, siehe
  „Umsetzung 1.8.120“) und legt sie an `request.state` ab; die Globals
  (`app/routers/pages.py`, jetzt mit `pass_context`) lesen nur dort. Ohne Schranke (Tests mit `router_test_client`) lädt der erste
  Global einer Anfrage einmal mit eigener Sitzung.
- **Pool unter PostgreSQL** (`app/database.py::engine_optionen()`, Begründung im Kopf der Datei): `pool_pre_ping=True`, `pool_size=5`,
  `max_overflow=35` (zusammen 40 = Plätze im Threadpool von anyio, je Prozess), `pool_timeout=10` s. Zwei Arbeitsprozesse brauchen
  höchstens 80 Verbindungen; bei `max_connections = 100` (davon 3 für den Superuser) bleiben 17 für Sicherung, `update.sh` samt Probe,
  den Outlook-Abgleich per Cron und psql. Dauerhaft offen bleiben 5 je Prozess. Zeitlimit 10 s: länger wartet nur ein überlasteter
  Prozess, die Anfrage endet dann mit 503, bevor der Baustein der Seite (60 s) oder Nginx (60 s) aufgibt; zugleich löst es den Stau, in
  dem alle Threads auf Verbindungen warten und alle Verbindungen auf einen Thread zum Serialisieren. Abweichende Werte über
  `ERP_DB_POOL_SIZE`, `ERP_DB_MAX_OVERFLOW`, `ERP_DB_POOL_TIMEOUT` (`.env.example`), ungültige brechen den Start mit Meldung ab. SQLite
  bleibt unverändert.

#### Festlegungen 1.8.114 (Bitte bestätigen)

1. **Pool je Arbeitsprozess 5 + 35 = 40 Verbindungen (= Threadpool), Zeitlimit 10 s, `pool_pre_ping`**; über `ERP_DB_POOL_SIZE`, `ERP_DB_MAX_OVERFLOW`, `ERP_DB_POOL_TIMEOUT` änderbar; SQLite unverändert.
2. **Leerer Pool: 503 mit `Retry-After: 5` und „Der Server ist gerade ausgelastet – bitte in einigen Sekunden noch einmal versuchen.“** -- in der Schranke und an jedem Endpunkt, statt 500.
3. **Alle Endpunkte schließen ihre Sitzung vor dem Senden** (`scope="function"` an allen 701 Stellen), nicht nur die Dateiantworten -- auch eine große JSON-Liste an ein langsames Tablet hält sonst ihre Verbindung, und gemischte Scopes ergäben zwei Sitzungen je Anfrage.
4. **Die 16 Uploads sind `def` statt `async def`** (Datei im Threadpool gelesen) -- statt die Datenbankarbeit einzeln in `run_in_threadpool` zu packen; Vorbild die Uploads der Checklisten (seit 1.3.62 `def`).
5. ~~**Die Schranke lädt die Seitendaten für jede GET-Anfrage außerhalb von `/api/`** (außer `/health`, `/manifest.json`, Umleitung auf `/login`), auch wenn die Seite danach umleitet -- einfacher als vorher zu wissen, ob eine Vorlage gezeichnet wird; fünf kleine Abfragen.~~ Korrigiert am 16.10.2026: nur für Seiten, die gezeichnet werden -- umgesetzt in 1.8.120.
6. **`/users` behält seine eigene Sitzung** (zwei Verbindungen nacheinander, nie zwei zugleich); umgestellt wird es mit Stufe 2.
7. **`fastapi>=0.121`** in `requirements.txt` (`scope=` gibt es erst ab 0.121; lokal 0.141.1) -- `update.sh` hebt den Server mit `pip install -r requirements.txt` an.
8. **Der Angriffstest ist Teil der Suite** (opt-in mit `ERP_TEST_POSTGRES_URL` wie alle PostgreSQL-Tests): echter uvicorn auf einem Wegwerf-Schema mit Pool 2, ohne Überlauf, Zeitlimit 3 s; rund 25 s.

#### Nebenbefunde (nur gemeldet, nicht behoben)

1. **`max_connections` auf dem Server ist nicht geprüft** -- die Rechnung oben nimmt die Vorgabe von PostgreSQL (100) an. Steht dort weniger
   oder läuft gunicorn mit mehr als zwei Prozessen, `ERP_DB_MAX_OVERFLOW` senken (Betreiberprüfung: `SHOW max_connections;`).
2. **Der Outlook-Abgleich per Cron (`scripts/sync_outlook_calendars.py`) nimmt denselben Pool** (`app.database`) -- ein Prozess je Lauf,
   unkritisch, aber er zählt bei `max_connections` mit.
3. **Der Threadpool liest auch die Dateien eines Downloads** (`FileResponse` über anyio): sind alle 40 Plätze mit Warten auf Verbindungen
   belegt, stocken laufende Downloads bis zum Zeitlimit des Pools. Im Angriffstest nicht aufgetreten (dort warten höchstens vier).

#### Tests und Prüfung

- Neu `tests/test_v419_verbindungen.py` (12 Tests, ohne PostgreSQL): jede Route der App (über `_IncludedRouter` von FastAPI 0.141
  aufgezählt, über 500) hat `get_db` nur mit `scope="function"`; kein async-Endpunkt und keine async-Abhängigkeit mit Datenbank; die
  Schranke öffnet ihre Sitzung nicht im Thread der Event-Loop; leerer Pool 503 in Schranke und Endpunkt; ein Download der Kundenakte
  beginnt erst, wenn Schranken- und Endpunkt-Sitzung geschlossen sind (ASGI-Beobachter auf `http.response.start`); jede Seite als Admin:
  eine Verbindung, `/users` zwei nacheinander, nie zwei zugleich (Pool-Ereignisse); die Globals zeigen Akzentfarbe, Modul-Schalter und
  Initialen aus den Seitendaten; Pool-Werte, Bezug zum Threadpool von anyio und zu `max_connections`, Umgebungsvariablen, SQLite,
  `.env.example`.
- Neu `tests/test_v419_verbindungen_unter_last.py` (4 Tests, PostgreSQL): echter uvicorn auf einem Wegwerf-Schema, Pool 2/0/3 s, eine
  Datei von 24 MB, langsame Downloads über einen eigenen Socket (Empfangspuffer 8 KB, 256 KB/s). (1) Vier Downloads zugleich: keine
  Verbindung des Servers länger als 1 s „idle in transaction“, Kunde, Seite und `/health` daneben in unter 2 s mit 200, die Downloads
  laufen die ganze Zeit. (2) 40 Seiten (darunter `/users`) und 30 Abfragen zugleich: alle 200. (3) `LOCK TABLE customers`, zwei Abfragen
  halten beide Verbindungen, `/health` und `/projects` warten in der Schranke und bekommen nach 3 s 503 -- ein laufender Download steht
  dabei nie länger als 1,5 s still; danach alles 200. (4) `pg_terminate_backend` auf alle Verbindungen des Servers: die nächsten drei
  Anfragen 200.
- Gegenproben (Regel 24): 7 Fälle, 13 erwartete rote Prüfungen, alle rot aus dem genannten Grund, jede Datei byte-genau zurück (SHA-256):
  Schranke wieder auf der Event-Loop (Thread-Test; Download stand 2,4 s still), ein Upload wieder async (Strukturtest), ohne 503-Handler
  (503-Test), Download der Kundenakte mit `Depends(get_db)` (Strukturtest; Sitzung beim Senden offen; zwei Verbindungen „idle in
  transaction“), Schranke ohne Seitendaten (eine Verbindung mehr je Seite), Globals je Aufruf mit eigener Sitzung (37 Verbindungen je
  Seite, `/users` zwei zugleich; unter Last 503), ohne `pool_pre_ping` (Werte; erste Anfrage nach beendeten Verbindungen 500). Der
  Lasttest „viele Seiten“ war in der ersten Fassung bei den Globals nur in einem von zwei Läufen rot -- die Rückfallwerte der Globals
  verdeckten die Verbindungsnot (Seite 200, aber ohne Akzentfarbe); seither prüft er zusätzlich, dass im Protokoll des Servers keine
  Seitendaten auf ihren Rückfallwert fallen, und die Dauer (unter 10 s statt 20 s): danach in zwei von zwei Läufen rot.
- **Angepasste Erwartungen** (Regel 28), nur Aufbau:
  - `test_v252` (8 Rückfall-Tests der Globals): altes Soll „Patch auf `pages.get_accent_color`/`is_module_enabled`/`sidebar_logo_filename`/`_sidebar_logo_height_px_lookup`/`SessionLocal`“, neues Soll „Patch auf dieselben Teile in `app/seitendaten.py`“; `_is_module_enabled(None, "wartungen")` mit Kontext; Erwartungen (Rückfallwerte) unverändert.
  - `test_v254` (2 Tests): altes Soll `_account_display(user)`, neues Soll `_account_display(None, user)`, Patch auf `seitendaten.resolve_account_display`; Erwartungen unverändert.
  - `test_v064`, `test_v065`, `test_v154` (6 Aufrufe), `test_v224` (1): altes Soll `asyncio.run(upload_…(…))`, neues Soll direkter Aufruf (die Endpunkte sind `def`); Erwartungen unverändert.

### Umsetzung 1.8.120: Seitendaten nur für Seiten, die gezeichnet werden (Korrektur 114-5 vom 16.10.2026)

Vorgabe: „Die Seitendaten lädt die Schranke nur für Seiten, die gerendert werden, nicht für /static, /health und Dateien.“ Bis 1.8.119
lud sie sie für jede GET-Anfrage außerhalb von `/api/` (außer `/health`, `/manifest.json` und der Umleitung eines Abgemeldeten auf
`/login`) -- also auch für `/docs`, `/openapi.json`, unbekannte Adressen wie `/static/app.css`, `/login` eines Angemeldeten und `/` eines
Monteurs (beide leiten nur um) und für eine Seitenadresse mit ungültiger ID (`/orders/abc`, 422 als JSON). Dateien unter `/api/` waren
schon ausgenommen.

- **Seitenroute** (`app/seitendaten.py::seitenroute()`): eine GET-Route der App mit `response_class` HTMLResponse (die Seiten in
  `app/routers/pages.py` und `/mobil`), die die Adresse trifft und deren Pfad- und Abfragewerte FastAPI annimmt
  (`request_params_to_args()` über den Endpunkt und seine Abhängigkeiten). Die Liste je App einmal ermittelt, über `_IncludedRouter`.
- **Umleitung an der Route** (`dk_ohne_seite` am Endpunkt, `app/routers/pages.py`): `/login` für einen Angemeldeten, `/` für einen
  Monteur. `wird_gezeichnet(request, user)` fragt es ab; die Schranke (`_seite_erwartet()`) lädt nur, wenn es eine Seitenroute ist, die
  für diesen Benutzer nicht umleitet, und nicht die Umleitung eines Abgemeldeten auf `/login`.
- **Ungültige Werte**: die Schranke lädt nicht. Als Admin oder Büro endet `/orders/abc` mit 422 (JSON). Als Monteur greift die
  Rollenprüfung des Endpunkts vorher (FastAPI löst die Abhängigkeiten vor den Pfadwerten) -- die 403-Seite wird gezeichnet und lädt ihre
  Daten einmal selbst (`laden_mit_eigener_sitzung()`, eine zweite Verbindung nacheinander, nie zugleich).

#### Festlegungen 1.8.120 (Bitte bestätigen)

1. **Seite = GET-Route mit HTMLResponse, deren Pfad- und Abfragewerte passen und die für diesen Benutzer nicht umleitet** -- nur dann lädt die Schranke die Seitendaten; HEAD wie bisher nicht.
2. **Ob eine Seitenroute umleitet, steht an der Route** (`dk_ohne_seite`, heute `/login` und `/`); eine neue umleitende Seitenroute braucht das Merkmal, der Strukturtest nennt sie.
3. **Ungültige Werte (`/orders/abc`): die Schranke lädt nicht**; zeichnet der Endpunkt trotzdem die 403-Seite (Rollenprüfung vor den Werten), lädt diese ihre Daten einmal selbst.

#### Tests und Prüfung

- Neu `tests/test_v425_seitendaten_nur_fuer_seiten.py` (7 Tests): jede GET-Route der Seiten, dazu `/health`, `/manifest.json`, `/docs`,
  `/redoc`, `/openapi.json`, `/static/app.css`, `/favicon.ico`, Download und Ansicht einer Datei der Kundenakte, unbekannte Adressen und
  Seitenadressen mit ungültiger ID, je Rolle (abgemeldet, Admin, Büro – Auftrag, Monteur): die Schranke lädt genau dann, wenn eine Vorlage
  gezeichnet wird (gezählt an `jinja2.Template.render`, mit der 403-Seite aus `app/main.py`), die Globals laden nie selbst nach (außer
  der 403-Seite bei ungültigen Werten); die Datei kommt vollständig (200, Inhalt) ohne Seitendaten; `/login` und `/` leiten je Rolle um
  oder zeichnen; jede Seitenroute mit `RedirectResponse` trägt `dk_ohne_seite`.
- Gegenproben (Regel 24): 4 Fälle, alle rot, jede Datei byte-genau zurück (SHA-256) -- alte Regel in der Schranke (`/docs`,
  `/openapi.json`, `/login`, `/` laden), Merkmal am Dashboard entfernt (`/` des Monteurs lädt, Strukturtest), jede GET-Route als Seite
  (`/health`, Dateien laden), Werte nicht geprüft (`/orders/abc` lädt).
- **Angepasste Erwartungen** (Regel 28): keine.

## Anmeldepflicht für jede Methode (seit 1.8.128)

*Seit 1.8.129 (Runde 1c): Schnittstellen-Doku nur mit `ERP_API_DOKU=1` und `ERP_ENV=development`/`test` (im Betrieb nicht angelegt),
`/health` auch mit HEAD, Befund Ersteinrichtung -- `docs/archiv/redesign.md`, „Runde 1c: Härtung vor Stufe 2“.*

Vorgabe vom 19.10.2026 (übernommen wie gegeben): „Runde 1b (Sicherheit, vor Stufe 2): Die Anmeldeschranke lässt HEAD und OPTIONS ohne
Anmeldung durch (Nebenbefund 1.8.127). Vorab bestätigt: Festlegungen 1.8.126 (alle) und 1.8.127 Nr. 1–10. 1. Befund zuerst, im Bericht:
Welche Methoden kommen heute ohne Anmeldung durch? Gibt es Routen, Mounts oder Middleware, die HEAD oder OPTIONS selbst beantworten?
2. Die Schranke gilt für jede Methode: Ohne gültige Sitzung wird alles abgewiesen wie ein GET bzw. POST auf diesem Pfad (Seite: Anmeldung,
API: 401). Ausnahmen nur für die bestehenden öffentlichen Pfade, dort nur GET und HEAD. 3. Angriffstests ohne Anmeldung gegen echten
uvicorn: HEAD, OPTIONS, PUT, PATCH, DELETE, TRACE und eine erfundene Methode, je auf eine Seite, eine API-Route und einen nicht vorhandenen
Pfad. Keine Anfrage erreicht einen Endpunkt. Gegenprobe: Mit der alten Schranke werden die Tests rot, und eine Testroute, die HEAD
beantwortet, war vorher ohne Anmeldung erreichbar. 4. Wächter: Jeder Dateiname in app/static/ passt zum Muster der Design-Ausnahme. Am Ende
die drei Testfestlegungen von 1.8.127 und die neuen Festlegungen wörtlich ausgeben, nicht bestätigen. Bericht wie bisher, committen, nicht
pushen.“

### Befund (am Stand 1.8.127)

- **Regeln bis 1.8.127**: `_request_requires_login()` verlangte die Anmeldung für POST, PUT, PATCH, DELETE (jeder Pfad außer
  `/api/auth/*`) und für GET auf `/api/` (401); `_page_requires_login()` leitete GET auf eine Seite (außer `/login`, `/health`,
  `/manifest.json`) auf `/login` um. **Ohne Anmeldung durch kamen**: HEAD, OPTIONS, TRACE und jede erfundene Methode (gemessen: FOO) auf jedem
  Pfad; jede Methode unter `/api/auth/` (auch unbekannte Pfade dort); GET auf die öffentlichen Seiten; GET/HEAD auf Design-Dateien. Die
  schreibenden Methoden fing zusätzlich die Ursprungsprüfung ab (403 ohne eigene Seite).
- **Wer HEAD oder OPTIONS selbst beantwortet**: 755 `APIRoute` mit GET (310), POST (246), PUT (126), DELETE (73), keine mit PATCH, HEAD
  oder OPTIONS (FastAPI ergänzt bei einer `APIRoute` kein HEAD). Vier Starlette-`Route` mit GET und HEAD: die Doku von FastAPI
  (`/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`, `docs_url`/`redoc_url`/`openapi_url` sind nicht abgeschaltet). Der Mount
  `/static` (`StaticFiles`: GET und HEAD). Middleware: nur die Schranke selbst -- kein CORS, nichts beantwortet OPTIONS.
- **Gemessen an der echten App** (ohne Anmeldung, über ASGI): HEAD auf `/openapi.json` 200 (`Content-Length` 910.161 -- die App berechnete
  dafür die ganze Schnittstellenbeschreibung), `/docs` 200, `/redoc` 200, `/docs/oauth2-redirect` 200; GET auf dieselben Pfade 302 auf
  `/login`. OPTIONS und TRACE dort 405. HEAD auf `/login`, `/health`, `/api/auth/status` 405.
- **Gemessen gegen einen echten uvicorn** (h11, Test-App mit der echten Schranke und Routen, die jede Methode annehmen): HEAD, OPTIONS,
  TRACE und `FOO` erreichten diese Routen ohne Anmeldung (200, achtmal); an Seiten- und API-Routen mit nur GET 405, an fehlenden Pfaden
  404 -- alles hinter der Schranke. PUT, PATCH, DELETE: 403 ohne eigene Seite, 401 mit.

### Umsetzung 1.8.128

- `app/anmeldeschranke.py`: `OEFFENTLICH` nennt die öffentlichen Pfade mit ihren Methoden -- `/login`, `/health`, `/manifest.json`,
  `/api/auth/status` mit GET und HEAD, `/api/auth/login` und `/api/auth/logout` mit POST; die Design-Dateien (GET, HEAD) bleiben die
  eigene Prüfung vorweg (`ist_design_pfad()`). `_request_requires_login()`: ohne Konten nie; öffentlich mit passender Methode nie; unter
  `/api/` jede Methode 401; sonst (Seite) jede Methode außer GET und HEAD 401. `_page_requires_login()`: GET und HEAD (bis 1.8.127 nur
  GET) auf eine nicht öffentliche Seite → Umleitung auf `/login`. Die Reihenfolge in der Middleware bleibt: Ursprung (schreibende
  Methoden) → 403, dann 401 bzw. Umleitung.
- Mit Sitzung ändert sich nichts: OPTIONS, TRACE und erfundene Methoden gehen durch die Schranke zum Routing (405/404).

#### Festlegungen 1.8.128 (Nr. 1–3, 5, 7–9 bestätigt am 19.10.2026; Nr. 6 ersetzt durch 1.8.129 Nr. 3; Nr. 4 ersetzt durch 1.8.130 Nr. 1)

1. **Öffentliche Pfade je Methode** (`OEFFENTLICH`): `/login`, `/health`, `/manifest.json`, `/api/auth/status` und die Design-Dateien mit GET
   und HEAD; `/api/auth/login` und `/api/auth/logout` mit POST -- Anmelden und Abmelden sind POST, „dort nur GET und HEAD“ gilt für sie
   nicht (sonst könnte sich niemand anmelden; die Ursprungsprüfung bleibt).
2. **`/api/auth/` kein Präfix mehr**: nur die drei Endpunkte sind öffentlich; jeder andere Pfad darunter und jede andere Methode an den
   dreien ohne Anmeldung 401.
3. **Abweisen**: eine Seite (nicht `/api/`) mit GET oder HEAD → Umleitung auf `/login?next=…`; eine Seite mit jeder anderen Methode → 401
   wie POST (auch ein fehlender Pfad); unter `/api/` jede Methode → 401 (mit Cookie ohne gültige Sitzung „Anmeldung abgelaufen“).
4. ~~**Ersteinrichtung** (noch kein Konto): bleibt offen wie bisher, für jede Methode.~~ Ersetzt durch 1.8.130 Nr. 1 (ohne Konto
   geschlossen, „Ersteinrichtung geschlossen (seit 1.8.130)“ unten); Befund in `docs/archiv/redesign.md`, „Runde 1c“.
5. **Mit Sitzung unverändert**: OPTIONS, TRACE und erfundene Methoden gehen zum Routing (405/404); keine Sperre für Angemeldete.
6. ~~**HEAD an öffentlichen GET-Routen**~~ (für `/health` ersetzt durch 1.8.129 Nr. 3): die Schranke lässt es durch, das Routing antwortet 405 (FastAPI ergänzt kein HEAD) -- so belassen.
7. **Ursprungsprüfung** unverändert nur für POST, PUT, PATCH, DELETE; OPTIONS, TRACE und erfundene Methoden ohne Sitzung 401, nicht 403.
8. **Angriffstabelle** (nur Test): 7 Methoden × 7 Pfade (Seite und API je als Zählroute für jede Methode und als echte Route, die
   Doku-Route `/openapi.json`, fehlende Seite, fehlender API-Pfad) × ohne/mit Kopfzeilen der eigenen Seite, gegen uvicorn mit h11 und
   httptools; „von der Schranke“ heißt 302 auf `/login`, 401 oder 403, „vom Server“ 400 -- nur für httptools mit der erfundenen Methode
   erlaubt.
9. **Wächter Namen in `app/static/`** (nur Test): jeder Ordner- und Dateiname, als `/static/<Pfad>` durch `ist_design_pfad()`; in der
   Gegenprobe wird ein Name, den Windows nicht anlegt (Punkt am Ende), übersprungen.

#### Tests und Prüfung

- Neu `tests/test_v433_schranke_alle_methoden.py` (76 Tests): Entscheidung je Methode für Seiten (4 Pfade × 9 Methoden), API (3 Pfade × 9),
  öffentliche Pfade mit genau ihren Methoden, Ersteinrichtung; Angriffe gegen echten uvicorn (h11, httptools): kein Endpunkt erreicht,
  jede Antwort von der Schranke (h11: HEAD auf Seiten 302, sonst 401, schreibend ohne eigene Seite 403; httptools: dasselbe, die erfundene
  Methode weist schon der Parser mit 400 ab); Gegenstück mit Sitzung: jede der 7 Methoden erreicht die Zählroute; Gegenprobe mit den
  Regeln von 1.8.127 per monkeypatch (HEAD auf beide Zählrouten erreicht, `/openapi.json` HEAD 200); Wächter der Namen in `app/static/`
  mit Fixture-Gegenprobe.
- **Gegenprobe nach Regel 24** im Code (beide Regeln wie bis 1.8.127, Marker): 41 Tests rot (beide Angriffstests, 39 Entscheidungstests);
  Datei danach byte-genau zurück (sha256 `5ad47739…`), kein Marker unter `app/`.
- **Nachher an der echten App**: HEAD auf `/openapi.json`, `/docs`, `/redoc`, `/docs/oauth2-redirect` 302 auf `/login`, OPTIONS und TRACE
  401; Design-Datei GET/HEAD 200, OPTIONS/TRACE 401.
- Bestehende Tests der Schranke (`test_v106`, `test_v256`, `test_v257`, `test_v409`, `test_v432`) unverändert grün.
- **Wackler in der vollen Suite** (nicht durch die Änderung): `test_v419_verbindungen_unter_last::test_langsame_downloads_halten_keine_verbindung`
  einmal rot bei 99 % des parallelen Laufs -- eine Anfrage brauchte 2,20 s gegen die Grenze von 2 s, während 16 Prozesse liefen; allein
  dreimal grün (12–14 s), im zweiten vollen Lauf grün. Die Schranke tut für eine angemeldete GET-Anfrage dasselbe wie vorher.
- **Angepasste Tests** (Regel 28): keine.

## Ersteinrichtung geschlossen (seit 1.8.130)

Runde 1d vor Stufe 2 des Redesigns. Vorgabe vom 19.10.2026 (Teil A, übernommen wie gegeben): „Vorab bestätigt: Festlegungen 1.8.129
Nr. 1–5. Teil A – Runde 1d (Sicherheit) 1. Ohne Konto bleibt die App geschlossen: Die Schranke lässt dann nur /health und die
Design-Dateien durch; Seiten zeigen einen Hinweis mit dem Befehl für die Ersteinrichtung, alles andere 503. Das erste Admin-Konto entsteht
nur per Befehl auf dem Server (Passwort verdeckt abfragen, nie als Argument). Ersetzt 1.8.128 Nr. 4. Tests, die die offene Ersteinrichtung
nutzen, umstellen und einzeln nennen. 2. Akzentfarbe nur für Admin änderbar, in Oberfläche und API. 3. /api/mobile-icon öffentlich wie
/manifest.json, nur GET und HEAD. Angriffstests mit Gegenprobe wie bisher. Bildvergleich gegen die letzte Grundlage: Abweichen darf nur die
Einstellungsseite der Büro-Rolle, jede weitere Abweichung begründen.“

Ausgangslage: Befund Ersteinrichtung und Akzentfarbe in `docs/archiv/redesign.md`, „Runde 1c“.

### Umsetzung 1.8.130

- **Schranke ohne Konto** (`app/anmeldeschranke.py`): nach `_lesen()` (wie bisher je Anfrage `users_exist()`) antwortet
  `ersteinrichtung_antwort(method, path)` selbst, wenn es kein Konto gibt -- `None` nur für `/health` mit GET oder HEAD; GET oder HEAD
  außerhalb von `/api/` (jede Seite, auch `/login`, `/users`, ein fehlender Pfad) → 503 mit einer eigenen kleinen HTML-Seite
  (`_ersteinrichtung_seite()`: Überschrift „Ersteinrichtung“, der Befehl `python scripts/erstes_konto.py <benutzername>` als Text, kein
  Formular; `ds.css` mit den Tokens, hell/dunkel nach dem Farbschema des Systems); jede andere Anfrage → 503
  `{"detail": …, "ersteinrichtung": true}`; beides `Cache-Control: no-store` und mit den Schutzkopfzeilen. Die Design-Dateien gehen wie
  bisher vor jeder Datenbankabfrage durch, die Ursprungsprüfung bleibt davor (fremde Seite schreibend → 403). `has_users` öffnet in
  `_request_requires_login()`/`_page_requires_login()` nichts mehr (bleibt in der Unterschrift).
- **Erstes Konto** (`scripts/erstes_konto.py`): `python scripts/erstes_konto.py <benutzername> [--anzeigename …]` im Projektordner mit
  geladener Umgebung. Ohne `DATABASE_URL` Abbruch (Rückgabe 2; `app.*` wird erst danach importiert -- eine leere Variable brach sonst schon
  den Import ab), ohne Terminal Abbruch (2), Datenbank nicht lesbar Abbruch (2, nur der Name der Ausnahme). Gibt es schon ein Konto, legt
  es nichts an (1) und fragt nicht nach dem Passwort. Sonst Passwort zweimal über `getpass`, geprüft mit den Grenzen von `AppUserCreate`
  (Meldung nennt Feld und Regel, nie den Wert), unter PostgreSQL `LOCK TABLE app_users IN SHARE ROW EXCLUSIVE MODE` und noch einmal
  geprüft, Konto mit Rolle `admin`, aktiv; Protokoll nur Benutzername und ID.
- **Endpunkte ohne Ausnahme**: `POST /api/users` mit `require_admin()` (die Rolle wie verlangt; bis 1.8.129 ohne Konto offen und immer
  Admin); `/users` mit `require_min_role(ROLE_OFFICE_AUFTRAG)` statt `_require_users_page_access()`; beide Einträge aus `ROLE_AUDIT_EXEMPT`
  bzw. `PAGE_AUDIT_EXEMPT` entfernt. Die Benutzerseite zeigt den Bereich zum Anlegen nur noch einem Admin (`isAdmin()` ohne
  `!status.configured`). Auf der Anmeldeseite fehlt der Hinweis „Noch kein ERP-Benutzer angelegt? Benutzerverwaltung öffnen.“ -- der
  Link führte ohne Anmeldung über `/users` zurück auf die Anmeldung, und ohne Konto ist die Anmeldeseite gar nicht mehr erreichbar.
  `access_denied.html` verweist ohne Benutzer auf `/` statt `/users` (ein Fall, den es nicht mehr gibt).
- **Akzentfarbe**: `PUT /api/settings/appearance` mit `require_min_role(ROLE_ADMIN)` (403 „Die Akzentfarbe ändert nur ein
  Administrator.“), `GET` unverändert ab Büro – Auftrag. `settings.html`: Feld, Knopf, Hinweis und die Erwähnungen im Menü, im Untertitel
  des Erscheinungsbilds und im Hinweis der Unternehmensdaten nur mit `ist_admin`; die Listener der beiden Felder und `loadAppearance()`
  nur mit `istAdmin` (ohne die Felder bräche das Seitenskript sonst an `addEventListener` ab -- Gegenprobe h). Logos und Logohöhe bleiben
  ab Büro – Auftrag.
- **PWA-Symbole**: `OEFFENTLICH` nennt `/api/mobile-icon/{groesse}.png` für jede Größe aus `ICON_SIZES` (192, 512 -- genau die des
  Manifests) mit GET und HEAD; die Route hat eine eigene HEAD-Route ohne Eintrag in der Schnittstellenbeschreibung, ebenso `/health`
  (eine Route mit GET und HEAD ergab dort zweimal dieselbe Operation-ID, Warnung beim Erzeugen von `/openapi.json`).

#### Festlegungen 1.8.130 (Bitte bestätigen)

1. **Ohne Konto geschlossen** (ersetzt 1.8.128 Nr. 4): „kein Konto“ heißt wie bisher keine Zeile in `app_users` (auch ein deaktiviertes
   Konto zählt). Dann gehen nur die Design-Dateien (GET, HEAD) und `/health` (GET, HEAD) durch; GET oder HEAD außerhalb von `/api/` → 503
   mit der Hinweisseite und dem Befehl, jede andere Anfrage → 503 als JSON mit `"ersteinrichtung": true`; beides `no-store`.
2. **Reihenfolge**: die Ursprungsprüfung bleibt vor der Ersteinrichtung -- POST, PUT, PATCH, DELETE von fremder Seite oder ohne Herkunft
   auch ohne Konto 403 (nicht 503); ein Fehler der Abfrage weiter 500, ein leerer Pool 503 „ausgelastet“.
3. **Der Befehl** heißt `python scripts/erstes_konto.py <benutzername>` (optional `--anzeigename`, Vorgabe der Benutzername), im
   Projektordner, mit geladener `.env` und der virtuellen Umgebung (auf dem Server `.venv/bin/python`). Seite und JSON nennen ihn so.
4. **Das Skript** verlangt `DATABASE_URL` (sonst Abbruch, kein Rückfall auf SQLite) und ein Terminal (sonst Abbruch, das Passwort ließe
   sich nicht verdeckt lesen); Passwort zweimal verdeckt, nie als Argument, mindestens 8 Zeichen (Benutzername 3–80, Anzeigename 1–160,
   die Grenzen von `AppUserCreate`); legt nur an, wenn es noch kein Konto gibt -- sonst Rückgabe 1 ohne Passwortfrage; Rolle immer
   `admin`. Rückgabe 0 angelegt, 1 nichts angelegt, 2 Umgebung fehlt. Der zweite Faktor wird beim ersten Anmelden eingerichtet (wie bisher).
5. **`POST /api/users` nur Admin, `/users` ab Büro – Auftrag** -- ohne Ausnahme für die Ersteinrichtung; der Hinweis auf der Anmeldeseite
   entfällt.
6. **Akzentfarbe nur Admin**: Ändern (`PUT /api/settings/appearance`) nur Admin, Lesen (`GET`) weiter ab Büro – Auftrag; in den
   Einstellungen sieht das Büro unter Erscheinungsbild nur die Logos, die Akzentfarbe wird ihm nirgends genannt.
7. **PWA-Symbole öffentlich**: genau `/api/mobile-icon/192.png` und `/api/mobile-icon/512.png` (die Größen aus `ICON_SIZES`) mit GET und
   HEAD ohne Anmeldung; jede andere Größe und jede andere Methode wie jede API-Anfrage 401; ohne Konto auch sie 503. HEAD an `/health`
   und den Symbolen als eigene Route ohne Eintrag in der Schnittstellenbeschreibung.
8. **Angriffstabelle** (nur Test): 9 Methoden (GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS, TRACE, FOO) × 18 Pfade (`/health`, eine
   Design-Datei, Anmelde-, Benutzer- und eine Fachseite, `/`, Manifest, Symbol, Status, Anmelden, Abmelden, Konto anlegen mit vollständigem
   Konto, API, Zählseite, Zähl-API, `/openapi.json`, fehlende Seite, fehlender API-Pfad) × ohne/mit Kopfzeilen der eigenen Seite, gegen
   uvicorn mit h11 und httptools, ohne Konto: nur `/health` und die Design-Datei mit GET/HEAD 200 von dahinter; schreibend ohne Herkunft
   403; httptools mit `FOO` 400; alles andere 503 der Ersteinrichtung (Seite als HTML, sonst JSON); kein Endpunkt erreicht, kein Konto
   angelegt.

#### Tests und Prüfung

- Neu `tests/test_v435_ersteinrichtung_geschlossen.py` (226 Tests): Entscheidung (`/health` frei, Seiten mit dem Befehl -- escaped, sonst
  503 als JSON, `has_users` öffnet nichts, Seite mit `ds.css` ohne Inhalt aus der Anfrage); Angriffe (Festlegung 8) für h11 und httptools;
  die Design-Datei ist wirklich die Datei; Gegenprobe mit der Schranke von 1.8.129 per monkeypatch (Zählrouten mit GET, HEAD, OPTIONS,
  POST erreicht, Status, Doku, Manifest, Zählseite, fehlende Pfade von dahinter; das Konto anlegen scheitert trotzdem am Endpunkt);
  Endpunkte ohne Schranke und ohne Konto (`POST /api/users` 403, `/users` 403) und mit Rollen; Symbole GET/HEAD ohne Anmeldung, andere
  Methoden und Größen 401, jedes Symbol des Manifests öffentlich, Gegenprobe ohne Eintrag; Akzentfarbe je Rolle (API und Seite); Skript
  (legt an, nichts neben einem Konto, ungültige Eingaben ohne den Wert in der Meldung, ohne `DATABASE_URL`, ohne Terminal, kein Passwort
  als Argument, AST: nur `benutzername`/`--anzeigename`, `getpass`, kein `input(`; als Prozess mit Pipe und ohne `DATABASE_URL`).
- Neue Klicktests: `klicktest_ersteinrichtung.py` (89 Prüfungen: Instanz ohne Konto, vier Seiten hell/dunkel auf 412 und 1440 px mit
  Status 503, Befehl als Text, kein Formular, Hintergrund aus `ds.css`, kein Bildlauf, Titel in Archivo; API aus der Seite 503 mit
  `ersteinrichtung`; `/health` und `ds.css` 200), `klicktest_akzentfarbe.py` (26 Prüfungen: Büro – Finanzen und Büro – Auftrag hell und
  dunkel ohne Akzentfarbe und ohne JS-Fehler, PUT 403; Admin: Vorschau, Speichern, nach dem Neuladen auch beim Büro).
- **Gegenproben nach Regel 24** (je eine Änderung mit Marker, Datei danach byte-genau zurück, sha256 verglichen, kein Marker unter `app/`):
  a Ersteinrichtungs-Antwort aus (`if False`) → beide Angriffstests und der Hinweis-Test in `test_v256` rot; b `POST /api/users` ohne
  `require_admin` → 2 rot; c `/users` ohne Rolle → 3 rot (auch `test_v260`); d Symbole nicht in `OEFFENTLICH` → 3 rot; e PUT Akzentfarbe
  ab Büro → 2 rot; f Akzentfarbe in der Seite für alle → 2 rot; g Befehl roh im HTML → 12 rot; h Listener ohne `istAdmin` →
  `klicktest_akzentfarbe` rot (TypeError an `addEventListener`, Seite nicht bereit). Bei b und c wurde der erste Versuch verworfen:
  `_admin: AppUser = None` lehnt FastAPI als Parametertyp ab -- rot aus dem falschen Grund; wiederholt mit `_admin=None`.
- **Angepasste Tests** (Regel 28), die die offene Ersteinrichtung oder deren Folgen voraussetzten:
  - `test_v106_access_control::test_no_login_required_before_bootstrap` → `test_login_required_also_before_the_first_account`: Soll
    `_request_requires_login(False, …)` False (GET `/api/employees`, POST `/api/projects`) → True.
  - `test_v256_login_wall_for_pages::test_page_requires_login_false_during_bootstrap_before_any_user_exists` →
    `test_page_requires_login_also_before_any_user_exists`: Soll False → True.
  - `test_v256_login_wall_for_pages::test_protected_page_is_reachable_without_login_before_any_user_exists` →
    `test_without_any_user_every_page_shows_the_setup_notice`: Soll „`/users` ohne Konto 200“ → „`/users`, `/login`, `/tasks` 503 mit dem
    Befehl“.
  - `test_v433_schranke_alle_methoden::test_ersteinrichtung_ohne_konten_bleibt_offen` → `test_ohne_konten_dieselbe_entscheidung`: Soll
    „ohne Konto für jede Methode False“ → „ohne Konto dieselbe Entscheidung wie mit“.
  - `test_v260_role_audit::TestPageRouteClassification::test_users_page_is_bootstrap_exempt_then_buero_only` →
    `test_users_page_buero_only_also_without_any_account`: Soll „Monteur ohne Konto in der Datenbank 200“ → 403 (Büro 200 wie bisher).
  - `test_v260_role_audit::test_403_on_a_page_route_renders_access_denied_html_not_json`: Soll `href="/users"` für einen 403 ohne Benutzer
    → `href="/"`.
  - `test_v398_speichern_baustein::test_every_rendered_page_script_is_valid_javascript`: Soll „mehr als 60 Seiten gezeichnet“ → „mindestens
    60“ (`/users` als Monteur war nur offen, weil die Testdatenbank kein Konto hatte).
  - `test_v419_verbindungen::test_jede_seite_braucht_eine_verbindung`: Soll „Seiten mit eigener Sitzung = {`/users`}“ → leer (die eigene
    Sitzung brauchte `/users` nur für die Ausnahme).
  - `test_v431_bildgrundlage::test_jede_adresse_zeichnet_ihre_vorlage` und `::test_monteur_hat_jede_seite_die_er_oeffnen_darf` -- nur
    Aufbau: der Helfer `_mit_konto()` (ein Konto anlegen, weil sonst `/users` für jeden offen war) ist weg; das Soll bleibt.

#### Bildvergleich

Gegen die Grundlage `bildgrundlage/08b538c` (Chrome 155.0.8059.40 in beiden), Arbeitsstand von Teil A, volle Läufe: **232 von 240 Bildern
gleich, 8 abweichend**:

- `buero__{hell,dunkel}__{412,1440}__einstellungen` (2585 bzw. 2642 Pixel) -- erlaubt (Vorgabe): im Menü fehlt „, Akzentfarbe“ unter
  „Erscheinungsbild“, im Hinweis der Unternehmensdaten „und Akzentfarbe“ (der Text bricht danach anders um). Der Bereich Erscheinungsbild
  selbst ist in der ersten Ansicht nicht sichtbar.
- `anonym__{hell,dunkel}__{412,1440}__anmeldung` (41.341 bis 46.176 Pixel, 3,2 % bzw. 12,4 %) -- **begründet**: der Hinweis „Noch kein
  ERP-Benutzer angelegt? Benutzerverwaltung öffnen.“ ist weg (Festlegung 5: ohne Konto erscheint die Anmeldeseite nicht mehr, mit Konto
  führte der Link über `/users` zurück auf die Anmeldung). Die Karte ist senkrecht zentriert und rückt um die halbe Höhe der Zeile nach
  unten -- daher die vielen Pixel; sonst ist sie unverändert.

Ein erster Lauf vor dem Entfernen des Hinweises ergab genau die vier Bilder der Büro-Einstellungsseite (236 gleich).

#### Nebenbefunde

1. **1.8.129 Nebenbefunde 1–3 erledigt**: Akzentfarbe nur Admin (Nr. 1), die Symbole sind öffentlich und der Kommentar in
   `ROLE_AUDIT_EXEMPT` stimmt (Nr. 2), `GET /api/auth/status` ist ohne Konto nicht mehr erreichbar (Nr. 3; die Hinweisseite sagt
   absichtlich selbst, dass das erste Konto fehlt).
2. **`/users` ab Büro – Auftrag, `GET /api/users` nur Admin** (unverändert, schon vor 1.8.130): das Büro öffnet die Seite (auch über
   Einstellungen → „Benutzer und Zugriff“), sieht statt der Liste „Fehler: Nur Administratoren dürfen die Benutzerliste einsehen.“ --
   so auch im Bild `buero__…__benutzer` der Grundlage. Nur gemeldet.

## HEAD für /login und / (seit 1.11.83)

Auftrag des Betriebs vom 09.12.2026 (Punkt 2), wörtlich: „HEAD: /login antwortet auf HEAD mit 405 (GET 200). Gefunden über die Ausfallüberwachung
(UptimeRobot fragt mit HEAD). HEAD bitte nicht pauschal freigeben: GET-Routen mit Nebenwirkung (Protokolle, Links aus Mails, Portal) dürfen nicht per HEAD
auslösbar werden. Mindestens /login und /, wie GET ohne Inhalt; die übrigen GET-Routen mit Nebenwirkung als Liste in den Bericht.“

### Befund: GET-Routen mit Nebenwirkung (am Stand 1.11.82)

- **ERP, Routen unter `/api/`:** `test_kein_get_schreibt` (`tests/test_v326_monteur_datengrenze.py`) ruft jede GET-Route als Monteur und als Admin, dazu
  auf Testdaten mit Lücken, mit Beobachter an Verbindung und Sitzung -- keine schreibt (Regel 23, seit 1.8.84 ohne Ausnahmeliste). Was nach Nebenwirkung
  klingt, läuft über POST: Abmelden, Feierabend in /mobil, Abgleich mit Outlook, „Jetzt abholen“ der Anfragen der Webseite, fällige Erinnerungen,
  jeder Versand, „Erledigt“.
- **ERP, Seiten:** die 62 GET-Routen außerhalb von `/api/` per AST durchgesehen (Aufrufe im Rumpf und die Hilfsfunktionen) -- keine schreibt, versendet
  oder legt eine Datei an; sie zeichnen eine Vorlage oder leiten um (lesend: `/orders/{id}` sucht das Projekt des Auftrags, `/manifest.json` liest
  Firmenname und Akzentfarbe). Die Anmeldeschranke schreibt beim Prüfen einer Sitzung nichts (`app/sitzungen.py` schreibt nur beim Anlegen und Beenden).
- **Links aus Mails:** Aufgaben-Mails verlinken eine Seite des ERP (nur Art und Link, seit 1.8.53) -- ein GET ohne Nebenwirkung. Der Link des
  Kundenportals trägt seinen Wert im Fragment (`#z=…`), das kein Server sieht; eingelöst wird er nur per POST.
- **Kundenportal:** beantwortet HEAD auf allen GET-Wegen schon seit P1 (`app/portal/routen.py`, `LESEN_METHODEN`): `/health`, `/api/kontakt`, `/`,
  `/s/portal.js`, `/s/portal.css`, `/api/code/stand`, `/api/willkommen`, `/datei/{freigabe}`, `/datei/{freigabe}/vorschau`,
  `/datei/{freigabe}/herunterladen`. Die Funktionen der Datenbank dahinter lesen nur; was schreibt oder protokolliert (Link einlösen, Code anfordern und
  prüfen, Sitzung weiter, Abmelden, Datei anfordern samt Protokoll der Freigabe), läuft nur über POST. Unverändert.
- **Ergebnis: keine GET-Route mit Nebenwirkung** -- die Liste für den Bericht ist leer. HEAD trotzdem nur für `/login` und `/` (Vorgabe); ein Wächter
  hält die Menge fest.

### Umsetzung 1.11.83

- `app/routers/pages.py`: `kopf_ohne_inhalt()` -- 200, `text/html; charset=utf-8`, ohne Inhalt, die Kopfzeile Content-Length entfernt;
  `kopf_wie_get(seite, user, request, *args)` -- leitet die Seite für diese Anmeldung um (`seite.dk_ohne_seite(user, request)`), ruft sie selbst auf
  (dieselbe Umleitung), sonst `kopf_ohne_inhalt()`; `@router.head("/login")` (`login_kopf()`, öffentlich wie GET) und `@router.head("/")`
  (`dashboard_kopf()`, dieselbe Rolle wie GET), beide `include_in_schema=False` wie `/health`. `login_page()` und `dashboard_page()` unverändert.
- Ohne Anmeldung leitet die Schranke HEAD auf `/` wie GET auf `/login?next=%2F` (seit 1.8.128); `/login` ist mit GET und HEAD öffentlich (`OEFFENTLICH`).
- Gemessen gegen echten uvicorn (Wegwerf-Instanz): GET `/login` 200 mit 49.772 Bytes; HEAD 200, derselbe Typ, ohne Inhalt. Ohne Content-Length ergänzt
  uvicorn mit h11 selbst „transfer-encoding: chunked“, mit httptools (im Betrieb: gunicorn mit `uvicorn[standard]`) nichts.
- Gegenprobe 7 zeigte nebenbei, warum HEAD nicht zeichnet: eine pauschal mit HEAD geöffnete Seite zeichnet ohne Seitendaten (die Schranke lädt sie nur
  für GET) und protokolliert je Global „Seitendaten: … nicht lesbar, Rückfallwert“.

### Abweichungen

Keine.

### Festlegungen 1.11.83 (bestätigt am 09.12.2026)

1. HEAD nur für `/login` und `/` neu; jede Route des ERP mit HEAD steht in `MIT_HEAD` (`/health`, `/api/mobile-icon/{size}.png`, `/login`, `/`), eine
   neue nur mit Grund -- keine pauschale Freigabe (andere Seiten 405, z. B. `/projects`).
2. Wo GET umleitet, antwortet HEAD mit derselben Umleitung über die GET-Funktion selbst; ob GET umleitet, sagt dasselbe Merkmal `dk_ohne_seite`, nach dem die
   Schranke keine Seitendaten lädt.
3. Sonst 200 mit `text/html; charset=utf-8`, ohne Inhalt und ohne Content-Length (nicht 0 -- die Länge stünde erst nach dem Zeichnen fest).
4. HEAD zeichnet keine Vorlage und schreibt nichts.
5. Schutz-Kopfzeilen und Cache-Control wie bei GET (setzt die Schranke für jede Antwort; geprüft im Vergleich mit GET).
6. Die Routen für HEAD stehen nicht in der Schnittstellenbeschreibung (`include_in_schema=False`, wie `/health`).
7. HEAD auf `/` verlangt dieselbe Rolle wie GET (`_any_role_dep`); ohne Anmeldung leitet die Schranke um wie bei GET.

### Tests und Prüfung 1.11.83

- Neu `tests/test_v871_head_login_und_start.py` (5 Tests): gegen echten uvicorn (h11 und httptools) je Anmeldung (ohne, Admin, Admin ohne zweiten Faktor,
  Büro – Auftrag, Monteurin) und fünf Adressen (mit `next` lokal und fremd) Status, Ziel, Typ, Schutz-Kopfzeilen und Cache-Control wie GET, ohne Inhalt
  und ohne Content-Length, `/projects` mit HEAD 405; HEAD zeichnet nicht und schreibt nicht (je Anmeldung das erwartete Ergebnis); nicht in der
  Schnittstellenbeschreibung; nur die Routen in `MIT_HEAD`.
- Angepasste Erwartung: `tests/test_v434_haertung.py::test_health_get_und_head_ohne_anmeldung_gegen_echten_uvicorn` -- alt: HEAD `/login` 405 („die
  übrigen öffentlichen GET-Routen bleiben ohne HEAD“); neu: 200.
- Erster Entwurf verworfen (vor dem Commit, im Teillauf): eine Hilfsfunktion berechnete das Ziel der Umleitung von `/login` für GET und HEAD. Rot wurden
  `test_v401_weiterleitung` (Regel 30: das Ziel jeder `RedirectResponse` fest oder `sicheres_ziel()` im selben Rumpf) und
  `test_v425_seitendaten_nur_fuer_seiten` (eine umleitende Seitenroute trägt `return RedirectResponse` sichtbar). Statt die Wächter zu lockern, ruft HEAD
  die GET-Funktion selbst auf -- keine neue Weiterleitung, die Zahl in `test_v401` (13) bleibt.

### Gegenproben 1.11.83

Je Festlegung `app/routers/pages.py` mit dem Marker `GEGENPROBE` geändert, die genannten Tests FAILED (nicht ERROR), danach die Datei byte-genau zurück
(SHA-256 vorher und nachher gleich).

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | nur `/login` und `/`, nicht pauschal | `/projects` mit GET und HEAD | `test_nur_diese_routen_mit_head`, `test_head_wie_get_gegen_echten_uvicorn` |
| 2 | Umleitung wie GET (`/login`) | `/login` immer 200 ohne Inhalt | `test_head_wie_get_gegen_echten_uvicorn`, `test_head_zeichnet_nicht_und_schreibt_nicht` |
| 2 | Umleitung wie GET (`/`) | die Monteurin ohne Umleitung | `test_head_wie_get_gegen_echten_uvicorn`, `test_head_zeichnet_nicht_und_schreibt_nicht` |
| 2 | dasselbe Merkmal | feste Bedingung „angemeldet“ statt `dk_ohne_seite` | `test_head_zeichnet_nicht_und_schreibt_nicht` |
| 3 | ohne Content-Length | Content-Length bleibt (0) | `test_head_wie_get_gegen_echten_uvicorn` |
| 3 | Typ der Seite | `text/plain` | `test_head_wie_get_gegen_echten_uvicorn` |
| 4 | zeichnet nicht | HEAD ruft immer die GET-Funktion | `test_head_wie_get_gegen_echten_uvicorn`, `test_head_zeichnet_nicht_und_schreibt_nicht` |
| 4 | schreibt nicht | HEAD `/` schreibt in `app_users` | `test_head_zeichnet_nicht_und_schreibt_nicht` |
| 6 | nicht in der Schnittstellenbeschreibung | `include_in_schema` weg | `test_head_nicht_in_der_schnittstellenbeschreibung` |
| 5, 7 | Kopfzeilen, Rolle | keine Gegenprobe an diesem Code: Kopfzeilen und Anmeldung setzt die Schranke für jede Antwort (ihre Gegenproben 1.8.104, 1.8.128); geprüft im Vergleich mit GET | – |

### Eingespielt am 09.12.2026 (34eef425)

Mit 1.11.82 eingespielt (Server-Schritte `server_schritte_11182_11183_34eef425.txt`, seitdem im Archiv der Berichte), keine Migration. Gemessen von außen:
HEAD `/login` 200 ohne content-length (nginx ergänzt keine), HEAD `/` 302, GET `/login` 200, HEAD `/api/auth/status` und `/manifest.json` 405, `/health` 200.
Server-Schritt 3 entfiel: die Ausfallüberwachung fragt `/login` als Keyword-Monitor mit GET ab und bleibt so (Betreiberangabe 09.12.2026) -- HEAD auf
`/login` und `/` bleibt trotzdem (für eine Prüfung mit HEAD, schadet nicht). Bestätigt: die Festlegungen 1.11.83-1 bis -7 und die Festlegung 1.11.83
(Nachtrag) zum Testablauf.

Befund dabei (Betreiber): die Erwartung in Schritt 2 nannte für `/login` „x-content-type-options: nosniff“ -- am Server fehlt sie bei HEAD und bei GET, dort
stehen nur `x-frame-options: DENY`, `content-security-policy: frame-ancestors 'none'` und `strict-transport-security`, kein Cache-Control. Das ERP setzt
`nosniff` heute nur an ausgelieferten Dateien und Design-Dateien (Regeln 31, 37), nicht an Seiten und `/api` -- die Erwartung war falsch, nicht der Server
(lokal am 09.12.2026 gemessen, dieselben Kopfzeilen). Befund „Schutz-Kopfzeilen“ (welche ERP und Portal senden sollen, wo gesetzt, was fehlt, warum die
Tests es nicht zeigten): `bildgrundlage/befund_schutzkoepfe_a5e3e4b5.txt`, nur Befund, nichts gebaut.

## Schutz-Kopfzeilen (seit 1.11.86)

Anlass: der Befund vom 09.12.2026 (`befund_schutzkoepfe_a5e3e4b5.txt`, seitdem im Archiv der Berichte) -- das ERP setzte `nosniff` nur an Dateien und
Design-Dateien, sonst nur `X-Frame-Options`, `frame-ancestors` und HSTS, `Cache-Control` nur angemeldet. Antworten des Betriebs vom 10.12.2026, wörtlich:
„1. Referrer-Policy same-origin. Bitte prüfen: Mit no-referrer senden Browser bei klassischen Formular-POSTs Origin: null (Fetch-Standard); das würde mit der
Prüfung „fremder Ursprung“ kollidieren. Test mit Formular-POST und fetch-POST gegen echten uvicorn bzw. im Klicktest. 2. Ja, no-store auch ohne Anmeldung,
außer Design-Dateien. 3. Ja, die nginx-Datei von app. ins Repo und in den Vergleich von update.sh; für nginx-eigene Fehlerseiten (502/504) den Satz mit
„always“ wie beim Portal.“ Befund am Server (nginx -T gefiltert): erp ohne add_header und ohne error_page; kunde. sendet den vollen Satz wie im Code.
Punkt 3 ist 1.11.87.

### Messung zu Frage 1 (Chrome 158 headless, `scripts/klicktest_schutzkoepfe.py`)

Drei POSTs von einer Seite des ERP an `/api/probe-ursprung` (gibt es nicht, 404 -- gelesen werden nur die Kopfzeilen auf der Leitung aus
`Network.requestWillBeSentExtraInfo`): `fetch()`, `XMLHttpRequest` und ein klassisches Formular (`<form method="post">`, abgeschickt).

| Referrer-Policy der Seite | fetch | XHR | Formular | Sec-Fetch-Site (alle drei) |
|---|---|---|---|---|
| `same-origin` (Kopfzeile des ERP) | `Origin` der Seite | `Origin` der Seite | `Origin` der Seite | `same-origin` |
| `no-referrer` (per `<meta>` nachgestellt) | `Origin` der Seite | `Origin` der Seite | **`Origin: null`** | `same-origin` |

Derselbe Formular-POST ohne `Sec-Fetch-Site` mit dem gemessenen `Origin` nachgespielt (urllib gegen die Instanz): mit dem Ursprung der Seite 404 (durch die
Schranke), mit `null` 403 „fremde Seite abgelehnt“ (`ursprung_passt()`, Regel 33). Chrome selbst kommt mit `no-referrer` noch durch, weil es
`Sec-Fetch-Site` schickt -- ein Browser ohne Fetch-Metadaten (ältere Tablets, für die die Prüfung über `Origin` gedacht ist) würde jeden klassischen
Formular-POST verlieren. Die Vermutung des Betriebs stimmt (Fetch-Standard, „append a request Origin header“: bei einer Anfrage außerhalb des Modus cors
und Referrer-Policy no-referrer ist der Ursprung „null“). Das ERP schickt heute keinen klassischen Formular-POST (alles über `speichern()`), darum
`same-origin`. Das Portal schickt nur fetch-POSTs (`app/portal/seiten/portal.js`) -- dort bleibt `no-referrer` ohne Wirkung auf die Prüfung.

### Umsetzung 1.11.86

- `app/anmeldeschranke.py`: `SCHUTZKOEPFE` (X-Frame-Options DENY, nosniff, Referrer-Policy same-origin, Permissions-Policy = die des Portals,
  COOP und CORP same-origin), `RAHMEN` (`frame-ancestors 'none'`) und `CSP_HTML` (`object-src 'none'`, `base-uri 'none'`, `form-action 'self'`).
  `_schutzkoepfe(response, cache)` setzt den Satz an jede Antwort (ersetzt einen Wert des Endpunkts), hängt an eine CSP des Endpunkts nur die Anweisungen
  an, die ihr fehlen (an HTML zusätzlich `CSP_HTML`), setzt `Cache-Control` (Vorgabe `no-store`, eine Design-Datei mit 200 ein Jahr) und HSTS. Aufgerufen
  an jeder Antwort der Schranke (auch 403 fremder Ursprung und Ersteinrichtung), an Design-Dateien, an der 503 „ausgelastet“ und an der 500
  (`serverfehler()`). `_setzt_sitzung()` entfällt -- `no-store`
  hängt nicht mehr an der Anmeldung.
- Die Zusätze der CSP ändern an den Seiten nichts: keine Vorlage nutzt `<object>`, `<embed>`, `<base>`, `formaction` oder ein Formular mit fremdem Ziel
  (Wächter in `tests/test_v874_schutzkoepfe.py`). Eine CSP gegen fremde Skripte wie im Portal geht im ERP erst ohne Inline-Skripte und Handler-Attribute --
  nicht Teil dieser Runde.
- Keine Kopfzeile zusätzlich in nginx (1.11.87 setzt nur an den Antworten, die nginx selbst erzeugt).

### Abweichungen

Keine.

### Festlegungen 1.11.86 (bestätigt am 10.12.2026)

1. Der volle Satz (`SCHUTZKOEPFE`) an jeder Antwort des ERP -- Seiten, `/api`, Design-Dateien, Dateien, Umleitungen, 401/403/404/405/422, 500, 503,
   Ersteinrichtung, HEAD, OPTIONS, TRACE; setzt ein Endpunkt eine dieser Kopfzeilen selbst, gilt der Wert der Schranke.
2. `Referrer-Policy: same-origin`, nicht `no-referrer` (Messung oben: no-referrer gäbe Formular-POSTs `Origin: null`).
3. `Permissions-Policy` wörtlich wie im Portal (`app/portal/schranke.py::PERMISSIONS`, mit `interest-cohort=()`); der Test vergleicht beide.
4. `Cross-Origin-Opener-Policy` und `Cross-Origin-Resource-Policy` je `same-origin` (das ERP öffnet nur eigene Adressen in neuen Tabs, gemessen: das PDF
   der Vorschau öffnet mit `opener`).
5. `frame-ancestors 'none'` an jeder Antwort; `object-src 'none'; base-uri 'none'; form-action 'self'` nur an `text/html`; eine CSP des Endpunkts (PDF,
   Download, SVG) bleibt, fehlende Anweisungen werden angehängt, keine ersetzt.
6. `Cache-Control: no-store` an jeder Antwort, auch ohne Anmeldung; nur eine Design-Datei mit 200 ein Jahr (`public, max-age=31536000, immutable`), eine
   Design-Adresse mit 404 `no-store`.
7. Eine Stelle (`_schutzkoepfe()`), jede Kopfzeile auf der Leitung genau einmal; nginx setzt keine davon zusätzlich.
8. Keine Vorlage mit `<object>`, `<embed>`, `<base>`, `formaction` oder einem Formular mit fremdem Ziel (Wächter) -- sonst bräche `CSP_HTML` sie still.

### Tests und Prüfung 1.11.86

- Neu `tests/test_v874_schutzkoepfe.py` (35 Tests): das Soll fest im Test (Namen und Werte wörtlich); Rundgang über alle GET-Routen als Admin, Monteurin und
  ohne Anmeldung; jede Art Antwort (24 Fälle: 200, 302, 401, 403, 404, 405, 422, 500, Design 200/404, HEAD, OPTIONS, TRACE); Dateien behalten ihre CSP;
  HTML mit den Zusätzen; Ersteinrichtung und 503; gegen echten uvicorn (h11) jede Kopfzeile genau einmal; der Satz = der des Portals bei der
  Permissions-Policy; Wächter über die Vorlagen; Gegenprobe der Prüfhilfe selbst.
- Neu `scripts/klicktest_schutzkoepfe.py` (15 Prüfungen): Kopfzeilen der Seite im Browser, die Messung oben (same-origin, no-referrer, Nachspielen ohne
  `Sec-Fetch-Site`), PDF-Vorschau des Angebots per echtem Klick in neuem Tab (Typ PDF, `opener` bleibt), keine Verletzung der CSP auf Start, Angebot,
  Kundenakte, Einstellungen und Suche (Formular per `requestSubmit()`), keine JS-Ausnahme.
- `tests/test_v403_kein_cache.py`: der Rundgang hält jede Kopfzeile fest (`kopf`), keine Erwartung geändert.
- Angepasste Erwartung: `scripts/klicktest_fremde_seite.py`, Prüfung „Angriffe gesendet (no-cors)“ -- alt: jeder der drei fetch der fremden Seite
  derselben Site endet mit einer opaken Antwort („gesendet“); neu: „Antworten der fremden Seite vorenthalten (no-cors)“, jeder scheitert („Failed to
  fetch“), dazu die neue Prüfung „Grund im Netzprotokoll: Cross-Origin-Resource-Policy“ (`net::ERR_BLOCKED_BY_RESPONSE.NotSameOrigin`). „Server antwortet
  403“ bleibt und belegt, dass die Angriffe weiter hinausgehen. Rot geworden im Lauf vor dem Commit (die einzige rote Prüfung) -- die Folge von
  Festlegung 4, keine Lücke: CORP nimmt der fremden Seite zusätzlich die Antwort.

### Gegenproben 1.11.86

Je Festlegung `app/anmeldeschranke.py` (Nr. 8: `app/templates/login.html`) mit dem Marker `GEGENPROBE` geändert, `tests/test_v874_schutzkoepfe.py` FAILED
(nicht ERROR), danach die Datei byte-genau zurück (SHA-256 vorher und nachher gleich).

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | voller Satz | `nosniff` fehlt im Satz | 22 Tests |
| 1 | Wert der Schranke gilt | `setdefault` statt Setzen (Wert des Endpunkts bleibt) | `test_jede_art_von_antwort` (Fall `/api/probe/eigener-cache`) |
| 2 | same-origin | `no-referrer` | 28 Tests; im Klicktest 3 von 16 rot („der volle Satz“, „Referrer-Policy der Seite“, Formular `Origin: null`) |
| 3 | Permissions-Policy des Portals | ohne `interest-cohort=()` | 28 Tests |
| 4 | COOP | `unsafe-none` | 28 Tests |
| 4 | CORP | `same-site` | 28 Tests; im Klicktest `klicktest_fremde_seite` „Grund im Netzprotokoll“ rot (`NotSameSite`) |
| 4 | CORP | `cross-origin` | im Klicktest `klicktest_fremde_seite` „vorenthalten“ (die fremde Seite bekommt ihre opaken Antworten) und „Grund“ rot |
| 5 | Zusätze nur an HTML | an jeder Antwort | 25 Tests |
| 5 | Zusätze an HTML | nie | 7 Tests |
| 5 | CSP des Endpunkts bleibt | verworfen, nur die Zusätze | `test_dateien_behalten_ihre_csp` |
| 6 | no-store auch ohne Anmeldung | nur angemeldet (wie bis 1.11.85) | 9 Tests (Rundgang „ohne Anmeldung“, acht Fälle ohne Anmeldung) |
| 6 | Design-Datei nur mit 200 ein Jahr | auch die 404 ein Jahr | `test_jede_art_von_antwort` (Fall `/static/ds/gibt-es-nicht.css`) |
| 7 | genau einmal | eine Kopfzeile zweimal angehängt | 25 Tests (auch gegen echten uvicorn) |
| 8 | keine Vorlage mit `<base>` u. a. | `<base href="/">` in `login.html` | `test_die_zusaetze_der_csp_aendern_an_den_seiten_nichts` |

### Die nginx-Datei des ERP im Repo (seit 1.11.87)

Antwort 3 des Betriebs (oben): die Datei von app.dachkonzepte.gmbh ins Repo und in den Vergleich von update.sh, für die Seiten, die nginx selbst erzeugt
(502/504), den Satz mit „always“ wie beim Portal. Die Datei kam als Kopie von `/etc/nginx/sites-available/erp` vom 10.12.2026 (`bildgrundlage/nginx-erp.conf`,
am 10.12.2026 gelöscht). Befund des Betriebs (nginx -T gefiltert): kein add_header, kein error_page.

**Umsetzung 1.11.87.**

- `scripts/server/nginx-erp.conf`: die Kopie vom Server Zeile für Zeile (Name, `client_max_body_size 25M`, Weiterleitung an 127.0.0.1:8000 mit Host,
  X-Real-IP, X-Forwarded-For und -Proto, `proxy_read_timeout 120s`, die Zeilen „managed by Certbot“, der Block für Port 80), dazu ein Kopf und ein Block:
  `error_page 502 504 /_wartung.html` mit `location = /_wartung.html { internal; alias /etc/nginx/dk-erp/wartung.html; … }` und dort der Satz der App
  (`SCHUTZKOEPFE`, `no-store`, HSTS) je mit `always`, die CSP eigen (`default-src 'none'`, der Stil über seine Prüfsumme, `base-uri 'none'`,
  `form-action 'none'`, `frame-ancestors 'none'`). `proxy_intercept_errors` bleibt aus: Antworten des ERP (auch seine 503) gehen unverändert durch. Am Ende
  ein Zeilenende (der Kopie fehlte es; `diff -u` zeigt deshalb einmal „\ No newline at end of file“ für die installierte Datei).
- `scripts/server/erp-wartung.html`: die Seite „Gleich wieder da“ nach dem Muster des Portals (`portal-wartung.html`), ohne Fußzeile und Links (das ERP hat
  keine öffentlichen Pflichtseiten), Titel „DACHKONZEPTE ERP – Gleich wieder da“, Text „Das ERP ist in wenigen Minuten wieder erreichbar. Lade die Seite dann
  neu.“, die Bildmarke der Leiste (`_bildmarke.html`), hell und dunkel, ohne Skript, nichts von außen.
- `scripts/pruefe_einheiten.py`, DATEIEN: `erp-wartung.html` -> `/etc/nginx/dk-erp/wartung.html` (`install -D`), danach `nginx-erp.conf` ->
  `/etc/nginx/sites-available/erp` mit Befehl „sudo install -m 644 -o tobias -g tobias <installiert> /home/tobias/nginx-erp.vor-<VERSION> && sudo install … && sudo nginx -t && sudo
  systemctl reload nginx && sleep 2“ (Betreibervorgaben 28.11. und 04.12.2026). update.sh meldet damit jede Abweichung der installierten Datei, auch eine von
  certbot (laut Quelltext ändert `certbot renew` sie nicht -- die erste Erneuerung um den 20.12.2026 zeigt es).
- Damit beantwortet (offener Punkt seit 1.8.104/1.8.107): nginx gibt den Host weiter und setzt kein HSTS und keine andere Kopfzeile zusätzlich.
- Lokal nicht prüfbar: nginx selbst (kein nginx auf dem Entwicklungsrechner). Dasselbe Muster läuft beim Portal seit P1f (S7: „Gleich wieder da“ bei 502 am
  Server gemessen); die Server-Schritte prüfen es für app. mit einem kurzen Halt des ERP.

**Abweichungen.** Keine. (Zusatz ohne Vorgabe: der Befehl im Vergleich sichert die installierte Datei vor dem Übernehmen -- Festlegung 4.)

**Festlegungen 1.11.87 (bestätigt am 10.12.2026)**

1. `scripts/server/nginx-erp.conf` ist die Datei vom Server; geändert wird sie nur im Repo und über update.sh/den Befehl des Vergleichs übernommen, nie am Server
   von Hand (ändert certbot sie, kommt die Fassung vom Server ins Repo).
2. nginx zeigt bei 502 und 504 die feste Seite `erp-wartung.html` (`/etc/nginx/dk-erp/wartung.html`), nur für seine eigenen Fehler (`proxy_intercept_errors` aus).
3. Dort der Satz der App (`SCHUTZKOEPFE`, `Cache-Control: no-store`, HSTS `max-age=31536000`) je mit `always`, die CSP eigen mit der Prüfsumme des Stils.
4. Sonst kein add_header in der Datei; der Befehl zum Übernehmen sichert vorher nach `/home/tobias/nginx-erp.vor-<VERSION>` (`install -o tobias -g tobias`), danach `nginx -t`, Neuladen,
   `sleep 2`; die Seite steht in DATEIEN vor der Datei.
5. Die Seite ohne Skript, ohne Link, nichts von außen, genau ein Stil, die Bildmarke der Leiste.
6. Je server{} ein listen über IPv4 (wie nginx-kunde.conf), kein http2 neu (die Datei vom Server hat keins -- unverändert übernommen).

**Tests und Prüfung 1.11.87.** Neu `tests/test_v875_nginx_erp.py` (8 Tests: Seite, Bildmarke, error_page und Ort, Satz mit always samt Prüfsumme, kein anderes
add_header, die Zeilen vom Server, nur IPv4, der Vergleich kennt beide in dieser Reihenfolge). `tests/test_v819_einheiten_vergleichen.py`: DATEIEN und ihre
Orte um die beiden Dateien, `test_datei_weicht_ab_mit_befehl` um ihre Befehle ergänzt. Angepasste Erwartungen: keine (nur ergänzt).

**Nachtrag 1.11.87 (10.12.2026, vor dem Endlauf selbst gefunden).** Der Befehl im Vergleich sicherte mit `sudo cp -p` -- die Sicherung hätte root
gehört. Die Vorgabe des Betriebs (28.11.2026) für Sicherungen nach `/home/tobias` ist `sudo install -m 644 -o tobias -g tobias`; der Befehl nimmt jetzt
diese Form (`test_datei_weicht_ab_mit_befehl[nginx-erp.conf]` mit dem neuen Wortlaut, Gegenprobe 7c mit dem neuen Anker wiederholt).

**Gegenproben 1.11.87.** Je Festlegung eine Datei mit dem Marker `GEGENPROBE` geändert, die genannten Tests FAILED (nicht ERROR), danach byte-genau zurück.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | Datei vom Server | `proxy_read_timeout 60s` | `test_die_zeilen_vom_server` |
| 2 | Seite bei 502/504 | `error_page` weg | `test_nginx_zeigt_sie_bei_502_und_504` |
| 2 | nur eigene Fehler | `proxy_intercept_errors on` | `test_nginx_zeigt_sie_bei_502_und_504` |
| 3 | mit always | nosniff ohne `always` | `test_am_ort_der_satz_der_app_mit_always` |
| 3 | voller Satz | CORP fehlt | `test_am_ort_der_satz_der_app_mit_always`, `test_sonst_kein_add_header` |
| 3 | Wert der App | Referrer-Policy `no-referrer` | `test_am_ort_der_satz_der_app_mit_always` |
| 4 | sonst kein add_header | nosniff an `location /` | `test_sonst_kein_add_header` |
| 4 | im Vergleich | Seite nicht in DATEIEN | `test_der_vergleich_kennt_beide`, `test_die_dateien_des_repos` |
| 4 | sleep 2 | Befehl ohne `sleep 2` | `test_der_vergleich_kennt_beide`, `test_datei_weicht_ab_mit_befehl[nginx-erp.conf…]` |
| 4 | Sicherung vorher | Befehl ohne Sicherung | `test_datei_weicht_ab_mit_befehl[nginx-erp.conf…]` |
| 5 | ohne Skript | `<script>` in der Seite | `test_seite_ohne_skript_und_ohne_fremdes` |
| 3, 5 | Prüfsumme des Stils | Stil geändert, Prüfsumme nicht | `test_am_ort_der_satz_der_app_mit_always` |
| 5 | Bildmarke der Leiste | andere Bildmarke | `test_dieselbe_bildmarke_wie_die_leiste` |
| 6 | nur IPv4 | `listen [::]:443 ssl` | `test_je_block_ein_listen_ueber_ipv4` |

### Eingespielt am 10.12.2026 (b91d530a)

1.11.86 und 1.11.87 mit Nachtrag eingespielt (Server-Schritte `server_schritte_schutzkoepfe_b91d530a.txt`, Bericht `bericht_11186_11187_b91d530a.txt`, seitdem
im Archiv der Berichte), ohne Befund (Betreiberangabe 10.12.2026): update.sh mit genau den erwarteten „!!!“; `/login` die neun Kopfzeilen, jede einmal;
`/api/auth/status` `frame-ancestors` und `no-store`; die Design-Datei ein Jahr und `nosniff`; der diff der nginx-Datei nur die Zeilen aus dem Repo (dazu das
Zeilenende am Schluss -- die Datei am Server hatte es, die Kopie nicht); `nginx -t` ok, Vergleich Rückgabe 0; bei angehaltenem ERP 502, „Gleich wieder da“, die
neun Kopfzeilen mit always, danach `/health` 1.11.87. Im Browser: Speichern, PDF-Vorschau im Tab und „Start“ ohne Befund, keine roten Meldungen. Bestätigt:
Festlegungen 1.11.86-1 bis -8, 1.11.87-1 bis -6 und die zwei zum Testablauf. `bildgrundlage/nginx-erp.conf` am 10.12.2026 gelöscht.

Antworten des Betriebs vom 10.12.2026 auf die Fragen des Berichts, wörtlich: „1. Ja, nginx-kunde.conf in den Vergleich; am Server liegt sie unter
/etc/nginx/conf.d/kunde.dachkonzepte.gmbh.conf. 2. 413 und 400 so lassen. Bitte prüfen, ob das ERP bei einem Upload über 25 MB eine verständliche Meldung
zeigt. 3. http2 für app. ja, aber als eigener Schritt nach dieser Runde. 4. Ja, jeder Befehl „Übernehmen“ sichert vorher nach /home/tobias.“ Dazu: „Chrome
meldet in der Konsole „Error with Permissions-Policy header: Unrecognized feature: 'interest-cohort'“. Bitte interest-cohort aus der Permissions-Policy von
ERP und Portal nehmen (App, nginx-erp.conf, nginx-kunde.conf); ERP und Portal bleiben gleich.“ -- als eine kleine Runde ab 1.11.88; http2 danach.

### Vergleich: nginx des Portals, Sicherung vor jedem Übernehmen (seit 1.11.88)

Antworten 1 und 4 (oben). **Umsetzung 1.11.88.**

- `scripts/pruefe_einheiten.py`, DATEIEN: nach den beiden Dateien des ERP `portal-wartung.html` -> `/etc/nginx/dk-portal/wartung.html` (`install -D`, wie
  S7 sie eingerichtet hat) und `nginx-kunde.conf` -> `/etc/nginx/conf.d/kunde.dachkonzepte.gmbh.conf` (`install`, `nginx -t`, Neuladen, `sleep 2`); die
  Seite zuerst (die Datei verweist auf sie). Der gemeinsame Schluss `NGINX_NEU` für beide nginx-Dateien.
- `_mit_sicherung(ort, name, befehl)`: vor jeden Befehl „Übernehmen“ -- Einheiten (`vergleichen()`) wie Dateien (`dateien_vergleichen()`) --
  `sudo install -m 644 -o tobias -g tobias <installiert> /home/tobias/<Name>.vor-<VERSION> && `. Name = Name im Repo, „/“ -> „-“
  (`erp.service.d-umask.conf.vor-…`); VERSION = die Fassung des Repos, also die, die eingespielt wird (wie „…vor-<Version>“ in den Server-Schritten).
  Gemeldet wird „Übernehmen“ nur für eine Datei, die da ist und abweicht -- die Sicherung hat immer eine Quelle. „Noch nicht“ ohne zwei Empfänger bleibt ein
  Grund ohne Befehl, ohne Sicherung. Der eigene Vorspann der nginx-Datei des ERP (1.11.87) entfällt -- er kommt jetzt von `_mit_sicherung()`.
- Nicht im Vergleich bleiben `age.sha256` (die Prüfsummen; geprüft wird age selbst gegen sie), `portal.env.beispiel` und `update_einheiten_einfuegen.py`.
- Unverändert und nicht Teil der Antwort 4: die Meldung zu einer authorized_keys bei nasbackup schlägt `sudo mv … /root/` vor (seit 1.11.63) -- das ist
  kein Übernehmen, sondern ein Beiseitelegen; ob es nach `/home/tobias` soll, ist eine Frage im Bericht.

**Abweichungen.** Keine. Zusatz ohne Vorgabe: die Seite für 502/504 des Portals steht mit im Vergleich (Festlegung 5) -- aus demselben Grund wie die des
ERP: die nginx-Datei verweist auf sie.

**Festlegungen 1.11.88 (bestätigt am 10.12.2026)**

1. Die Sicherung heißt `/home/tobias/<Name im Repo>.vor-<VERSION>`, ein „/“ wird „-“; die der nginx-Datei des ERP damit `nginx-erp.conf.vor-…` (bis 1.11.87
   `nginx-erp.vor-…`).
2. Gesichert wird mit `sudo install -m 644 -o tobias -g tobias` -- auch Skripte (755 am Ort): die Sicherung ist eine Kopie zum Vergleichen und Zurückholen,
   nicht ausführbar; auch backup.sh, dessen Übernahme selbst ohne sudo als tobias läuft.
3. VERSION im Namen ist die Fassung des Repos, also die, die eingespielt wird; ein zweiter Lauf mit derselben Fassung überschreibt die Sicherung nur, solange
   die installierte Datei noch nicht übernommen ist (danach keine Meldung mehr).
4. „Noch nicht“ (ohne zwei Empfänger) bleibt ohne Befehl und ohne Sicherung.
5. Die Seite für 502/504 des Portals (`portal-wartung.html` -> `/etc/nginx/dk-portal/wartung.html`) steht vor `nginx-kunde.conf` im Vergleich.
6. Der Befehl für `nginx-kunde.conf`: `install -m 644 -o root -g root`, `nginx -t`, Neuladen, `sleep 2` -- wie für das ERP.

**Tests und Prüfung 1.11.88.** `tests/test_v819_einheiten_vergleichen.py`: DATEIEN und Orte um die beiden Dateien; die Sicherung in jedem Befehl. Angepasste
Erwartungen: `test_abweichung_und_fehlende_mit_befehl_nichts_installiert` (alt: „Übernehmen: sudo install … && sudo systemctl daemon-reload && sudo systemctl
restart erp-portal.service“; neu: davor „sudo install -m 644 -o tobias -g tobias <installiert> /home/tobias/erp-portal.service.vor-<VERSION> && “);
`test_dienst_mit_timer_ohne_neustart` (alt: nur das Ende geprüft; neu: dazu der Anfang mit der Sicherung); `test_datei_weicht_ab_mit_befehl` (alt: der Befehl
je Datei; neu: davor die Sicherung, für `nginx-erp.conf` ohne den eigenen Vorspann von 1.11.87; dazu `dk_zertifikate_pruefen.py`, `portal-wartung.html`,
`nginx-kunde.conf`); `test_alle_wie_im_repo` und die übrigen über `ALLES_GLEICH` (alt: elf Dateien; neu: dreizehn).

**Gegenproben 1.11.88.** Je Festlegung `scripts/pruefe_einheiten.py` mit dem Marker `GEGENPROBE` geändert, die genannten Tests FAILED (nicht ERROR), danach
byte-genau zurück -- 10 von 10 wie erwartet.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | „/“ wird „-“ | Name unverändert | `test_datei_weicht_ab_mit_befehl[erp.service.d/umask.conf…]` |
| 1 | Name der nginx-Datei | wieder `nginx-erp.vor-…` | `test_datei_weicht_ab_mit_befehl[nginx-erp.conf…]` |
| 2 | install -o tobias | `sudo cp -p` | 15 Tests (Einheit, Timer, jede Datei) |
| 3 | Fassung des Repos | fest „1.11.87“ | 14 Tests |
| 4 | „noch nicht“ ohne Sicherung | Sicherung auch davor | `test_noch_ohne_empfaenger_kein_befehl` (v865, die Fälle ohne zwei Empfänger) |
| 4 | auch an Einheiten | Einheiten ohne Sicherung | `test_abweichung_und_fehlende_mit_befehl_nichts_installiert`, `test_dienst_mit_timer_ohne_neustart` |
| 5 | Seite des Portals im Vergleich | nicht in DATEIEN | `test_die_dateien_des_repos`, `test_alle_wie_im_repo` |
| 5 | Seite vor der Datei | Reihenfolge getauscht | `test_die_dateien_des_repos` |
| 5 | Ort laut Betrieb | `/etc/nginx/sites-available/kunde` | `test_die_dateien_des_repos` |
| 6 | `sleep 2` | ohne | `test_datei_weicht_ab_mit_befehl[nginx-kunde.conf…]`, `[nginx-erp.conf…]`, `test_der_vergleich_kennt_beide` |

### Permissions-Policy ohne interest-cohort (seit 1.11.89)

Betreiberangabe vom 10.12.2026: „Chrome meldet in der Konsole „Error with Permissions-Policy header: Unrecognized feature: 'interest-cohort'“. Bitte
interest-cohort aus der Permissions-Policy von ERP und Portal nehmen (App, nginx-erp.conf, nginx-kunde.conf); ERP und Portal bleiben gleich.“

**Umsetzung 1.11.89.**

- `PERMISSIONS` in `app/anmeldeschranke.py` und `app/portal/schranke.py`: „accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(),
  microphone=(), payment=(), usb=()“. Dieselbe Zeile in `scripts/server/nginx-erp.conf` (Seite für 502/504) und `scripts/server/nginx-kunde.conf`
  (`location ^~ /_portal_dateien/`). Die Seite für 502/504 des Portals setzt keine Permissions-Policy (sie hat sie nie gehabt -- Frage im Bericht).
- Gemessen: `klicktest_schutzkoepfe.py` liest die Meldungen von Chrome (`Log.enable`, `Log.entryAdded` -> `tab.browser_meldungen`, siehe Archiv
  „Testablauf und Klicktests“) und verlangt keine zur Permissions-Policy. Die Meldung des Betriebs lässt sich lokal nicht nachstellen: Chrome 158 headless
  (der Chrome dieses Rechners) meldet mit interest-cohort nichts -- die Vorher-Messung auf 377d47f1 war grün. Mit einer Antwort, deren Kopfzeile der Klicktest
  selbst setzt (`Fetch.fulfillRequest`), gemessen: „camera=(), interest-cohort=()“ nichts; „camera=(), foo-bar=()“ „Error with Permissions-Policy header:
  Unrecognized feature: 'foo-bar'.“ (source security, level warning); „camera=(), browsing-topics=()“ nichts; „camera=(); usb=()“ „… Parse of permissions
  policy failed …“ (level error). Ob der Chrome des Betriebs eine andere Fassung ist, ist eine Frage im Bericht. Das Portal hat denselben Wert
  (`test_der_satz_der_schranke_ist_das_soll`), seine Seiten misst der Klicktest nicht eigens.

**Abweichungen.** Keine.

**Festlegungen 1.11.89 (bestätigt am 10.12.2026)**

1. Die Permissions-Policy von ERP und Portal ist „accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), payment=(),
   usb=()“ -- ohne interest-cohort; App, Portal und beide nginx-Dateien gleich.
2. Ein Merkmal, das Chrome nicht kennt, kommt nicht in die Permissions-Policy; geprüft über die Meldungen des Chrome des Klicktests
   (`klicktest_schutzkoepfe.py`) -- was nur eine andere Fassung von Chrome meldet (wie hier interest-cohort), sieht der Klicktest nicht.

**Tests und Prüfung 1.11.89.** Angepasste Erwartungen: `tests/test_v874_schutzkoepfe.py`, `SOLL["permissions-policy"]` (alt: „…, usb=(),
interest-cohort=()“; neu: „…, usb=()“) -- trifft jeden Test der Datei, der `SOLL` vergleicht; `scripts/klicktest_schutzkoepfe.py`, `SOLL` ebenso (Prüfung
„Start: der volle Satz, je einmal“). Neu im Klicktest: „Chrome meldet nichts zur Permissions-Policy“ und „Chrome hat gemeldet (die Probe-Anfragen -- Log.enable
wirkt)“. Unverändert grün: `test_v875` (die Seite für 502/504 gegen die App), `test_v825` (die Dateien des Portals gegen den Dienst).

**Gegenproben 1.11.89.** interest-cohort an je einer Stelle zurück (Marker `GEGENPROBE`), die genannten Tests FAILED, danach byte-genau zurück; dazu zwei
am Klicktest -- 6 von 6 wie erwartet.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | ERP ohne interest-cohort | zurück in `app/anmeldeschranke.py` | `test_der_satz_der_schranke_ist_das_soll`, `test_jede_antwort_des_rundgangs_traegt_den_vollen_satz` (3 Rollen) |
| 1 | Portal gleich | zurück in `app/portal/schranke.py` | `test_der_satz_der_schranke_ist_das_soll`, `test_v825::test_internal_block_vollstaendig` |
| 1 | nginx des ERP gleich | zurück in `nginx-erp.conf` | `test_v875::test_am_ort_der_satz_der_app_mit_always` |
| 1 | nginx des Portals gleich | zurück in `nginx-kunde.conf` | `test_v825::test_internal_block_vollstaendig` |
| 2 | Chrome meldet nichts | „foo-bar=()“ in der App | `klicktest_schutzkoepfe`: „Chrome meldet nichts zur Permissions-Policy“ (dreimal „Unrecognized feature: 'foo-bar'“, security/warning), dazu „Start: der volle Satz“ |
| T1 | Meldungen kommen an | Klicktest ohne `Log.enable` | `klicktest_schutzkoepfe`: „Chrome hat gemeldet (die Probe-Anfragen …)“ (0 Meldungen) |

Erwartung korrigiert (nicht der Test): in Gegenprobe 1 erwartete ich zuerst auch `test_v875::test_am_ort_der_satz_der_app_mit_always` rot -- der Test vergleicht
die nginx-Datei mit dem festen Soll aus `test_v874`, nicht mit der App; eine Änderung nur an der App lässt ihn zu Recht grün (Gegenprobe 1 danach mit den
zwei Tests von `test_v874` wiederholt).

### Hochladen über 25 MB (seit 1.11.90)

Antwort 2 des Betriebs vom 10.12.2026: „413 und 400 so lassen. Bitte prüfen, ob das ERP bei einem Upload über 25 MB eine verständliche Meldung zeigt.“

**Prüfung (vor 1.11.90).** nginx nimmt höchstens 25 MiB je Anfrage (`client_max_body_size 25M`, 26.214.400 Bytes); darüber antwortet es selbst mit 413 und
einer HTML-Seite. Die Seiten laden über `speichern()` (Baustein, XMLHttpRequest) und lesen eine Ablehnung über `fehlerText(body, status, …)`: ohne JSON
bleibt nur „Fehler 413“. Gemessen in `scripts/klicktest_zu_gross.py` mit der Antwort von nginx im Browser (Fetch.fulfillRequest, HTML, Status 413) auf
dem Stand von 1.11.89 (0ab27dda):

| Seite | Meldung mit der 413 von nginx (HTML) |
|---|---|
| Kundenakte, Dokumente | „Fehler nach 0 Datei(en): Fehler 413“ |
| Akte, Dateien | „Fehler nach 0 Datei(en): Fehler 413“ |
| Objekt, Dokumente | „Fehler: Fehler 413“ |
| Objekt in /mobil (Monteurin, 412 px) | „Fehler 413“ |

Lokal ohne nginx geht eine Datei bis 50 MB durch (Grenzen der App: Kunde, Projekt, Objekt je 50 MiB; Abnahme und Mangel zusammen 30 MB) -- hinter nginx sind
diese Grenzen nicht erreichbar, der Dialog von Abnahme und Mangel nennt aber „zusammen 30 MB“. Frage im Bericht, nicht geändert. Bricht nginx bei einer
langsamen Übertragung die Verbindung ab, bevor der Browser die 413 liest, zeigt die Seite „Failed to fetch“ (der Baustein meldet einen Netzfehler).

**Umsetzung 1.11.90.** Im Baustein `app/templates/_speichern.html`, nicht je Seite (Regel 29: jedes Hochladen geht über `speichern()`):

- `DK_HOCHLADEN_GRENZE = 25 * 1024 * 1024`, `DK_HOCHLADEN_GRENZE_TEXT = '25 MB'` (als `var`, der Baustein ist mehrfach einbindbar); `tests/test_v878` vergleicht
  beide mit `client_max_body_size` der nginx-Datei des ERP.
- Vor dem Senden (`_dkZuGross()`): die Größe des Bodys nach oben geschätzt -- Dateien, Texte, je Eintrag eines FormData 512 Bytes für den Rahmen von multipart
  (`_dkHochladenGroesse()`). Darüber geht keine Anfrage hinaus; die Seite bekommt eine Response 413 mit `{"detail": …}` (`_dk413()`), wie eine Ablehnung des
  Servers -- `fehlerText()` zeigt den Text, der Bereich gilt als gescheitert (abschließende Aktionen sperrt das wie jede Ablehnung), nicht als „unklar“.
- Meldungen: eine Datei „„<Name>“ ist zu groß zum Hochladen (<x> MB, höchstens 25 MB).“; mehrere zu große „Zu groß zum Hochladen (höchstens 25 MB auf
  einmal): „a“ (x MB), „b“ (y MB).“; zusammen zu groß „Zu groß zum Hochladen: zusammen <x> MB, höchstens 25 MB auf einmal.“ Größen in MiB, auf eine Stelle
  aufgerundet (nie „25,0 MB“ über der Grenze), Komma aus der Rechnung (`_dkMb()`, ohne toFixed -- Regel 34).
- Nach dem Senden (`_dkGrenzeVonNginx()`): eine 413 ohne JSON (das ERP antwortet immer mit JSON) wird „Zu groß zum Hochladen (höchstens 25 MB).“; eine 413
  des ERP („Datei ist größer als 50 MB.“) bleibt.

**Abweichungen.** Keine. (Die Antwort von nginx bleibt, wie sie ist -- „413 und 400 so lassen“; geändert ist nur, was die Seiten daraus machen.)

**Festlegungen 1.11.90 (bestätigt am 10.12.2026)**

1. Die Grenze fürs Hochladen im Browser ist die von nginx (`client_max_body_size` der nginx-Datei des ERP, heute 25 MiB) -- eine Stelle im Baustein, an
   die Datei gebunden durch einen Test.
2. Über der Grenze geht nichts hinaus; die Seite bekommt eine Ablehnung 413 mit Meldung (Name, Größe, Grenze), wie vom Server.
3. Geschätzt wird nach oben (512 Bytes Rahmen je Eintrag, mehr als Trennzeile und Kopfzeilen eines Eintrags brauchen): knapp unter 25 MiB kann der
   Baustein ablehnen, was nginx noch nähme -- lieber so als umgekehrt.
4. Größen in MB = MiB, auf eine Stelle aufgerundet; Grenze als „25 MB“.
5. Eine 413 ohne JSON gilt als die von nginx und wird „Zu groß zum Hochladen (höchstens 25 MB).“; eine 413 mit JSON (das ERP) bleibt.
6. Eine Datei unter der Grenze, aber über der Grenze der App (Logo 5 MB, Briefbogen 10 MB …), lehnt weiter das ERP mit seiner Meldung ab -- der Baustein
   prüft nur die Grenze von nginx.

**Tests und Prüfung 1.11.90.** Neu `tests/test_v878_hochladen_zu_gross.py` (Grenze wie nginx; eine Datei über der Grenze geht nicht hinaus; genau an der
Grenze geht es hinaus, ein Byte darüber nicht -- als Blob und als Binärdaten; mehrere Dateien; knapp unter der Grenze zählt der Rahmen im FormData mit;
413 von nginx lesbar, 413 des ERP bleibt; der Text über `fehlerText()` wie auf einer Seite), `scripts/klicktest_zu_gross.py` (Kundenakte, Akte, Objekt als
Büro – Auftrag, Objekt in /mobil als Monteurin bei 412 px: über 25 MB Meldung ohne Anfrage, die 413 von nginx lesbar, nichts gespeichert -- vor 1.11.90
10 von 23 Prüfungen wie erwartet, danach 23 von 23). Angepasste Erwartungen: keine.

**Gegenproben 1.11.90.** Je eine Stelle im Baustein ausgehebelt (Marker `GEGENPROBE`), die genannten Tests FAILED, danach byte-genau zurück (Prüfsumme);
dazu eine am Klicktest -- 7 von 7 wie erwartet.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | Grenze von nginx | `DK_HOCHLADEN_GRENZE` 30 MiB | `test_grenze_wie_nginx`, `test_eine_datei_ueber_der_grenze_geht_nicht_hinaus` |
| 2 | über der Grenze geht nichts hinaus | Prüfung vor dem Senden aus (`if (false && zuGross)`) | `test_eine_datei_ueber_der_grenze_geht_nicht_hinaus`, `test_genau_an_der_grenze_geht_es_hinaus_ein_byte_darueber_nicht`, `test_mehrere_dateien`, `test_die_seite_zeigt_den_text_ueber_fehlertext` |
| 2 | dasselbe im Browser | wie Nr. 2 | `klicktest_zu_gross`: je Seite „über 25 MB -- keine Anfrage hinaus“ und „-- Meldung“, „nichts gespeichert (Kunde, Projekt, Objekt)“ (9 rote Prüfungen) |
| 3 | nach oben geschätzt | Rahmen 0 statt 512 Bytes | `test_knapp_unter_der_grenze_zaehlt_der_rahmen` -- im ersten Lauf blieb die Gegenprobe grün (kein Test sah den Rahmen: bei 26 MB fällt er in der Rundung weg); Test nachgezogen, dieselbe Gegenprobe noch einmal: rot |
| 4 | aufgerundet | `Math.round` statt `Math.ceil` | `test_genau_an_der_grenze_geht_es_hinaus_ein_byte_darueber_nicht` („25,0 MB“ für ein Byte darüber) |
| 5 | 413 von nginx lesbar | `_dkGrenzeVonNginx` aus der Kette genommen | `test_eine_413_von_nginx_wird_lesbar_eine_des_erp_bleibt` |
| 5 | 413 des ERP bleibt | jede 413 ersetzt (ohne Blick auf JSON) | `test_eine_413_von_nginx_wird_lesbar_eine_des_erp_bleibt` |
| 6 | -- | keine Gegenprobe: reine Abgrenzung (der Baustein prüft keine Grenze der App), nichts, was sich aushebeln ließe | -- |

### Eingespielt am 10.12.2026 (017828a9)

1.11.88 bis 1.11.90 eingespielt (Server-Schritte `server_schritte_11188_11190_5fb993d9.txt`, Bericht `bericht_11188_11190_5fb993d9.txt`, seitdem im Archiv
der Berichte), ohne Befund (Betreiberangabe 10.12.2026): update.sh mit genau den zwei erwarteten Meldungen zu den nginx-Dateien, keine zu
portal-wartung.html; Prüfsummen gleich; die diffs je genau die Zeile der Permissions-Policy; `nginx -t` ok, interest-cohort nirgends mehr unter /etc/nginx,
Zählung 2, Vergleich 13 Dateien, Rückgabe 0; ERP und Portal senden die Policy ohne interest-cohort. Im Browser: die Konsole des ERP ohne Warnung; gross.pdf
(26 MB) ergab „ist zu groß zum Hochladen (26,0 MB, höchstens 25 MB)“, nichts gespeichert; Speichern, PDF-Vorschau und „Start“ wie bisher. Bestätigt:
Festlegungen 1.11.88-1 bis -6, 1.11.89-1 bis -2, 1.11.90-1 bis -6 und die zum Testablauf (1.11.89).

Antworten des Betriebs vom 10.12.2026 auf die Fragen des Berichts, wörtlich: „1. Ja, die Seite für 502/504 des Portals bekommt denselben vollen Satz wie die
des ERP. 2. Überall 25 MB: die Grenzen der App (Kunde, Projekt, Objekt 50 MB; Abnahme und Mangel zusammen 30 MB) auf 25 MB senken, Dialoge entsprechend.
3. Ja, die Meldung zur authorized_keys schlägt /home/tobias statt /root vor. 4. Chrome 158.0.8127.108 (Offizieller Build, 64-Bit), normal mit Fenster, nicht
headless. 5. „Fehler nach 0 Datei(en):“ so lassen. 6. http2 für app. danach als eigener Schritt.“ Dazu: „Dazu gesehen in der Konsole des Portals (nicht
angemeldet): „GET /favicon.ico 404“; wenn klein, bitte ein Tab-Symbol fürs Portal wie im ERP. Und „POST /api/sitzung/weiter 401“ beim Öffnen; ist das gewollt,
bitte nur kurz bestätigen.“ -- als eine kleine Runde ab 1.11.91; http2 danach.

Dazu festgehalten:
- Zu Antwort 4: der Chrome dieses Rechners hat dieselbe Fassung (Dateiversion 158.0.8127.108 am 10.12.2026). Die Meldung zu interest-cohort kommt also nur mit
  Fenster, headless nicht -- der Klicktest sieht sie deshalb nicht (Festlegung 1.11.89-2 gilt so: was Chrome nur mit Fenster meldet, sieht er nicht).
- Zum Tab-Symbol: das ERP hat keins (kein `rel="icon"`, keine Route `/favicon.ico`; ohne Anmeldung leitet die Schranke `/favicon.ico` auf `/login` um, mit
  Anmeldung 404 -- Chrome zeigt sein Standardsymbol). Rückfrage am 10.12.2026, Antwort des Betriebs: „Portal und ERP“ -- dieselbe Bildmarke (die der Leiste)
  als Tab-Symbol in beiden.
- Zu „POST /api/sitzung/weiter 401“: gewollt. Ohne Link prüft die Seite beim Öffnen, ob eine Sitzung besteht (`ohneLink()` in `portal.js`); 401 heißt
  „keine Sitzung“ -- danach setzt der Tab eine laufende Anmeldung fort oder zeigt „Lesezeichen“. Chrome schreibt jede Antwort 4xx auf einen fetch in die
  Konsole; das ist kein Fehler der Seite. Nicht geändert.

### Seite für 502/504 des Portals mit dem vollen Satz (seit 1.11.91)

Antwort 1 des Betriebs vom 10.12.2026: „Ja, die Seite für 502/504 des Portals bekommt denselben vollen Satz wie die des ERP.“

**Stand vor 1.11.91.** `location = /_wartung.html` in `scripts/server/nginx-kunde.conf` setzte CSP (mit der Prüfsumme des Stils), X-Frame-Options DENY,
nosniff, Referrer-Policy no-referrer, Cache-Control no-store und HSTS -- jede mit „always“. Es fehlten Permissions-Policy, Cross-Origin-Opener-Policy und
Cross-Origin-Resource-Policy: die Seite des ERP (`nginx-erp.conf`, seit 1.11.87) trägt sie, ebenso jede Antwort des Portals selbst
(`app/portal/schranke.py::schutz_kopfzeilen`).

**Umsetzung 1.11.91.**

- Im Block drei Zeilen dazu: `Permissions-Policy` (derselbe Wert wie im Dienst und an den Dateien des Portals), `Cross-Origin-Opener-Policy same-origin`,
  `Cross-Origin-Resource-Policy same-origin`, je mit „always“. Damit trägt die Seite den Satz des Dienstes außer dessen CSP, dazu `Cache-Control: no-store`
  -- dieselben Namen wie die Seite des ERP.
- Werte des Portals, nicht des ERP: die Referrer-Policy bleibt `no-referrer` (das Portal sendet sie an jeder Antwort; das ERP nimmt same-origin nur wegen
  des Formular-POST, der sonst `Origin: null` schickt -- die Seite „Gleich wieder da“ hat kein Formular). Die CSP bleibt die eigene der Seite.
- Tests in `tests/test_v812_portal_wartung.py`: `test_am_ort_der_satz_des_dienstes_mit_always` (der Block -- jede Kopfzeile genau einmal, jede mit
  „always“ -- gleich `schutz_kopfzeilen(True)` ohne CSP, dazu no-store), `test_dieselben_kopfzeilen_wie_die_seite_des_erp` (dieselben Namen wie in
  `nginx-erp.conf`, verschieden nur CSP und Referrer-Policy).

**Abweichungen.** Eine Lesart: „denselben vollen Satz wie die des ERP“ ist umgesetzt als dieselben Kopfzeilen mit den Werten des Portals -- die
Referrer-Policy bleibt `no-referrer`, nicht `same-origin` wie an der Seite des ERP (sonst wiche die Seite vom Portal ab). Frage im Bericht.

**Festlegungen 1.11.91 (bestätigt am 10.12.2026)**

1. Die Seite für 502/504 des Portals trägt den Satz des Dienstes (`app/portal/schranke.py::schutz_kopfzeilen`) außer dessen CSP, dazu `Cache-Control:
   no-store`, jede Kopfzeile genau einmal und mit „always“; ein Test vergleicht den Block mit dem Dienst.
2. Werte des Portals: Referrer-Policy dort `no-referrer`; zur Seite des ERP für 502/504 unterscheiden sich nur CSP und Referrer-Policy.

**Tests und Prüfung 1.11.91.** Neu: die zwei Tests oben. Unverändert grün: `test_v812` (übrige), `test_v825`, `test_v815`, `test_v837`, `test_v875`,
`test_v801`, `test_v819`. Angepasste Erwartungen: keine. Klicktests: keiner zeigt die Seite für 502/504 über nginx (die Attrappe liest nur den Block der
Dateien); `klicktest_portal_dateien` läuft mit, weil die Attrappe die geänderte Datei liest.

**Gegenproben 1.11.91.** Je eine Zeile im Block ausgehebelt (Marker `GEGENPROBE`), die genannten Tests FAILED, danach byte-genau zurück (Prüfsumme) -- 6 von
6 wie erwartet.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | Satz des Dienstes | ohne Cross-Origin-Opener-Policy | `test_am_ort_der_satz_des_dienstes_mit_always`, `test_dieselben_kopfzeilen_wie_die_seite_des_erp` |
| 1 | Satz des Dienstes | ohne Cross-Origin-Resource-Policy | beide |
| 1 | Satz des Dienstes | Permissions-Policy mit anderem Wert | beide |
| 1 | mit „always“ | Permissions-Policy ohne „always“ | beide |
| 1 | dazu no-store | ohne Cache-Control | beide |
| 2 | Werte des Portals | Referrer-Policy same-origin | beide |

### Überall 25 MB (seit 1.11.92)

Antwort 2 des Betriebs vom 10.12.2026: „Überall 25 MB: die Grenzen der App (Kunde, Projekt, Objekt 50 MB; Abnahme und Mangel zusammen 30 MB) auf 25 MB
senken, Dialoge entsprechend.“

**Stand vor 1.11.92.** Je Datei `MAX_UPLOAD_BYTES = 50 * 1024 * 1024` in `app/customer_documents.py`, `app/project_documents.py` (auch der Lieferschein der
Arbeitsvorbereitung, `app/routers/work_preparation.py`) und `app/property_documents.py` (auch das Objekt in /mobil, `app/routers/field_view.py`); die fünf
Wege meldeten „Datei ist größer als 50 MB.“ von Hand. Abnahme und Mangel: je Datei 15.000.000, zusammen `MAX_TOTAL_BYTES = 30_000_000`, die Dialoge
(`_abnahme.html`, `_maengel.html`) lesen „je … MB, zusammen … MB“ aus den Optionen (`acceptance_options()`, `defect_options()`, in Millionen Bytes). Die
Arbeitsvorbereitung nannte beim Lieferschein „max. 50 MB“ fest im Markup. Alle übrigen Grenzen fürs Hochladen lagen schon darunter (Logo 5 MiB, Briefbogen,
Dachskizze, Betriebsmittel, Eingangsrechnungen, wiederkehrende Kosten je 10 MiB, Fotos 15 MiB, Belege, Vollmacht, Scan je 15 MB).

**Umsetzung 1.11.92.**

- Je Datei 25 MiB (`25 * 1024 * 1024`) an den drei Konstanten -- gleich `client_max_body_size 25M` und `DK_HOCHLADEN_GRENZE` des Bausteins; die fünf
  Meldungen 413 aus der Konstante (`f"Datei ist größer als {MAX_UPLOAD_BYTES // (1024 * 1024)} MB."`), der Lieferschein nennt „max. 25 MB“.
- Abnahme und Mangel zusammen `MAX_TOTAL_BYTES = 25_000_000` -- in der Einheit dieser Module (je Datei 15.000.000, angezeigt „je 15 MB“). Mit 25 MiB
  wäre eine Anfrage mit vollen Belegen, dem Rahmen je Datei und den übrigen Feldern über der Grenze von nginx gelandet; so bleibt sie darunter (der Test
  rechnet 512 Bytes je Datei wie der Baustein und 64 KiB für die Felder). Die Dialoge zeigen „zusammen 25 MB“ ohne Änderung an den Vorlagen.

**Abweichungen.** Keine. (Lesart von „25 MB“ bei Abnahme und Mangel: 25.000.000 Bytes wie dort „je 15 MB“ -- Festlegung 2.)

**Festlegungen 1.11.92 (bestätigt am 10.12.2026)**

1. Je Datei an Kunde, Projekt (auch Lieferschein der Arbeitsvorbereitung) und Objekt (auch aus /mobil) höchstens 25 MiB, gleich nginx; die Meldung 413
   nennt die Grenze aus der Konstante, keine Zahl von Hand.
2. Abnahme und Mangel zusammen höchstens 25.000.000 Bytes (Einheit dieser Module, wie „je 15 MB“) -- mit Rahmen und Feldern unter der Grenze von nginx;
   die Dialoge nennen „zusammen 25 MB“ aus den Optionen.
3. Keine Grenze der App fürs Hochladen liegt über der von nginx: jede Konstante `MAX_…BYTES` unter app/ höchstens `client_max_body_size` der nginx-Datei
   des ERP (Wächter).

**Tests und Prüfung 1.11.92.** Neu `tests/test_v879_grenzen_25_mb.py`: Wächter über jede Konstante `MAX_…BYTES` unter app/ (über den Import, mindestens 15
gefunden), je Datei 25 MiB wie nginx (drei Module), zusammen 25.000.000 und mit Rahmen unter nginx (Abnahme, Mangel), die Dialoge, die fünf Meldungen aus
der Konstante, kein „50 MB“ und kein „30 MB“ mehr unter app/, ein echter Aufruf an die Kundenakte mit 25 MiB + 1 Byte (413 „Datei ist größer als 25 MB.“,
nichts abgelegt). Angepasste Erwartung: `tests/test_v878_hochladen_zu_gross.py::test_eine_413_von_nginx_wird_lesbar_eine_des_erp_bleibt`, Beispiel einer
413 des ERP (alt „Datei ist größer als 50 MB.“, neu „Die Belege sind zusammen größer als 25 MB.“) -- nur der Text des Beispiels, die Prüfung bleibt.
Klicktests der betroffenen Seiten: `klicktest_abnahme`, `klicktest_maengel`, `klicktest_maengel_monteur`, `klicktest_arbeitsvorbereitung`,
`klicktest_kundenakte`, `klicktest_zu_gross`, `klicktest_dateien_nie_aktiv`, `klicktest_hochladen`.

**Gegenproben 1.11.92.** Je eine Stelle ausgehebelt (Marker `GEGENPROBE`), die genannten Tests FAILED, danach byte-genau zurück (Prüfsumme) -- 11 von 11 wie
erwartet.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | Kunde 25 MiB | `app/customer_documents.py` wieder 50 MiB | `test_je_datei_25_mib_wie_nginx[app.customer_documents]`, `test_keine_grenze_ueber_der_von_nginx` |
| 1 | Objekt 25 MiB | `app/property_documents.py` wieder 50 MiB | `test_je_datei_25_mib_wie_nginx[app.property_documents]`, `test_keine_grenze_ueber_der_von_nginx` |
| 1 | Meldung aus der Konstante | „25 MB“ von Hand in `app/routers/customers.py` | `test_meldung_nennt_die_grenze_aus_der_konstante[customers.py]` (der echte Aufruf bleibt grün: der Text stimmt zufällig) |
| 1 | Meldung in MiB | `// 1_000_000` statt `// (1024 * 1024)` | `test_meldung_…[customers.py]`, `test_kunde_ueber_25_mb_wird_abgelehnt_mit_der_grenze` („26 MB“) |
| 1 | Lieferschein | alte Meldung „50 MB“ in `app/routers/work_preparation.py` | `test_meldung_…[work_preparation.py]`, `test_keine_50_mb_und_keine_30_mb_mehr_unter_app` |
| 1 | Dialog Lieferschein | „max. 50 MB“ in `work_preparation.html` | `test_keine_50_mb_und_keine_30_mb_mehr_unter_app` |
| 2 | Abnahme 25 MB | `app/acceptances.py` wieder 30.000.000 | `test_zusammen_25_mb_und_mit_rahmen_unter_nginx[app.acceptances]`, `test_dialoge_nennen_25_mb` |
| 2 | Einheit Millionen Bytes | `app/defects.py` 25 MiB | `test_zusammen_…[app.defects]`, `test_dialoge_nennen_25_mb` |
| 2 | Dialog aus den Optionen | „zusammen 30 MB“ fest in `_maengel.html` | `test_dialoge_nennen_25_mb`, `test_keine_50_mb_und_keine_30_mb_mehr_unter_app` |
| 2 | Optionen aus der Konstante | `"max_total_mb": 30` in `defect_options()` | `test_dialoge_nennen_25_mb` |
| 3 | Wächter | neue Konstante `MAX_PROBE_BYTES = 30 MiB` in `app/checklists.py` | `test_keine_grenze_ueber_der_von_nginx` |

### authorized_keys bei nasbackup: beiseite nach /home/tobias (seit 1.11.93)

Antwort 3 des Betriebs vom 10.12.2026: „Ja, die Meldung zur authorized_keys schlägt /home/tobias statt /root vor.“

**Stand vor 1.11.93.** `scripts/pruefe_einheiten.py` meldet seit 1.11.63 eine Datei aus `NIE_DA` (`/home/nasbackup/.ssh/authorized_keys`,
`…/authorized_keys2`): nasbackup meldet sich seit N-1b nur mit Passwort an, ein Schlüssel wäre ein zweiter Weg. Die zweite Zeile schlug vor:
„Ansehen und entfernen: sudo ls -la <Datei> && sudo mv <Datei> /root/“ -- gegen die Vorgabe vom 28.11.2026 (Sicherungen nach `/home/tobias`, nicht nach
`/root`), die 1.11.88 für jeden Befehl „Übernehmen“ umgesetzt hatte (`_mit_sicherung()`).

**Umsetzung 1.11.93.** Die zweite Zeile nimmt `_mit_sicherung()` wie jeder Befehl „Übernehmen“: „Ansehen und entfernen: sudo ls -la <Datei> && sudo install
-m 644 -o tobias -g tobias <Datei> /home/tobias/nasbackup-<Name>.vor-<Version> && sudo rm <Datei>   (dann prüfen, woher er kam)“. Der Name trägt
„nasbackup-“ davor, damit er nicht wie eine Datei von tobias aussieht; die Datei enthält nur öffentliche Schlüssel, 644 wie jede Sicherung. Entfernt wird
erst nach der Sicherung (`&&`). Die erste Zeile („!!! … ist da“) und die Rückgabe 1 bleiben.

**Abweichungen.** Keine.

**Festlegungen 1.11.93 (bestätigt am 10.12.2026)**

1. Die Meldung zu einer authorized_keys bei nasbackup schlägt vor: ansehen, beiseite nach `/home/tobias/nasbackup-<Name>.vor-<Version>` (wie jede
   Sicherung des Vergleichs, `install -m 644 -o tobias -g tobias`), erst danach `sudo rm` -- kein Befehl des Vergleichs nennt `/root`.

**Tests und Prüfung 1.11.93.** Angepasste Erwartung: `tests/test_v819_einheiten_vergleichen.py::test_authorized_keys_bei_nasbackup` (beide Dateien), zweite
Zeile (alt „… && sudo mv <Datei> /root/   (dann prüfen, woher er kam)“; neu „… && sudo install -m 644 -o tobias -g tobias <Datei>
/home/tobias/nasbackup-<Name>.vor-<Version> && sudo rm <Datei>   (dann prüfen, woher er kam)“), dazu: „/root“ in keiner Zeile der Ausgabe.

**Gegenproben 1.11.93.** Je eine Stelle ausgehebelt (Marker `GEGENPROBE`), der Test FAILED (beide Dateien), danach byte-genau zurück -- 3 von 3 wie
erwartet.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | nicht nach /root | wieder `sudo mv <Datei> /root/` | `test_authorized_keys_bei_nasbackup` (beide) |
| 1 | erst sichern | nur `sudo rm <Datei>` ohne Sicherung | `test_authorized_keys_bei_nasbackup` (beide) |
| 1 | erst sichern, dann entfernen | `sudo rm` vor der Sicherung | `test_authorized_keys_bei_nasbackup` (beide) |

### Tab-Symbol in Portal und ERP (seit 1.11.94)

Betreiberangabe vom 10.12.2026: „Dazu gesehen in der Konsole des Portals (nicht angemeldet): „GET /favicon.ico 404“; wenn klein, bitte ein Tab-Symbol fürs
Portal wie im ERP.“ Das ERP hatte keins (siehe „Eingespielt am 10.12.2026 (017828a9)“); Rückfrage, Antwort: „Portal und ERP“ -- dieselbe Bildmarke als
Tab-Symbol in beiden.

**Das Symbol.** `app/portal/seiten/symbol.svg` (389 Bytes): die drei Flächen der Bildmarke wörtlich aus `_bildmarke.html` (auch im Makro `bildmarke()` der
Seite des Portals), mittig auf einer weißen, quadratischen Kachel (viewBox 1641 × 1641 um die Mitte der Marke, Rand 100 links und rechts, Ecken 300) --
wie in der Leiste des ERP auf Weiß, auch im dunklen Tab-Streifen. Nur `svg`, `rect`, `polygon` mit festen Attributen, kein Skript, kein Verweis, kein Stil.
Angesehen bei 16, 24, 32, 64 und 128 px auf hellem (#DFE1E5) und dunklem (#202124) Grund (Chrome 158 headless, Aufnahme im Bericht).

**Umsetzung 1.11.94 (Portal).** Die CSP des Portals lässt Bilder nur von der eigenen Adresse zu (`img-src 'self'`) -- deshalb ein Weg: `/s/symbol.svg`
wie `/s/portal.js` und `/s/portal.css` (`OEFFENTLICH`, nur GET und HEAD, Typ fest `image/svg+xml`, `Cache-Control` ein Jahr, `seiten.DATEIEN`, Prüfsumme in
`?v=`), im Kopf der Seite `<link rel="icon" type="image/svg+xml" href="/s/symbol.svg?v=…">` -- dieselbe Vorlage zeichnet die Fehlerseite, auch sie hat es.
nginx leitet `/s/` schon an den Dienst (`location /`), keine Änderung an `nginx-kunde.conf`. Ein Dateiweg, den Chrome direkt anzeigt (PDF in einem eigenen
Tab), fragt weiter `/favicon.ico` -- ohne Seite des Portals gibt es dort keinen Link; die Antwort bleibt die Fehlerseite mit 404.

**Abweichungen.** Keine.

**Festlegungen 1.11.94 (bestätigt am 10.12.2026)**

1. Das Tab-Symbol ist die Bildmarke der Leiste (dieselben Flächen wie `_bildmarke.html`) mittig auf einer weißen, quadratischen Kachel mit runden Ecken.
2. Im Portal eine feste Datei unter `/s/symbol.svg` wie Skript und Stil (öffentlich, GET/HEAD, Typ fest, ein Jahr im Speicher, `?v=<Prüfsumme>`), genannt im
   Kopf jeder Seite des Portals (auch der Fehlerseite); nur Flächen, kein Skript, kein Verweis, kein Stil.

**Tests und Prüfung 1.11.94.** Neu `tests/test_v880_portal_tab_symbol.py` (dieselben Flächen wie `_bildmarke.html` und das Makro der Seite; mittig auf
weißer, quadratischer Kachel; nur Flächen; der Weg öffentlich und nur lesend; Typ, Speicher, CSP, HEAD, kein POST; die Seite und die Fehlerseite nennen es
genau einmal mit der Prüfsumme). Angepasste Erwartungen: keine. Klicktest `klicktest_portal_seiten` (die Seite des Portals).

**Gegenproben 1.11.94.** Je eine Stelle ausgehebelt (Marker `GEGENPROBE`; im Symbol als Kommentar am Ende der Datei), die genannten
Tests FAILED, danach byte-genau zurück (Prüfsumme) -- 10 von 10 wie erwartet. Im ersten Lauf trugen die fünf Gegenproben am Symbol keinen Marker in der
Datei (das Skript ersetzte nur Werte); mit Marker wiederholt: 5 von 5.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | dieselben Flächen | eine Farbe der Marke anders (#367338) | `test_dieselben_flaechen_wie_die_bildmarke` |
| 1 | mittig | viewBox und Kachel um 40 nach links | `test_mittig_auf_weisser_quadratischer_kachel` |
| 1 | auf Kachel | ohne Kachel | `test_mittig_auf_weisser_quadratischer_kachel` |
| 1 | weiß | Kachel dunkel (#202124) | `test_mittig_auf_weisser_quadratischer_kachel` |
| 2 | nur Flächen | `<script>` im Symbol | `test_nur_flaechen_ohne_skript_verweis_oder_stil` |
| 2 | öffentlich | nicht in `OEFFENTLICH` | `test_weg_oeffentlich_nur_lesend` |
| 2 | Typ fest | `text/plain` | `test_ausgeliefert_mit_festem_typ_und_der_csp_des_portals` |
| 2 | ein Jahr im Speicher | ohne `Cache-Control` | `test_ausgeliefert_mit_festem_typ_und_der_csp_des_portals` |
| 2 | im Kopf | Link fehlt | `test_die_seite_nennt_das_symbol_im_kopf` |
| 2 | mit Prüfsumme | ohne `?v=` | `test_die_seite_nennt_das_symbol_im_kopf` |

**Umsetzung 1.11.95 (ERP).** Im ERP kein Weg: `_ds_kopf.html`, den jede Seite einbindet (Regel 37), nennt zuletzt
`<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,…">` mit genau der Datei des Portals, kodiert nur `<`, `>` und `#` (# beendete sonst die
Adresse). So geht nichts an der Anmeldeschranke vorbei (kein neuer Eintrag in `OEFFENTLICH`), und es gibt keine Anfrage; die CSP des ERP an HTML
(`CSP_HTML`: object-src, base-uri, form-action, frame-ancestors) beschränkt keine Bilder. Eine Datei unter `/static/` ginge nicht -- dort liegen nur `.css`,
`.woff2` und Lizenztexte (Regel 37).

**Abweichungen.** Keine. (Ein Weg `/favicon.ico` oder `/symbol.svg` im ERP wäre ein neuer öffentlicher Pfad gewesen -- nicht nötig.)

**Festlegungen 1.11.95 (bestätigt am 10.12.2026)**

1. Im ERP nennt `_ds_kopf.html` das Tab-Symbol als data:-Adresse mit genau der Datei des Portals (ein Test hält beide gleich) -- kein neuer öffentlicher
   Weg; jede Seite hat es, weil jede Seite den Kopf einbindet.

**Tests und Prüfung 1.11.95.** Neu `tests/test_v881_erp_tab_symbol.py` (die Adresse enthält genau die Datei des Portals, nur `<`, `>`, `#` kodiert; jede Seite
nennt sie genau einmal im Kopf; die CSP des ERP lässt das Bild zu). Angepasste Erwartung: `tests/test_v432_design_fundament.py::
test_ds_kopf_bindet_ds_css_und_ds_basis_mit_pruefsumme_ein` -- die Zeilen des Kopfs (alt: vier Stilblätter; neu: dieselben vier und zuletzt der Link des
Tab-Symbols). Klicktest `klicktest_schutzkoepfe` (die Seiten des ERP mit allen Kopfzeilen und den Meldungen von Chrome).

**Gegenproben 1.11.95.** Je eine Stelle ausgehebelt (Marker `GEGENPROBE`, im Kopf als Jinja-Kommentar), die genannten Tests FAILED, danach
byte-genau zurück (Prüfsumme) -- 5 von 5 wie erwartet.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | im Kopf | `rel="nicht-icon"` | `test_der_kopf_nennt_die_datei_des_portals`, `test_jede_seite_hat_das_symbol` |
| 1 | die Datei des Portals | eine Farbe der Marke in der Adresse anders | `test_der_kopf_nennt_die_datei_des_portals` |
| 1 | richtig kodiert | `#` nicht kodiert | `test_nur_die_noetigen_zeichen_kodiert` (der Vergleich des Inhalts bliebe grün: unquote ändert ein `#` nicht) |
| 1 | genau einmal | ein zweiter Link | `test_der_kopf_nennt_die_datei_des_portals`, `test_jede_seite_hat_das_symbol` |
| 1 | Bild erlaubt | `img-src 'self'` in `CSP_HTML` | `test_die_csp_des_erp_laesst_das_bild_zu` |

### Eingespielt am 10.12.2026 (01f5899c)

1.11.91 bis 1.11.95 eingespielt (Server-Schritte `server_schritte_11191_11195_01f5899c.txt`, Bericht `bericht_11191_11195_01f5899c.txt`, Bild
`tab_symbol_11194.png`, seitdem im Archiv der Berichte), ohne Befund (Betreiberangabe 10.12.2026): update.sh nur mit der erwarteten Meldung zu
nginx-kunde.conf; Prüfsummen gleich; ERP 1.11.95, Portal ok; `/s/symbol.svg` 200, image/svg+xml, ein Jahr, CSP des Portals; `rel=icon` im Portal 1,
data:-Symbol im ERP 1; der diff nur die drei Kommentarzeilen und die drei Kopfzeilen; `nginx -t` ok, Vergleich 13 Dateien, Rückgabe 0; das Portal kurz
angehalten: 502 mit vollem Satz, jede Zeile einmal, danach active. Im Browser: Tab-Symbol in ERP und Portal, kein `favicon.ico` 404 mehr, 25 MB in den
Dialogen, Speichern, PDF-Vorschau und „Start“ wie bisher. Bestätigt: Festlegungen 1.11.91-1/-2, 1.11.92-1 bis -3, 1.11.93-1, 1.11.94-1/-2, 1.11.95-1 und die
Abweichung (Referrer-Policy no-referrer an der Seite des Portals).

Antworten des Betriebs vom 10.12.2026 auf die Fragen des Berichts, wörtlich: „1. Die Portal-Seite bleibt bei no-referrer, wie das übrige Portal. 2. Kein
/favicon.ico im Portal; der 404 beim PDF im Tab ist unsichtbar für Kunden, kein weiterer öffentlicher Pfad. 3. Bitte jetzt http2 für app. als eigenen kleinen
Schritt vorbereiten (nur nginx-erp.conf, wie bei kunde. mit „http2 on“).“ -- Antwort 3 als 1.11.96.

### HTTP/2 für app. (seit 1.11.96)

Antwort 3 des Betriebs vom 10.12.2026: „Bitte jetzt http2 für app. als eigenen kleinen Schritt vorbereiten (nur nginx-erp.conf, wie bei kunde. mit „http2
on“).“

**Stand vor 1.11.96.** Der Block des ERP für 443 in `scripts/server/nginx-erp.conf` hatte kein HTTP/2 -- die Datei vom Server war so übernommen
(Festlegung 1.11.87-6: „kein http2 neu“). app. antwortete mit HTTP/1.1 (Server-Schritte zu 1.11.86 am 10.12.2026: „HTTP/1.1 200 OK“), kunde. seit 1.11.40
mit HTTP/2 (`http2 on;`, nginx-kunde.conf). Seit nginx 1.25.1 gilt die Anweisung `http2` je server{} (gewählt über den Namen beim TLS-Handshake), der
Parameter `http2` von `listen` ist veraltet und galt für jeden Block an derselben Adresse.

**Umsetzung 1.11.96.** Im Block für 443 direkt unter `listen 443 ssl; # managed by Certbot` die Zeile `http2 on;` mit Kommentar, im Kopf der Datei „und
„http2 on;““ unter dem, was von der Datei vom Server abweicht. Die Zeilen von certbot bleiben unverändert; „certbot renew“ fasst die Datei nicht an. Sonst
nichts: nur diese Datei, nur dieser Name (dachkonzepte.gmbh und web. bleiben, wie sie sind).

Was sich für das ERP damit ändert -- geprüft im Code, nicht nur angenommen:
- Zwischen nginx und dem ERP bleibt alles wie bisher (`proxy_pass` ohne `proxy_http_version` -- HTTP/1.0, die Vorgabe von nginx): die App sieht dieselben
  Anfragen, `Host` aus `$host`, dieselben `X-Forwarded-*`.
- Auf der Leitung zum Browser sind die Namen der Kopfzeilen klein (Regel von HTTP/2). Die Anmeldeschranke liest Kopfzeilen über Starlette
  (`request.headers.get(…)`, ohne Rücksicht auf Groß und Klein), der Baustein `_speichern.html` über `antwort.headers.get('X-DK-Anmeldung')` (ebenso). Die
  Kopfzeilen selbst und ihre Zahl setzt weiter nur das ERP (`tests/test_v874_schutzkoepfe.py`).
- Kein WebSocket und keine EventSource im ERP (nichts unter `app/templates`) -- nichts, was über HTTP/2 anders liefe.
- Hochladen: `client_max_body_size 25M` gilt für HTTP/2 wie für HTTP/1.1; über der Grenze geht ohnehin nichts hinaus (Baustein seit 1.11.90).
- Eine Verbindung teilen sich app. und kunde. nicht: jeder Name hat sein eigenes Zertifikat (Archiv „Zertifikate“), ein Browser nimmt eine Verbindung nur
  für Namen, die ihr Zertifikat nennt.

**Abweichungen.** Keine. Festlegung 1.11.87-6 gilt für das http2 nicht mehr (dort: „kein http2 neu“, weil die Datei vom Server keins hatte) -- auf
Anweisung des Betriebs, siehe Festlegung 1.11.96-1; „je server{} ein listen über IPv4“ bleibt.

**Festlegungen 1.11.96 (bestätigt am 10.12.2026)**

1. Der Block des ERP für 443 schaltet HTTP/2 mit eigener Anweisung ein (`http2 on;`), wie der des Portals -- kein „listen … http2“, der Block für 80 ohne;
   ein Test hält beide Dateien gleich.

**Tests und Prüfung 1.11.96.** Neu in `tests/test_v875_nginx_erp.py`: `test_http2_mit_eigener_anweisung_wie_das_portal` (je Block die Zeilen „http2“:
443 genau `http2 on;`, 80 keine; kein `listen … http2`; nginx-kunde.conf ebenso `http2 on;`). Unverändert grün: übrige `test_v875`, `test_v815`, `test_v819`
(der Vergleich meldet die geänderte Datei mit dem Befehl), `test_v878`, `test_v879` (lesen `client_max_body_size`). Angepasste Erwartungen: keine.
Klicktest `klicktest_zu_gross` (liest die Grenze aus der Datei). nginx selbst und HTTP/2 lassen sich lokal nicht prüfen (kein nginx, die Klicktests sprechen
direkt mit uvicorn) -- dafür die Server-Schritte: `nginx -t`, `%{http_version}` vorher 1.1 und nachher 2, die Kopfzeilen über HTTP/2 je genau einmal, der
Browser.

**Gegenproben 1.11.96.** Je eine Stelle ausgehebelt (Marker `GEGENPROBE`), die genannten Tests FAILED, danach byte-genau zurück (Prüfsumme) -- 6 von 6 wie
erwartet.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | http2 an | die Zeile auskommentiert (wie vor 1.11.96) | `test_http2_mit_eigener_anweisung_wie_das_portal` |
| 1 | kein „listen … http2“ | `listen 443 ssl http2;` statt der eigenen Anweisung | `test_http2_…`, `test_je_block_ein_listen_ueber_ipv4` |
| 1 | nicht im Block für 80 | `http2 on;` auch dort | `test_http2_…` |
| 1 | an, nicht aus | `http2 off;` | `test_http2_…` |
| 1 | genau einmal | zweimal im Block für 443 | `test_http2_…` |
| 1 | wie das Portal | in nginx-kunde.conf auskommentiert | `test_http2_…`, `test_v815::test_je_block_genau_ein_listen_ueber_ipv4` |

### Eingespielt am 10.12.2026 (ae47e808)

1.11.96 eingespielt (Server-Schritte `server_schritte_11196_95462837.txt`, Bericht `bericht_11196_95462837.txt`, seitdem im Archiv der Berichte), ohne
Befund (Betreiberangabe 10.12.2026): update.sh nur mit der erwarteten Meldung zu nginx-erp.conf; Prüfsumme gleich; der diff genau die zwei Stellen;
`nginx -t` ok ohne Warnung, Vergleich 13 Dateien, Rückgabe 0; app. mit HTTP/2 200, mit `--http1.1` weiter 1.1 200, die neun Kopfzeilen des Satzes über
HTTP/2 je einmal, kunde. mit HTTP/2 200. Im Browser: Protokoll h2 bei allen Anfragen an app., Speichern, PDF-Vorschau, „Start“, Hochladen und Löschen, /mobil
wie bisher. Bestätigt: Festlegung 1.11.96-1.

## Passwort der Datenbank wechseln (seit 1.11.98)

Aufgabe des Betriebs vom 11.12.2026: „Server: Datenbankpasswort ändern“ -- zuerst nur ein Befund (wo wird das Passwort gebraucht, peer oder Passwort, eigene
Rollen; Plan ohne Anzeige des Passworts, nie in Verlauf, Git, Bericht oder Chat; Neustart, Prüfungen, Rückweg), mit Nachtrag: „In /home/tobias liegen
.pgpass (14.09.), .psql_history und .bash_history. Nicht öffnen. … Prüfung nur ohne Passwortfeld (z. B. Rechte und Felder 1–4).“ Befund
`befund_db_passwort_2a540678.txt` (seitdem im Archiv der Berichte); keine Zugangsdaten geöffnet.

### Befund (am Stand 2a540678)

- **Rollen.** `erp` (ERP, Werkzeuge, Migrationen, Sicherung; kein Superuser, S0 vom 25.11.2026), `dkportal` (Portal, eigenes Passwort aus S3, nur in
  `/etc/dk-portal/portal.env`, nie angezeigt), `postgres` (nur `sudo -u postgres psql` am Socket, peer). Anmeldung per Passwort über TCP
  (`password_encryption = scram-sha-256`, PostgreSQL nur auf localhost); dkportal mit drei eigenen Zeilen vorn in pg_hba.
- **Wo das Passwort von erp gebraucht wird.** Aus `.env` (DATABASE_URL): erp.service (EnvironmentFile, Pool -- Neustart nötig), erp-portalpost (dauerhaft --
  Neustart nötig), erp-webanfragen (alle 5 min), erp-sicherung (stündlich :10), der Outlook-Abgleich (crontab, alle 15 min), update.sh und die Skripte von
  Hand (je Lauf, folgen von selbst). Aus `~/.pgpass`: backup.sh (`pg_dump -w -h localhost -U erp`, liest .env absichtlich nie) und psql als tobias. Nicht
  betroffen: erp-portal (eigene Rolle, sieht weder .env noch .pgpass), die Prüfungen ohne Datenbank, die lokale Entwicklung.
- **Was schwierig ist.** Ein ALTER ROLE mit Klartext landet bei einem Fehler im Protokoll („STATEMENT: …“) und steht in pg_stat_activity; zwischen ALTER
  ROLE und Neustart scheitern neue Verbindungen; jede Sicherung trägt `.env` (verschlüsselt) -- nach dem Wechsel tragen ältere das alte Passwort, wertlos.
- **Lokal geprüft** (Wegwerf-Cluster PostgreSQL 17.11, pg_hba scram-sha-256, erfundene Passwörter): Prüfwert angenommen, neues Passwort gilt (psycopg und
  .pgpass), altes abgelehnt, Rückweg über den gesicherten Prüfwert, ein Fehler im ALTER ROLE ohne Anweisung im Protokoll.

**Festlegungen DB-1 bis DB-9 (bestätigt am 11.12.2026)**

- DB-1 An PostgreSQL geht nur der SCRAM-Prüfwert (4096 Runden, am Server berechnet), nie der Klartext; dazu log_statement none, log_min_error_statement
  panic (seit 1.11.98 dazu log_min_duration_statement -1, Antwort zu F1).
- DB-2 Neues Passwort: 40 Zeichen 0–9a–f, entsteht am Server in einer Datei 600, wird nie angezeigt.
- DB-3 .pgpass bleibt und wird angepasst (nur die Zeilen mit Benutzer erp); geprüft nur über Rechte und Felder 1–4.
- DB-4 Arbeitsordner /home/tobias/dbpw (700), jede Datei 600, nicht unter backups/; die Kopien der alten .env und .pgpass bleiben bis nach der ersten
  gelungenen nächtlichen Sicherung, dann wird der Ordner gelöscht.
- DB-5 Rückweg über den alten Prüfwert aus pg_authid, nicht über das alte Passwort.
- DB-6 Gewechselt wird nur erp (Antwort zu F2: dkportal bleibt).
- DB-7 Der Wechsel ist eine Kette mit && (ALTER ROLE, mv .env, mv .pgpass, Neustart erp und erp-portalpost), Abbruch beim ersten Fehler.
- DB-8 Die Suche nach dem alten Passwort gibt nur Dateinamen aus und lässt .bash_history und .psql_history aus.
- DB-9 Das Hilfsskript kommt als scripts/server/db_passwort.py ins Repo, mit Tests, in einer eigenen Version.

**Antworten des Betriebs vom 11.12.2026 zu den Fragen.** F1: Skript mit Tests ins Repo („u. a.: gibt nie ein Passwort oder einen Prüfwert aus, sql/zurueck
brechen am Terminal ab, env/pgpass ändern nur die eine Zeile bzw. die erp-Zeilen, alle Abbruchfälle“); „sql und zurueck zusätzlich: SET
log_min_duration_statement = -1; Schritt 0 zeigt log_statement, log_min_error_statement und log_min_duration_statement“; „Schritt 4 um hh:22 statt hh:20
(Webanfragen alle 5 Minuten)“. F2: „dkportal bleibt, Teil B raus.“ F3: „zeigt Schritt 0 für postgres ein Passwort, ein eigener Schritt ALTER ROLE postgres
PASSWORD NULL (vorher prüfen, dass keine pg_hba-Zeile es für postgres braucht).“ F4: „.psql_history in Schritt 6 leeren, ohne sie zu öffnen (: > Datei).“
F5: „kein Werkzeug außerhalb des Servers. In Schritt 5 echte Anmeldung im Portal mit dem Testkunden „Rauchtest Portal“ (Code an meine Adresse).“

### Umsetzung 1.11.98

`scripts/server/db_passwort.py` -- nur Standardbibliothek (`python3 -I` am Server), nur `verbinden` braucht psycopg (aus der .venv, Import in der Funktion).
Befehle: `pruefen` (Felder ohne Passwort: Benutzer, Rechner, Port, Datenbank der DATABASE_URL; Felder 1–4 der .pgpass -- das Passwortfeld liest es nicht),
`neu` (40 Zeichen 0–9a–f), `alt` (das jetzige Passwort in drei Schreibweisen -- roh, wie in der Adresse, wie in .pgpass -- als Suchmuster für `grep -F -f`),
`env` (nur die Zeile DATABASE_URL, Anführung, `export` und Zeilenende bleiben, zurückgelesen vor dem Schreiben), `pgpass` (nur die Zeilen der Rolle, Feld 4
genau gleich), `sql` (die drei SET der Sitzung, dann ALTER ROLE mit dem Prüfwert), `zurueck` (dasselbe mit einem gesicherten Prüfwert aus pg_authid),
`verbinden` (neues Passwort verbindet nur lesend, nennt Benutzer, Datenbank, Adresse, Revision; mit der Datei des alten muss es scheitern).
Jede Datei entsteht mit O_EXCL und 600 unter umask 077, nie über eine vorhandene. Rückgabe 0 fertig, 1 Abbruch („Abbruch:“ oder „!!!“), 2 unerwarteter
Fehler. Keine Ausgabe nach stderr, kein Protokoll.

Die Sitzung des ALTER ROLE (`SITZUNG`): `SET log_statement = 'none'`, `SET log_min_error_statement = 'panic'`, `SET log_min_duration_statement = -1`. Lokal
gemessen gegen einen Wegwerf-Cluster mit `log_statement=all` und `log_min_duration_statement=0` am Server: mit den drei Zeilen kein ALTER ROLE und kein
Prüfwert im Protokoll; ohne die dritte steht die Anweisung samt Prüfwert über die Dauer im Protokoll („duration: … statement: ALTER ROLE …“) -- die Zeile
ist nötig, sobald am Server eine Dauer gesetzt ist.

Die Server-Schritte stehen im Bericht `server_schritte_db_passwort_<commit>.txt` (nach dem Einspielen im Archiv der Berichte): 0 nur lesend (dazu die vier
Einstellungen des Protokolls, Festlegung 1.11.98-8), 1 Ordner und Sicherung, 2 neue Dateien, 3 Suche nach dem alten Passwort (nur Namen), 4 Wechsel um hh:22,
5 Prüfungen samt Anmeldung im ERP und im Portal mit „Rauchtest Portal“, 6 postgres ohne Passwort (nur wenn Schritt 0 eins zeigt), 7 Aufräumen samt
`: > /home/tobias/.psql_history`, R Rückwege.

### Abweichungen

- Schritt 0 zeigt neben den drei verlangten Einstellungen auch `shared_preload_libraries` (Festlegung 1.11.98-8): eine Erweiterung wie pgaudit
  (Protokoll) oder pg_stat_statements (Text der Anweisung; ob der Prüfwert darin ersetzt wird, ist nicht geprüft) hielte die Anweisung
  fest, unabhängig von den drei SET.
- Schritt 4 bleibt um hh:22, dazu vorher ein Blick auf den nächsten Lauf von erp-webanfragen (Festlegung 1.11.98-9): der Timer läuft mit
  `OnUnitActiveSec=5min`, nicht zur vollen Minute -- hh:22 allein schließt einen Lauf im Wechsel nicht aus.
- Die Prüfung vor `ALTER ROLE postgres PASSWORD NULL` (F3) prüft mehr als pg_hba (Festlegung 1.11.98-7): auch Verbindungen von postgres über TCP, Zeilen
  der .pgpass und Dateien, die sich als postgres über TCP anmelden.

**Festlegungen 1.11.98 (bestätigt am 11.12.2026)**

1. Rückgabe 0 = fertig, 1 = Abbruch, 2 = unerwarteter Fehler; bei einem unerwarteten Fehler nur seine Art, nie die Meldung (sie könnte Teile einer Datei
   enthalten); bei einem Fehler des Dateisystems Grund und Dateiname.
2. `sql` und `zurueck` prüfen das Terminal, bevor sie eine Datei lesen -- nicht erst vor der Ausgabe.
3. `env` bricht ab, wenn DATABASE_URL kein Passwort trägt (der Entwurf hätte eins hineingeschrieben; dann nutzt das ERP die .pgpass -- anderer Plan).
4. Ein nicht kodiertes „@“ im Passwort der DATABASE_URL ist ein Abbruch („keine Adresse“), keine Zerlegung mit einem Teil des Passworts im Rechner.
5. Die Datei für `zurueck` hat genau eine Zeile mit einem Prüfwert (SCRAM-SHA-256 oder md5), sonst Abbruch ohne ihren Inhalt.
6. `verbinden`: scheitert das neue Passwort, „!!! neues Passwort: keine Verbindung“ mit Art, SQLSTATE und der ersten Zeile der Meldung des Treibers, jedes
   bekannte Passwort darin durch *** ersetzt, höchstens 200 Zeichen; Rückgabe 1.
7. Vor `ALTER ROLE postgres PASSWORD NULL` (nur wenn Schritt 0 für postgres „scram“ oder „md5“ zeigt): die erste Zeile in pg_hba für den Socket, die postgres
   trifft, ist „peer“; keine Zeile nennt postgres ausdrücklich mit Passwort; keine Verbindung von postgres über TCP; keine Zeile der .pgpass mit postgres;
   keine Datei unter cron, systemd, /usr/local und keine Skripte in /home/tobias melden sich als postgres über TCP an -- sonst nicht ausführen und fragen.
   Rückweg über den gesicherten Prüfwert (`zurueck postgres …`).
8. Schritt 0 zeigt die vier Einstellungen log_statement, log_min_error_statement, log_min_duration_statement und shared_preload_libraries; die drei des
   Protokolls nur zur Kenntnis (die Sitzung setzt sie selbst), steht in shared_preload_libraries etwas (pgaudit, pg_stat_statements …), wird vor Schritt 4
   gefragt.
9. Schritt 4 beginnt um hh:22, und nur wenn der nächste Lauf von erp-webanfragen mehr als eine Minute entfernt ist (`systemctl list-timers`); sonst nach dem
   Lauf.
10. Die Anmeldung im Portal in Schritt 5 über „Link senden“ in der Kundenakte von „Rauchtest Portal“ an die Adresse des Betriebs, dann „Code senden“ und
   „Anmelden“ -- der Code kommt vom Postboten (Rolle erp, nach dem Neustart), die Seite vom Portal (Rolle dkportal). Der bisherige Link des Testkunden gilt
   danach nicht mehr.
11. `.psql_history` wird in Schritt 7 (Aufräumen, gleich nach den Prüfungen) mit `: > /home/tobias/.psql_history` geleert, ohne sie zu öffnen; geprüft nur
   Größe und Rechte. `.bash_history` bleibt.

**Tests und Prüfung 1.11.98.** Neu: `tests/test_v883_db_passwort.py` (65 Tests): keine Ausgabe -- auch kein Abbruch, kein unerwarteter Fehler -- mit einem
Passwort in drei Schreibweisen, einem fremden Passwort oder Teilen eines Prüfwerts; `sql` und `zurueck` am Terminal (auch mit fehlender Datei) nur der
Abbruch; `env` je LF und CRLF, mit doppelter, einfacher und ohne Anführung, mit und ohne export genau die eine Zeile; `pgpass` je LF und CRLF genau die zwei
Zeilen von erp, nicht „erp2“ und nicht die Zeile von dkportal; 25 Abbruchfälle mit Rückgabe 1 und unverändertem Ordner; falscher Aufruf nennt die Anleitung;
der Prüfwert nach den Testwerten von RFC 7677; die drei SET vor dem ALTER ROLE; O_EXCL, 600, umask 077; `verbinden` mit einer Attrappe von psycopg (gilt,
altes gilt noch, anders abgelehnt, Meldung mit Passwort maskiert, ohne Datei des alten); der ganze Ablauf als Kindprozess mit `python -I` aus einem anderen
Ordner; nur Standardbibliothek beim Laden (auch in try/if). Angepasste Erwartungen: keine. Lokal gegen einen Wegwerf-Cluster (PostgreSQL 17.11,
`log_statement=all`, `log_min_duration_statement=0`) der Ablauf der Server-Schritte mit dem Skript aus dem Repo: Schritt 1 bis 5 und R1, im Protokoll kein
ALTER ROLE, kein Prüfwert, kein Passwort, zwei Ablehnungen von erp (je eine aus `verbinden`), der Fehlerfall nur als „ERROR: role … does not exist“. Nicht
lokal: PostgreSQL 18.6, sudo, peer, systemd, die Pfade am Server -- dafür die Erwartungen der Schritte.

**Gegenproben 1.11.98.** Je eine Stelle in `scripts/server/db_passwort.py` ausgehebelt, `test_v883` mit FAILED (kein ERROR), danach byte-genau zurück
(Prüfsumme) -- 20 von 20 wie erwartet. Die erste Runde fand eine Lücke im Test: ein `import psycopg` in einem try auf Modulebene sah er nicht (nur
`baum.body`); seitdem jeder Import außerhalb von Funktionen und Klassen. Dazu die Dauer im Wegwerf-Cluster (oben). Festlegungen 7 bis 11 sind Server-Schritte
ohne Code -- keine Gegenprobe möglich, geprüft beim Einspielen über die Erwartungen der Schritte.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| DB-1/F1 | nie ein Passwort | `pgpass` nennt das neue Passwort in der Ausgabe | `test_pgpass_…` (beide), `test_kindprozess_…` |
| DB-3 | nur Felder 1–4 | `pruefen` zeigt das Passwortfeld der .pgpass | `test_pruefen_nennt_felder_ohne_passwort`, `test_kindprozess_…` |
| F1 | Terminal (sql) | Prüfung in `sql` entfernt | `test_am_terminal_abbruch[sql-…]` (beide) |
| F1 | Terminal (zurueck) | Prüfung in `zurueck` entfernt | `test_am_terminal_abbruch[zurueck-…]` (beide) |
| 2 | vor dem Lesen | `sql` liest die Datei vor der Prüfung | `test_am_terminal_abbruch[sql-gibt-es-nicht]` |
| F1 | eine Zeile | Zeilenende der Zeile immer LF | `test_env_…` (4 × CRLF) |
| F1 | eine Zeile | Anführung fällt weg | `test_env_…` (4 mit Anführung) |
| DB-3 | nur die Rolle | Feld 4 als Teilstring verglichen | `test_pgpass_…` (beide) |
| F1 | Abbruch | fremder Benutzer durchgelassen | `test_abbruch[env falscher Benutzer]` |
| F1 | Abbruch | O_TRUNC statt O_EXCL | `test_abbruch[… Ziel vorhanden]` (4), `test_dateien_…`, `test_kindprozess_…` |
| F1 | Abbruch | Doppelpunkt/Backslash für .pgpass erlaubt | `test_abbruch[pgpass Passwort mit …]` (beide) |
| F1 | Abbruch | Rolle ungeprüft | `test_abbruch[sql Rolle ungültig]`, `[zurueck Rolle ungültig]` |
| DB-1 | Dauer | ohne `log_min_duration_statement` | `test_sql_prueft_wert_statt_passwort`, `test_zurueck_…` |
| DB-1 | Prüfwert | „Client Key“ und „Server Key“ vertauscht | `test_pruefwert_nach_rfc_7677` |
| 1 | nur die Art | Meldung statt Art | `test_unerwarteter_fehler_nur_die_art` |
| DB-9 | Standardbibliothek | `import psycopg` in try auf Modulebene | `test_nur_standardbibliothek_auf_modulebene` |
| 6 | maskiert | Meldung ohne Maskieren | `test_verbinden_neues_scheitert_maskiert` |
| F1 | altes gilt noch | ohne Abbruch | `test_verbinden_altes_gilt_noch` |
| DB-2/DB-4 | 600 | 0o644 | `test_dateien_exklusiv_und_600` |
| DB-4 | umask | ohne `os.umask(0o077)` | `test_dateien_exklusiv_und_600` |

### Eingespielt am 11.12.2026 (c0610b2d)

1.11.98 eingespielt, der Server von ae47e808 auf c0610b2d (Server-Schritte `server_schritte_db_passwort_c0610b2d.txt`, Bericht `bericht_11198_c0610b2d.txt`,
seitdem im Archiv der Berichte). Schritte 0 bis 5 und der erste Teil von 7 ohne Befund; Schritt 6 entfiel -- Schritt 0 zeigte für postgres kein Passwort
(Betreiberangabe 11.12.2026). Wechsel um 13:23 Berliner Zeit: das neue Passwort gilt, das alte wird abgelehnt; Ablehnungen von erp im Protokoll von 0 auf 2,
nur die beiden aus `verbinden`. ERP, Postbote und die Anmeldung im Portal mit „Rauchtest Portal“ ok; `backup.sh` mit Stempel 20261211-122331, Rückgabe 0; nach
20 Minuten erp-webanfragen und erp-sicherung je `Result=success`, im Outlook-Abgleich 0 Fehler der Anmeldung. `.psql_history` geleert. Bestätigt: Festlegungen
1.11.98-1 bis -11.

**Offen:** `/home/tobias/dbpw` am 14.12.2026 nach der nächtlichen Sicherung löschen (Schritt 7, zweiter Teil).

**Nebenbefund beim Einspielen.** In der interaktiven Bash wertet die Shell „!“ in doppelten Anführungszeichen als Verlaufsausdruck aus: aus
`echo "!!! Wechsel abgebrochen -- Rückweg R1"` in Schritt 4 wurde „sudo -v! Wechsel abgebrochen“ -- „!!“ ist der vorige Befehl, dort `sudo -v` (ebenso stand
es im Rückweg R1, der nicht gebraucht wurde). Betroffen war nur der Text der Meldung für den Fehlerfall; der Wechsel lief laut Betrieb ohne Befund. Seitdem
Vorgabe des Betriebs für jeden Server-Schritt: ein Text mit „!“ in einfachen Anführungszeichen
(CLAUDE.md, „Der Weg einer Änderung auf den Server“). Im Repo betrifft es nichts: Skripte laufen ohne Verlauf, `db_passwort.py` und `pruefe_einheiten.py` geben
„!!!“ nur aus.
