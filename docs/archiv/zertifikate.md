# Zertifikate -- Ablauf prüfen, Hinweis auf „Start“, Mail an die Admins

Archiv zur Prüfung der TLS-Zertifikate (seit 1.11.84). Vor einer Änderung an `scripts/server/dk_zertifikate_pruefen.py`, seinen Einheiten oder
`app/zertifikate.py` lesen (Regel 14).

## Auftrag (09.12.2026)

Der Server soll täglich prüfen, wann die Zertifikate von app., kunde., dachkonzepte.gmbh/www und web. ablaufen; Hinweis auf „Start“ für Admins (wie
„NAS-Sicherung“), dazu ob certbot.timer aktiv ist. Anlass: die Ausfallüberwachung (UptimeRobot) prüft Zertifikate im Gratis-Tarif nicht. Zuerst nur Befund
und kurzer Bauplan in den Chat (wie werden sie erneuert, was darf der Prüfer lesen, keine Rechte auf private Schlüssel), gebaut nach der Antwort.

## Befund und Bauplan (09.12.2026, im Chat vorgelegt)

Im Repo beschrieben war nur das Zertifikat von kunde. (`certbot certonly --nginx`, ECDSA, Server-Schritte P1, S7 vom 25.11.2026). Vorschlag: ein Prüfer, der
keine Datei unter /etc/letsencrypt liest, sondern das Zertifikat, das nginx tatsächlich ausliefert -- je Name ein TLS-Handshake an 127.0.0.1:443 mit SNI;
so fällt auch „erneuert, aber nginx nicht neu geladen“ auf (das ausgelieferte altert weiter). Dazu `systemctl` für certbot.timer und certbot.service (ohne
Rechte lesbar). Eigene Einheit ohne Rechte auf /etc/letsencrypt, Status in einer Datei, die das ERP wie `app/sicherung.py` liest; Hinweis auf „Start“, Mail
über erp-sicherung.timer. Offene Fragen: Grenze fest 21 Tage oder ein Viertel der Laufzeit (Let's Encrypt verkürzt die Laufzeit, siehe unten), Mail ja/nein,
gescheiterter certbot-Lauf als eigener Grund, alle vier Namen über dieses nginx, nur lesende Befehle für den Befund am Server.

## Antworten des Betriebs (09.12.2026)

- a) Grenze: ein Viertel der Laufzeit.
- b) Mail an die Admins wie bei der NAS-Sicherung.
- c) certbot gescheitert als Grund -- aber erst, wenn certbot an zwei Prüftagen in Folge gescheitert ist (eine kurze Störung bei Let's Encrypt soll keine
  Mail auslösen).
- d) Alle vier über dieses nginx (server_name: app., dachkonzepte.gmbh mit www, kunde., web.).
- e) Befund am Server: vier einzelne Zertifikate, alle ECDSA -- app. bis 10.02.2027, dachkonzepte.gmbh mit www bis 20.01.2027, kunde. bis 23.02.2027, web. bis
  19.01.2027. In allen vier Erneuerungsdateien `authenticator = nginx` und `installer = nginx`; `renewal-hooks/deploy` leer; certbot 4.0.0; certbot.timer
  enabled und active.
- Wunsch: web. und dachkonzepte.gmbh werden um den 20.12. erstmals erneuert -- wenn möglich vorher einspielen, dann ist das die erste echte Probe.

## Wie erneuert wird (certbot 4.0.0) und ob das zu 64 und 45 Tagen passt

- **certbot 4.0.0 erneuert nicht mehr fest 30 Tage vor Ablauf**, sondern sobald weniger als ein Drittel der Laufzeit bleibt (bei unter 10 Tagen Laufzeit die
  Hälfte). Changelog 4.0.0: „Certificates now renew with 1/3rd of lifetime left (or 1/2 of lifetime left, if the lifetime is shorter than 10 days). This is a
  change from a hardcoded renewal at 30 days before expiration.“ Doku: „As of Certbot 4.0.0, a certificate is considered ready for renewal when less than
  1/3rd of its lifetime remains.“ Ein gesetztes `renew_before_expiry` in der Erneuerungsdatei überstimmt das („The config field renew_before_expiry still
  overrides this default“) -- certbot legt die Zeile auskommentiert an; ob sie am Server gesetzt ist, zeigt ein nur lesender Befehl der Server-Schritte.
- **ARI (ACME Renewal Information) kann certbot erst ab 4.1.0** („ACME Renewal Info (ARI) support“, Changelog 4.1.0; verbessert in 5.0). 4.0.0 folgt also
  keinem Hinweis von Let's Encrypt auf eine frühere Erneuerung (etwa vor einem Massenwiderruf). Neuere Fassungen kommen nur über die Pakete von Ubuntu oder
  einen anderen Weg der Installation -- eine Entscheidung des Betriebs, nicht Teil dieser Runde.
- **Laufzeiten bei Let's Encrypt**: heute 90 Tage; ab 10.02.2027 64 Tage (Standardprofil), ab 16.02.2028 45 Tage. Empfehlung von Let's Encrypt: bei etwa ⅔
  der Laufzeit erneuern oder ARI nutzen; fest „x Tage vor Ablauf“ soll auf ⅔ umgestellt werden.
- **Passt certbot 4.0.0 dazu?** Ja: ein Drittel Restlaufzeit heißt Erneuerung bei ⅔ -- 90 Tage: 30 Tage vor Ablauf, 64 Tage: 21,3 Tage vor Ablauf, 45 Tage:
  15 Tage vor Ablauf. (Fest 30 Tage hätte bei 45 Tagen schon nach 15 Tagen erneuert.)
- **Abstand zum Hinweis im ERP** (ein Viertel der Laufzeit, Antwort a): 90 Tage -> Hinweis unter 22,5 Tagen, 7,5 Tage nach dem ersten Versuch von certbot;
  64 -> unter 16 Tagen, 5,3 Tage danach; 45 -> unter 11,25 Tagen, 3,75 Tage danach. certbot.timer läuft laut Paket zweimal am Tag -- das sind etwa 15, 10
  bzw. 7 Versuche, bevor der Hinweis kommt; scheitert certbot, meldet das ERP es nach zwei Prüftagen in Folge schon vorher (Antwort c).
- **Neu laden von nginx**: mit `installer = nginx` lädt `certbot renew` nach einer gelungenen Erneuerung nginx selbst neu (Quelltext von certbot,
  `renew_cert()`: nach der Erneuerung `installer.restart()`) -- am Server nicht belegt; die erste echte Probe um den 20.12. zeigt es: der Prüfer sieht dann
  das neue Zertifikat mit neuem Fingerabdruck. Lüde nginx nicht neu, altert das ausgelieferte weiter und der Hinweis kommt unter einem Viertel.
- **Erste echte Erneuerung**: web. läuft am 19.01.2027 ab, dachkonzepte.gmbh mit www am 20.01.2027 -- ein Drittel von 90 Tagen vorher ist der 20. bzw.
  21.12.2026; danach app. (~11.01.2027) und kunde. (~24.01.2027), alle noch mit 90 Tagen. Die ersten Zertifikate mit 64 Tagen kommen mit der Erneuerung ab
  Mitte Februar 2027.

Quellen: https://community.letsencrypt.org/t/certbot-4-0-0-released/236108, https://community.letsencrypt.org/t/certbot-4-1-0-release/238369,
https://eff-certbot.readthedocs.io/en/stable/using.html, https://letsencrypt.org/2026/10/07/64-day-certs.html,
https://letsencrypt.org/2025/12/02/from-90-to-45.html (gelesen am 09.12.2026).

## Umsetzung 1.11.84 -- der Prüfer auf dem Server

`scripts/server/dk_zertifikate_pruefen.py` (installiert als `/usr/local/lib/dk-zertifikate/dk_zertifikate_pruefen.py`, root:root 755) mit
`dk-zertifikate-pruefen.service` und `.timer` (täglich 05:20 UTC, Persistent):

- je Name aus `NAMEN` (app.dachkonzepte.gmbh, dachkonzepte.gmbh, www.dachkonzepte.gmbh, kunde.dachkonzepte.gmbh, web.dachkonzepte.gmbh) ein TLS-Handshake an
  127.0.0.1:443 mit dem Namen als SNI und `ssl.create_default_context()` -- Prüfung gegen die Zertifikate des Systems und den Namen, seit Python 3.13 streng
  (VERIFY_X509_STRICT; Let's Encrypt erfüllt das, am 09.12. gegen letsencrypt.org geprobt). Gilt es nicht, steht die Art (`FEHLER`: verbindung, handshake,
  zertifikat, abgelaufen, noch-nicht-gueltig, name, kette, pruefung) und der Code von OpenSSL dabei; ein zweiter Handshake ohne Prüfung liest dann nur
  Daten und Fingerabdruck;
- Beginn und Ende der Gültigkeit aus den DER-Bytes (eigener kleiner Leser für Certificate -> TBSCertificate -> Validity, UTCTime und GeneralizedTime; jede
  andere Form ist ein ValueError und heißt „zertifikat“), Fingerabdruck SHA-256 über die DER-Bytes -- daran erkennt das ERP, welche Namen sich ein
  Zertifikat teilen;
- certbot: `systemctl show --timestamp=unix` mit UnitFileState und ActiveState von certbot.timer, Result und ExecMainExitTimestamp von certbot.service --
  ohne Rechte lesbar. War der letzte Lauf nicht „success“, zählt der Prüftag (UTC-Datum) einmal; ein gelungener Lauf setzt zurück; der Zähler steht in der
  eigenen Statusdatei vom Vortag. Ist systemctl nicht lesbar, steht „systemctl“ da und der Zähler bleibt;
- schreibt `/var/lib/dk-zertifikate/status.json` (Fassung 1, 0644, atomar) und je Name eine Zeile auf stdout (Journal, Lauf von Hand) -- ohne Bewertung;
  Rückgabe 0, wenn der Status geschrieben ist, sonst 1.

Die Einheit läuft als Systembenutzer `dkzert` (ohne Anmeldung, ohne weitere Gruppen): `InaccessiblePaths=-/etc/letsencrypt`, `ProtectSystem=strict`,
`ProtectHome=true`, `PrivateTmp`, `PrivateDevices`, `NoNewPrivileges`, `CapabilityBoundingSet=` (leer), `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6`,
`IPAddressDeny=any` mit `IPAddressAllow=localhost`, `StateDirectory=dk-zertifikate` (0755), `UMask=0027`. `scripts/pruefe_einheiten.py` vergleicht den
Prüfer an seinem Ort (DATEIEN) und die beiden Einheiten.

### Abweichungen

- Bauplan: „DynamicUser“. Gebaut: ein fester Systembenutzer `dkzert`. Grund: mit DynamicUser legt systemd den StateDirectory unter `/var/lib/private/` an
  (0700, nur root kommt hinein) -- das ERP (tobias) könnte den Status nicht lesen. Ein fester Benutzer ohne Anmeldung und ohne Gruppen hat auf
  /etc/letsencrypt ebenso kein Recht (live und archive 0700 root), dazu die Sperre in der Einheit. Bestätigt am 10.12.2026.

### Festlegungen 1.11.84 (bestätigt am 10.12.2026)

1. Geprüft wird, was nginx ausliefert: je Name ein TLS-Handshake an 127.0.0.1:443 mit SNI -- keine Datei unter /etc/letsencrypt.
2. Die fünf Namen stehen fest im Prüfer (app., dachkonzepte.gmbh, www., kunde., web.); ein neuer Name ist eine neue Version.
3. „Gilt“ heißt: wie ein Browser gegen die Zertifikate des Systems und den Namen (Python streng); die Art des Fehlers aus dem Code von OpenSSL (9, 10, 62,
   2/18–21), jeder andere Code „pruefung“ mit Code.
4. Auch für ein Zertifikat, das nicht gilt, stehen Daten und Fingerabdruck im Status (zweiter Handshake ohne Prüfung, nur zum Lesen).
5. Die Gültigkeit liest ein eigener Leser aus den DER-Bytes (UTCTime 1950–2049, GeneralizedTime, mit und ohne Fassungsfeld); jede andere Form heißt
   „zertifikat“.
6. certbot über `systemctl show --timestamp=unix` (certbot.timer: aktiviert, Zustand; certbot.service: Ergebnis, Ende des letzten Laufs); nicht lesbar heißt
   „systemctl“, der Zähler bleibt.
7. „Gescheitert“ zählt je Prüftag (UTC-Datum) einmal, wenn der letzte Lauf nicht „success“ war; ein gelungener Lauf setzt zurück; der Zähler steht in der
   eigenen Statusdatei. Ob es an zwei Tagen derselbe Lauf war, prüft er nicht -- dann liefe certbot.timer nicht, das ist ein eigener Grund.
8. Status `/var/lib/dk-zertifikate/status.json` (Fassung 1, genau diese Schlüssel, 0644, atomar); Rückgabe 0, wenn geschrieben (auch mit Befund), sonst 1;
   bewertet wird im ERP.
9. Die Einheit läuft als Systembenutzer `dkzert` ohne Anmeldung und Gruppen (kein DynamicUser), StateDirectory 0755, UMask 0027,
   `InaccessiblePaths=-/etc/letsencrypt`, ProtectSystem=strict, ProtectHome, keine Capabilities, Netz nur zu localhost.
10. Der Timer läuft täglich um 05:20 UTC, Persistent.
11. `pruefe_einheiten.py` vergleicht den Prüfer an seinem Ort (`/usr/local/lib/dk-zertifikate/`, root:root 755), die Einheiten wie jede andere.
12. Je Name eine Zeile und eine für certbot auf stdout (Journal, Lauf von Hand) -- ohne Bewertung.

### Tests und Prüfung 1.11.84

`tests/test_v872_zertifikate_pruefer.py` (41 Tests): ein TLS-Server des Tests auf 127.0.0.1 mit SNI und Zertifikaten einer Test-CA (Namen unter
example.test, erfunden; mit den Erweiterungen, die Python streng verlangt, wie echte) -- gilt, zwei Namen ein Zertifikat, RSA, abgelaufen (Code 10), noch
nicht gültig (9), falscher Name (62), unbekannter Aussteller (20), niemand lauscht, kein TLS; der Leser der DER-Bytes (UTCTime/GeneralizedTime, ohne
Fassungsfeld, falsche Zeiten, jeder Anfang und 2000 zufällig veränderte Fassungen eines echten Zertifikats: nur ValueError); certbot über ein nachgebautes
systemctl (Befehl, gescheitert, ohne Lauf, unbekannte Werte, nicht lesbar); der Zähler je Prüftag; Status mit genau diesen Schlüsseln, nichts liegen
geblieben, Zusammenfassung; Aufbau des Skripts (nur Standardbibliothek, keine Shell, geöffnet nur die eigene Statusdatei, „letsencrypt“ nur in Erklärungen);
die Einheit ohne Rechte auf Schlüssel; der Timer; der Eintrag in pruefe_einheiten. Den echten Server prüfen die Server-Schritte.

Angepasste Erwartungen:
- `tests/test_v819_einheiten_vergleichen.py` EINHEITEN: alt 8 Einheiten, neu 10 (dazu dk-zertifikate-pruefen.service und .timer).
- `tests/test_v819_einheiten_vergleichen.py` DATEIEN und `test_die_dateien_des_repos`: alt 8 Dateien, neu 9 (dazu dk_zertifikate_pruefen.py ->
  /usr/local/lib/dk-zertifikate/dk_zertifikate_pruefen.py).
- `tests/test_v864_rechte_erp_data.py::test_jede_einheit_mit_benutzer_hat_eine_umask_ohne_rechte_fuer_andere`: alt 4 Einheiten mit Benutzer, neu 5 (dazu
  dk-zertifikate-pruefen.service mit UMask 0027).

### Gegenproben 1.11.84

Je Festlegung eine Änderung mit dem Marker GEGENPROBE an Prüfer, Einheit, Timer oder pruefe_einheiten.py (nichts unter app/), danach byte-genau zurück
(SHA-256 verglichen). 21 von 21 rot wie erwartet (FAILED, kein ERROR):

| Nr. | Festlegung | Änderung | rot |
|---|---|---|---|
| 1 | 1 | Konstante „/etc/letsencrypt/live“ im Prüfer | test_skript_aufbau |
| 2 | 2 | www fehlt in NAMEN | test_skript_aufbau |
| 3a | 3 | erster Handshake ohne Prüfung | test_gilt_nicht_mit_daten (4) |
| 3b | 3 | Code 62 als „kette“ | test_gilt_nicht_mit_daten[name] |
| 4 | 4 | kein zweiter Handshake | test_gilt_nicht_mit_daten (4) |
| 5a | 5 | UTCTime immer ab 2000 | test_utctime_und_generalizedtime |
| 5b | 5 | Fassungsfeld nicht übersprungen | test_gilt, test_ohne_versionsfeld |
| 5c | 5 | Längenprüfung fehlt (IndexError) | test_kaputte_bytes_nur_valueerror |
| 6a | 6 | ohne --timestamp=unix | test_certbot_lesen |
| 6b | 6 | unlesbar setzt den Zähler zurück | test_zaehler_ueber_mehrere_laeufe |
| 7a | 7 | jeder Lauf zählt | test_gescheitert_zaehlt_je_pruefungstag, test_zaehler_ueber_mehrere_laeufe |
| 7b | 7 | Erfolg setzt nicht zurück | test_gescheitert_zaehlt_je_pruefungstag |
| 8a | 8 | weiterer Schlüssel im Status | test_status_genau_diese_schluessel |
| 8b | 8 | Datei .neu bleibt liegen | test_status_genau_diese_schluessel |
| 9a | 9 | ohne InaccessiblePaths | test_einheit_ohne_rechte_auf_schluessel |
| 9b | 9 | DynamicUser statt dkzert | test_einheit_ohne_rechte_auf_schluessel |
| 9c | 9 | ohne IPAddressDeny | test_einheit_ohne_rechte_auf_schluessel |
| 9d | 9 | StateDirectoryMode 0750 | test_einheit_ohne_rechte_auf_schluessel |
| 10 | 10 | stündlich statt täglich | test_timer_taeglich |
| 11 | 11 | nicht in DATEIEN | test_in_pruefe_einheiten, test_v819::test_die_dateien_des_repos |
| 12 | 12 | keine Zusammenfassung | test_status_genau_diese_schluessel |

Ohne Gegenprobe hier: die Rechte 0644 der Statusdatei (nur unter Linux messbar, der Test prüft sie dort; unter Windows übersprungen) -- am Server in den
Server-Schritten mit `ls -l`.

## Umsetzung 1.11.85 -- Hinweis auf „Start“ und Mail an die Admins

`app/zertifikate.py` liest den Status des Prüfers (Ordner `DK_ZERTIFIKATE_STATUS`, im Betrieb ohne Angabe `/var/lib/dk-zertifikate`, in Entwicklung und
Test ohne Angabe aus) ohne Datenbank und bewertet ihn -- dasselbe Muster wie die NAS-Sicherung (`app/sicherung.py`): `gruende()` aus der Datei,
`gruende_mit_mail()` für „Start“ (dazu fehlende Adresse und eine gescheiterte letzte Mail), `melden()` für die Mail.

Gründe (je ein Satz, ohne Pfade des Servers):

- `ablauf-<Name>`: weniger als ein Viertel der Laufzeit übrig (Laufzeit = Ende − Beginn des ausgelieferten Zertifikats, nicht fest 90 Tage): bei 90 Tagen
  unter 22,5, bei 64 unter 16, bei 45 unter 11,25 Tagen -- 7,5 / 5,3 / 3,75 Tage nach dem ersten Versuch von certbot (ein Drittel).
- `abgelaufen-<Name>`: Ende erreicht oder Fehler „abgelaufen“ des Prüfers.
- `ungueltig-<Name>`: der Prüfer meldet einen Fehler (Name, Kette, noch nicht gültig, anderer Code; keine Verbindung, kein Handshake, nicht lesbar).
- `certbot-timer`: certbot.timer nicht „enabled“ oder nicht „active“; `certbot-gescheitert`: an zwei Prüftagen in Folge (Antwort c); `certbot-unlesbar`:
  systemctl war bei der Prüfung nicht lesbar.
- `pruefung-alt`: die Prüfung ist über 26 Stunden alt; `status`: der Status fehlt oder hat nicht die erwartete Form.
- nur auf „Start“: `mail-adresse` (kein aktives Admin-Konto mit E-Mail auf der Mitarbeiterkarte), `mail-gescheitert` (die letzte Mail der Art
  „zertifikate“ ist gescheitert).

Namen, die sich ein Zertifikat teilen (gleicher Fingerabdruck und Fehler: dachkonzepte.gmbh und www), stehen in einem Grund; Namen ohne gelesenes Zertifikat
je Fehler ebenso -- steht nginx, kommt eine Mail statt fünf. Der Grund heißt nach dem ersten Namen (höchstens 40 Zeichen, der Schlüssel der Mail passt so
in `dispatch_key`).

`GET /api/betrieb/zertifikate` (nur Admin) liefert `eingerichtet` und die Gründe; „Start“ zeigt sie dem Admin als eigenen Hinweis „Zertifikate“ unter dem
der NAS-Sicherung, je Grund eine Zeile über textContent -- andere Rollen fragen nicht. `scripts/sicherung_melden.py` (erp-sicherung.timer, stündlich zur
zehnten Minute) meldet nach der Sicherung auch die Zertifikate: je Grund aus der Datei höchstens eine Mail am Tag, Schlüssel „zertifikate:<Grund>:<Tag>“
(Berlin), Betreff „ERP: Warnung zu den Zertifikaten“, Versandart „zertifikate“ ohne Firmenangaben und im Versandprotokoll nur für den Admin
(`INTERNE_MAILS`); Rückgabe 1, wenn eine Mail von Sicherung oder Zertifikaten scheitert. Den Ablauf je Grund und Tag (Adressen, Schlüssel, „heute schon“,
Zähler) teilen sich beide über `app/sicherung.py::warnungen_mailen()` (bis 1.11.84 in `sicherung.melden()`); die Mail selbst sendet jedes Modul mit fester
Versandart im Aufruf von `dispatch_email()` (`_senden()` in `app/sicherung.py` und `app/zertifikate.py`) -- eine Versandart aus einer Variablen lassen die
Wächter `tests/test_v355_aufgaben_mail_ohne_inhalt.py` (könnte eine Aufgaben-Mail sein) und `tests/test_v371_kopien_an_personen.py` (könnte ein Dokument mit
„Kopie an:“ sein) nicht zu, und ihre Ausnahmelisten bleiben, wie sie sind. `erp-sicherung.service` bekommt nur Kommentar und Beschreibung neu -- auf dem
Server einmal neu installieren (`pruefe_einheiten.py` meldet die Abweichung).

Lesen kann das ERP den Status: der Ordner gehört `dkzert` mit 0755, die Datei 0644; `erp.service` und `erp-sicherung.service` laufen als tobias,
`ProtectSystem=full` lässt /var/lib lesbar.

### Abweichungen

keine

### Festlegungen 1.11.85 (bestätigt am 10.12.2026)

1. Hinweis, sobald weniger als ein Viertel der Laufzeit des ausgelieferten Zertifikats (Ende − Beginn) übrig ist; genau ein Viertel noch nicht. Die Laufzeit
   kommt aus dem Zertifikat -- so gilt die Grenze auch für 64 und 45 Tage.
2. Abgelaufen (Ende erreicht oder Fehler „abgelaufen“ des Prüfers) ist ein eigener Grund und ersetzt den Grund zum Ablauf.
3. Ein Grund je Zertifikat (gleicher Fingerabdruck und Fehler); Namen ohne gelesenes Zertifikat je Fehler in einem Grund; der Grund heißt nach dem ersten
   Namen.
4. „Gilt nicht“: je Fehlerart des Prüfers ein fester Satz; das ERP kennt genau die Fehlerarten des Prüfers.
5. certbot gescheitert erst ab zwei Prüftagen in Folge (Antwort c).
6. certbot.timer muss aktiviert und aktiv sein, sonst ein Grund.
7. War der Stand von certbot nicht lesbar, ist das ein eigener Grund; der alte Zähler wird dann nicht bewertet.
8. Ist die Prüfung über 26 Stunden alt, ist das ein Grund (der Timer läuft täglich).
9. Der Status wird streng gelesen: jede andere Form (Fassung, Zeiten, Namen klein mit Punkt und höchstens 40 Zeichen, Fingerabdruck 64 Hex-Zeichen, ohne
   Fehler nur mit Zertifikat, Werte von certbot nur a–z und „-“, höchstens 64 KB, ASCII) heißt „Status fehlt oder ist nicht lesbar“.
10. Mail wie bei der NAS-Sicherung: an die E-Mail auf der Mitarbeiterkarte jedes aktiven Admin-Kontos, je Grund höchstens eine am Tag (Schlüssel
    „zertifikate:<Grund>:<Tag>“), Versandart „zertifikate“ ohne Firmenangaben, im Versandprotokoll nur für den Admin.
11. Gemailt werden nur Gründe aus der Datei; fehlende Adresse und eine gescheiterte letzte Mail zeigt nur „Start“.
12. `GET /api/betrieb/zertifikate` nur für den Admin.
13. „Start“: eigener Hinweis „Zertifikate“ unter dem der NAS-Sicherung, nur für den Admin (andere Rollen fragen nicht), je Grund eine Zeile als Text.
14. Gemeldet wird im Lauf von `scripts/sicherung_melden.py` (erp-sicherung.timer) -- keine eigene Einheit; Rückgabe 1, wenn eine Mail von Sicherung oder
    Zertifikaten scheitert.
15. Restzeit im Satz: „noch N Tage“, „noch 1 Tag“, „noch unter einem Tag“; Datum in Berlin; Laufzeit in ganzen Tagen.
16. Ohne `DK_ZERTIFIKATE_STATUS`: im Betrieb `/var/lib/dk-zertifikate`, in Entwicklung und Test aus.
17. Den Ablauf je Grund und Tag teilen sich Sicherung und Zertifikate (`warnungen_mailen()`, Schlüssel je Art); die Mail sendet jedes Modul selbst mit
    fester Versandart (`_senden()`) -- keine Versandart aus einer Variablen.

### Tests und Prüfung 1.11.85

`tests/test_v873_zertifikate_hinweis.py`: Ordner, alles in Ordnung, Status fehlt, kaputt in 27 Formen, zu groß, zu alt (Grenze 26 h), die Grenze ein Viertel
bei 90, 64 und 45 Tagen (genau ein Viertel, eine Sekunde darunter, ein Drittel), Text zum Ablauf mit zwei Namen eines Zertifikats und der Restzeit,
abgelaufen, gilt nicht und nicht erreichbar (je Fehlerart, Namen ohne Zertifikat zusammen), Fehlerarten wie der Prüfer, der Status des echten Prüfers (niemand
lauscht, systemctl fehlt), certbot (Timer, erst ab zwei Prüftagen, unlesbar), Texte ohne Pfade, Mail (Adresse fehlt, letzte gescheitert, einmal je Grund und
Tag, Schlüssel, Versandart, Text genau, ohne Firmenangaben, nach gescheitertem Versand nicht noch einmal), Schnittstelle (Admin 200, Büro – Finanzen, Büro –
Auftrag und Monteurin 403), „Start“ (nur Admin, nur Text), `sicherung_melden.py` meldet beides. Klicktest `scripts/klicktest_zertifikate_hinweis.py`
(Status fehlt, alles in Ordnung, drei Warnungen als Zeilen, 412 px dunkel ohne Überlauf, Büro – Finanzen ohne Hinweis und ohne Anfrage).

Der erste Commit-Lauf (Stand mit `warnungen_mailen(…, art, betreff, text)`, das `dispatch_email()` mit `document_type=art` aufrief) war rot: 2 von 13 626
Tests -- `test_v355::test_jede_versandart_ist_konstant_oder_begruendet` und `test_v371::test_documents_with_kopie_an_are_mailed_only_through_dispatch_to_client`
meldeten den Aufruf mit Versandart aus einer Variablen; die 17 Klicktests der Seite „Start“ waren grün. Behoben, ohne die Ausnahmelisten der Wächter
anzufassen: jedes Modul sendet mit fester Versandart (`_senden()`), `warnungen_mailen()` bekommt die Funktion. Danach alle Gegenproben noch einmal.

Angepasste Erwartungen:
- `tests/test_v852_sicherung_hinweis.py::test_schnittstelle_nur_fuer_den_admin`: alt 2 Routen in `app/routers/betrieb.py`, neu 3 (dazu die Zertifikate).
- `tests/test_v852_sicherung_hinweis.py::test_versandprotokoll_nur_fuer_den_admin_ohne_ergebnis`: `INTERNE_MAILS` alt {aufgabe, sicherung}, neu dazu
  zertifikate.
- `tests/test_v813_firmenangaben_mails.py::test_jede_versandart_eingeordnet`: `OHNE_FIRMENANGABEN` alt {aufgabe, sicherung}, neu dazu zertifikate.

### Gegenproben 1.11.85

Je Festlegung eine Änderung mit dem Marker GEGENPROBE an `app/zertifikate.py`, `app/sicherung.py`, `app/email_dispatch.py`, `app/routers/betrieb.py`,
`app/templates/dashboard.html` oder `scripts/sicherung_melden.py`, danach byte-genau zurück (SHA-256 vor und nach dem Lauf verglichen, kein Marker
geblieben). 25 von 25 rot wie erwartet (FAILED, kein ERROR), alle auf dem Stand nach der Behebung des ersten Commit-Laufs (feste Versandart je Modul) --
der erste Durchgang davor (24 Gegenproben) ebenso; 13b lief dort nach einem eindeutigen Muster nach (das erste traf auch die Liste der NAS-Sicherung).

| Nr. | Festlegung | Änderung | rot |
|---|---|---|---|
| 1a | 1 | genau ein Viertel löst schon aus (`<=`) | test_grenze_ein_viertel_der_laufzeit |
| 1b | 1 | ein Drittel statt ein Viertel | test_grenze_ein_viertel_der_laufzeit |
| 2 | 2 | abgelaufen nur mit Fehler des Prüfers | test_abgelaufen |
| 3a | 3 | je Name statt je Zertifikat | test_ablauf_text_und_zwei_namen_ein_zertifikat, test_gilt_nicht_und_nicht_erreichbar |
| 3b | 3 | Namen ohne Zertifikat je Name | test_gilt_nicht_und_nicht_erreichbar, test_status_des_echten_pruefers |
| 4a | 4 | eine Fehlerart anders als im Prüfer | test_fehler_wie_der_pruefer |
| 4b | 4 | Satz zur Kette ohne Grund | test_gilt_nicht_und_nicht_erreichbar |
| 5 | 5 | certbot schon ab einem Prüftag | test_certbot_erst_ab_zwei_pruefungstagen |
| 6 | 6 | Timer: aktiviert oder aktiv genügt | test_certbot_timer |
| 7 | 7 | unlesbar bewertet den alten Stand | test_certbot_unlesbar |
| 8 | 8 | zu alt schon ab 25 Stunden | test_pruefung_zu_alt |
| 9a | 9 | Eintrag ohne Fehler und ohne Zertifikat angenommen | test_status_kaputt |
| 9b | 9 | Name ohne Prüfung | test_status_kaputt |
| 10a | 10 | Versandart „sicherung“ im Aufruf von `_senden()` | test_melden_je_grund_einmal_am_tag |
| 10b | 10 | mit Firmenangaben | test_versandart, test_v813::test_jede_versandart_eingeordnet |
| 10c | 10 | im Versandprotokoll für alle | test_versandart, test_v852::test_versandprotokoll_nur_fuer_den_admin_ohne_ergebnis |
| 11 | 11 | Mail auch zu Adresse und gescheitertem Versand | test_melden_ohne_grund_ohne_adresse_und_nach_gescheitertem_versand |
| 12 | 12 | Schnittstelle ab Büro – Finanzen | test_schnittstelle, test_v852::test_schnittstelle_nur_fuer_den_admin |
| 13a | 13 | „Start“ fragt für jede Rolle | test_startseite_zeigt_nur_dem_admin_und_nur_als_text |
| 13b | 13 | Zeilen als Markup (innerHTML) | test_startseite_zeigt_nur_dem_admin_und_nur_als_text |
| 14 | 14 | Rückgabe nur aus der Sicherung | test_melden_ruft_beide |
| 15 | 15 | Restzeit ohne „unter einem Tag“ | test_ablauf_text_und_zwei_namen_ein_zertifikat |
| 16 | 16 | Prüfung auch in Test und Entwicklung an | test_ordner |
| 17 | 17 | gemeinsamer Ablauf mit festem Schlüssel „sicherung“ | test_melden_je_grund_einmal_am_tag |
| 17b | 17 | Versandart aus einer Variablen (`MAIL_ART`) | test_v355::test_jede_versandart_ist_konstant_oder_begruendet, test_v371::test_documents_with_kopie_an_are_mailed_only_through_dispatch_to_client |

Ohne Gegenprobe hier: dass das ERP den Status auf dem Server lesen kann (Rechte von /var/lib/dk-zertifikate, `ProtectSystem=full` der Einheiten) --
lokal nicht messbar, am Server in den Server-Schritten (Hinweis auf „Start“ und Journal von erp-sicherung).

## Eingespielt am 10.12.2026 (1.11.84 mit 1.11.85, Pull bis 6642a7af)

Eingespielt mit `server_schritte_zertifikate_a5e3e4b5.txt` (seitdem im Archiv der Berichte), ohne Befund (Betreiberangabe 10.12.2026):

- Schritt 0: `certbot.timer` mit `OnCalendar=*-*-* 00,12:00:00`, `RandomizedDelaySec=43200`, `Persistent=true` -- zweimal am Tag, je bis zu zwölf Stunden
  verzögert (die Annahme „zweimal am Tag“ aus dem Paket stimmt). `renew_before_expiry` steht in allen vier Erneuerungsdateien nur auskommentiert -- es gilt
  die Regel von certbot 4.0.0 (ein Drittel der Laufzeit).
- update.sh mit genau den erwarteten „!!!“ (die neuen Einheiten und der Prüfer vor ihrer Installation).
- `dkzert` bekam uid 997 und gid 981 -- die Nummern des früher gelöschten Benutzers `plantafel`; es gibt keine Dateien mit diesen Nummern (geprüft).
  `ls /etc/letsencrypt/live` als dkzert: „Permission denied“. Der Prüfer an seinem Ort: verify 0.
- Erster Lauf: alle fünf Namen gültig wie im Befund vom 09.12., certbot zuletzt „success“ (07:16 UTC). Das ERP: Zertifikate 0 Gründe, Vergleich
  (`pruefe_einheiten.py`) Rückgabe 0, „Start“ ohne Hinweis.
- Die Mail „Status fehlt“ kam einmal um 08:10 -- der stündliche Lauf von erp-sicherung lag zwischen Schritt 1 (Pull, ab da meldet das ERP) und
  Schritt 5 (erster Lauf des Prüfers). Erwartet, so in den Server-Schritten genannt.

Bestätigt: die Festlegungen 1.11.84-1 bis -12 und 1.11.85-1 bis -17 und die Abweichung „fester Benutzer dkzert statt DynamicUser“. Offen: Schritt 7 der
Server-Schritte (die erste echte Erneuerung, nur lesend) um den 21.12.2026.
