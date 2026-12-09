# NAS-Sicherung (Bauplan NAS, ab 28.11.2026; Runde N-1b ab 1.11.59)

Das NAS des Betriebs (UGOS) holt die Sicherungen des Servers ab: täglich um 05:30 Berlin meldet es sich als `nasbackup` mit Passwort per SSH an und
liest mit rsync `/home/tobias/backups` (dort legt `backup.sh` um 02:00 UTC Datenbank und `erp-data` ab, bis 1.11.61 auch die Plantafel, 14 Tage). Der Bauplan „NAS-Sicherung
absichern und überwachen“ liegt in Fassungen im Archiv der Berichte (`C:\DACHKONZEPTE-ERP\Archiv\berichte\`): Fassung 1 (28.11.2026), Fassung 2
(29.11.2026), Fassung 3 (01.12.2026, nur die Änderungen gegenüber Fassung 2; bestätigt am 01.12.2026, seitdem im Archiv der Berichte) -- Fassung 2 seit
03.12.2026 ebenfalls dort. Frühere Notizen (W3, Antworten NAS-1 bis NAS-10): Archiv „Webseite und Kundenportal“, „Server-Schritte S2-0 und Antworten zu
1.11.54 und zum Bauplan NAS“.

Runden: N-1a Beobachtung (erledigt), N-1b Regeln (am Server 01.12.2026, geplanter Lauf am 03.12.2026 in Ordnung), N-2 Überwachung (ab 1.11.60, am Server
03.12.2026, geplanter Lauf offen) (Status von `backup.sh` und der Abholung, Warnung auf „Start“, Mail),
N-3 Verschlüsselung und Frist auf dem NAS, N-4 Herkunft (feste Adresse).

## Ergebnis der Beobachtung N-1a (Betreiberangabe 01.12.2026)

UGOS vor und nach dem Update auf 1.21.1.0016 gleich.

- Geplanter Lauf 05:30: 1 Anmeldung, nur `rsync --server --sender -svtre.iLsfxCIvu`, rc=0.
- „Jetzt sichern“: 2 Anmeldungen, erst `rsync --server --sender -sde.LsfxCIvu` (rc=0), dann `-svtre.iLsfxCIvu` (rc=0).
- Ordnerauswahl: 5× `-sde.LsfxCIvu` in 8 s, einmal rc=23. Verbindungsverwaltung: keine Anmeldung.
- Kein sftp, keine Shell, kein „ohne-befehl“. Pfade und weitere Optionen kommen wegen `-s` erst im Datenstrom.
- rrsync 3.4.1 auf dem Server kennt `-absolute` nicht und lehnt den Befehl ab (Trockenprobe: „option -s has been disabled on this server“, rc=1). Damit
  entfallen rrsync, die Pfade P1–P3, Befund B8 und Vorschlag V2 aus Fassung 2.
- `nasbackup`: Home 750, `.bashrc`/`.profile` 644, `.ssh` 700, alles `nasbackup:nasbackup`.
- NAS und Rechner des Betriebs kommen über dieselbe Adresse; Rückweg ist die Konsole im IONOS Cloud Panel.

Vorgaben des Betriebs für N-1b (01.12.2026): ForceCommand mit strenger Liste statt rrsync (nur `rsync --server --sender` mit genau einem Block in der
beobachteten Form, rsync mit fester Argumentliste ohne Shell oder eval, alles andere abgelehnt und mit Kennung ins Journal, Tests mit Gegenprobe; ein
Skript im Repo als eigene Version); V9 geändert (bash liest unter sshd `~/.bashrc` vor dem ForceCommand -- Shell `/bin/sh`, Home samt Dateien root-eigen);
vor der Sperre ein nur lesender Befund, was `nasbackup` außerhalb von `/home/tobias/backups` lesen kann; sonst wie Fassung 2 (Match-Block, fail2ban V5,
neues Passwort 3.4, `backup.log` ins Journal 5.1, Probe mit „Jetzt sichern“ und geplantem Lauf, Entsperren über die Konsole).

## Befund B9 (01.12.2026): `-s` versteckt Argumente vor dem ForceCommand

Gelesen im Quelltext von rsync 3.4.1 (Stand des Servers):

- Mit `-s` (secluded/protect args) endet die sichtbare Befehlszeile nach dem Block (`options.c::server_options()`: „unprotected args stop here“). Der Client
  schickt den Rest zuerst über stdin (`main.c::send_protected_args()`): „rsync“, die übrigen Optionen, „.“, die Pfade -- je mit NUL am Ende, zuletzt ein
  leeres.
- Der Server liest sie (`main.c` 1825–1832, `io.c::read_args()`/`read_line()`) und ruft `parse_arguments()` ein zweites Mal auf. Dort gilt jede Option --
  auch `--daemon` (`options.c` 1407–1482: neu geparst mit den Optionen des Daemons, `am_daemon = 1`), danach startet `main()` den Daemon über stdin/stdout
  (`main.c` 1842–1844). Mit `--config=<lesbare Datei mit einem [Abschnitt]>` und `--dparam` (`path=`, `use chroot=no`, `pre-xfer exec=…`) führte ein
  solcher Aufruf Befehle als `nasbackup` aus -- ohne Shell und am ForceCommand vorbei, wenn dieser nur die sichtbare Zeile prüft. Ebenso gingen
  `--log-file` (schreibt, wo `nasbackup` schreiben darf) und `--remove-source-files`.
- `read_args()` erweitert jeden Pfad nach „.“ mit `glob_expand()`; das ruft `clean_fname()` mit `CFN_COLLAPSE_DOT_DOT_DIRS` auf. So wird `a/../--daemon`
  zu `--daemon` und danach als Option gelesen (popt liest Optionen auch nach den Pfaden). Ein relatives Muster wie `*` erweiterte gegen das Home -- ein
  Name mit „-“ am Anfang würde ebenso zur Option.
- `read_line()` schneidet ein Argument nach 4095 Zeichen still ab und nimmt bei EOF, was da ist.

Folge: der ForceCommand muss die geschützten Argumente selbst lesen, genau wie rsync, und auch sie streng prüfen. rrsync lehnt `-s` deshalb ab; UGOS
schickt immer `-s` (N-1a). Am Server war das bisher nicht ausnutzbar ohne das Passwort von `nasbackup` -- mit ihm gab es seit jeher auch eine Shell (B1).

## Umsetzung 1.11.59

### Was gebaut ist

- `scripts/server/dk_nas_abholung.py`, installiert als `/usr/local/lib/dk-sicherung/dk_nas_abholung.py` (root:root 755; `nasbackup` liest
  `/home/tobias/erp` nicht). Erste Zeile `#!/usr/bin/python3 -I`, nur Standardbibliothek.
  - `befehl_pruefen()`: `SSH_ORIGINAL_COMMAND` genau `rsync --server --sender -<Block>`, Block `-` Buchstaben `e.` Buchstaben, vor `e.` ein `s` und keiner
    der Buchstaben `B T f M e` (Optionen mit Argument).
  - `argumente_lesen()`: die geschützten Argumente aus stdin bis zum leeren; alle gelesenen Bytes bleiben für rsync. Abgelehnt: EOF vorher, ein Argument
    über 4095 Zeichen, über 64 Argumente oder 64 KB, nach 30 s nicht da (`FRIST`).
  - `argumente_pruefen()`: „rsync“, dann nur Optionen aus `ERLAUBT`/`ERLAUBT_MUSTER`, dann „.“, dann mindestens ein Pfad nach `pfad_erlaubt()`.
  - `main()`: startet `/usr/bin/rsync --server --sender <Block>` (Liste, ohne Shell), gibt ihm die gelesenen Bytes und danach stdin weiter
    (`weiterreichen()`, eigener Thread), stdout und stderr gehören rsync; Rückgabe die von rsync. Umgebung nur `PATH=/usr/bin:/bin`, `HOME`, `USER`,
    `LOGNAME`, `LANG`, `LC_*`.
  - Journal über syslog, Kennung `dk-nas-abholung`, Einrichtung authpriv: `start <Nr> block=… optionen=… pfade=…`, `ende <Nr> rc=…`,
    `abgelehnt <Nr> grund=… wert=…` (druckbares ASCII, gekürzt). Nie eine Adresse.
- `scripts/server/sshd-nasbackup.conf`, installiert als `/etc/ssh/sshd_config.d/nasbackup-regeln.conf`: `Match User nasbackup` mit ForceCommand,
  `PermitTTY no`, `AllowTcpForwarding no`, `AllowStreamLocalForwarding no`, `X11Forwarding no`, `AllowAgentForwarding no`, `PermitTunnel no`,
  `PermitUserRC no`. `nasbackup.conf` (Passwort) bleibt, `nasbackup-beobachtung.conf` (N-1a) entfällt.
- `pruefe_einheiten.py` vergleicht beides noch nicht (nur `*.service`/`*.timer`); das kommt mit N-2.
- Am Server ist nichts geändert. Bauplan Fassung 3 und Server-Schritte N-1b: `bildgrundlage/`.

Die Liste `ERLAUBT` ist, was `server_options()` von rsync 3.4.1 einem Server schicken kann, wenn der Client empfängt (das NAS holt ab), ohne:
`--backup-dir`/`--suffix` (Sicherungskopien beim Empfänger; der Block hätte „b“), `--files-from`/`--from0`/`--no-relative` (Dateiliste aus dem Strom),
`--copy-devices`, `--remove-source-files`/`--remove-sent-files` und freie Optionen (`-M`). Welche davon UGOS schickt, war bisher verborgen; schickt es eine
andere, lehnt der ForceCommand ab, die Aufgabe in UGOS scheitert sichtbar und das Journal nennt die Option -- dann wird sie geprüft und aufgenommen.

### Festlegungen 1.11.59 (Bitte bestätigen)

1. Befehlszeile nur `rsync --server --sender -<Block>`: genau diese vier Teile mit je einem Leerzeichen, „rsync“ ohne Pfad; gestartet wird immer
   `/usr/bin/rsync`.
2. Block: „-“, Buchstaben, „e.“, Buchstaben (keine Ziffern); vor „e.“ ein „s“ und keiner der Buchstaben B, T, f, M, e -- jeder solche Block, nicht nur die
   zwei beobachteten.
3. Die geschützten Argumente liest der ForceCommand selbst, wie rsync; ohne leeres Ende, ein Argument über 4095 Zeichen, über 64 Argumente oder 64 KB, oder
   nach 30 s nicht da: abgelehnt.
4. Angenommen nur „rsync“, Optionen aus der festen Liste (jeder Wert mit festem Muster, nie als eigenes Argument), „.“ und mindestens ein Pfad.
5. Pfade: nicht leer, ohne Steuerzeichen, nicht mit „-“, kein Teil „..“, relativ ohne Platzhalter; keine Beschränkung auf `/home/tobias/backups` (Frage
   NAS-16) -- was `nasbackup` darüber hinaus lesen kann, zeigt der Befund in den Server-Schritten.
6. rsync startet mit fester Argumentliste ohne Shell, bekommt jedes gelesene Byte unverändert und danach den Rest von stdin; stdout und stderr gehören rsync,
   seine Rückgabe gilt.
7. Umgebung für rsync nur `PATH` (fest `/usr/bin:/bin`), `HOME`, `USER`, `LOGNAME`, `LANG`, `LC_*`.
8. Journal: Kennung `dk-nas-abholung` (authpriv), je Aufruf „start“ mit Block, Optionen und Pfaden und „ende … rc=…“, je Ablehnung „abgelehnt … grund=…“
   mit dem Wert; nie eine Adresse, nie ein Inhalt; auf stderr nur „abgelehnt“.
9. Installiert unter `/usr/local/lib/dk-sicherung/dk_nas_abholung.py` (root:root 755), von Hand aus dem Repo wie die Einheiten; erste Zeile
   `#!/usr/bin/python3 -I`, nur Standardbibliothek.
10. sshd: `nasbackup-regeln.conf` mit `Match User nasbackup`, ForceCommand auf den installierten Pfad, ohne TTY, Weiterleitungen, Tunnel und UserRC;
    `nasbackup.conf` bleibt, `nasbackup-beobachtung.conf` entfällt.
11. Shell von `nasbackup` `/bin/sh` (V9 geändert); Home und Dateien darin root:root (Home 755, Dateien 644, `.ssh` 755), `nasbackup` schreibt dort nichts.
12. Vor der Sperre ein nur lesender Befund: je Ordner, wie viele Dateien `nasbackup` lesen und wie viele Ordner es beschreiben kann, und benannte Stellen
    „lesbar/gesperrt“ -- nie Namen oder Inhalte von Dateien.
13. Reihenfolge am Server: ForceCommand und Match-Block, dann das neue Passwort, erst danach die längeren Sperren von fail2ban.
14. Entsperren (dieselbe Adresse wie das Büro): in der Konsole des IONOS Cloud Panel mit dem Befehl aus den Schritten.

### Tests und Prüfung

- Neu `tests/test_v849_nas_abholung.py` (184 Tests): Befehlszeilen (sftp, ohne Befehl, zusätzliche Argumente, `;`, `$( )`, `|`, `&&`, Backticks, Zeilenumbruch,
  Leerzeichen, Tab, ohne `--sender`, anderer Pfad zu rsync, Ziffern, ohne „s“, Optionen mit Argument), Lesen in Stücken von 1 bis 65536 Bytes, Grenzen,
  66 gefährliche oder nicht gelistete Optionen (darunter `--daemon`, `--config`, `--dparam`, `-M…`, `--log-file`, `--remove-source-files`, `--files-from`),
  Pfade (`a/../--daemon`, `*`, Steuerzeichen), Option nach „.“; Ende zu Ende als Kindprozess mit nachgebautem rsync: 300 KB Zufallsbytes unverändert
  weitergereicht, Binärdaten auf stdout, Rückgabe 23, Umgebung, Ablehnungen ohne Start von rsync, Argumente in Teilen, Frist; Wächter: erste Zeile,
  nur Standardbibliothek, keine Shell, kein eval, genau ein Popen mit `rsync_aufruf()`, Match-Block gleich dem installierten Pfad, keine Einheit für
  `pruefe_einheiten.py`.
- Das echte rsync 3.4.1 prüfen die Server-Schritte N-1b (rsync als Client über einen nachgebauten SSH-Aufruf mit `runuser`, Liste und eine Datei, dann
  „Jetzt sichern“ und der geplante Lauf).
- Angepasste Erwartungen: keine.

**Gegenproben** (Regel 24, Marker `GEGENPROBE`, je Datei byte-genau zurück, Prüfsumme verglichen) -- 23 von 23 rot:

| Festlegung | Gegenprobe | Ergebnis |
|---|---|---|
| 1 (nur mit `--sender`) | `--sender` freigestellt | rot, 2 (Liste, Ende zu Ende) |
| 1 (nur „rsync“) | `/usr/bin/`, `/tmp/`, `./` davor erlaubt | rot, 3 |
| 2 (nur Buchstaben) | Ziffern im Block erlaubt | rot, 2 |
| 2 („s“ vor „e.“) | Prüfung auf „s“ aus | rot, 2 |
| 2 (keine Option mit Argument) | Liste B, T, f, M, e leer | rot, 5 |
| 3 (leeres Ende) | bei EOF genommen, was da ist | rot, 2 (Lesen, Ende zu Ende) |
| 3 (4095 Zeichen) | Grenze aufgehoben | rot, 1 |
| 3 (Frist) | Wecker nicht gestartet | rot, 1 (Ende zu Ende) |
| 4 (nur Optionen der Liste) | jede Option erlaubt | rot, 66 |
| 4 (zuerst „rsync“) | erstes Argument nicht geprüft | rot, 3 |
| 5 (kein „..“) | „..“ erlaubt | rot, 8 |
| 5 (relativ ohne Platzhalter) | Platzhalter erlaubt | rot, 4 |
| 5 (nicht mit „-“, auch nach „.“) | „-“ am Anfang erlaubt | rot, 4 |
| 5 (ohne Steuerzeichen) | Steuerzeichen erlaubt | rot, 4 |
| 6 (jedes Byte weiter) | schon gelesene Bytes nicht weitergegeben | rot, 2 |
| 6 (Rückgabe von rsync) | immer 0 | rot, 1 |
| 6 (ohne Shell) | `shell=True` mit Text | rot, 6 (darunter der Wächter) |
| 7 (Umgebung) | ganze Umgebung durchgereicht | rot, 2 |
| 8 (jede Ablehnung ins Journal) | Ablehnung nicht geschrieben | rot, 7 |
| 8 (nie eine Adresse) | `SSH_CONNECTION` in „start“ | rot, 1 |
| 9 (`python3 -I`) | erste Zeile ohne `-I` | rot, 1 |
| 10 (Match-Block vollständig) | `PermitTTY no` entfernt | rot, 1 |
| 10 (ForceCommand = installierter Pfad) | anderer Pfad | rot, 1 |

Ohne eigene Gegenprobe: 11 bis 14 -- Einstellungen und Reihenfolge am Server, keine Prüfung im Code; geprüft in den Server-Schritten (Shell, Rechte, sshd -T
vorher und nachher, Proben).

### Fragen

- NAS-16: Pfade auf `/home/tobias/backups` beschränken (in N-2), sobald das Journal zeigt, welche Pfade UGOS schickt? Die Ordnerauswahl ginge dann nur mit
  vorübergehend aufgehobener Sperre (V3).
- Offen aus Fassung 2: NAS-2 (feste Adresse, N-4); NAS-4, -5, -6, -7, -9 (vor N-3); NAS-11, -13, -14, -15 (N-2). NAS-12 ist mit V5 beantwortet.

## Antworten des Betriebs zu N-1b (01.12.2026)

N-1b ist am Server umgesetzt (Schritte 1–9 der Server-Schritte N-1b, mit Ergänzungen); Festlegungen 1.11.59-1 bis -14 bestätigt; NAS-16: ja, in N-2
beschränken. Ergebnisse (Angaben des Betriebs):

- Eingespielt 66194310 -> c28f1e2d, Prüfsummen gleich. rsync auf dem Server ist seit 01.12.2026 06:56 (unattended-upgrade) 3.5.2 (Protokoll 33), nicht
  3.4.1 -- alle Proben liefen mit 3.5.2. 3.5.2 kennt `--confine-root=DIR`.
- Befund Schritt 2: über `user:nasbackup:--x` auf `/home/tobias` konnte `nasbackup` 266 für alle lesbare Einträge im Home lesen (Upload-Ordner, Stände der
  Webseite, `backup.log`). Behoben mit `chmod o-rwx` auf alle Einträge außer `backups` (alte Rechte in `~/rechte-home.vor-n1b`); danach 0 lesbar außerhalb
  `backups`. Neue Uploads (umask 002) öffnen das wieder -- NAS-16 ist die dauerhafte Lösung. `/var/lib/postgresql` nur als Ordner lesbar, 0 Dateien.
- Neu gefunden: `/home/nasbackup/.ssh/authorized_keys` mit dem Schlüssel aus `nas_key` (der private Schlüssel lag auf dem Server) und `nas_key.pub`, alle
  vom 22.09.; keine Anmeldung mit Schlüssel im auth.log (rund 15 Tage). Nach `/root/nasbackup-schluessel-entfernt/` verschoben. Vorgabe: im Match-Block
  `PubkeyAuthentication no` und `AuthorizedKeysFile none`, mit Test und Gegenprobe.
- Proben: 3a fünfmal abgelehnt; 3b 153 = 153, Kopie gleich (Block `-ste.LsfxCIvu`, optionen=-). Shell `/bin/sh`, Home root:root, Marke 0, `sshd -T` wie
  erwartet. Von 127.0.0.1: Liste ok, `id` und sftp abgelehnt -- `ssh -tt` gab rc=255 statt 1 (Journal: „abgelehnt grund=befehl wert=id“); die Erwartung
  steht seitdem in den Schritten N-1b korrigiert.
- UGOS mit neuem Passwort: „Passwort bestätigen“ und „Jetzt sichern“ listen zuerst „/“ (`-sde.LsfxCIvu --list-only`, Pfad `/`), dann die Übertragung
  `-svtre.iLsfxCIvu`, optionen=-, Pfad `/home/tobias/backups/`, rc=0. Ordnerauswahl: `--list-only` von `/`, `/home//`, `/home/tobias//` (rc=23), `/dev/`,
  `/dev/hugepages/`.
- fail2ban 3600/600/5, increment, maxtime 7d, dbpurgeage 30 Tage, Prüfsummen gleich. Zeitplan Zeile 24 jetzt „… backup.sh 2>&1 | systemd-cat -t
  erp-sicherung“. Schritt 10 (geplanter Lauf 02.12.) folgt.

Vorgaben für N-2 (01.12.2026): NAS-16 mit `--confine-root=/home/tobias/backups` für die Übertragung, erlaubt bleibt nur die nicht rekursive Auflistung genau
von „/“, die Ordnerauswahl außerhalb nur mit vorübergehend aufgehobener Sperre (V3); Abholung = Block mit „r“ und rc=0, Auflistungen nur ins Journal;
`PubkeyAuthentication` aus; `pruefe_einheiten.py` vergleicht künftig auch Wächter, sshd-Datei und fail2ban-Dateien und meldet eine `authorized_keys` bei
`nasbackup`; sonst wie Fassung 2/3 (`backup.sh` ins Repo mit Status, der Teil der Plantafel fällt weg -- NAS-15; Warnung auf „Start“, Mail nur bei einem
Problem).

## Prüfung gegen rsync 3.5.2 (01.12.2026)

Gelesen im Quelltext von rsync 3.5.2 (4. November 2026, `rsync-3.5.2.tar.gz` von download.samba.org, SHA-256
`a10d591825251e070f74c98df3daad195def4ed81b4a2de16169026aea33f6c8`):

- **B9 gilt unverändert.** Der Server liest die geschützten Argumente wie bisher (`main.c` 1960–1967: `read_args()`, danach `parse_arguments()` ein zweites
  Mal) und startet mit `am_daemon` den Daemon (`main.c` 1974–1977); `--daemon` setzt `am_daemon` (`options.c` 1556–1640, Optionen des Daemons samt
  `--config`/`--dparam`). `read_line()` schneidet weiter still ab und nimmt bei EOF, was da ist (`io.c` 1420–1470), `read_args()` erweitert jeden Pfad nach
  „.“ mit `glob_expand()` (`io.c` 1487–1555), das weiter `CFN_COLLAPSE_DOT_DOT_DIRS` nimmt (`util1.c` 835–881). Der Puffer ist `MAXPATHLEN` des Systems
  (Linux 4096) -- 4095 Zeichen je Argument bleiben die Grenze.
- **Die Liste `ERLAUBT` gilt unverändert.** `server_options()` (`options.c` 2833–3268) schickt einem Server, der sendet, dieselben Optionen wie 3.4.1; neu ist
  nur `--nice=local:<cpu>[/<io>]` (`niceness.c` 226–250, nur wenn der Client `--nice` setzt). Nicht aufgenommen: es setzt die Priorität des Servers, UGOS
  schickt es nicht, und abgelehnt nennt das Journal es. `--insecure-links` schickt ein Client nie (lokale Abwahl).
- **Befund B10 (neu): Filterregeln im Datenstrom.** Der Client schickt seine Filterregeln über das Protokoll, nicht als Argument -- der ForceCommand sieht sie
  nicht. Eine Regel „merge“/„dir-merge“ nennt eine Datei auf dem Server; mit einer reinen Ausschlussregel („-“) liest der Client deren Zeilen an den fehlenden
  Namen seiner Liste ab (NEWS 3.5.0, „SECURITY FIXES“). Unter N-1b traf das jede Datei, die `nasbackup` lesen konnte. Ab 3.5.0 lehnt
  `--confine-root=DIR` jede solche Datei außerhalb von DIR ab (`syscall.c` 230–290, `abspath_outside_confinement()`; `exclude.c` 1680–1684). **Aber:**
  ausdrücklich genannte Quellpfade bleiben frei („Explicit source roots remain operator-selected transfer roots“, `rsync.1.md` zu `--confine-root`) --
  `--confine-root` allein hätte NAS-16 nicht umgesetzt. Darum beides: die Pfadregel im ForceCommand und `--confine-root` beim Start von rsync.
- Der Server nimmt `--confine-root` aus der ersten Befehlszeile; die zweite Auswertung (geschützte Argumente) setzt es nicht zurück (`options.c` 2446–2464).
  Ein Client könnte es dort überschreiben (`--confine-root=/` hieße keine Grenze) -- es steht nicht in `ERLAUBT`.

## Umsetzung 1.11.60 (N-2, Teil 1: Pfade, Ordnerauswahl, Status der Abholung, kein Schlüssel)

### Was gebaut ist

- `scripts/server/dk_nas_abholung.py`:
  - `art_bestimmen()` nach Block und Pfaden: mit „r“ nur Pfade gleich `/home/tobias/backups` oder darin (`in_quelle()`, absolut, Grenze am „/“) -- ohne
    `--list-only` und ohne „n“ eine **Abholung**, sonst eine **Auflistung**; ohne „r“ nur `--list-only`, ohne Freigabe genau ein Pfad „/“ (**Auflistung**);
    mit Freigabe jeder absolute Pfad (**Auswahl**). Sonst abgelehnt mit `grund=ausserhalb` bzw. `grund=ohne-r`.
  - Freigabe der Ordnerauswahl (V3): `/etc/dk-sicherung/ordnerauswahl-bis`, regulär, von root, für Gruppe und andere nicht schreibbar, kein Link
    (`O_NOFOLLOW`, `vertrauenswuerdig()`), Inhalt eine Unix-Zeit (nur Ziffern) höchstens 3600 s im Voraus (`freigabe_pruefen()`); gefragt nur, wenn eine
    nicht rekursive Auflistung etwas anderes als „/“ nennt. Ist die Datei da, gilt aber nicht: „freigabe <Nr> gilt-nicht=…“ im Journal.
  - rsync startet mit `--confine-root=/home/tobias/backups` (`rsync_aufruf()`, braucht rsync ab 3.5.0).
  - Nach einer Abholung der Status `/var/lib/dk-sicherung/abholung/status.json`: `{"fassung": 1, "letzte": {"beginn", "ende", "rc"}, "gelungen": {"beginn",
    "ende"}}`, Zeiten in UTC; „gelungen“ bleibt aus dem alten Status, wenn die Abholung nicht gelang (`status_neu()`). Geschrieben atomar (neue Datei, dann
    umbenennen) unter einer Sperre im Ordner (`status_schreiben()`); ein Fehler steht als „status <Nr> fehler=…“ im Journal, die Rückgabe bleibt die von
    rsync. Startet rsync nicht, ist es eine Abholung mit Fehler (Rückgabe 1). Auflistungen und Auswahl schreiben keinen Status.
  - Journal: „start <Nr> art=<abholung|auflistung|auswahl> block=… optionen=… pfade=…“.
- `scripts/server/sshd-nasbackup.conf`: im Match-Block dazu `PubkeyAuthentication no` und `AuthorizedKeysFile none`.

Am Server ist nichts geändert; die Schritte (Statusordner, Freigabe, Installation, Proben) folgen mit den Server-Schritten N-2.

### Festlegungen 1.11.60 (Bitte bestätigen)

1. Abholung ist ein angenommener Aufruf mit „r“ im Block, ohne `--list-only` und ohne „n“, dessen Pfade alle `/home/tobias/backups` sind oder darin liegen
   (absolut, Grenze am „/“); nur sie schreibt den Status. Eine Probe ohne Übertragung („n“) ist keine Abholung.
2. Mit „r“ und `--list-only` oder „n“: Auflistung, dieselbe Pfadregel, nur ins Journal.
3. Ohne „r“ nur `--list-only`; ohne Freigabe genau ein Pfad „/“ (so prüfen „Passwort bestätigen“ und „Jetzt sichern“ die Verbindung).
4. Ordnerauswahl (V3): solange root sie freigibt, nicht rekursive Auflistungen beliebiger absoluter Pfade (Art „auswahl“, nur Journal); die Freigabe hebt
   nichts anderes auf und wird nur gefragt, wenn es darauf ankommt.
5. Freigabe: Datei `/etc/dk-sicherung/ordnerauswahl-bis` von root (regulär, nicht für Gruppe/andere schreibbar, kein Link), Inhalt eine Unix-Zeit aus
   Ziffern; gilt bis dahin, höchstens 60 Minuten im Voraus. Eine vorhandene, ungültige Datei steht mit Grund im Journal.
6. rsync startet immer mit `--confine-root=/home/tobias/backups` (Befund B10); `--confine-root`, `--insecure-links` und `--nice` vom Client abgelehnt.
7. Status `/var/lib/dk-sicherung/abholung/status.json`: nur Fassung, letzte Abholung (Beginn, Ende, Rückgabe) und letzte gelungene (Beginn, Ende), Zeiten
   UTC -- keine Adresse, kein Pfad, kein Inhalt (V8); atomar unter Sperre; ein Fehler beim Schreiben steht im Journal und ändert die Rückgabe nicht.
8. Startet rsync nicht, gilt die Abholung als „mit Fehler“ (Rückgabe 1).
9. Journal: jede Zeile „start“ nennt die Art.
10. sshd: für `nasbackup` `PubkeyAuthentication no` und `AuthorizedKeysFile none`.

### Tests und Prüfung

- Neu `tests/test_v850_nas_abholung_n2.py` (90 Tests): Art und Pfade (UGOS-Aufrufe aus N-1b, Grenze am „/“, relativ, „.“, mehrere Pfade), Ordnerauswahl mit
  Freigabe und was sie nicht aufhebt, Freigabe nur bei Bedarf gefragt, Optionen, mit denen ein Client die Grenze aufhöbe; `vertrauenswuerdig()` mit
  nachgebauten Stat-Ergebnissen, `freigabe_pruefen()` mit Inhalten und Zeiten; Status (gelungen, Fehler behält die letzte gelungene, kaputter alter Status,
  nur Zeiten und Rückgabe, atomar, ohne Ordner); Ende zu Ende mit dem Harness aus v849: `--confine-root` im Aufruf, Status nach Abholung und Fehler, kein
  Status nach Auflistung, Status nicht schreibbar, rsync startet nicht, Abholung außerhalb abgelehnt ohne rsync, Ordnerauswahl ohne, mit und mit
  abgelaufener Freigabe; sshd ohne Schlüssel; kein Testschalter im Skript.
- **Angepasste Erwartungen** in `tests/test_v849_nas_abholung.py`:
  - `test_feste_argumentliste`: alt `[rsync, --server, --sender, <Block>]`, neu mit `--confine-root=/home/tobias/backups` vor dem Block.
  - `test_ende_zu_ende_angenommen_jedes_byte_weitergereicht`: alt argv ohne `--confine-root` und „start <Nr> block=…“, neu argv mit `--confine-root` und
    „start <Nr> art=abholung block=…“.
  - `test_ende_zu_ende_rueckgabe_von_rsync`: alt Auflistung von `/home/` ohne `--list-only`, neu `--list-only` von „/“ (seit 1.11.60 ohne „r“ nur das).
  - `test_ende_zu_ende_rsync_fehlt`: alt Pfad `/x`, neu `/home/tobias/backups/` (sonst abgelehnt, bevor rsync startet).
  - `test_sshd_match_block`: alt ohne, neu mit `PubkeyAuthentication no` und `AuthorizedKeysFile none`.
  - `test_erste_zeile_und_nur_standardbibliothek`: alt os, re, subprocess, sys, threading, syslog; neu dazu fcntl, json, stat, time.
  - Aufbau: der Harness reicht Status- und Freigabepfad aus der Umgebung des Tests durch und prüft unter Windows Eigentümer und Rechte nicht (dort gibt es
    sie nicht); `_laufen()` nimmt weitere Umgebung.
- Das echte rsync 3.5.2 mit `--confine-root`, sshd und die Freigabe prüfen die Server-Schritte N-2.

**Gegenproben** (Regel 24, Marker `GEGENPROBE`, je Datei byte-genau zurück, Prüfsumme verglichen) -- 22 von 22 rot:

| Festlegung | Gegenprobe | Ergebnis |
|---|---|---|
| 1 (nur aus der Quelle) | `in_quelle()` immer wahr | rot, 16 |
| 1 (Grenze am „/“) | Vergleich ohne „/“ | rot, 3 (`backupsX`) |
| 1 (Probe keine Abholung) | „n“ übergangen | rot, 1 |
| 2/3 (ohne „r“ nur `--list-only`) | Prüfung aus | rot, 3 |
| 3 (ohne Freigabe genau „/“) | jeder absolute Pfad | rot, 11 |
| 4 (Freigabe nicht rekursiv) | Freigabe auch für „r“ | rot, 2 |
| 4 (nur bei Bedarf gefragt) | immer gefragt | rot, 9 |
| 5 (nur von root) | nur „regulär“ geprüft | rot, 4 |
| 5 (höchstens 60 min) | Grenze aus | rot, 1 |
| 5 (abgelaufen gilt nicht) | Prüfung aus | rot, 3 |
| 5 (nur Ziffern) | Vorzeichen, 13 Stellen | rot, 2 |
| 6 (`--confine-root`) | aus dem Aufruf entfernt | rot, 4 |
| 6 (nicht vom Client) | `--confine-root=/`, `--insecure-links`, `--nice` in der Liste | rot, 3 |
| 7 (nur nach Abholung) | Status nach jeder Art | rot, 2 |
| 7 (letzte gelungene bleibt) | bei Fehler leer | rot, 3 |
| 7 (atomar) | direkt in die Datei | rot, 1 |
| 7 (nur Zeiten und Rückgabe) | Quelle im Status | rot, 2 |
| 7 (Rückgabe bleibt) | Status-Fehler gibt 1 | rot, 1 |
| 8 (rsync startet nicht) | kein Status | rot, 1 |
| 9 (Art im Journal) | ohne Art | rot, 4 |
| 10 (`PubkeyAuthentication no`) | Zeile entfernt | rot, 2 |
| 10 (`AuthorizedKeysFile none`) | Zeile entfernt | rot, 2 |

Ohne eigene Gegenprobe: „kein Link“ bei der Freigabe (`O_NOFOLLOW`) -- unter Windows gibt es dafür keinen Test (übersprungen), geprüft in den Server-Schritten.
Eine erste Fassung der Gegenprobe zu 6 („nicht vom Client“) kommentierte mit dem Marker den Rest der Zeile aus und traf einen weiteren Test; wiederholt mit dem
Marker am Zeilenende, rot genau in den drei Tests.

## Umsetzung 1.11.61 (N-2, Teil 2: backup.sh mit Status, Prüfung der Anmeldungen)

### Was gebaut ist

- `scripts/server/backup.sh`: die Fassung vom Server (Kopie `bildgrundlage/backup_server.sh`), installiert von Hand als `/home/tobias/backup.sh` (V6,
  NAS-14: Kopie mit Vergleich, kein Link). Unverändert: Zwischenordner, `pg_dump -w` mit `~/.pgpass`, Prüfung auf „PostgreSQL database dump complete“,
  `tar` mit Rückgabe 1 als gültig, `gzip -t`, `chmod 640`, `setfacl -m u:nasbackup:r`, `mv`, 14 Tage, „Backup fertig: <Stempel>“. Entfallen: der Teil der
  Plantafel (NAS-15, Antwort 01.12.2026). Neu: der Status `/var/lib/dk-sicherung/sicherung/status.json` -- `{"fassung": 1, "letzte": {"beginn", "ende",
  "rc", "stempel"}, "gelungen": {"beginn", "ende", "stempel"}}`, Zeiten UTC, geschrieben in der EXIT-Falle (am Ende und bei jedem Abbruch, auch `exit 1`)
  über ein kurzes `python3 -I` (atomar: neue Datei, 644, umbenennen); „gelungen“ bleibt aus dem alten Status, wenn der Lauf scheitert. Scheitert das
  Schreiben, steht „WARNUNG: Status der Sicherung … nicht geschrieben“ auf stderr (Journal `erp-sicherung`), die Rückgabe bleibt die der Sicherung.
- `scripts/server/dk_sicherung_pruefen.py` (Bauplan NAS 4.3), installiert als `/usr/local/lib/dk-sicherung/dk_sicherung_pruefen.py` (root:root 755), nur
  Standardbibliothek, ohne Shell; läuft stündlich zur fünften Minute als root über `dk-sicherung-pruefen.service`/`.timer` (NoNewPrivileges, PrivateTmp,
  ProtectSystem=full, ProtectHome, Persistent). Es liest
  - das Journal der letzten 15 Tage von sshd (`-t sshd -t sshd-session -t sshd-auth -g nasbackup`, OpenSSH ab 9.8 bzw. 10.0 meldet sich unter den neuen
    Namen): letzte Anmeldung („Accepted … for nasbackup“) und die Fehlversuche mit Passwort seitdem („Failed password|keyboard-interactive/pam for
    nasbackup“);
  - das Journal des ForceCommand (`-t dk-nas-abholung`): Ablehnungen seit dem Beginn der letzten Abholung -- so fällt eine neue Option von UGOS nach einem
    Update binnen einer Stunde auf, nicht erst nach 26 h (Ergänzung zu 4.3);
  - `fail2ban-client get sshd banip --with-time`: ob eine Adresse des NAS gesperrt ist und bis wann (Adressen des NAS = die der letzten Anmeldung und die
    mit Fehlversuchen seitdem, nur im Speicher; eine Zeile ohne lesbares Ende zählt als gesperrt ohne „bis“).
  Es schreibt `/var/lib/dk-sicherung/pruefung/status.json`: Zeit, letzte Anmeldung, Zahl und letzter Fehlversuch, gesperrt (ja, nein, unbekannt) und bis,
  Zahl und letzte Ablehnung, die Namen gescheiterter Quellen (`journal-sshd`, `journal-abholung`, `fail2ban`) -- keine Adresse (V8). Eine gescheiterte
  Quelle verhindert den Status nicht.
- Die Statusordner legen die Server-Schritte N-2 an (4.4): `/var/lib/dk-sicherung` root 755, darin `sicherung` (tobias), `abholung` (nasbackup), `pruefung`
  (root), je 755, Dateien 644.

### Festlegungen 1.11.61 (Bitte bestätigen)

1. `backup.sh` liegt im Repo als `scripts/server/backup.sh` und wird als Kopie nach `/home/tobias/backup.sh` installiert (V6, NAS-14); Inhalt wie die Fassung
   vom Server ohne den Teil der Plantafel (NAS-15).
2. Status der Sicherung `/var/lib/dk-sicherung/sicherung/status.json`: Fassung, letzte (Beginn, Ende, Rückgabe, Stempel), letzte gelungene (Beginn, Ende,
   Stempel), Zeiten UTC; geschrieben am Ende und bei jedem Abbruch, atomar; ein Fehler beim Schreiben ändert die Rückgabe nicht.
3. Prüfung der Anmeldungen stündlich zur fünften Minute als root; Status `/var/lib/dk-sicherung/pruefung/status.json` ohne Adressen: letzte Anmeldung,
   Fehlversuche mit Passwort seitdem, Sperre in fail2ban (Adressen des NAS = letzte Anmeldung und Fehlversuche seitdem) mit Ende, Ablehnungen des ForceCommand
   seit der letzten Abholung, gescheiterte Quellen.
4. Quellen nur Journal (15 Tage, Kennungen sshd, sshd-session, sshd-auth bzw. dk-nas-abholung) und `fail2ban-client`; eine gescheiterte Quelle steht unter
   „fehler“, „gesperrt“ ist dann unbekannt; der Status wird trotzdem geschrieben.
5. Die Einheit der Prüfung läuft als root mit NoNewPrivileges, PrivateTmp, ProtectSystem=full und ProtectHome; der Timer holt einen verpassten Lauf nach
   (Persistent).

### Tests und Prüfung

- Neu `tests/test_v851_sicherung_status.py` (22 Tests): `backup.sh` als Kindprozess in der Bash von Git (`usr/bin/bash.exe` -- `bin/bash.exe` ist ein
  Starter, der `usr/bin` vor PATH setzt und so den nachgebauten `setfacl` verdeckte) auf einer Kopie, in der nur die vier festen Pfade auf den Ordner des Tests
  zeigen, mit nachgebautem `pg_dump`, `setfacl`, `python3`: gelungen mit Status und Dateien, Abbruch bei `pg_dump` und bei unvollständigem Auszug (Rückgabe,
  letzte gelungene bleibt), Abbruch beim Archiv, kaputter alter Status, Status nicht schreibbar, 14 Tage und Reste im Zwischenordner, Aufbau (Befehle wie
  vom Server, ohne Plantafel, kein Passwort, atomar). Prüfung der Anmeldungen: Auswertung von Anmeldungen, Fehlversuchen (nicht „Failed none“, nicht „invalid
  user“), Ablehnungen; mit nachgebautem `journalctl` und `fail2ban-client` als Kindprozess: Aufrufe, Fehlversuche und Sperre ohne Adresse im Status, Sperre
  ohne lesbares Ende, gescheiterte und fehlende Quellen, `journalctl` mit Rückgabe 1 ohne Einträge, Status atomar; Einheiten (root, gehärtet, zur fünften
  Minute).
- **Angepasste Erwartungen** in `tests/test_v819_einheiten_vergleichen.py`: `EINHEITEN` alt vier Einheiten, neu dazu `dk-sicherung-pruefen.service` und
  `.timer` (sechs); `test_abweichung_und_fehlende_mit_befehl_nichts_installiert` alt „Einheiten: 4 im Repo …“, neu die Zahl aus `EINHEITEN`.
- Das echte `pg_dump`, `journalctl`, fail2ban, die Rechte der Statusordner und den Lauf als root prüfen die Server-Schritte N-2.

**Gegenproben** -- 18 von 18 rot:

| Festlegung | Gegenprobe | Ergebnis |
|---|---|---|
| 1 (ohne Plantafel) | Zeile `PT=/opt/plantafel` zurück | rot, 1 |
| 2 (Status am Ende und bei jedem Abbruch) | EXIT-Falle entfernt | rot, 7 |
| 2 (letzte gelungene bleibt) | bei Fehler leer | rot, 2 |
| 2 (Rückgabe bleibt) | Fehler beim Status gibt 9 | rot, 1 |
| 2 (atomar) | direkt in die Datei | rot, 1 |
| 3 (Fehlversuche seit der letzten Anmeldung) | alle Fehlversuche | rot, 1 |
| 3 (nur Passwort) | jedes „Failed … for nasbackup“ | rot, 1 |
| 3 (keine Adresse) | Adressen im Status | rot, 2 |
| 3 (nur Adressen des NAS) | jede Sperre zählt | rot, 1 |
| 3 (Sperre ohne lesbares Ende) | Zeile übergangen | rot, 1 |
| 3 (Ablehnungen seit der letzten Abholung) | alle Ablehnungen | rot, 1 |
| 3 (atomar) | direkt in die Datei | rot, 1 |
| 3 (zur fünften Minute) | `OnCalendar=hourly` | rot, 1 |
| 4 (trotz gescheiterter Quelle) | Fehler weitergeworfen | rot, 3 |
| 4 (`journalctl` Rückgabe 1 ohne Einträge) | nur 0 gilt | rot, 1 |
| 4 (Kennungen von OpenSSH 9.8/10) | nur `sshd` | rot, 1 |
| 5 (gehärtet) | `ProtectHome` entfernt | rot, 1 |
| 5 (als root) | `User=nobody` | rot, 1 |

## Umsetzung 1.11.62 (N-2, Teil 3: Hinweis auf „Start“, Schnittstelle, Mail)

### Was gebaut ist

- `app/sicherung.py` liest die drei Statusdateien ohne Datenbank (`gruende()`): aus `DK_SICHERUNG_STATUS`, ohne Angabe im Betrieb `/var/lib/dk-sicherung`,
  in Entwicklung und Test aus (`ordner()`, wie `app/logging_config.py::im_betrieb()`). Jede Datei wird streng gelesen (höchstens 64 KB, ASCII, Fassung 1,
  Zeiten nur `JJJJ-MM-TTTHH:MM:SSZ`, Zahlen ganz, Quellen nur `[a-z0-9-]`); was nicht passt, ist der Grund „Status … fehlt oder ist nicht lesbar“ -- nie
  still grün. Gründe (je ein fester Schlüssel und ein Satz, Zeiten in Berliner Zeit, nie eine Adresse, ein Pfad oder ein Inhalt):
  `sicherung-fehler`, `sicherung-alt` (keine gelungene in 26 h), `abholung-fehler`, `abholung-alt` (keine gelungene seit 26 h), `nicht-abgeholt` (die letzte
  gelungene Sicherung ist über 6 h alt und die letzte Abholung begann davor -- nur, wenn die Abholung nicht ohnehin zu alt ist), `pruefung-alt` (über 2 h),
  `pruefung-unvollstaendig`, `fehlversuche`, `gesperrt` (mit Ende und dem Weg zum Entsperren), `ablehnungen`, `status-<Teil>`.
- `GET /api/betrieb/sicherung` (`app/routers/betrieb.py`, nur Admin): ob die Überwachung eingerichtet ist und die Gründe; dazu aus der Datenbank
  `mail-adresse` (kein aktives Admin-Konto mit E-Mail auf der Mitarbeiterkarte, NAS-13) und `mail-gescheitert` (die letzte Mail der Art „sicherung“ ist
  gescheitert).
- „Start“ (`dashboard.html`): nur für den Admin fragt die Seite (`sicherungHinweis()`, über `lesen()`), ein Hinweis „NAS-Sicherung“ wie der Stau des
  Postboten, je Grund eine Zeile über `textContent`.
- Mail (`scripts/sicherung_melden.py` über `erp-sicherung.service`/`.timer`, stündlich zur zehnten Minute als `tobias` mit `.env`): je Grund aus den
  Dateien höchstens eine Mail am Tag (Schlüssel `sicherung:<Grund>:<Tag in Berlin>` im Versandprotokoll -- auch nach einem gescheiterten Versuch nicht noch
  einmal am selben Tag), an alle Adressen der aktiven Admins in einer Mail; Text nur der Satz des Grunds und der Weg zu „Start“ (`public_base_url` aus den
  Einstellungen, sonst „im ERP unter „Start““). Ohne Adresse keine Mail -- „Start“ zeigt das. Ein gescheiterter Versand hält die übrigen Gründe nicht auf.
- Versandart „sicherung“ („Warnung zur NAS-Sicherung“): ohne Firmenangaben (`OHNE_FIRMENANGABEN`), im Versandprotokoll wie die Aufgaben-Mails nur für den
  Admin und ohne Versandergebnis (`INTERNE_MAILS`); Klären eines hängenden Eintrags geht ohne Dokument (`app/archivschutz.py::pruefen_dokument()` nimmt eine
  leere ID an).
- `.env.example`: `DK_SICHERUNG_STATUS`.

### Festlegungen 1.11.62 (Bitte bestätigen)

1. Das ERP liest die Statusdateien ohne Datenbank aus `DK_SICHERUNG_STATUS`; ohne Angabe im Betrieb `/var/lib/dk-sicherung`, in Entwicklung und Test ist die
   Überwachung aus. Eine fehlende oder nicht lesbare Datei ist selbst ein Grund.
2. Gründe: Sicherung abgebrochen; keine gelungene Sicherung seit 26 h; Abholung mit Fehler; keine gelungene Abholung seit 26 h; Sicherung seit über 6 h
   nicht abgeholt (seit 1.11.64 nur die nächtliche Sicherung aus dem Zeitplan -- Antwort des Betriebs vom 01.12.2026, unten; statt „Abholung älter als die letzte Sicherung“, Fassung 2 4.5 -- das wäre jeden Tag zwischen 02:00 und 05:30 Uhr wahr); Prüfung über 2 h
   alt oder unvollständig; Fehlversuche ab 1; Adresse gesperrt (mit Ende und dem Weg zum Entsperren); Ablehnungen ab 1.
3. Texte mit Zeiten in Berliner Zeit, ohne Adresse, Pfad oder Inhalt.
4. `GET /api/betrieb/sicherung` nur für den Admin; dazu fehlende Adresse und gescheiterte letzte Mail.
5. „Start“: nur der Admin fragt und sieht den Hinweis, je Grund eine Zeile, nur Text.
6. Mail stündlich zur zehnten Minute, je Grund aus den Dateien höchstens eine am Tag (auch nach einem gescheiterten Versuch), an die E-Mail der
   Mitarbeiterkarte jedes aktiven Admin-Kontos in einer Mail (NAS-13); nur der Grund und der Weg zu „Start“; ohne Adresse keine Mail (NAS-11: einmal je Grund
   und Tag, solange das Problem besteht).
7. Versandart „sicherung“ ohne Firmenangaben, im Versandprotokoll nur für den Admin, ohne Versandergebnis.

### Tests und Prüfung

- Neu `tests/test_v852_sicherung_hinweis.py` (41 Tests): Ordner je Umgebung; alles in Ordnung; fehlende und elf Arten kaputter Dateien; jeder Grund mit
  genauem Text in Berliner Zeit; Grenzen 26 h und 2 h je eine Minute davor und danach; „nicht abgeholt“ vor und nach 6 h; Texte ohne Adressen und Pfade;
  Empfänger (nur aktive Admins, ohne doppelte); fehlende Adresse und gescheiterte Mail; Mail je Grund einmal am Tag, auch nach einem gescheiterten Versand
  nicht noch einmal, genauer Text, ohne Firmenangaben, ohne Adresse keine; Schnittstelle nur mit der Abhängigkeit des Admins; „Start“ fragt nur als Admin
  und setzt nur Text; Versandprotokoll: „sicherung“ nur für den Admin, ohne Versandergebnis (404), Klären ohne Dokument; Einheiten; Skript ohne
  `DATABASE_URL` bricht ab.
- Neuer Klicktest `scripts/klicktest_sicherung_hinweis.py` (13 Prüfungen, stehende Uhr 02.12.2026 11:00): kein Hinweis, wenn alles stimmt; drei Gründe als je
  eine Zeile, nur Text; 412 px dunkel ohne Überlauf; Büro – Finanzen ohne Hinweis und ohne Anfrage. Bilder hell und dunkel angesehen.
- **Angepasste Erwartungen**: `tests/test_v813_firmenangaben_mails.py::test_jede_versandart_eingeordnet` alt `OHNE_FIRMENANGABEN == {"aufgabe"}`, neu
  `{"aufgabe", "sicherung"}`; `tests/test_v819_einheiten_vergleichen.py` `EINHEITEN` alt sechs, neu dazu `erp-sicherung.service` und `.timer` (acht).
- Während der Arbeit fand der Wächter `tests/test_v754_reihenfolge.py` ein `order_by` auf der Mailadresse (darf leer sein) ohne `nulls_last()` -- behoben.

**Gegenproben** -- 20 von 20 rot (die zwanzigste nach dem Endlauf von 1.11.63 nachgeholt, 01.12.2026):

| Festlegung | Gegenprobe | Ergebnis |
|---|---|---|
| 1 (in Entwicklung und Test aus) | immer `/var/lib/dk-sicherung` | rot, 2 |
| 1 (kaputt ist ein Grund) | Fassung nicht geprüft | rot, 1 |
| 2 (26 h) | 27 h | rot, 1 |
| 2 (6 h bis zur Abholung) | 2 h | rot, 1 |
| 2 (Prüfung 2 h) | 3 h | rot, 2 |
| 3 (Berliner Zeit) | UTC | rot, 4 |
| 3 (ohne Pfad) | Ordner im Text der Sperre (nachgeholt) | rot, 3 |
| 4 (nur Admin) | ab Büro – Auftrag | rot, 1 |
| 4 (gescheiterte Mail) | nie gemeldet | rot, 2 |
| 5 (nur der Admin fragt) | Prüfung der Rolle entfernt | rot, 1 |
| 5 (nur Text) | `innerHTML` | rot, 1 |
| 6 (nur aktive Admins) | auch inaktive | rot, 1 |
| 6 (je Grund und Tag) | Schlüssel je Lauf | rot, 2 |
| 6 (nach Fehlschlag nicht noch einmal) | Prüfung des Schlüssels entfernt | rot, 2 |
| 6 (ohne Adresse keine Mail) | Ersatzadresse | rot, 1 |
| 6 (nur Grund und Link) | Ordner im Text | rot, 1 |
| 6 (zur zehnten Minute) | zur vollen Stunde | rot, 1 |
| 7 (ohne Firmenangaben) | „sicherung“ nicht in der Liste | rot, 3 |
| 7 (nur Admin, ohne Ergebnis) | „sicherung“ nicht in `INTERNE_MAILS` | rot, 1 |
| 7 (Klären ohne Dokument) | leere ID nicht abgefangen | rot, 1 |

## Umsetzung 1.11.63 (N-2, Teil 4: Vergleich der Dateien in update.sh)

### Was gebaut ist

- `scripts/pruefe_einheiten.py` (läuft in `update.sh` vor FERTIG) vergleicht neben den Einheiten jetzt `DATEIEN` byte-genau mit ihrem Ort am Server:
  `backup.sh` (`/home/tobias/backup.sh`), `dk_nas_abholung.py` und `dk_sicherung_pruefen.py` (`/usr/local/lib/dk-sicherung/`), `sshd-nasbackup.conf`
  (`/etc/ssh/sshd_config.d/nasbackup-regeln.conf`), `fail2ban-dachkonzepte.local` (`/etc/fail2ban/jail.d/dachkonzepte.local`), `fail2ban.local`
  (`/etc/fail2ban/fail2ban.local`). Je Abweichung „Ansehen“ (`diff -u`) und „Übernehmen“ mit dem Befehl der Art: `backup.sh` per `cp` als tobias (die
  Rechte der installierten Datei bleiben), die Skripte `install -m 755` root, sshd `install -m 644` mit `sshd -t`, `reload` und `sleep 2` (vorher `sshd -T`
  wie in den Server-Schritten), fail2ban `install -m 644` mit `fail2ban-client -t` und Neustart. Eine nicht lesbare Datei nennt `sudo cmp`.
- Eine `authorized_keys` oder `authorized_keys2` unter `/home/nasbackup/.ssh` ist eine eigene Meldung mit dem Befehl zum Ansehen und Wegräumen (`NIE_DA`).
- Installiert wird weiter nichts. Zwei Zeilen am Ende: „Einheiten wie im Repo: …“ bzw. „Einheiten: n im Repo, mindestens eine weicht ab …“ und „Dateien wie
  im Repo: …; keine authorized_keys bei nasbackup.“ bzw. „Dateien: 6 im Repo, mindestens eine weicht ab oder eine authorized_keys ist da …“; Rückgabe 1 bei
  jeder Meldung. `--wurzel` nur für Tests.
- Die beiden Dateien von fail2ban liegen jetzt im Repo (`scripts/server/fail2ban-dachkonzepte.local`, `scripts/server/fail2ban.local`), byte-genau wie in
  den Server-Schritten N-1b angelegt (Prüfsummen vom Betrieb bestätigt).

### Festlegungen 1.11.63 (Bitte bestätigen)

1. `update.sh` vergleicht über `pruefe_einheiten.py` auch die sechs Dateien der NAS-Sicherung byte-genau mit ihrem Ort am Server.
2. Je Abweichung der Befehl zum Ansehen und zum Übernehmen, passend zur Datei (backup.sh als tobias per `cp`; Skripte root 755; sshd mit `sshd -t`, Neuladen
   und `sleep 2`; fail2ban mit `-t` und Neustart); installiert wird nichts.
3. Eine `authorized_keys` oder `authorized_keys2` bei nasbackup ist eine Meldung.
4. Eine nicht lesbare Datei nennt den Befehl `sudo cmp`.
5. Rückgabe 1 bei jeder Meldung; je eine Schlusszeile für Einheiten und Dateien.
6. Die Dateien von fail2ban liegen im Repo, byte-genau wie am Server.

### Tests und Prüfung

- Neue Fälle in `tests/test_v819_einheiten_vergleichen.py` (zusammen 21): die sechs Dateien mit ihrem Ort (gleich `INSTALLIERT` der beiden Skripte), fail2ban
  byte-genau wie am Server (Prüfsummen aus N-1b), je Datei eine Abweichung mit genau ihrem Befehl und ohne etwas zu schreiben, fehlende und nicht lesbare
  Datei, `authorized_keys` und `authorized_keys2`, ohne `--wurzel` gilt „/“.
- **Angepasste Erwartungen** in `tests/test_v819_einheiten_vergleichen.py`: `test_alle_wie_im_repo` und `test_als_kindprozess_wie_update_sh` alt eine Zeile
  „Einheiten wie im Repo …“, neu zwei Zeilen (dazu „Dateien wie im Repo: …; keine authorized_keys bei nasbackup.“), beide mit `--wurzel`;
  `test_abweichung_und_fehlende_mit_befehl_nichts_installiert` alt die letzte Zeile „Einheiten: n im Repo …“, neu die vorletzte, als letzte „Dateien wie im
  Repo …“; `test_dienst_mit_timer_ohne_neustart` nur im Aufbau (`--wurzel`). In `tests/test_v849_nas_abholung.py::test_keine_einheit_fuer_pruefe_einheiten`
  alt nur „keine Einheit“, neu dazu „steht in `DATEIEN` mit dem installierten Ort“.

**Gegenproben** -- 9 von 9 rot:

| Festlegung | Gegenprobe | Ergebnis |
|---|---|---|
| 1 (alle sechs Dateien) | fail2ban.local fehlt in der Liste | rot, 11 |
| 1 (byte-genau) | immer gleich | rot, 10 |
| 2 (sshd mit `-t` und `sleep 2`) | nur `reload` | rot, 1 |
| 2 (backup.sh als tobias) | `sudo install` | rot, 1 |
| 3 (authorized_keys) | Liste leer | rot, 3 |
| 4 (nicht lesbar mit `cmp`) | ohne Befehl | rot, 1 |
| 5 (Rückgabe 1) | nur bei Einheiten | rot, 9 |
| 6 (fail2ban wie am Server) | `bantime = 2h` | rot, 1 |
| -- (Prüfung unter der Wurzel, nur Tests) | Wurzel übergangen | rot, 3 |

## Antworten des Betriebs zu N-2 (01.12.2026)

1.11.60 bis 1.11.63 geprüft; bestätigt alle Festlegungen 1.11.60-1 bis 1.11.63-6 außer 1.11.62-2 „nicht abgeholt“. NAS-17: ja, nach dem Einspielen von N-2
(Fassung 2 und die Server-Schritte N-1a ins Archiv, `bildgrundlage/backup_server.sh` löschen). Eingespielt werden 1.11.60 bis 1.11.64 zusammen am 02.12.2026,
nach Schritt 10 von N-1b (geplanter Lauf).

Korrektur zu 1.11.62-2: `update.sh` ruft `/home/tobias/backup.sh` auch tagsüber auf (z. B. 01.12. 13:26 UTC, Datei `plantafel_20261201-132632`). Mit Status
zählt jede solche Sicherung als „gelungen“ -- sechs Stunden nach jedem Einspielen stünde „seit über 6 h nicht abgeholt“ auf „Start“ und ginge als Mail
hinaus, bis zur nächsten Abholung um 05:30 Uhr. Vorgabe: nur die nächtliche Sicherung aus dem Zeitplan kann diesen Grund auslösen (etwa eine Art im
Status, vom Zeitplan gesetzt), Sicherungen aus `update.sh` oder von Hand nicht; „keine gelungene Sicherung seit 26 h“ zählt weiter jede. Mit Test und
Gegenprobe als 1.11.64, die Server-Schritte N-2 angepasst (Zeitplanzeile).

## Umsetzung 1.11.64 (N-2: „nicht abgeholt“ nur nach der nächtlichen Sicherung)

### Was gebaut ist

- `scripts/server/backup.sh`: `ART` ist „zeitplan“ nur, wenn das erste Argument genau `--zeitplan` ist, sonst „hand“ -- jedes andere oder kein Argument
  bricht nichts ab (so läuft `update.sh` unverändert weiter). Der Status trägt `letzte.art` und zusätzlich `zeitplan` (Beginn, Ende, Stempel der letzten
  gelungenen Sicherung aus dem Zeitplan): ein gelungener Lauf mit `--zeitplan` setzt sie, jeder andere Lauf übernimmt sie aus dem alten Status.
- `app/sicherung.py`: der Status der Sicherung wird mit `_sicherung()` gelesen -- `letzte.art` muss „zeitplan“ oder „hand“ sein, `zeitplan` leer oder mit
  gültigen Zeiten, sonst „Status der Sicherung … nicht lesbar“. „nicht-abgeholt“ rechnet nur mit `zeitplan.ende` („Die nächtliche Sicherung von … hat das NAS
  seit über 6 Stunden nicht abgeholt.“); ohne eine Sicherung aus dem Zeitplan gibt es den Grund nicht. „sicherung-fehler“ und „sicherung-alt“ (26 h) zählen
  weiter jede Sicherung.
- Server-Schritte N-2, Schritt 5: die Zeitplanzeile wird `0 2 * * * /home/tobias/backup.sh --zeitplan 2>&1 | systemd-cat -t erp-sicherung` (sed mit
  diff genau eine Zeile, lokal an einer Musterzeile geprüft; Rückweg R5b).

### Festlegungen 1.11.64 (Bitte bestätigen)

1. `backup.sh` schreibt die Art in den Status: „zeitplan“ nur mit genau dem Argument `--zeitplan` (nur die Zeile des Zeitplans), jeder andere Aufruf
   (`update.sh`, von Hand) „hand“.
2. Der Status hält zusätzlich die letzte gelungene Sicherung aus dem Zeitplan; ein Lauf von Hand oder ein gescheiterter ersetzt sie nicht.
3. „Seit über 6 Stunden nicht abgeholt“ nur aus der letzten gelungenen Sicherung des Zeitplans (ersetzt 1.11.62-2 in diesem Punkt); ohne sie kein solcher
   Grund. „Seit 26 h keine gelungene Sicherung“ und „abgebrochen“ zählen weiter jede Sicherung.
4. Das ERP verlangt die Art im Status der Sicherung und liest die Sicherung des Zeitplans streng; sonst „Status … nicht lesbar“.
5. Zeitplan: `0 2 * * * /home/tobias/backup.sh --zeitplan 2>&1 | systemd-cat -t erp-sicherung`.

### Tests und Prüfung

- `tests/test_v851_sicherung_status.py`: neu `test_zeitplan_und_hand` (mit `--zeitplan`, dann von Hand, dann gescheitert mit `--zeitplan` -- die Sicherung
  des Zeitplans bleibt) und `test_nur_genau_zeitplan` (vier ähnliche Argumente sind „hand“). `tests/test_v852_sicherung_hinweis.py`: neu eine Sicherung von
  Hand tagsüber löst nichts aus, nur die nächtliche zählt (mit genauem Text), ohne Sicherung des Zeitplans kein Grund, jede Sicherung zählt für 26 h und
  „abgebrochen“; vier kaputte Status der Sicherung mehr (ohne Art, fremde Art, Zeitplan als Text, Zeitplan mit falscher Zeit).
- **Angepasste Erwartungen**: `test_v851::test_sicherung_gelingt_mit_status` alt Schlüssel `fassung, letzte, gelungen`, neu dazu `zeitplan`, und
  `letzte.art` „hand“ mit `zeitplan` leer (Lauf ohne Argument). Nur im Aufbau: der Helfer `_lauf()` in `test_v852` schreibt für die Sicherung Art und
  Sicherung des Zeitplans (Vorgabe „zeitplan“ -- die Erwartungen der bestehenden Tests bleiben); `klicktest_sicherung_hinweis` schreibt den Status der
  Sicherung mit Art und Zeitplan (13 von 13 wie bisher). Der Text von „nicht abgeholt“ heißt jetzt „Die nächtliche Sicherung …“ (vorher „Die Sicherung …“; kein
  Test prüfte den alten Wortlaut).

**Gegenproben** -- 6 von 6 rot:

| Festlegung | Gegenprobe | Ergebnis |
|---|---|---|
| 1 („zeitplan“ nur mit `--zeitplan`) | immer „zeitplan“ | rot, 6 |
| 2 (Lauf von Hand ersetzt sie nicht) | jeder gelungene Lauf setzt sie | rot, 6 |
| 2 (bleibt aus dem alten Status) | nicht übernommen | rot, 1 |
| 3 (nur aus dem Zeitplan) | „nicht abgeholt“ aus der letzten gelungenen | rot, 3 |
| 4 (Art Pflicht) | Art nicht geprüft | rot, 2 |
| 4 (Zeitplan streng) | Zeitplan als Text übergangen | rot, 1 |

Ohne eigene Gegenprobe: 5 (Zeitplanzeile) -- eine Einstellung am Server, geprüft in den Server-Schritten (grep und diff, am nächsten Morgen „art“:
„zeitplan“ im Status).

## Einspielen von N-2 (Betreiberangabe 03.12.2026)

N-2 (1.11.60 bis 1.11.64) am 03.12.2026 eingespielt, Schritte 1–9 der Server-Schritte auf be5627fb; Festlegungen 1.11.64-1 bis -5 bestätigt. Schritt 10
(geplanter Lauf am 04.12.2026) folgt. NAS-17: ja, jetzt -- Fassung 2 des Bauplans und die Server-Schritte N-1a liegen seit 03.12.2026 im Archiv der
Berichte, `bildgrundlage/backup_server.sh` ist gelöscht (die Fassung auf dem Server ist seit 1.11.61 `scripts/server/backup.sh`).

- **N-1b, Schritt 10:** der geplante Lauf am 02.12. um 05:30 Uhr scheiterte einmal mit „unauthorized“ -- der Planer im NAS nutzte noch das alte Passwort,
  „Jetzt sichern“ am 01.12. lief schon mit dem neuen. Am 03.12. um 05:30 Uhr ohne Eingriff in Ordnung (Accepted password, `-svtre`, rc=0). `backup.log` und
  `/root/nasbackup-schluessel-entfernt` gelöscht.
- `update.sh` c28f1e2d -> be5627fb mit den erwarteten „!!!“-Meldungen, alle Prüfsummen gleich; rsync 3.5.2 mit `--confine-root`.
- Proben (Schritt 3a–3c): viermal abgelehnt (außerhalb `/home/`, außerhalb `/etc/`, Option `--confine-root=/`, ohne „r“); „/“ 1 und rc=0, 141 = 141 und rc=0,
  `/home/` rc=12, Kopie gleich, Status in Ordnung (`.sperre` und `status.json`); Ordnerauswahl mit Freigabe in Ordnung, ohne rc=12.
- Nach 3c versehentlich den Rückweg R3 ausgeführt (ForceCommand von 1.11.59); der von 1.11.60 ist danach wieder installiert (Prüfsumme `caa0d57d…`, Probe
  `/etc/` -> „abgelehnt grund=ausserhalb“).
- sshd: im Vergleich nur `pubkeyauthentication no` und `authorizedkeysfile none`; neue Sitzung in Ordnung.
- `backup.sh` installiert (`9f603da1…`), Lauf von Hand rc=0, Status `art` „hand“, `zeitplan` null; Zeitplanzeile mit `--zeitplan`.
- „Jetzt sichern“: Auflistung von „/“ und Abholung `-svtre` aus `/home/tobias/backups/`, beide rc=0, Status in Ordnung.
- Prüfung der Anmeldungen: Kennung `sshd-session`; Status ohne Fehler, 0 Fehlversuche, 0 Ablehnungen; Timer zur fünften Minute. Mail-Timer: 0 Gründe.
- „Start“ zeigte „Für die Mail zur Sicherung fehlt eine Adresse“: das Konto „Admin“ hat keine Mitarbeiterkarte; der Betrieb hat die E-Mail auf der Karte
  des anderen Admin-Kontos eingetragen, der Hinweis ist weg (so gebaut: der Hinweis steht nur, solange kein aktives Admin-Konto eine Adresse hat).
- `pruefe_einheiten.py`: Einheiten und Dateien wie im Repo, rc=0. Home: `o-rwx` auch auf die neuen Sicherungskopien, `nasbackup` liest außerhalb von
  `backups` 0 Einträge.

**Merkposten für den Betrieb:** nach jedem Wechsel des Passworts von `nasbackup` den nächsten geplanten Lauf prüfen -- der Planer im NAS übernimmt das neue
Passwort nicht mit „Passwort bestätigen“ oder „Jetzt sichern“ (02.12.2026). Seit N-2 meldet „Start“ eine ausgebliebene Abholung sechs Stunden nach dem Ende
der nächtlichen Sicherung, die Mail kommt mit dem nächsten Lauf des Mail-Timers (zur zehnten Minute jeder Stunde).

**Für künftige Server-Schritte** (Hinweise des Betriebs vom 03.12.2026):

- `ls -1 /home/tobias/backups | tail -n 3` zeigt alphabetisch die Dateien der Plantafel (bis sie nach 14 Tagen wegfallen) -- die jüngsten zeigt
  `ls -1t … | head -n 3`.
- `journalctl -u erp-sicherung … | tail -n 3` zeigt nur die Zeilen von systemd -- die Zeile des ERP findet `… | grep 'Sicherung geprüft'`. Schritt 10 von
  N-2 steht deshalb korrigiert in `bildgrundlage/server_schritte_n2_abschluss_be5627fb.txt`.

**Aufräumen unter `/home/tobias`** (Vorgabe 03.12.2026, ausgeführt nach Schritt 10 von N-2): alle Sicherungskopien aus den Server-Schritten -- N-1a, N-1b,
N-2 (`…vor-1.11.59/60/61/64`, `sshd-T-*`, `crontab.*`, `rechte-home.vor-n1b`) und aus früheren Schritten (`crontab.vor-1.11.49` aus S2-0,
`erp.service.vor-1.11.22` aus S6b, `update.sh.vor-p1` aus P1, `update.sh.vor-1.11.26` aus S11, `kunde.dachkonzepte.gmbh.conf.vor-1.11.47` und
`wartung.html.vor-1.11.47`). Befehl mit fester Liste (kein Muster) in derselben Datei; was danach noch nach einer Sicherungskopie aussieht, wird nur genannt.
Außerhalb von `/home/tobias` liegen aus der Zeit vor der Regel vom 28.11.2026 `/root/kunde.dachkonzepte.gmbh.conf.vor-p2b`, `…vor-1.11.40` und neben der
`pg_hba.conf` deren `…vor-p1` -- nicht Teil der Liste.

**Abschluss von N-2 (04.12.2026, Betreiberangaben):** Schritt 10 wie erwartet -- Sicherung 02:00 UTC mit `art=zeitplan`, Abholung 04:30 UTC mit `rc=0`,
Prüfung 0 Ablehnungen und 0 Fehlversuche, Mail-Prüfung „Sicherung geprüft: 0 Gründe“. Schritt 11 (Aufräumen) erledigt: die Liste aus Schritt 11 gelöscht,
dazu `crontab.alt`, `*.vor-p2b`, `erp-portalpost.service.vor-1.11.35`, `rsyslog.logrotate.vor-p1` und `sshd-T-*.vor-w3` (alle unter `/home/tobias`, nicht
in `/root`), außerdem `/etc/nginx/sites-available/erp.save` und `/etc/postgresql/18/main/pg_hba.conf.vor-p1`. `~/rechte-home.vor-n1b` bleibt bis zur
Bereinigung der Rechte in `erp-data` (N-3). Die Server-Schritte von N-1b und N-2 (`server_schritte_n1b_c28f1e2d.txt`, `server_schritte_n2_be5627fb.txt`,
`server_schritte_n2_abschluss_be5627fb.txt`) liegen seitdem im Archiv der Berichte (`C:\DACHKONZEPTE-ERP\Archiv\berichte\`), nicht mehr unter
`bildgrundlage/`. N-2 ist damit abgeschlossen; als Nächstes N-3 (Verschlüsselung, Frist), dann N-4.

## Antworten des Betriebs zum Bauplan N-3 (04.12.2026)

Bauplan N-3 (kurz, Stand 3110a83e, `bildgrundlage/bauplan_n3_3110a83e.txt`, nach der Bestätigung von NAS-5 und NAS-7 ins Archiv der Berichte).

Ausgaben von Abschnitt 5 am Server: `/home/tobias` 750, `erp-data` 770, `backups` 775; 482 Einträge in erp-data mit Rechten für andere, 0 mit fremdem Besitzer
oder fremder Gruppe; die Gruppe tobias hat keine weiteren Mitglieder; UMask von erp, erp-webanfragen und erp-sicherung 0022, von erp-portalpost 0027; keine
Schlüsseldatei in erp-data, ERP_SECRET_KEY steht in .env (1); keine auffälligen Dateinamen in erp-data; `~/rechte-home.vor-n1b` 266 Zeilen; 108 GB frei,
backups 474 MB, die letzte Nacht rund 11 MB; age 1.2.1 als Paket verfügbar.

Entscheidungen:
- **NAS-4:** ja -- tägliche Stände 30 Tage, Monatsstände 12 Monate; die 12 Monate kommen in die Datenschutzerklärung.
- **NAS-6:** ja -- age mit zwei Schlüsselpaaren; A verschlossen im Büro, B beim Betreiber zu Hause. **Abweichung des Betriebs vom Vorschlag:** B kommt nie
  auf den Server -- B wird am Rechner geprüft (eine Sicherungsdatei mit age.exe entschlüsseln), nur A kurz im tmpfs des Servers für die
  Probe-Wiederherstellung. Für das Erzeugen am Rechner: Schritte für Windows (age von der offiziellen Release-Seite, Prüfsumme vergleichen, keine Ausnahme im
  Virenschutz).
- **NAS-9:** ja, unter den drei Bedingungen (sieben Nächte verschlüsselt ohne Hinweis, Probe-Wiederherstellung samt B, A und B verwahrt).
- **NAS-5, NAS-7:** folgen nach dem Blick in UGOS.
- **N-3a** jetzt bauen wie Abschnitt 2, zusätzlich: eine Schreibprobe in `update.sh` bzw. `pruefe_einheiten.py` für jeden Ordner in erp-data, in den tobias
  nicht schreiben kann (Anlass: `project_files` ohne u+w seit dem Umzug, 500 beim Hochladen am 03.12.2026); backups auf 750, die ACL für nasbackup bleibt
  wirksam (Abholung danach prüfen); danach `~/rechte-home.vor-n1b` löschen. Danach N-3b. Server-Schritte wie vereinbart (voller Pfad, Sicherung und `diff -u`,
  PGOPTIONS).

## Umsetzung 1.11.75 (N-3a: Rechte in erp-data und im Ordner der Sicherungen)

### Was gebaut ist

- **Ablage 0440:** `app/sent_documents.py::store_sent_document()` und `app/acceptances.py::_write_file()` setzen eine abgelegte Datei schreibgeschützt nur für
  Besitzer und Gruppe (`S_IREAD | S_IRGRP`); bis 1.11.74 dazu `S_IROTH` (0444). Andere Stellen unter `app/` setzen keinen Modus mit Rechten für andere
  (`portal_kopien.py` 0640).
- **UMask 0027:** `scripts/server/erp-webanfragen.service` und `erp-sicherung.service` bekommen `UMask=0027` (wie `erp-portalpost`); `erp-portal` hat 0077.
  Für `erp.service` (von Hand eingerichtet, S6b, nicht im Repo) die Ergänzung `scripts/server/erp.service.d/umask.conf` (`[Service]` / `UMask=0027`), Ort
  `/etc/systemd/system/erp.service.d/umask.conf`, in `pruefe_einheiten.py::DATEIEN` mit dem Befehl `sudo install -D -m 644 -o root -g root … && sudo
  systemctl daemon-reload && sudo systemctl restart erp`.
- **Ordner in `pruefe_einheiten.py`** (`ordner_pruefen()`, nach den Dateien, eigene Zusammenfassung „Ordner: …“, ein Befund heißt Rückgabe 1):
  - Schreibprobe: jeder Ordner in erp-data (auch erp-data selbst), in den der aufrufende Benutzer nicht schreiben und nicht hinein kann -- über access(2)
    (`os.access(W_OK | X_OK)`, berücksichtigt ACL und nur lesbare Mounts), es wird nichts geschrieben; ein Ordner, den os.walk nicht lesen kann, steht mit
    „(nicht lesbar: …)“ dabei. Höchstens 20 namentlich, dann „… und N weitere“, darunter der Befehl zum Beheben.
  - Rechte für andere: die Zahl der Einträge in erp-data (Ordner und Dateien, ohne Verknüpfungen) mit einem Bit für andere, ohne Namen, mit
    `chmod -R o-rwx /home/tobias/erp-data`.
  - backups: genau 0750, sonst die Meldung mit `chmod 750` und dem Hinweis auf die Maske der ACL.
  - Als root ohne Aussage (root darf überall schreiben): dann statt der Schreibprobe eine Meldung „bitte als tobias aufrufen (wie update.sh)“. Unter Windows
    (nur Tests) ohne eingespeiste Rechte „Ordner: nicht geprüft (nur unter Linux)“.

### Abweichungen vom Bauplan und vom Auftrag

1. Zusätzlich zur Schreibprobe meldet `pruefe_einheiten.py` die Einträge in erp-data mit Rechten für andere und backups ungleich 0750 -- im Bauplan nur als
   einmalige Bereinigung am Server, im Auftrag nur die Schreibprobe. Grund: sonst fiele die Bereinigung unbemerkt zurück (ein Dienst ohne UMask, ein
   `chmod` von Hand).
2. Die Schreibprobe schreibt nicht (access(2) statt einer Probedatei je Ordner): `pruefe_einheiten.py` schreibt nach der Vorgabe vom 25.11.2026 nichts, und
   access(2) sieht auch ACL und nur lesbare Mounts. Sie meldet zusätzlich Ordner, in die der Benutzer nicht hinein kann.
3. Ein Befund an den Ordnern ergibt Rückgabe 1 wie eine abweichende Einheit; `update.sh` (nicht im Repo) schreibt dann seine Zeile „!!! Einheiten weichen vom
   Repo ab (oben)“ -- der Text passt nicht ganz, die Zeilen darüber nennen den Befund.
4. Der Wächter verlangt die UMask ohne Rechte für andere in jeder Einheit mit eigenem Benutzer (auch `erp-portal` unter dkportal), der Bauplan nannte nur die
   Einheiten unter tobias.
5. Die Probe „ein Versand -> Ablage 0440“ aus dem Bauplan steht in den Server-Schritten nicht als eigener Versand (der ginge an einen Kunden bzw. schriebe ein
   Dokument fest): die nächste abgelegte Datei prüft `pruefe_einheiten.py` beim nächsten Einspielen mit; geprüft ist 0440 in den Tests.
6. An der Gruppe ändert sich nichts (erp-data 770, Gruppe tobias ohne weitere Mitglieder): `chmod -R o-rwx` nimmt nur die Rechte für andere.

### Festlegungen 1.11.75 (Bitte bestätigen)

1. Die Ablage (Versand und Abnahme) legt jede Datei schreibgeschützt nur für Besitzer und Gruppe an (0440); kein Modus unter `app/` gibt anderen ein Recht.
2. Jede Einheit des Repos mit eigenem Benutzer hat eine UMask ohne Rechte für andere: `erp-webanfragen` und `erp-sicherung` 0027 (neu), `erp-portalpost` 0027,
   `erp-portal` 0077.
3. `erp.service` bekommt `UMask=0027` über die Ergänzung `scripts/server/erp.service.d/umask.conf` -> `/etc/systemd/system/erp.service.d/umask.conf`; die
   Einheit selbst bleibt von Hand; `pruefe_einheiten.py` vergleicht die Ergänzung wie die übrigen Dateien.
4. `pruefe_einheiten.py` meldet jeden Ordner in erp-data, in den der aufrufende Benutzer nicht schreiben oder nicht hinein kann (access(2), schreibt nichts),
   höchstens 20 namentlich, mit dem Befehl zum Beheben.
5. `pruefe_einheiten.py` meldet die Zahl der Einträge in erp-data mit Rechten für andere, ohne Namen, mit `chmod -R o-rwx`.
6. `pruefe_einheiten.py` meldet backups, wenn der Ordner nicht genau 0750 hat.
7. Als root gibt die Schreibprobe keine Aussage und meldet das; unter Windows ohne eingespeiste Rechte „Ordner: nicht geprüft (nur unter Linux)“.
8. Ein Befund an den Ordnern ergibt Rückgabe 1.
9. Am Server einmal: `chmod -R o-rwx /home/tobias/erp-data` (Besitzer, Gruppe und Schreibschutz der Ablage bleiben), `chmod 750 /home/tobias/backups`,
   Probe der Abholung, danach `~/rechte-home.vor-n1b` löschen.

### Tests und Prüfung 1.11.75

- Neu `tests/test_v864_rechte_erp_data.py` (26): Ablage des Versands und der Abnahme setzen 0440 (über das echte `os.chmod`, aufgezeichnet); Wächter ohne
  Rechte für andere unter `app/` samt Selbstprobe (8 Fälle); jede Einheit mit Benutzer hat eine UMask ohne Rechte für andere; die Ergänzung zu `erp.service` und
  ihr Eintrag in `DATEIEN`; `ordner_pruefen()` mit eingespeisten Rechten: alles gut (nichts geändert), Ordner ohne Schreibrecht, erp-data selbst und ein nicht
  lesbarer, höchstens 20, Rechte für andere ohne Verknüpfungen, backups genau 0750 (4 Fälle), Ordner fehlen, als root, unter Windows nicht geprüft, Rückgabe 1
  und die Zusammenfassung in `main()`.
- Angepasste Erwartungen in `tests/test_v819_einheiten_vergleichen.py`:
  - `DATEIEN` (Liste im Test): alt 6 Dateien, neu 7 (dazu `erp.service.d/umask.conf`); `test_die_dateien_des_repos` mit ihrem Ort.
  - `ALLES_GLEICH`: alt zwei Zeilen, neu drei (dazu „Ordner: in erp-data jeder Ordner beschreibbar, nichts für andere; backups 0750.“).
  - `test_abweichung_und_fehlende_mit_befehl_nichts_installiert`: alt die letzten zwei Zeilen, neu die letzten drei (mit „Ordner: …“).
  - `test_datei_weicht_ab_mit_befehl`: alt „Dateien: 6 im Repo …“, neu „Dateien: 7 im Repo …“ und die Zeile „Ordner: …“; ein Fall mehr (die Ergänzung).
  - `test_als_kindprozess_wie_update_sh`: alt die Ausgabe = `ALLES_GLEICH`, neu die dritte Zeile unter Windows „Ordner: nicht geprüft (nur unter Linux).“, unter
    Linux wie `ALLES_GLEICH` (die Wurzel legt erp-data und backups mit 0750 an).
  - Nur der Aufbau: die Aufrufe von `main()` im Test bekommen eingespeiste Rechte (`GUT`), `_wurzel()` legt erp-data/project_files und backups an.

### Gegenproben 1.11.75

Je Festlegung `gegenprobe_11175.py` (außerhalb des Repos): Stelle mit Marker `GEGENPROBE` ausgehebelt, `test_v864` (und wo genannt `test_v819`) laufen lassen,
Datei danach byte-gleich zurück (SHA-256 geprüft), am Ende kein Marker unter `app/`. 15, alle rot aus dem geprüften Grund.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1a | 1 | Ablage des Versands wieder 0444 | `test_ablage_des_versands_…`, Wächter |
| 1b | 1 | Ablage der Abnahme wieder 0444 | `test_ablage_der_abnahme_…`, Wächter |
| 2a | 2 | erp-webanfragen ohne UMask | `test_jede_einheit_mit_benutzer_…` |
| 2b | 2 | erp-sicherung mit UMask 0022 | `test_jede_einheit_mit_benutzer_…` |
| 3a | 3 | Ergänzung zu erp.service mit 0022 | `test_ergaenzung_zu_erp_service` |
| 3b | 3 | Ergänzung nicht in `DATEIEN` | v864 (2), v819 (15) |
| 4a | 4 | Schreibprobe aus | v864 (3) |
| 4b | 4 | nicht lesbare Ordner übergangen | `test_der_datenordner_selbst_und_nicht_lesbare` |
| 4c | 4 | alle Ordner genannt, ohne Grenze | `test_hoechstens_zwanzig_ordner_genannt` |
| 5a | 5 | Rechte für andere nicht gezählt | `test_eintraege_fuer_andere_ohne_verknuepfungen` |
| 5b | 5 | Verknüpfungen mitgezählt | `test_eintraege_fuer_andere_ohne_verknuepfungen` |
| 6 | 6 | backups nur auf Rechte für andere geprüft | `test_backups_genau_0750` (0700, 0770) |
| 7a | 7 | als root trotzdem Schreibprobe | `test_als_root_ohne_aussage` |
| 7b | 7 | unter Windows trotzdem geprüft | `test_ohne_linux_nicht_geprueft`, v819 Kindprozess |
| 7c | 8 | Befund an den Ordnern ohne Rückgabe 1 | `test_main_meldet_befund_mit_rueckgabe_1` |
| -- | 9 | -- | keine Gegenprobe möglich: Schritte am Server; geprüft dort mit den Zählungen und der Abholung (Server-Schritte N-3a) |

## Umsetzung 1.11.76 (N-3b, Teil 1: Verschlüsselung in backup.sh)

### Was gebaut ist

- **`scripts/server/backup.sh`** (installiert von Hand als `/home/tobias/backup.sh`):
  - Zuerst, vor dem Auszug: die Empfänger (`empfaenger_pruefen()`): `/etc/dk-sicherung/empfaenger.txt` da, genau zwei verschiedene Zeilen `age1[0-9a-z]+`
    (Kommentare mit `#` und leere Zeilen zählen nicht; Python prüft die rohen Bytes -- kein CR, kein Leerzeichen, dieselbe Regel wie
    `pruefe_einheiten.py::empfaenger_bereit()`; grep behandelt ein CR je nach System anders), und age verschlüsselt für beide zusammen (`printf probe | age -R … > /dev/null`) -- das prüft auch,
    ob die installierte Fassung von age die Art der Schlüssel kennt; Post-Quanten- und klassische Schlüssel gemischt lehnt age selbst ab. Dann `.env` lesbar.
    Sonst Rückgabe 1 mit „FEHLER: … -- Sicherung <Stempel> nicht angelegt“, nichts entsteht; der Status trägt rc 1 (Hinweis auf „Start“, Mail).
  - Der Auszug wie bisher, nach der Prüfung „dump complete“ mit `gzip -n` komprimiert (ersetzt den Klartext) und mit `gzip -t` geprüft; das Archiv von
    erp-data wie bisher (`tar` Code 1 geduldet, `gzip -t`).
  - Verschlüsselt mit `age -R /etc/dk-sicherung/empfaenger.txt` (jede Datei für beide, jeder allein öffnet sie): Auszug und Archiv, der Klartext gleich
    danach gelöscht; dazu `/home/tobias/erp/.env` als `env_<Stempel>.age` (nur verschlüsselt, nie gelesen).
  - `kopf_pruefen()`: jede Datei beginnt mit `age-encryption.org/v1` und nennt genau zwei Empfänger (`X25519` oder `mlkem768x25519`), sonst Abbruch vor
    chmod, setfacl und mv.
  - Freigegeben (640, ACL für nasbackup) und abgelegt werden nur die drei `.age`-Dateien. Der EXIT-Trap löscht bei jedem Ende alles dieses Laufs im
    Zwischenordner (`rm -f -- "$TMP"/*_"$STAMP".*`), danach der Status; die Regel „älter als 120 Minuten“ bleibt für hart abgebrochene Läufe.
  - Fester Suchpfad `PATH=/usr/local/bin:/usr/bin:/bin` (crontab kennt `/usr/local/bin` nicht).
  - Die alten unverschlüsselten Sicherungen am Server laufen nach der bisherigen Frist (14 Tage) aus; auf dem NAS bleiben sie bis N-3c (NAS-9).
- **`scripts/server/sicherung-empfaenger.txt`** (neu): die beiden öffentlichen Schlüssel, Ort `/etc/dk-sicherung/empfaenger.txt` (root:root 644), vorerst nur
  Kommentare -- die Schlüssel erzeugt der Betrieb (Schritte am Rechner), sie kommen als Nachtrag ins Repo. Neu `.gitattributes`: die Datei auch unter
  Windows mit LF (`text eol=lf`; hier steht `core.autocrlf=true`, eine frische Arbeitskopie bekäme sonst CR, und die Prüfungen nehmen die rohen Bytes).
- **`scripts/pruefe_einheiten.py`**: die Empfängerdatei in `DATEIEN`; `empfaenger_bereit()` -- solange im Repo keine zwei Empfänger stehen, nennt die Meldung
  für backup.sh und die Empfängerdatei statt des Befehls „Übernehmen: noch nicht -- im Repo stehen noch keine zwei Empfänger …“.
- **Tests** über `tests/sicherung_welt.py` (aus test_v851 herausgezogen) mit dem echten age (siehe CLAUDE.md, „age in Tests“).

### Frage N3b-1: welche Fassung von age am Server (entschieden am 07.12.2026: Variante 2, siehe unten)

Neu seit dem Bauplan: auf der Release-Seite ist seit 01.12.2026 **age 1.4.0** die aktuelle Fassung -- `age-keygen` erzeugt dort ab Werk Post-Quanten-Schlüssel
(ML-KEM-768 + X25519, Empfänger `age1pq1…` rund 2.000 Zeichen, geheime Zeile `AGE-SECRET-KEY-PQ-1…` rund 75 Zeichen); jede Verwendung eines klassischen
Schlüssels quittiert 1.4.0 mit einer Warnung („could be decrypted by a future quantum computer“), und laut README werden künftige Fassungen das Verschlüsseln
für klassische Schlüssel sperren. Das Paket in Ubuntu 26.04 ist **age 1.2.1** -- es kennt nur klassische Schlüssel (Post-Quanten erst ab 1.3 oder mit der
Erweiterung age-plugin-pq). Für die Windows-Datei von 1.2.1 zeigt GitHub keine Prüfsumme an (nur einen Sigsum-Beleg), für 1.4.0 schon.

- Variante 1: am Server das Paket 1.2.1 (apt, Updates über Ubuntu), klassische Schlüssel (`age-keygen -pq=false` mit 1.4.0 am Rechner). Einfach; aber die
  Schlüssel müssen ersetzt werden, sobald der Server ein age bekommt, das für klassische Schlüssel nicht mehr verschlüsselt (frühestens mit der nächsten
  Ubuntu-Fassung), und die Sicherungen gelten als für einen künftigen Quantenrechner angreifbar.
- Variante 2 (Vorschlag): am Server age 1.4.0 von der Release-Seite (`age-v1.4.0-linux-amd64.tar.gz`, SHA-256 gegen die Angabe von GitHub, nur `age` nach
  `/usr/local/bin`, root:root 755), Post-Quanten-Schlüssel. Die Schlüssel halten über Jahre; dafür ein Programm außerhalb von apt -- Updates von Hand, und
  `pruefe_einheiten.py` würde seine Prüfsumme gegen einen Wert im Repo vergleichen (kleiner Nachtrag, erst nach der Entscheidung).

backup.sh ist für beide gebaut (der feste Suchpfad nimmt `/usr/local/bin` vor `/usr/bin`); die Tests laufen mit beiden Arten von Schlüsseln.

### Abweichungen vom Bauplan und vom Auftrag

1. Die Tests laufen mit age 1.4.0 von der Release-Seite (lokal unter `%LOCALAPPDATA%\age-portable`, Prüfsumme gegen GitHub), nicht mit der Fassung 1.2.1 des
   Pakets am Server -- und mit beiden Arten von Schlüsseln. Grund: siehe Frage N3b-1.
2. backup.sh ruft age über einen festen Suchpfad (`/usr/local/bin` vor `/usr/bin`) statt eines festen Pfads -- bis zur Antwort auf N3b-1 passt er zu beiden
   Varianten.
3. Die Empfängerdatei kommt ohne Schlüssel ins Repo; die Schlüssel folgen als Nachtrag, sobald der Betrieb sie erzeugt hat (Bauplan: Schlüssel ins Repo --
   unverändert, nur später).
4. Neu, nicht im Bauplan: `pruefe_einheiten.py` nennt für backup.sh und die Empfängerdatei „noch nicht“, solange im Repo keine zwei Empfänger stehen.
5. Neu, nicht im Bauplan: der Kopf jeder verschlüsselten Datei wird geprüft (genau zwei Empfänger), und ein SSH-Schlüssel gilt nicht als Empfänger (age
   nähme ihn neben einem klassischen Schlüssel).
6. Die Probe-Wiederherstellung und die Server-Schritte N-3b (Bauplan: Teil von N-3b) folgen nach der Antwort auf N3b-1 und den Schlüsseln -- vorher ließe sich
   nichts davon ausführen. Die Schritte am Rechner (Windows) liegen bei: `bildgrundlage/schritte_schluessel_windows_n3b.txt`.
7. Umgesetzt nach der Vorgabe des Betriebs (Abweichung vom Vorschlag des Bauplans): B kommt nie auf den Server -- backup.sh braucht nur die öffentlichen
   Schlüssel, B wird am Rechner an einer echten Sicherung geprüft (`age -d -i … -o NUL`), nur A kurz für die Probe in den Arbeitsspeicher des Servers.
8. Neu, nicht im Bauplan: die erste `.gitattributes` des Repos, nur für die Empfängerdatei (`text eol=lf`).

### Festlegungen 1.11.76 (Bitte bestätigen)

1. backup.sh verschlüsselt jede Sicherung mit age für genau die zwei Empfänger aus `/etc/dk-sicherung/empfaenger.txt`; jeder allein öffnet jede Datei.
2. Abgelegt werden nur `db_<Stempel>.sql.gz.age`, `data_<Stempel>.tar.gz.age` und `env_<Stempel>.age`; der Auszug wird vor dem Verschlüsseln mit `gzip -n`
   komprimiert und mit `gzip -t` geprüft, die bisherigen Prüfungen bleiben davor.
3. `/home/tobias/erp/.env` geht verschlüsselt mit, wird nie gelesen; fehlt sie oder ist sie nicht lesbar, bricht die Sicherung vor dem Auszug ab.
4. Vor allem anderen prüft backup.sh die Empfänger: genau zwei verschiedene Zeilen `age1…` (keine SSH-Schlüssel, kein CR, kein Leerzeichen), und age verschlüsselt für beide; sonst
   Rückgabe 1, nichts angelegt, Status mit rc 1.
5. Nach dem Verschlüsseln nennt der Kopf jeder Datei genau zwei Empfänger, sonst Abbruch vor der Freigabe.
6. Klartext nur im Zwischenordner während des Laufs; nach dem Verschlüsseln sofort gelöscht, bei jedem Ende räumt der EXIT-Trap alles dieses Laufs weg.
7. backup.sh setzt den Suchpfad fest auf `/usr/local/bin:/usr/bin:/bin`.
8. Die Empfängerdatei liegt im Repo (`scripts/server/sicherung-empfaenger.txt`, root:root 644 am Server) und steht in `DATEIEN`; ohne zwei Empfänger im Repo
   nennt `pruefe_einheiten.py` für backup.sh und die Empfängerdatei „noch nicht“ statt des Befehls; sie hat in jeder Arbeitskopie LF (`.gitattributes`).
9. Keine Datei des Repos enthält einen privaten Schlüssel von age (Wächter über alle Dateien, die git kennt oder kennen würde).
10. Die Tests von backup.sh laufen mit dem echten age (beide Arten von Schlüsseln), ohne age übersprungen; age liegt nicht im Repo.

### Tests und Prüfung 1.11.76

- Neu `tests/sicherung_welt.py`: die Testwelt von backup.sh (aus test_v851), mit der Hülle um das echte age (zählt die Aufrufe; zwei Schalter verschlüsseln nur
  für einen Empfänger bzw. kopieren Klartext -- für die Prüfung des Kopfs).
- Neu `tests/test_v865_sicherung_verschluesselt.py` (28 Tests): Rundreise mit Post-Quanten- und mit klassischen Schlüsseln -- jede Datei mit A und mit B
  entschlüsselt und mit dem Original verglichen, Kopf mit zwei Empfängern, ein fremder Schlüssel öffnet nichts, setfacl nur für die drei `.age`; ohne zwei
  gültige Empfänger entsteht nichts (11 Fälle: keine Datei, die Datei des Repos, einer, drei, zweimal derselbe, privater Schlüssel, CRLF, Leerzeichen, gemischt,
  kaputt, SSH-Schlüssel neben einem klassischen -- jedes Mal kein Aufruf von pg_dump, nichts abgelegt, nichts liegen geblieben, Status rc 1); `.env` fehlt; Abbruch nach dem Auszug
  lässt keinen Klartext; Kopf mit einem Empfänger bzw. Klartext bricht ab; Aufbau und Reihenfolge von backup.sh; kein privater Schlüssel im Repo; die
  Empfängerdatei im Repo; `pruefe_einheiten.py` (DATEIEN, „noch nicht“ in 7 Fällen).
- Angepasste Erwartungen in `tests/test_v851_sicherung_status.py`:
  - `test_sicherung_gelingt_mit_status`: alt abgelegt `data_<S>.tar.gz`, `db_<S>.sql`; neu `data_<S>.tar.gz.age`, `db_<S>.sql.gz.age`, `env_<S>.age`.
  - `test_aufbau_von_backup_sh`: alt die Zeilen `chmod 640`/`setfacl` mit `db_<S>.sql` und `data_<S>.tar.gz`, neu mit den drei `.age`; alt „`.env` kommt nicht
    vor“, neu „`.env` nur als `ENV_DATEI=…`, nie gelesen“; alt der EXIT-Trap beginnt mit `status_schreiben`, neu mit dem Löschen im Zwischenordner davor.
  - Nur der Aufbau: die Testwelt aus `tests/sicherung_welt.py` mit zwei Testschlüsseln; die Tests von backup.sh brauchen age (ohne übersprungen).
- Angepasste Erwartungen in `tests/test_v819_einheiten_vergleichen.py`: `DATEIEN` alt 7, neu 8 (dazu `sicherung-empfaenger.txt` mit Ort); `test_datei_weicht_ab_mit_befehl`
  alt „Dateien: 7 im Repo“, neu die Zahl aus der Liste; für backup.sh alt der Befehl `cp …`, neu ohne zwei Empfänger im Repo „noch nicht …“ (mit ihnen wieder
  `cp …`); ein Fall mehr (die Empfängerdatei).
- **Nachtrag (Endlauf auf 35eea10d, ein Test rot):** `test_aufbau` (v865) verlangte „kein CR“ in backup.sh. In einer frischen Arbeitskopie unter Windows
  (`core.autocrlf=true`) hat die Datei CRLF -- im Repo und am Server LF. Der Test liest sie seither wie die Testwelt (`sicherung_welt.welt_bauen()`) und
  v851: CRLF zu LF. Angepasste Erwartung: `test_aufbau` alt „kein CR in backup.sh (Arbeitskopie)“, neu „CRLF der Arbeitskopie zu LF, dann dieselben Prüfungen“.
  Die Commit-Kette kopiert die Dateien der Hauptkopie (dort LF) in ihre Arbeitskopie und sah es deshalb nicht; erst der Endlauf auf einer frisch
  ausgecheckten Arbeitskopie. An backup.sh ändert sich nichts. Geprüft in einer Wegwerf-Arbeitskopie auf 35eea10d (backup.sh dort CRLF): v865 mit
  dem alten Test rot an `test_aufbau`, mit dem neuen grün.

### Gegenproben 1.11.76

Je Festlegung `gegenprobe_11176.py` (außerhalb des Repos): Stelle mit Marker `GEGENPROBE` ausgehebelt, die genannten Tests laufen lassen, Datei danach
byte-gleich zurück (SHA-256 geprüft), am Ende kein Marker unter `app/` und `scripts/server/`.

18 Gegenproben, alle rot aus dem geprüften Grund. 4a, 4c und 4d nach der Änderung des Falls „SSH-Schlüssel“ (jetzt neben einem klassischen Empfänger –
neben einem Post-Quanten-Schlüssel lehnt age die Mischung selbst ab, der Fall prüfte dort die Form nicht) wiederholt: 4d zusätzlich rot an diesem Fall.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | 1 | nur für den ersten Empfänger verschlüsselt | `test_rundreise_mit_a_und_b` (pq, klassisch: B öffnet nicht, Kopf mit einem Empfänger), `test_aufbau` |
| 2a | 2 | Auszug nicht mit gzip komprimiert | `test_rundreise_mit_a_und_b` (2), `test_aufbau` |
| 2b | 6 | Klartext erst am Ende gelöscht | `test_aufbau` (Löschen gleich nach dem Verschlüsseln) |
| 3a | 3 | `.env` nicht in der Sicherung (Kopie des Archivs als `env_<S>.age`) | `test_rundreise_mit_a_und_b` (2), `test_aufbau` |
| 3b | 3 | fehlende `.env` erst nach dem Auszug bemerkt | `test_env_fehlt` (pg_dump lief), `test_aufbau` |
| 4a | 4 | Empfänger nicht geprüft | alle 11 Fälle von `test_ohne_zwei_gueltige_empfaenger_entsteht_nichts`, Rundreise (2), `test_aufbau` |
| 4b | 4 | zwei gleiche Empfänger zugelassen | `…[zweimal derselbe]` |
| 4c | 4 | ohne Probe mit age | Rundreise (2, Zahl der Aufrufe von age), `…[Post-Quanten und klassisch gemischt]`, `…[kaputter Empfänger]` |
| 4d | 4 | jede Zeile als Empfänger (ohne Form `age1…`) | `…[Zeilenende CRLF]`, `…[SSH-Schlüssel statt age1]` |
| 5 | 5 | Kopf nicht geprüft | `test_kopf_mit_einem_empfaenger_oder_klartext_bricht_ab` (2), `test_aufbau` |
| 6 | 6 | EXIT-Trap räumt den Zwischenordner nicht | `test_abbruch_nach_dem_auszug_laesst_keinen_klartext`, Kopf (2), `test_aufbau`; v851 `test_aufbau_von_backup_sh` |
| 7 | 7 | ohne festen Suchpfad | v865 (18: die Testwelt verlangt die Zeile, `test_aufbau`) – das Verhalten unter cron (ohne `/usr/local/bin`) lässt sich unter Windows nicht nachstellen, geprüft ist die Zeile |
| 8a | 8 | Empfängerdatei nicht in `DATEIEN` | v865 (8), v819 (12) |
| 8b | 8 | Befehl auch ohne Empfänger im Repo | `test_noch_ohne_empfaenger_kein_befehl` (6) |
| 8c | 8 | Empfänger im Repo ohne Prüfung der Form | `test_noch_ohne_empfaenger_kein_befehl` (3: zweimal derselbe, CRLF, privater Schlüssel) |
| 8d | 8 | `.gitattributes` ohne die Regel (nach dem Commit, in einer Wegwerf-Arbeitskopie auf 35eea10d mit `core.autocrlf=true`, Datei neu ausgecheckt) | `test_empfaengerdatei_im_repo` (die Datei bekam CRLF); mit der Regel grün |
| 9 | 9 | privater Schlüssel (klassisch, frisch erzeugt) in einer neuen Datei unter `scripts/server/` | `test_kein_privater_schluessel_im_repo` |
| – | 10 | – | keine Gegenprobe: Arbeitsweise der Tests (mit echtem age, ohne übersprungen) – belegt dadurch, dass jede Gegenprobe oben mit dem echten age rot wird |

### Wiederherstellen aus der verschlüsselten Sicherung (ab 1.11.76)

Schlüssel A oder B (Datei vom Stick) kommt am Server nur in den Arbeitsspeicher und wird danach gelöscht. **Seit 07.12.2026 (Betreibervorgaben) so:**

1. Am Server vorher den Swap prüfen: `swapon --show`. Zeigt er eine Zeile (am Server seit jeher `/swapfile`, 2 GB), für die Dauer abschalten -- sonst
   könnte der Kernel Seiten von `/dev/shm` samt Schlüssel und Daten auf die Platte auslagern: `free -m` (der belegte Swap muss in den verfügbaren
   Arbeitsspeicher passen, sonst nicht abschalten und zuerst klären), dann `sudo swapoff -a && swapon --show` (keine Zeile mehr).
2. Am Rechner vorher prüfen: Einstellungen → System → Zwischenablage -- „Zwischenablageverlauf“ und „Teilen über Geräte“ aus.
3. Die Schlüsseldatei nie in einem Editor öffnen (der Windows-Editor stellt Inhalte wieder her). Nur die geheime Zeile per PowerShell in die
   Zwischenablage (Laufwerk und Name der Datei auf dem Stick anpassen):
   `Get-Content E:\<Datei des Schlüssels> | Where-Object { $_ -like 'AGE-SECRET-KEY-PQ-1*' } | Set-Clipboard`
4. Am Server verdeckt einfügen, dann Enter (die Zeile erscheint nicht):
   `install -d -m 700 /dev/shm/dk-schluessel && (umask 077 && IFS= read -rs Z && printf '%s\n' "$Z" > /dev/shm/dk-schluessel/k.txt); echo`
5. Gleich danach am Rechner die Zwischenablage überschreiben: `Set-Clipboard -Value 'leer'`.
6. Am Ende am Server: `shred -u /dev/shm/dk-schluessel/k.txt; rmdir /dev/shm/dk-schluessel`, dazu alles Zurückgespielte aus `/dev/shm` löschen; erst
   danach den Swap wieder an: `sudo swapon -a && swapon --show` (die Zeile von vorher).

`S` ist der Stempel der Sicherung.

- Datenbank (in eine leere Datenbank): `age -d -i /dev/shm/dk-schluessel/k.txt db_$S.sql.gz.age | gunzip | psql -v ON_ERROR_STOP=1 -d <leere Datenbank>`
- Dateien: `age -d -i /dev/shm/dk-schluessel/k.txt data_$S.tar.gz.age | tar xzf - -C <Ziel>` (legt `erp-data` an)
- Umgebung: `age -d -i /dev/shm/dk-schluessel/k.txt -o <Ziel>/.env env_$S.age && chmod 600 <Ziel>/.env`

Die vollständige Probe-Wiederherstellung (Wegwerf-Datenbank, Vergleich von Revision, Zeilen je Tabelle und Ablage) steht in den Server-Schritten
N-3b, Schritt 6 (`server_schritte_n3b_3a49d6c4.txt`, nach dem Einspielen im Archiv der Berichte) -- für eine künftige Probe als Vorlage, Swap und
Schlüssel wie oben (1 bis 6).
Seit 1.11.77: `age` ist am Server `/usr/local/bin/age` (1.4.0, im Suchpfad vor `/usr/bin`) -- das Paket aus Ubuntu (1.2.1) öffnet die
Post-Quanten-Schlüssel nicht. Außerhalb des Servers age 1.4.0 oder neuer.


## Ergänzung des Betriebs zu NAS-5 und NAS-7 (Blick in UGOS, 04.12.2026)

Befund in UGOS (Betreiberangabe):
- Sync & Backup kennt drei Modi, wählbar nur beim Anlegen einer Aufgabe: „Schrittweise Sicherung“ (heute; Gelöschtes bleibt im Ziel), „Imagesicherung“ (Ziel =
  Abbild der Quelle, was in der Quelle fehlt, wird im Ziel gelöscht), „Sicherung mehrerer Versionen“ (je Lauf ein Versionsordner; keine Frist dafür gefunden).
- „Versionsaufbewahrung“ gilt nur für Synchronisationsaufgaben, die „Reinigungsrichtlinie“ nur für Übertragungsprotokolle.
- Snapshot-App 1.15.0.0014 im App Center (nicht installiert); Schnappschüsse nur für ganze Benutzer- oder freigegebene Ordner. Volume Btrfs, RAID 1,
  2 × 3,6 TB, 178 GB belegt. Papierkorb je freigegebenem Ordner mit Bereinigungsplan.
- Benachrichtigungen nur in UGOS (je App ein Schalter), keine Mail; keine UGREEN-App auf dem Handy.
- Der Assistent der Aufgabe hat beim Aufklappen von /home/ zwei Ablehnungen ausgelöst (04.12. 17:45 UTC, grund=ausserhalb) -- erwartet, keine Aufgabe angelegt.
  Bis zur nächsten Abholung zeigt „Start“ dazu „Ablehnungen“ (und die Prüfung kann einmal mailen); nach der Abholung zählen sie nicht mehr.

Entscheidungen:
- **NAS-5: F2 mit Imagesicherung.** backup.sh hält am Server 30 tägliche und 12 monatliche Stände. Auf dem NAS eine neue Aufgabe „Imagesicherung“ in einen
  eigenen freigegebenen Ordner; für diesen Ordner die Snapshot-App täglich, Aufbewahrung 30 Tage. Zu prüfen: welche Optionen die Imagesicherung an den Wächter
  schickt, und den Wächter nur so weit erweitern, dass gelöscht nur innerhalb von --confine-root wird. Alte Aufgabe und alter Ordner laufen unter NAS-9. Für
  die Datenschutzerklärung: höchstens 13 Monate (12 Monate + 30 Tage Schnappschüsse).
- **NAS-7: keine App.** Statt dessen auf „Start“ für Admins einmal pro Woche (montags) der Hinweis „Meldungen des NAS ansehen“ mit „Erledigt“.
- Reihenfolge bleibt: N-3a, N-3b, dann N-3c mit den Schritten in UGOS (Ordner anlegen, Snapshot-App installieren und einrichten, neue Aufgabe, alte löschen,
  ohne Daten im Ziel zu löschen) -- die UGOS-Schritte als „nur Klicks“, vom Betrieb vorher geprüft.

Erste Prüfung der Optionen (Quelltext rsync 3.5.2, `options.c`, `server_options()`, für N-3c): die Optionen zum Löschen (`--delete`, `--delete-before`,
`-during`, `-delay`, `-after`, `--delete-excluded`, `--force`, `--max-delete`) schickt der Client nur, wenn er selbst sendet (`if (am_sender)`). Beim Abholen
sendet der Server, das NAS empfängt und löscht in seinem Ziel -- beim Wächter kommt dafür voraussichtlich keine Option an, er bräuchte dann keine Erweiterung.
Eine andere neue Option ist möglich (etwa `--ignore-errors`, die rsync unabhängig von der Richtung mitschickt); der Wächter lehnt jede unbekannte ab und
schreibt sie ins Journal. Belegt wird das in N-3c mit einem beobachteten Lauf der neuen Aufgabe, bevor am Wächter etwas geändert wird.


## Antworten des Betriebs vom 07.12.2026 (Bestätigung 1.11.75 und 1.11.76, Frage N3b-1)

- 1.11.75 und 1.11.76 bestätigt: die Festlegungen 1.11.75-1 bis -9 und 1.11.76-1 bis -10 sowie die Abweichungen. Bericht und Bauplan N-3 liegen seither im
  Archiv der Berichte (`bericht_11175_11176_9e6d24b5.txt`, `bauplan_n3_3110a83e.txt`).
- **N3b-1: Variante 2.** age 1.4.0 von der Release-Seite mit Prüfsumme nach `/usr/local/bin`, Post-Quanten-Schlüssel; update.sh vergleicht die Prüfsumme.
- Auf die Arbeitsliste (Archiv „Befund vor dem Echtbetrieb“, „Arbeitsliste“): der Befund an den Ordnern erscheint in update.sh unter „Einheiten weichen vom
  Repo ab“ -- eigener Text.
- N-3a wird am 07.12.2026 mit 4c6f15f5 eingespielt (1.11.76 noch nicht). Die Schlüssel erzeugt der Betrieb danach; die beiden Empfänger kommen dann.


## Umsetzung 1.11.77 (N-3b, Teil 2: age am Server mit Prüfsumme, nur Post-Quanten-Schlüssel)

### Was gebaut ist

- **`scripts/server/age.sha256`** (neu): zwei Zeilen im Format von `sha256sum` -- die Datei von der Release-Seite `age-v1.4.0-linux-amd64.tar.gz`
  (`63d2f666…650867cd`, wie die Schnittstelle von GitHub sie für die Release v1.4.0 im Feld „digest“ angibt, abgerufen am 07.12.2026) und `age/age` daraus
  (`6626cb0c…17f5707af`, gerechnet an der so geprüften Datei). Ohne Kommentar: am Server prüft `sha256sum -c /home/tobias/erp/scripts/server/age.sha256`
  im Ordner der heruntergeladenen und entpackten Datei beide Zeilen (vorgeführt hier mit `sha256sum` aus Git: beide „OK“). `.gitattributes` hält die Datei bei LF.
- **`scripts/pruefe_einheiten.py`**: `age_soll()` liest Fassung (aus dem Namen der Datei von der Release-Seite) und Prüfsumme von `age/age`; `age_pruefen()`
  vergleicht `/usr/local/bin/age` damit -- fehlt die Datei: „!!! age 1.4.0 ist nicht installiert (/usr/local/bin/age fehlt) -- Einrichtung in den
  Server-Schritten.“; weicht sie ab: Ist, Soll und „Neu einrichten wie in den Server-Schritten (Datei von der Release-Seite, sha256sum -c, install).“; nicht
  lesbar oder `age.sha256` nicht wie erwartet: je eine Zeile. Kein Befehl zum Übernehmen (die Einrichtung hat mehrere Schritte). Zusammenfassung zwischen
  „Dateien“ und „Ordner“: „age: /usr/local/bin/age mit der Prüfsumme aus dem Repo (1.4.0).“ bzw. „age: fehlt, weicht ab oder nicht geprüft -- nichts
  installiert.“; Rückgabe 1 bei jeder Meldung. `empfaenger_bereit()` zählt nur noch `age1pq1…`.
- **`scripts/server/backup.sh`**: `AGE=/usr/local/bin/age`, jeder Aufruf über `"$AGE"` (der feste Suchpfad bleibt für die übrigen Programme); fehlt die Datei,
  bricht die Sicherung vor dem Auszug ab („FEHLER: /usr/local/bin/age fehlt (age 1.4.0 von der Release-Seite) -- Sicherung <Stempel> nicht angelegt“).
  Empfänger nur `age1pq1…`; der Kopf jeder Datei genau zweimal `mlkem768x25519`, sonst „… ist nicht für genau zwei Post-Quanten-Empfänger verschlüsselt“.
- **Tests**: neu `tests/test_v866_age_pruefsumme.py`; angepasst `tests/test_v865_sicherung_verschluesselt.py`, `tests/test_v819_einheiten_vergleichen.py`,
  `tests/test_v864_rechte_erp_data.py`, `tests/sicherung_welt.py` (AGE zeigt auf die Hülle in bin/, neuer Schalter `DK_TEST_KLASSISCH`: verschlüsselt für zwei
  klassische Schlüssel).
- Außerhalb des Repos: die Schritte am Rechner (`bildgrundlage/schritte_schluessel_windows_n3b.txt`) nur noch mit Post-Quanten-Schlüsseln (ohne `-pq=false`;
  ein Schlüssel, der nicht mit `age1pq1` beginnt, heißt abbrechen).

### Abweichungen vom Auftrag

1. Neu, nicht ausdrücklich verlangt: backup.sh und `pruefe_einheiten.py` nehmen nur Post-Quanten-Empfänger (`age1pq1…`), und der Kopf jeder Datei muss zweimal
   ML-KEM-768 + X25519 nennen -- folgt aus „Post-Quanten-Schlüssel“; ein versehentlich klassischer Schlüssel (`-pq=false`, ein älteres age-keygen) fiele sonst
   nicht auf, age 1.4.0 verschlüsselt für zwei klassische Schlüssel ohne Fehler.
2. Neu, nicht ausdrücklich verlangt: backup.sh ruft age nur als `/usr/local/bin/age` statt über den Suchpfad -- so verschlüsselt genau die Datei, deren
   Prüfsumme update.sh vergleicht (bis 1.11.76 war der Suchpfad für beide Varianten offen).
3. Die Prüfsummen stehen in einer Datei des Repos (`scripts/server/age.sha256`, beide: die Datei von der Release-Seite und `age/age`), nicht im Skript --
   dieselbe Datei prüft die Einrichtung am Server mit `sha256sum -c`.
4. Bei einer Abweichung von age nennt die Meldung keinen Befehl zum Übernehmen (anders als bei den Dateien des Repos), nur die Server-Schritte.
5. Wie der Befund an den Ordnern erscheint auch die Meldung zu age in update.sh unter „Einheiten weichen vom Repo ab“ -- update.sh liegt nur auf dem Server;
   der eigene Text kommt mit dem Punkt der Arbeitsliste.

### Festlegungen 1.11.77 (Bitte bestätigen)

1. backup.sh ruft age nur als `/usr/local/bin/age` (`AGE=`), nie über den Suchpfad; fehlt die Datei, bricht die Sicherung vor dem Auszug ab, Status rc 1.
2. Empfänger sind nur Post-Quanten-Schlüssel: genau zwei verschiedene Zeilen `age1pq1…`, in backup.sh und in `pruefe_einheiten.py::empfaenger_bereit()`;
   zwei klassische X25519-Schlüssel gelten wie ein kaputter.
3. Nach dem Verschlüsseln nennt der Kopf jeder Datei genau zwei Empfänger, beide `mlkem768x25519`; jede andere Zeile „-> …“ bricht ab.
4. `pruefe_einheiten.py` (in update.sh) vergleicht die SHA-256 von `/usr/local/bin/age` mit der Zeile `age/age` aus `scripts/server/age.sha256`; fehlt die
   Datei, weicht sie ab oder ist sie nicht lesbar: Meldung ohne Befehl, Rückgabe 1, nichts geändert.
5. `scripts/server/age.sha256` hat genau zwei Zeilen im Format von `sha256sum`, ohne Kommentar: die Datei von der Release-Seite mit der Prüfsumme, die
   GitHub angibt, und `age/age` daraus; sonst meldet `pruefe_einheiten.py` „age nicht geprüft“.
6. `.gitattributes` hält `scripts/server/age.sha256` bei LF.
7. Die Zusammenfassung „age: …“ steht zwischen „Dateien“ und „Ordner“; stimmt die Prüfsumme, nennt sie die Fassung.
8. Eine neue Fassung von age heißt: neue `age.sha256` im Repo (beide Zeilen, die erste gegen die Angabe von GitHub), dann die Einrichtung am Server -- bis
   dahin meldet update.sh die Abweichung.

### Tests und Prüfung 1.11.77

- Neu `tests/test_v866_age_pruefsumme.py` (21 Tests): die Datei (Form, LF, erste Zeile wie die Angabe von GitHub, `age_soll()`); `.gitattributes` über
  `git check-attr` (auch für die Empfängerdatei); gegen die heruntergeladene Datei von der Release-Seite (`ERP_TEST_AGE_RELEASE`, sonst
  `%LOCALAPPDATA%\age-portable\v1.4.0\linux-amd64\` -- hier vorhanden, SHA-256 gegen die Angabe von GitHub geprüft, nicht im Repo; ohne sie übersprungen):
  beide Zeilen stimmen, die echte Datei besteht `age_pruefen()`; Vergleich gleich, fehlt, weicht ab, nicht lesbar (nichts geschrieben); `age.sha256` in 12
  Fassungen (2 gültig, 10 nicht); backup.sh ruft den geprüften Ort; ohne age entsteht nichts (kein Aufruf von pg_dump, Status rc 1).
- Angepasste Erwartungen (alt -> neu):
  - v865 `test_rundreise_mit_a_und_b`: alt je eine Rundreise mit Post-Quanten- und mit klassischen Schlüsseln, neu nur Post-Quanten (zwei klassische sind ein
    Fall in `test_ohne_zwei_gueltige_empfaenger_entsteht_nichts`).
  - v865 `test_ohne_zwei_gueltige_empfaenger_entsteht_nichts`: alt 11 Fälle, neu 12 (dazu „zwei klassische (X25519)“); „SSH-Schlüssel statt age1“ alt ein
    klassischer und ein SSH-Schlüssel, neu „SSH-Schlüssel statt age1pq1“ mit zwei SSH-Schlüsseln (age nähme sie, neben einem Post-Quanten-Schlüssel nicht);
    „kaputter Empfänger“ alt `age1q…`, neu `age1pq1q…`.
  - v865 `test_kopf_mit_einem_empfaenger_oder_klartext_bricht_ab`: alt 2 Schalter und „ist nicht für genau zwei Empfänger verschlüsselt“, neu 3 (dazu
    `DK_TEST_KLASSISCH`) und „… genau zwei Post-Quanten-Empfänger …“.
  - v865 `test_aufbau`: alt `age -R …` unter den Pflichtzeilen, neu `"$AGE" -R …`, `AGE=/usr/local/bin/age` und die Prüfung „$AGE fehlt“; neu dazu: kein Aufruf
    von age über den Suchpfad, genau drei `"$AGE" -R "$EMPFAENGER"`; „kein `-d`“ alt an `age`, neu an `"$AGE"`.
  - v865 `test_empfaengerdatei_im_repo`: alt „age1…“, neu „age1pq1…“.
  - v865 `test_noch_ohne_empfaenger_kein_befehl`: alt Testempfänger `age1q…`/`age1p…`, neu `age1pq1…`; ein Fall mehr (zwei klassische -> nicht bereit).
  - v819 `ALLES_GLEICH`: alt drei Zeilen, neu vier (dazu „age: …“ vor „Ordner: …“); `test_abweichung_und_fehlende_mit_befehl_nichts_installiert` alt die
    letzten drei, neu die letzten vier; `test_datei_weicht_ab_mit_befehl` dazu die Zeile „age: …“; `test_als_kindprozess_wie_update_sh` alt das Skript aus dem
    Repo, neu aus einer Kopie des Repos, deren `age.sha256` die Attrappe nennt (sonst byte-gleich), dazu ein Lauf ohne age (Meldung, Rückgabe 1). Nur der
    Aufbau: `_wurzel()` legt eine Attrappe von age an, `GUT` speist ihre Prüfsumme ein.
  - v864 `test_main_meldet_befund_mit_rueckgabe_1`: nur der Aufbau -- Attrappe von age mit eingespeister Prüfsumme.

### Gegenproben 1.11.77

Je Aussage `gegenproben_11177.py` (außerhalb des Repos): die Stelle geändert, die genannten Tests laufen lassen (erwartet FAILED, kein ERROR), die Datei danach
byte-gleich zurück (SHA-256 geprüft). Geändert wurden nur Dateien unter `scripts/` und `.gitattributes`, nichts unter `app/`.

12 Gegenproben, alle rot aus dem geprüften Grund.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1a | 1 | ein Aufruf in backup.sh wieder über den Suchpfad (`age -R …`) | v865 `test_aufbau` |
| 1b | 1 | backup.sh ohne die Prüfung „$AGE fehlt“ | v866 `test_backup_ohne_age_entsteht_nichts` (Meldung von age statt „fehlt“) |
| 2a | 2 | backup.sh nimmt jeden Empfänger `age1…` | v865 `…[zwei klassische (X25519)]` (pg_dump lief, erst der Kopf brach ab) |
| 2b | 2 | `empfaenger_bereit()` nimmt jeden Empfänger `age1…` | v865 `test_noch_ohne_empfaenger_kein_befehl` (zwei klassische) |
| 3 | 3 | Kopf: zwei Empfänger beliebiger Art | v865 `test_kopf_…[DK_TEST_KLASSISCH]` |
| 4a | 4 | Prüfsumme nicht verglichen | v866 `test_vergleich[weicht ab]`, `test_pruefsummen_im_repo_kaputt` (2 gültige Fassungen) |
| 4b | 4 | fehlendes age nicht als „nicht installiert“ gemeldet | v866 `test_vergleich[fehlt]` |
| 4c | 4 | Rückgabe ohne age | v819 `test_als_kindprozess_wie_update_sh` |
| 4d | 7 | Zusammenfassung „age: …“ anders | v819 (11: jeder Vergleich der vollen Ausgabe) |
| 5a | 5 | `age.sha256`: Prüfsumme von `age/age` um eine Ziffer anders | v866 `test_gegen_die_datei_der_release_seite` |
| 5b | 5 | `age.sha256`: Prüfsumme der Datei von der Release-Seite um eine Ziffer anders | v866 `test_pruefsummen_datei` |
| 6 | 6 | `.gitattributes` ohne die Regel für `age.sha256` | v866 `test_lf_ueber_gitattributes` |
| – | 8 | – | keine Gegenprobe: Arbeitsweise (wie eine neue Fassung ins Repo kommt); die Prüfung selbst belegen 5a und 5b |


## Einspielen von N-3a (Betreiberangabe 07.12.2026)

N-3a (Stand 4c6f15f5 = 1.11.75; 1.11.76 noch nicht) am 07.12.2026 eingespielt mit `bildgrundlage/server_schritte_n3a_4c6f15f5.txt` (seitdem im Archiv der
Berichte):

- Schritt 0 wie erwartet: 482 Einträge in erp-data mit Rechten für andere, 0 Ordner ohne Schreibrecht, ACL von backups mit `nasbackup` r-x, UMask 0022 bei
  den drei Einheiten, kein `erp.service.d`, `~/rechte-home.vor-n1b` mit 266 Zeilen.
- update.sh mit genau den angekündigten Meldungen; Hash und die vier Prüfsummen gleich.
- Einheiten und Ergänzung installiert: UMask 0027 bei allen drei, `/health` in Ordnung (1.11.75).
- `chmod -R o-rwx` auf erp-data: rc=0, danach 0 Einträge mit Rechten für andere; die Ablage bleibt schreibgeschützt.
- backups auf 750: `nasbackup` r-x, Maske r-x, andere ---; 125 von 125 Dateien für `nasbackup` lesbar; Abholung von Hand rc=0.
- Probe: eine neue Datei 640, ein neuer Ordner 750; `pruefe_einheiten.py` ohne „!!!“, rc=0.
- Aufgeräumt: `~/rechte-home.vor-n1b` und die drei Sicherungskopien von diesem Tag.

**Abweichung des Betriebs von den Server-Schritten:** zusätzlich die Standard-ACL von backups gesetzt (`setfacl -d -m g::r-x,o::---,m::r-x`) -- vorher
stand dort `default:other::r-x`. Eine Standard-ACL gilt für jede im Ordner neu angelegte Datei statt der umask: neue Sicherungen wären für andere lesbar
gewesen, geschützt nur durch die 0750 des Ordners selbst. Die Server-Schritte N-3a hatten die Standard-ACL nicht betrachtet (Schritt 0 zeigte sie mit
`getfacl -p`, die Schritte danach setzten nur den Modus). Auftrag dazu: in `pruefe_einheiten.py` mit prüfen und hier vermerken -- umgesetzt in 1.11.78.


## Umsetzung 1.11.78 (N-3a, Nachtrag: Standard-ACL von backups)

### Was gebaut ist

- **`scripts/pruefe_einheiten.py`**: `ordner_pruefen()` liest nach dem Modus von `/home/tobias/backups` dessen Standard-ACL -- das erweiterte Attribut
  `system.posix_acl_default` über `os.getxattr` (Standardbibliothek, ohne `getfacl`, folgt keiner Verknüpfung). `andere_in_standard_acl()` liest daraus die
  Rechte für andere: Format des Kernels, Kopf 4 Bytes (Fassung 2, little-endian), je Eintrag 8 Bytes (Art, Rechte, ID), genau ein Eintrag der Art 0x20.
  Meldungen (je eine Zeile, Rückgabe 1):
  - Rechte für andere: „!!! /home/tobias/backups: die Standard-ACL gibt anderen r-x -- jede dort neu angelegte Datei bekäme diese Rechte; beheben:
    setfacl -d -m o::--- /home/tobias/backups“;
  - anderes Format: „!!! /home/tobias/backups: Standard-ACL in unbekanntem Format -- prüfen mit: getfacl -d /home/tobias/backups“;
  - Lesefehler: „!!! /home/tobias/backups: Standard-ACL nicht lesbar (<Art des Fehlers>) -- prüfen mit: getfacl -d /home/tobias/backups“.
  Keine Standard-ACL (`ENODATA`) oder kein ACL im Dateisystem (`ENOTSUP`, `EOPNOTSUPP`) ist kein Befund; fehlt backups, wird nichts gelesen (Meldung wie
  bisher „fehlt“). Die Zusammenfassung heißt jetzt „Ordner: in erp-data jeder Ordner beschreibbar, nichts für andere; backups 0750, Standard-ACL ohne
  andere.“
- **Tests**: neu `tests/test_v867_standard_acl.py` (22 Tests); angepasst `tests/test_v819_einheiten_vergleichen.py`, `tests/test_v864_rechte_erp_data.py`
  (die Zusammenfassung).

### Abweichungen vom Auftrag

1. Geprüft wird nur der Eintrag für andere in der Standard-ACL, nicht Gruppe, Maske und der Eintrag für `nasbackup` -- verlangt war „keine Rechte für andere
   auch in der Standard-ACL“. Ob `nasbackup` neue Sicherungen lesen kann, zeigt die Abholung selbst (Status der Abholung, Hinweis auf „Start“).
2. Nur backups, nicht die Standard-ACL der Ordner in erp-data -- nicht verlangt; dort setzt kein Schritt eine ACL. Auf Wunsch eine weitere Prüfung.
3. Wie die übrigen Befunde an den Ordnern erscheint auch dieser in update.sh unter „Einheiten weichen vom Repo ab“ (Punkt der Arbeitsliste, eigener Text).

### Festlegungen 1.11.78 (Bitte bestätigen)

1. `pruefe_einheiten.py` liest die Standard-ACL von `/home/tobias/backups` (nur dieses Ordners, ohne Verknüpfungen zu folgen); Rechte für andere darin --
   jede Kombination außer `---` -- sind ein Befund mit dem Befehl `setfacl -d -m o::--- /home/tobias/backups`, Rückgabe 1, nichts geändert.
2. Keine Standard-ACL (oder kein ACL im Dateisystem) ist kein Befund.
3. Ein Inhalt, der nicht dem Format des Kernels entspricht (Fassung 2, Einträge zu 8 Bytes, genau ein Eintrag für andere), und ein Lesefehler sind je ein
   Befund mit `getfacl -d /home/tobias/backups` zum Ansehen.
4. Die Zusammenfassung der Ordner nennt die Standard-ACL: „…; backups 0750, Standard-ACL ohne andere.“
5. Gelesen wird über `os.getxattr` (Standardbibliothek), kein Aufruf von `getfacl` -- wie die übrigen Prüfungen des Skripts ohne fremde Programme.

### Tests und Prüfung 1.11.78

- Neu `tests/test_v867_standard_acl.py` (22 Tests): das Format (11 Fälle: wie am Server vor und nach der Abweichung des Betriebs, ohne Maske, abgeschnitten,
  andere Fassung, ohne und mit zwei Einträgen für andere, leer, kürzer als der Kopf); das Lesen (keine Standard-ACL und kein ACL im Dateisystem -> keine,
  folgt keiner Verknüpfung, jeder andere Fehler geht weiter); `ordner_pruefen()` in 7 Fällen (liest nur backups, genau einmal, schreibt nichts); ohne backups
  nichts gelesen; `main()` mit Befund (Rückgabe 1) und mit passender Standard-ACL (Zusammenfassung). Echte ACL gibt es unter Windows nicht -- gelesen wird an
  einer Attrappe von `os.getxattr`, die Bytes im Format des Kernels liefert (aus den Ausgaben von `getfacl -d` am Server nachgebaut, ID von `nasbackup`
  erfunden).
- Angepasste Erwartungen (alt -> neu):
  - v819 `ORDNER_GUT` (die letzte Zeile jedes Vergleichs der vollen Ausgabe): alt „Ordner: in erp-data jeder Ordner beschreibbar, nichts für andere; backups
    0750.“, neu „… backups 0750, Standard-ACL ohne andere.“
  - v864 `test_main_meldet_befund_mit_rueckgabe_1`: dieselbe Zeile alt -> neu wie bei v819.
  - Nur der Aufbau: unter Windows liest das Skript keine Standard-ACL (`os.getxattr` fehlt), die übrigen Tests von v819 und v864 laufen unverändert.

### Gegenproben 1.11.78

Je Aussage `gegenproben_11178.py` (außerhalb des Repos): die Stelle in `scripts/pruefe_einheiten.py` geändert, die genannten Tests laufen lassen (erwartet
FAILED, kein ERROR), die Datei danach byte-gleich zurück (SHA-256 geprüft). Nichts unter `app/`.

9 Gegenproben, alle rot aus dem geprüften Grund.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | 1 | Rechte für andere in der Standard-ACL nicht gemeldet | v867 `test_ordner_pruefen` (3 Fälle), `test_main_mit_befund_und_zusammenfassung` |
| 6 | 1 | `os.getxattr` folgt Verknüpfungen | v867 `test_lesen_ohne_standard_acl_oder_ohne_acl_im_dateisystem` |
| 5 | 2 | keine Standard-ACL (`ENODATA`) als Fehler | v867 `test_lesen_ohne_standard_acl_oder_ohne_acl_im_dateisystem` |
| 2a | 3 | Eintrag der Maske statt für andere gelesen | v867 `test_format` (4), `test_ordner_pruefen` (3), `test_main_mit_befund_und_zusammenfassung` |
| 2b | 3 | Fassung des Formats nicht geprüft | v867 `test_format[andere Fassung]` |
| 2c | 3 | zwei Einträge für andere zugelassen (der erste zählt) | v867 `test_format[zwei Einträge]` |
| 3 | 3 | unbekanntes Format nicht gemeldet | v867 `test_ordner_pruefen[kaputt]` |
| 4 | 3 | Lesefehler nicht abgefangen | v867 `test_ordner_pruefen[PermissionError]` |
| 7 | 4 | Zusammenfassung ohne die Standard-ACL | v867, v819 (10), v864 (1) -- 12 Tests |
| – | 5 | – | keine Gegenprobe: Bauart (womit gelesen wird), keine Aussage über das Ergebnis |


## Schlüssel A und B (Betreiberangabe 07.12.2026)

- Erzeugt mit age 1.4.0 am Rechner (Prüfsumme gegen GitHub geprüft), Post-Quanten. Die öffentlichen Schlüssel liegen in
  `C:\Users\User\age-v1.4.0\empfaenger-A.txt` (A, Büro) und `…\empfaenger-B.txt` (B, zu Hause): je eine Zeile `age1pq1…`, 1959 Zeichen, verschieden.
- Probe am Rechner: eine Datei für beide verschlüsselt, mit Stick A und mit Stick B je „probe“ entschlüsselt.
- **Abweichung des Betriebs von den Schritten am Rechner:** der Desktop ist nach OneDrive umgeleitet -- Empfänger und Probe liegen deshalb im Ordner von age
  statt auf dem Desktop. (So landet nichts davon in OneDrive; der Schritt „B prüfen“ der Server-Schritte N-3b nimmt denselben Ordner.)
- Auftrag: die beiden als Nachtrag in `scripts/server/sicherung-empfaenger.txt`, danach die Server-Schritte N-3b (age 1.4.0 nach `/usr/local/bin` mit
  Prüfsumme, Empfängerdatei, Lauf von Hand, Probe-Wiederherstellung mit A nur im tmpfs).


## Umsetzung 1.11.79 (N-3b, Teil 3: die Empfänger A und B im Repo)

### Was gebaut ist

- **`scripts/server/sicherung-empfaenger.txt`**: die beiden Zeilen aus den Dateien des Betriebs (nur die öffentlichen Schlüssel gelesen), A vor B, vor jedem
  seine Kennung („# A -- verschlossen im Büro“, „# B -- außer Haus (beim Betreiber zu Hause)“); der Kopf nennt seit 1.11.79, wie ein neuer Schlüssel
  hineinkommt. Vorher geprüft: je genau eine Zeile `age1pq1…` mit 1959 Zeichen und LF, verschieden; mit age 1.4.0 lokal für beide verschlüsselt -- zweimal
  `mlkem768x25519` im Kopf.
- **Wirkung in `pruefe_einheiten.py`**: `empfaenger_bereit()` ist wahr, die Meldung für backup.sh und die Empfängerdatei nennt den Befehl zum Übernehmen
  statt „noch nicht“ (Code unverändert, nur der Kopfkommentar).
- **Server-Schritte N-3b**: `bildgrundlage/server_schritte_n3b_<Commit von 1.11.79>.txt` (nach dem Einspielen im Archiv der Berichte) -- age 1.4.0 von der Release-Seite mit `sha256sum -c` nach `/usr/local/bin`, die Empfängerdatei,
  backup.sh mit Sicherung und diff, ein Lauf von Hand, die Probe-Wiederherstellung mit A, dazu „B prüfen“ am Rechner nach der Abholung.
- **Tests**: `tests/test_v865_sicherung_verschluesselt.py` (neu `test_sicherung_mit_den_empfaengern_aus_dem_repo`, angepasst siehe unten).

### Abweichungen vom Auftrag

1. Vor jedem Schlüssel steht seine Kennung als Kommentar (`# A …`, `# B …`) -- nicht verlangt; ein Test hält die Reihenfolge fest, und die Server-Schritte
   zeigen damit, in welcher Zeile A steht (`age-keygen -y` aus dem Schlüssel A).
2. In den Server-Schritten über „nur im tmpfs“ hinaus: der Schlüssel A wird verdeckt eingegeben (`read -s`, erscheint nicht im Terminal) und am Ende mit
   `shred` gelöscht; auch die zurückgespielten Dateien aus erp-data liegen nur in `/dev/shm` (kein Klartext auf der Platte); ist Swap aktiv, erst Rückfrage
   vor Schritt 6 (der Kernel kann Seiten des tmpfs auslagern).
3. Zurückgespielt wird in eine eigene Wegwerf-Datenbank `dk_probe_n3b`, nicht in `spielwiese` (die Probe der Migrationen von update.sh bleibt unberührt);
   verglichen werden je Tabelle die Zahl der Zeilen und die Revision von alembic mit dachkonzepte (lesend), dazu erp-data über Prüfsummen und die Ablage
   gegen ihre Prüfsummen in der Datenbank -- ausgegeben werden nur Zahlen.

### Festlegungen 1.11.79 (Bitte bestätigen)

1. In `scripts/server/sicherung-empfaenger.txt` stehen genau die beiden öffentlichen Schlüssel des Betriebs vom 07.12.2026, A vor B, vor jedem seine Kennung
   als Kommentar „# A …“ bzw. „# B …“; LF, jeder `age1pq1…` mit 1959 Zeichen.
2. Ein neuer Schlüssel heißt: seine Zeile im Repo ersetzen, dann am Server mit dem Befehl aus `pruefe_einheiten.py` installieren; ältere Sicherungen öffnet
   weiter nur der alte Schlüssel -- so im Kopf der Datei.
3. Die Meldung „noch nicht“ für backup.sh und die Empfängerdatei bleibt als Schutz, falls die Datei im Repo wieder ohne zwei Empfänger ist.
4. Probe-Wiederherstellung am Server: Schlüssel A nur in `/dev/shm` (Ordner 700, verdeckt eingegeben, danach `shred`), Daten nur in `/dev/shm` und in der
   Wegwerf-Datenbank `dk_probe_n3b` (nie dachkonzepte, nie spielwiese), .env nur mit `cmp` verglichen, sonst nur Zahlen und Prüfsummen; B nur am Rechner.

### Tests und Prüfung 1.11.79

- Neu `test_sicherung_mit_den_empfaengern_aus_dem_repo`: backup.sh mit genau der Empfängerdatei aus dem Repo und dem echten age 1.4.0 -- rc 0, die drei
  Dateien, kein Klartext, im Kopf jeder Datei zweimal `mlkem768x25519`. Entschlüsseln kann der Test nicht (die privaten Schlüssel gibt es nur auf den Sticks).
- Angepasste Erwartungen (alt -> neu):
  - v865 `test_empfaengerdatei_im_repo`: alt „keine Zeile oder zwei `age1pq1…`“, neu genau zwei mit je 1959 Zeichen, davor „# A “ bzw. „# B “,
    `empfaenger_bereit()` wahr, age verschlüsselt für die Datei.
  - v865 `test_noch_ohne_empfaenger_kein_befehl`: alt der Fall „wie im Repo“ nicht bereit (Meldung „noch nicht“), neu bereit (der Befehl); dazu der Fall „nur
    Kommentare“ (so bis 1.11.78 im Repo) mit „noch nicht“.
  - v865 `test_ohne_zwei_gueltige_empfaenger_entsteht_nichts`: der Fall „Datei aus dem Repo (noch ohne Schlüssel)“ heißt „nur Kommentare (wie im Repo bis
    1.11.78)“ und nimmt nur die Kommentarzeilen der Datei (die Datei selbst ist jetzt gültig).
  - v819 `test_datei_weicht_ab_mit_befehl[backup.sh]` und `[sicherung-empfaenger.txt]`: Test unverändert, er folgt der Datei -- alt „Übernehmen: noch nicht …“,
    neu der Befehl (`cp …` bzw. `sudo install -D -m 644 …`).

### Gegenproben 1.11.79

Je Aussage `gegenproben_11179.py` (außerhalb des Repos): die Stelle geändert, die genannten Tests laufen lassen (erwartet FAILED, kein ERROR), die Datei danach
byte-gleich zurück (SHA-256 geprüft). Geändert wurden nur `scripts/server/sicherung-empfaenger.txt` und `scripts/pruefe_einheiten.py`, nichts unter `app/`.

5 Gegenproben, alle rot aus dem geprüften Grund.

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1a | 1 | nur noch ein Empfänger (die Zeile von B fehlt) | v865 `test_empfaengerdatei_im_repo`, `test_sicherung_mit_den_empfaengern_aus_dem_repo`, `test_noch_ohne_empfaenger_kein_befehl[None-True]` |
| 1b | 1 | Schlüssel A um ein Zeichen anders (Prüfsumme der Kodierung falsch, Form unverändert) | v865 `test_empfaengerdatei_im_repo`, `test_sicherung_mit_den_empfaengern_aus_dem_repo` (age lehnt ab) |
| 1c | 1 | die Datei mit CRLF | v865 dieselben drei wie 1a |
| 1d | 1 | Kennungen vertauscht (`# B` vor dem ersten Schlüssel) | v865 `test_empfaengerdatei_im_repo` |
| 3 | 3 | „noch nicht“ ohne zwei Empfänger entfällt (`if False:`) | v865 `test_noch_ohne_empfaenger_kein_befehl` (7 Fälle ohne zwei gültige Empfänger) |
| – | 2 | – | keine Gegenprobe: Arbeitsweise (wie ein neuer Schlüssel ins Repo kommt), steht im Kopf der Datei |
| – | 4 | – | keine Gegenprobe: Server-Schritte, geprüft am Server (A passt, env gleich, Zählungen, Ablage) |


## Antworten des Betriebs vom 07.12.2026 (Bestätigung 1.11.77 bis 1.11.79)

- 1.11.77 bis 1.11.79 bestätigt: die Festlegungen 1.11.77-1 bis -8, 1.11.78-1 bis -5 und 1.11.79-1 bis -4 sowie die Abweichungen 1 bis 12. Der Bericht
  (`bericht_11177_11179_3a49d6c4.txt`) und die Schritte am Rechner (`schritte_schluessel_windows_n3b.txt`) liegen seither im Archiv der Berichte.
- **Vorgabe zu Schritt 6a der Server-Schritte N-3b und für jede künftige Probe-Wiederherstellung:** den Schlüssel nicht im Editor öffnen (der Windows-Editor
  stellt Inhalte wieder her), sondern per PowerShell nur die Zeile in die Zwischenablage legen; vorher Zwischenablageverlauf und Teilen über Geräte prüfen
  (aus), danach die Zwischenablage überschreiben. Übernommen in „Wiederherstellen aus der verschlüsselten Sicherung“ oben und in Schritt 6a von
  `server_schritte_n3b_3a49d6c4.txt`.
- N-3b wird am 07.12.2026 eingespielt (3a49d6c4), Schritt 8 am Morgen des 08.12., danach Schritt 9 (B am Rechner).


## Einspielen von N-3b (Betreiberangabe 07.12.2026)

N-3b (Stand 3a49d6c4 = 1.11.79, darin 1.11.76 bis 1.11.78) am 07.12.2026 eingespielt mit `bildgrundlage/server_schritte_n3b_3a49d6c4.txt`, Schritte 0 bis 7:

- Schritt 0 wie erwartet, **aber Swap aktiv** (`/swapfile`, 2 GB) -- für Schritt 6 mit `swapoff -a` abgeschaltet, danach mit `swapon -a` wieder an (die
  Server-Schritte sahen dafür nur eine Rückfrage vor).
- update.sh mit genau den drei angekündigten Meldungen (backup.sh, Empfängerdatei, age); Hash und die vier Prüfsummen gleich.
- age 1.4.0: `sha256sum -c` OK für die Datei von der Release-Seite und `age/age`; die Angabe der Release-Seite gleich der ersten Zeile von `age.sha256`
  (63d2f666…650867cd); installiert `6626cb0c…`, `v1.4.0`, `command -v age` = `/usr/local/bin/age`.
- Empfängerdatei gleich der aus dem Repo, Probe zweimal `mlkem768x25519`.
- backup.sh: vorher `9f603da1…` (1.11.64), 96 Zeilen Unterschied, danach `c912303b…`; `pruefe_einheiten.py` ohne „!!!“, rc=0.
- Lauf von Hand (Stempel 20261207-160648): rc=0, die drei `.age`, `backups-unfertig` leer, Status „hand“; je Datei zwei Empfänger, Anfang „ag“,
  `nasbackup` r--, für `nasbackup` lesbar.
- Probe-Wiederherstellung mit A (Zeile per `Set-Clipboard`, Zwischenablageverlauf und Teilen über Geräte aus, danach überschrieben): A passt (Zeile 9),
  .env gleich, Auszug vollständig; erp-data 465 = 465 Dateien, 0 Abweichungen der Prüfsummen; `dk_probe_n3b` rc=0, 217 = 217 Zeilen (Tabellen und Revision)
  ohne Unterschied, alembic `b7d4f2a8c6e3`; Ablage 3 von 3 ohne Abweichung.
- Aufgeräumt: Schlüssel mit `shred`, `/dev/shm/dk-probe` und die Wegwerf-Datenbank gelöscht, Swap wieder an, `~/age-v1.4.0` gelöscht.

**Vorgabe für künftige Probe-Wiederherstellungen:** Swap prüfen und für die Dauer abschalten -- übernommen in „Wiederherstellen aus der verschlüsselten
Sicherung“ (Punkte 1 und 6) und in die Schritte 0, 6 und 6g der Server-Schritte N-3b (die Vorlage, wenn sie ins Archiv der Berichte wandert). Dazu ergänzt:
vor `swapoff` mit `free -m` prüfen, dass der belegte Swap in den verfügbaren Arbeitsspeicher passt (der Server hat 4 GB).

Offen: Schritt 8 (Zeitplan und Abholung am 08.12.2026 früh), dann Schritt 9 (B am Rechner); danach N-3c. Seit diesem Lauf sichert der Server nur noch
verschlüsselt; die Sicherungen im Klartext von vorher löscht backup.sh nach 14 Tagen, am NAS bleiben sie bis NAS-9.


## Umsetzung 1.11.80 (N-3c, Teil 1: die Frist in backup.sh)

### Was gebaut ist

- `scripts/server/backup.sh`, Schritt 5: statt `find "$ZIEL" -type f -mtime +14 -delete` die Funktion `frist_anwenden()` (ein Python-Teil wie
  `status_schreiben()`, `python3 -I -`, Argumente Ordner und Stempel des Laufs). Sie läuft als letzter Schritt nach dem Verschieben in den Ordner, also nur
  nach einer gelungenen Sicherung; vor „Backup fertig“.
- Erkannt als Sicherung wird nur, was oben im Ordner genau so heißt: `db_<Stempel>.sql.gz.age`, `data_<Stempel>.tar.gz.age`, `env_<Stempel>.age`, Stempel
  `JJJJMMTT-HHMMSS` mit gültigem Datum. Der Tag kommt aus dem Stempel (UTC wie STAMP), nie aus der Zeit der Datei.
- Bleibt: (a) jede Sicherung, deren Tag weniger als 30 Tage vor dem Tag des Laufs liegt (heute und die 29 Tage davor; ein Tag nach dem Lauf ebenso), (b) je
  Monat der Monatsstand -- die älteste vollständige Sicherung des Monats (alle drei Dateien) --, solange der Monat weniger als 12 Monate vor dem Monat des Laufs
  liegt (dieser und die 11 davor). Eine unvollständige Sicherung ist nie Monatsstand; nach 30 Tagen geht sie. Alles andere einer Sicherung wird gelöscht (alle
  ihre Dateien).
- Alles andere im Ordner -- die Sicherungen im Klartext von vor 1.11.76, Dateien mit fremdem Namen, Dateien in Unterordnern -- wie bis 1.11.79: nach der Zeit
  der Datei, gelöscht ab 15 ganzen Tagen (dieselbe Rechnung wie `find -mtime +14`). Ordner bleiben stehen. Links folgt sie nicht und löscht sie nicht (wie
  `find -type f`).
- Schutz: ist der Stempel des Laufs kein Datum oder liegt die Sicherung dieses Laufs nicht vollständig im Ordner, bricht sie ab, bevor sie etwas löscht
  (Meldung auf stderr, über `set -e` Rückgabe 1, Status und Hinweis auf „Start“ wie bei jedem Abbruch).
- Auf stdout schreibt sie nichts -- dort steht weiter nur „Backup fertig: <Stempel>“ (das Journal des Zeitplans und die Tests lesen genau das).

Längste Frist: ein Monatsstand vom Tag d des Monats m geht beim ersten Lauf im Monat m+12 -- er lag also höchstens 12 Monate am Server. Das NAS spiegelt den
Ordner (Imagesicherung, NAS-5) und hält 30 Tage Schnappschüsse; zusammen höchstens 13 Monate (12 Monate + 30 Tage), die Frist für die Datenschutzerklärung.
Platz am Server: rund 42 Sicherungen (30 tägliche, bis zu 12 Monatsstände, die sich teils decken), heute je Nacht rund 11 MB.

Eingespielt wird erst nach den Schritten 8 und 9 von N-3b (Betriebsvorgabe 07.12.2026); update.sh installiert backup.sh nicht -- `pruefe_einheiten.py`
meldet die Abweichung mit dem Befehl (Server-Schritte N-3c).

### Abweichungen vom Bauplan und von den Antworten

1. Monatsstand: der Bauplan N-3 (NAS-4) nannte „die erste gelungene nächtliche Sicherung eines Monats“. backup.sh sieht an den Dateien nicht, ob eine
   Sicherung aus dem Zeitplan oder von Hand (update.sh) kam -- Monatsstand ist deshalb die älteste vollständige Sicherung des Monats. Am Monatsersten ist das
   die nächtliche um 02:00 UTC, außer jemand sichert am Ersten zwischen 00:00 und 02:00 UTC von Hand; auch die ist eine vollständige, geprüfte Sicherung.
2. Tag und Monat zählen nach dem Stempel in UTC (der Server läuft in UTC), nicht nach Berliner Zeit (Regel 20 gilt für das ERP, backup.sh rechnet wie seine
   Dateinamen). Die nächtliche Sicherung am Ersten um 02:00 UTC liegt auch in Berlin am Ersten; nur eine Sicherung von Hand am Ersten zwischen 00:00 und
   01:00 Uhr Berliner Zeit (Sommerzeit bis 02:00) zählt zum Monat davor -- ohne Folgen für die Frist.

### Festlegungen 1.11.80 (Bitte bestätigen)

1. Tägliche Stände bleiben, solange ihr Tag weniger als 30 Tage vor dem Tag des Laufs liegt (heute und die 29 davor) -- nach dem Stempel im Namen.
2. Monatsstände bleiben, solange ihr Monat weniger als 12 Monate vor dem Monat des Laufs liegt (dieser und die 11 davor).
3. Monatsstand ist die älteste vollständige Sicherung des Monats (alle drei Dateien); eine unvollständige ist nie Monatsstand und geht nach 30 Tagen.
4. Gerechnet wird nach dem Stempel im Namen (UTC), nie nach der Zeit der Datei.
5. Alles andere im Ordner (Klartext von vor 1.11.76, fremde Namen, Unterordner) wie bis 1.11.79 nach 14 Tagen (`find -mtime +14`); Ordner bleiben.
6. Ohne gültigen Stempel oder ohne die vollständige Sicherung dieses Laufs im Ordner: Abbruch ohne zu löschen, Rückgabe 1.
7. Die Frist ist der letzte Schritt, nach dem Verschieben in den Ordner -- nur nach einer gelungenen Sicherung.
8. Auf stdout schreibt die Frist nichts; sie protokolliert nicht, was sie löscht (wie `find -delete` vorher).
9. Links folgt sie nicht und löscht sie nicht, auch nicht in Unterordnern.
10. Eine Sicherung mit einem Tag nach dem Lauf (Uhr verstellt) bleibt.

### Tests und Prüfung 1.11.80

- Neu `tests/test_v868_sicherung_frist.py` (13 Tests): der Python-Teil aus backup.sh wörtlich mit festem Stempel (Grenzen 29/30 Tage und 11/12 Monate,
  Monatsstand, unvollständige, Stempel statt Zeit der Datei, Zukunft, andere Dateien mit der Grenze von find, Abbruch ohne eigene Sicherung und ohne
  gültigen Stempel, Links echt -- auf diesem Rechner übersprungen, Windows erlaubt ohne Recht keine Links -- und nachgestellt), der Aufbau in backup.sh und
  backup.sh als Ganzes in der Testwelt mit echtem age.
- Angepasste Erwartung: `tests/test_v851_sicherung_status.py::test_aufbau_von_backup_sh` -- alt: die Zeile `find "$ZIEL" -type f -mtime +14 -delete` genau
  einmal; neu: der Aufruf `frist_anwenden` genau einmal (Prüfung der Frist selbst in test_v868). `test_alte_sicherungen_und_reste` unverändert grün (die alte
  Datei `db_…sql` fällt jetzt unter „anderes nach 14 Tagen“).

### Gegenproben 1.11.80

Je Festlegung backup.sh geändert, der genannte Test FAILED (nicht ERROR), danach byte-genau zurück (SHA-256 gleich):

| Festlegung | Gegenprobe | rot |
|---|---|---|
| 1 | 31 statt 30 Tage | test_taeglich_30_tage |
| 2 | 13 statt 12 Monate | test_monatsstand_12_monate |
| 3 | Monatsstand auch unvollständig; Monatsstand die jüngste | test_monatsstand_ist_die_aelteste_vollstaendige (beide) |
| 4 | Tag aus der Zeit der Datei | test_nach_dem_stempel_nicht_nach_der_zeit_der_datei |
| 5 | 13 statt 14 Tage | test_andere_dateien_nach_14_tagen_wie_bisher |
| 6 | ohne Prüfung der eigenen Sicherung; ohne Prüfung des Stempels | test_ohne_die_sicherung_dieses_laufs_nichts_geloescht; test_stempel_kein_datum |
| 7 | Frist vor dem Verschieben | test_aufbau, test_backup_sh_mit_frist |
| 8 | eine Zeile auf stdout | test_taeglich_30_tage, test_backup_sh_mit_frist |
| 9 | Links wie Dateien; in Unterordnern wie Dateien | test_links_folgt_sie_nicht_nachgestellt (beide) |
| 10 | „0 <= Alter“ (Zukunft gelöscht) | test_zukunft_bleibt |

Zwei blieben beim ersten Lauf grün und wurden nachgezogen: 9 (der nachgestellte Link sah gefolgt weder wie eine Datei noch wie ein Ordner aus -- jetzt mit
echtem Ziel) und 10 (die künftige Sicherung war zugleich Monatsstand -- jetzt zwei im selben Monat); danach dieselben Gegenproben rot, alle dreizehn noch
einmal auf dem Endstand der Tests.


## Umsetzung 1.11.81 (N-3c, Teil 2: Hinweis „Meldungen des NAS ansehen“, Schritte am NAS, Datenschutzerklärung)

### Was gebaut ist

- `app/nas_meldungen.py`: `faellig()` -- der Montag der laufenden Woche (Europe/Berlin, `berlin_today()`), solange für sie niemand „Erledigt“ geklickt hat,
  sonst None; ohne Überwachung (`app/sicherung.py::ordner()` None, also in Entwicklung und Test ohne `DK_SICHERUNG_STATUS`) immer None. `stand()` für die
  Antwort (`nas_woche`, `nas_text`). `erledigen()`: nur die laufende Woche (sonst `WocheVorbei`, 409), schon erledigt nichts; Zeile und Eintrag der
  Änderungshistorie (Aktion „nachgesehen und erledigt“, Art „NAS-Meldungen“, Kennung = der Montag, Bezeichnung „Woche ab TT.MM.JJJJ“, Konto) in einem
  SAVEPOINT -- klicken zwei Admins zugleich, scheitert der zweite an UNIQUE(woche) und es bleibt bei einem Eintrag.
- Tabelle `nas_meldungen_erledigt` (id, woche UNIQUE, erledigt_am naives UTC), Migration `c4a8e2f6b9d1` (neu, leer; downgrade entfernt sie). Keine Spalte für
  das Konto: wer erledigte, steht nur in der Änderungshistorie (kein Fremdschlüssel auf `app_users`, ein Konto bleibt löschbar wie bisher).
- `GET /api/betrieb/sicherung` (nur Admin) nennt zusätzlich `nas_woche` und `nas_text`; neu `POST /api/betrieb/nas-meldungen/erledigt` (nur Admin, Eingabe
  `{woche}`, `extra="forbid"`), Antwort der neue Stand wie das GET.
- `dashboard.html`: eigener Hinweis `#nasMeldungen` unter dem der Sicherung, Titel „Meldungen des NAS ansehen“, Text vom Server über textContent, „Erledigt“
  über `abschliessen('sicherung', …)` (in `ABSCHLIESSEND` von test_v399), bei Fehler die Meldung im Hinweis und neu lesen. Gefragt wird nur als Admin (wie
  die Warnungen).
- Die Tabelle steht in `KEIN_ZUGRIFF` des Kundenportals (test_v799).

### Schritte am NAS und Datenschutzerklärung (beim Bericht, nach der Bestätigung im Archiv der Berichte)

- `bildgrundlage/ugos_schritte_n3c_<Hash>.txt` -- nur Klicks, vom Betrieb vorher zu prüfen: A Benachrichtigungen, neuer Ordner „erp-sicherung“ (Papierkorb
  aus), „Snapshot-App“ täglich 07:00, 30 Tage, nur für diesen Ordner; B neue Aufgabe „Imagesicherung“ aus /home/tobias/backups/ (mit der Freigabe der
  Ordnerauswahl am Server), täglich 05:30; C der beobachtete Lauf (Journal des Wächters, Zahl der Dateien), danach die alte Aufgabe löschen, Daten behalten;
  D (NAS-9, frühestens nach der Abholung am 14.12.2026) der alte Ordner samt Papierkorb.
- `bildgrundlage/server_schritte_n3c_<Hash>.txt` -- erst nach N-3b, Schritt 8 und 9: update.sh, backup.sh mit Sicherung und diff, ein Lauf von Hand,
  „Start“, der Klartext am Server (Frage N3c-1), die Freigabe der Ordnerauswahl, der beobachtete Lauf, der nächste Morgen.
- `bildgrundlage/datenschutz_sicherung_<Datum>.md` -- Stichpunkte für den Webseiten-Chat: was gesichert wird, verschlüsselt mit zwei Schlüsseln offline beim
  Betrieb, Server bei IONOS und eigenes NAS im Büro, täglich 30 Tage, monatlich 12 Monate, Schnappschüsse 30 Tage, längstens 13 Monate, gelöscht wird auch
  aus den Sicherungen spätestens nach 13 Monaten; offen: der Umgang mit gelöschten Daten nach einem Zurückspielen.

### Frage N3c-1 (Bitte entscheiden)

Der Klartext am Server (Sicherungen von vor dem 07.12.2026, 16:06 UTC) läuft nach NAS-9 „von selbst nach 15 Tagen“ aus, also bis zum 23.12.2026. Richtet
der Betrieb die Imagesicherung vorher ein, holt sie ihn in den neuen Ordner, und die Schnappschüsse hielten ihn danach noch 30 Tage. Vorschlag (Server-Schritt
5): den Klartext am Server vor UGOS B von Hand löschen -- am NAS liegt er unverändert im alten Ordner, bis NAS-9 erfüllt ist. Alternative: UGOS B erst nach
dem 23.12.2026.

### Abweichungen vom Bauplan und von den Antworten

1. „montags“ (NAS-7) ist als „ab Montag, bis erledigt“ gebaut: wer am Montag nicht auf „Start“ schaut, sieht den Hinweis am Dienstag noch.
2. NAS-9 sah vor, dass der Klartext am Server von selbst ausläuft; die Server-Schritte schlagen vor, ihn vor der Imagesicherung von Hand zu löschen (Frage
   N3c-1).
3. Die UGOS-Schritte nennen den Papierkorb des neuen Ordners „aus“ -- der Bauplan N-3 hatte für F2 einen Papierkorb von 7 Tagen erwogen; mit den
   Schnappschüssen ist er überflüssig, und er verlängerte die Frist der Datenschutzerklärung.

### Festlegungen 1.11.81 (Bitte bestätigen)

1. Der Hinweis steht ab Montag 00:00 Uhr (Europe/Berlin) die ganze Woche, bis ein Admin „Erledigt“ klickt.
2. Die Woche beginnt nach Berliner Zeit (Montag 00:30 Uhr in Berlin ist schon die neue Woche, auch wenn es in UTC noch Sonntag ist).
3. Einmal je Woche für alle Admins: eine Zeile je Woche (UNIQUE), ein Eintrag in der Historie -- auch, wenn zwei zugleich klicken.
4. „Erledigt“ schickt die Woche, die der Hinweis zeigt; eine andere als die laufende 409 mit „Diese Woche ist vorbei …“, der Hinweis zeigt dann die neue.
5. Wer und wann: nur in der Änderungshistorie (Aktion „nachgesehen und erledigt“, Art „NAS-Meldungen“, Woche); die Tabelle hält nur Woche und Zeitpunkt.
6. Nur, wo die Überwachung der Sicherung eingerichtet ist; sonst kein Hinweis und „Erledigt“ 409.
7. Nur für Admins: Schnittstelle (GET und POST) und Seite.
8. Der Text kommt fest vom Server und steht als Text auf der Seite (kein Markup, kein Inhalt aus UGOS).
9. „Erledigt“ ist eine abschließende Aktion (`abschliessen()`), im Bereich der Warnungen der Sicherung.
10. Migration `c4a8e2f6b9d1`: neue, leere Tabelle; downgrade entfernt sie.
11. Schritte am NAS: Ordner „erp-sicherung“, Papierkorb aus, Schnappschüsse täglich 07:00, 30 Tage, nur dieser Ordner; Imagesicherung täglich 05:30, die alte
    Aufgabe gleich nach dem beobachteten Lauf gelöscht (Daten behalten), der alte Ordner erst mit NAS-9.
12. Datenschutzerklärung: längste Frist 13 Monate (12 Monate am Server + 30 Tage Schnappschüsse), so in den Stichpunkten.

### Gegenproben 1.11.81

Je Festlegung eine Änderung unter `app/` bzw. an der Migration (Marker `GEGENPROBE`), die genannten Tests FAILED (kein ERROR), danach jede Datei
byte-genau zurück (SHA-256 verglichen).

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | ab Montag die ganze Woche | Hinweis nur am Montag selbst | `test_ab_montag_die_ganze_woche_bis_erledigt` |
| 2 | Woche nach Berliner Zeit | Woche aus dem Datum in UTC | `test_montag_nach_berliner_zeit` |
| 3 | eine Zeile je Woche | UNIQUE an `woche` entfernt | `test_zugleich_nur_ein_eintrag`, `test_tabelle_eine_zeile_je_woche` |
| 4 | nur die laufende Woche | jede Woche angenommen | `test_andere_woche_abgelehnt`, `test_schnittstelle` |
| 5 | wer und wann in der Historie | kein Eintrag | `test_einmal_fuer_alle_mit_eintrag_in_der_historie`, `test_schnittstelle` |
| 6 | nur mit Überwachung | Prüfung auf `ordner()` entfernt | `test_ohne_ueberwachung_kein_hinweis`, `test_schnittstelle_ohne_ueberwachung` |
| 7 | nur Admin | „Erledigt“ ab Büro – Finanzen | `test_schnittstelle_nur_fuer_den_admin[buero_finanzen]` |
| 8 | Text als Text | `innerHTML` statt `textContent` | `test_startseite` |
| 9 | abschließend | `speichern()` statt `abschliessen()` | `test_startseite`, `test_v399` (dashboard.html) |
| 10 | downgrade entfernt die Tabelle | downgrade ohne `drop_table` | `test_migration_sqlite` |
| 11, 12 | Schritte am NAS, Datenschutzerklärung | keine Gegenprobe möglich: Anleitung und Stichpunkte, kein Code liest sie | – |

### Tests und Prüfung 1.11.81

- Neu `tests/test_v869_nas_meldungen.py`: Woche, ohne Überwachung, die ganze Woche bis erledigt, Montag nach Berliner Zeit (Uhr um Mitternacht), andere
  Woche abgelehnt, einmal für alle mit Historie, zwei zugleich (UNIQUE), Tabelle, Text, Schnittstelle (GET, POST, 409, 422, zweiter Klick, Konto in der
  Historie), nur Admin (drei Rollen), ohne Überwachung, die Startseite, die Migration unter SQLite und (opt-in) PostgreSQL.
- Neu `scripts/klicktest_nas_meldungen.py` (27 Prüfungen): Montag 07.12.2026 (stehende Uhr), Hinweis mit Text, „Erledigt“, neu geladen weg, Historie;
  Samstag kein Hinweis; nächster Montag wieder da; Seite von letzter Woche -> Meldung, neue Woche, erledigen; 412 px dunkel ohne Überlauf; Büro – Finanzen
  ohne Hinweis und ohne Anfrage.
- Angepasste Erwartungen: `tests/test_v852_sicherung_hinweis.py::test_schnittstelle` -- alt: Antwort genau `{eingerichtet, gruende}`; neu: dazu
  `nas_woche` „2026-11-30“ und `nas_text` (der 02.12.2026 ist ein Mittwoch). `test_schnittstelle_nur_fuer_den_admin` -- alt: eine Route mit der Abhängigkeit
  des Admins; neu: zwei. `tests/test_v399_abschliessen.py` -- `ABSCHLIESSEND` um `nasMeldungenErledigen` ergänzt; `tests/test_v799_portal_rechte.py` --
  `KEIN_ZUGRIFF` um `nas_meldungen_erledigt` ergänzt (Aufbau, kein Soll geändert).
- Fund im ersten Lauf der vollen Suite (vor dem Commit): `tests/test_v732_lohndatei_vermerk_postgresql.py::test_jede_aktion_passt_in_ihre_spalte` rot --
  die Aktion stand als Konstante `AKTION` im Aufruf von `record_audit_entry()`, der Wächter prüft nur wörtliche Texte gegen die Länge von
  `audit_logs.action`. Behoben: die Aktion steht wörtlich im Aufruf (24 Zeichen), die Konstante ist entfernt; Gegenprobe 5 danach erneut rot.


## Abschluss von N-3b und Einspielen von N-3c (Betreiberangaben vom 08.12.2026)

**N-3b, Schritte 8 und 9 ohne Befund:** die Nacht zum 08.12. -- Sicherung 02:00 UTC mit `art=zeitplan`, rc 0; Abholung 04:30 UTC, rc 0; 0 Ablehnungen;
Vergleich (`pruefe_einheiten.py`) rc 0. Schlüssel B am Rechner an `env_20261208-020001` geöffnet, rc 0. Die Server-Schritte N-3b
(`server_schritte_n3b_3a49d6c4.txt`) liegen seitdem im Archiv der Berichte. N-3b ist damit abgeschlossen.

**N-3c am 08.12.2026 eingespielt** (b29fe4e2 = 1.11.81, Datenbank auf `c4a8e2f6b9d1`). Bestätigt: die Festlegungen 1.11.80-1 bis -10 und 1.11.81-1 bis -12
und die Abweichungen 1 bis 6 des Berichts. Frage N3c-1: der Klartext am Server von Hand gelöscht (Server-Schritt 5: 124 Dateien, 463 MB, 0 jünger als der
Umstieg auf die Verschlüsselung). Der Bericht (`bericht_11180_11181_b29fe4e2.txt`) und die Stichpunkte für die Datenschutzerklärung
(`datenschutz_sicherung_2026-12-07.md`) liegen seitdem im Archiv der Berichte; die Server- und UGOS-Schritte N-3c bleiben unter `bildgrundlage/`, bis
Schritt 8, Teil D (NAS-9) und Schritt 10 erledigt sind -- berichtigt am 08.12.2026 nach den Punkten unten.

- update.sh: vor FERTIG zwei Zeilen mit „!!!“ -- die Meldung von `pruefe_einheiten.py` („backup.sh weicht vom Repo ab …“) und darunter die Zusammenfassung
  von update.sh „Einheiten weichen vom Repo ab (oben)“. Die Server-Schritte nannten nur die erste. **Für künftige Server-Schritte:** jede erwartete Meldung
  des Vergleichs bringt in update.sh diese zweite Zeile mit -- die Erwartung nennt beide (update.sh liegt nur am Server, die Zeile steht nicht im Repo).
- backup.sh: 81 Zeilen Unterschied, danach `4d6be513…`; Lauf von Hand rc 0; 12 `.age` (vier Sicherungen: N-3b von Hand am 07.12., die Nacht, update.sh und
  Schritt 3 am 08.12.).
- „Erledigt“ am Hinweis „Meldungen des NAS ansehen“ wurde vor dem Blick in UGOS geklickt (Woche 2026-12-07, ein Eintrag in der Historie) -- der Hinweis
  kommt am 14.12.2026 wieder.
- UGOS B: `/home/tobias` ließ sich im Assistenten nicht aufklappen -- `nasbackup` hat dort nur `--x` (ACL seit N-1b), die Auflistung endet mit rc 23 (so
  schon in N-1b beobachtet). Gelöst mit `setfacl -m u:nasbackup:r-x /home/tobias` für die Dauer des Assistenten, danach wieder `--x`. Aufgenommen in
  „Neueinrichtung der Abholung am NAS“ unten und in Schritt 6 der Server-Schritte N-3c. `pruefe_einheiten.py` prüft diese ACL nicht (seit 1.11.82
  schon, siehe „Umsetzung 1.11.82“).
- Die neue Aufgabe lief gleich nach dem Erstellen (Einstellung „Sicherung sofort nach Erstellung“, ab Werk an -- noch mit `r-x` und der Freigabe der
  Ordnerauswahl) und danach einmal von Hand mit `--x` ohne Freigabe: beide rc 0, Block `-svtre.iLsfxCIvu` wie bisher, keine Ablehnung; 12 Dateien in
  „erp-sicherung“, gleich der Zahl am Server.
- Die alte Aufgabe ist gelöscht -- UGOS fragt dabei nicht nach den Daten, sie bleiben. Der alte Bestand liegt nicht in einem eigenen freigegebenen Ordner,
  sondern im Benutzerordner: „Persönlicher Ordner/Backup ERP“, 445 Elemente, unverändert. Teil D der UGOS-Schritte löscht nur diesen Unterordner (Papierkorb
  des übergeordneten Ordners in UGOS nachsehen).

**UGOS, wie es heißt** (Betreiberangabe 08.12.2026; die UGOS-Schritte N-3c sind entsprechend berichtigt):

- Ordner: Systemsteuerung → Freigegebene Ordner. Für „erp-sicherung“: „Im Netzwerk ausblenden“ an, „Unterordner … ausblenden“ an, Papierkorb aus, „Ordner
  verschlüsseln“ aus; Rechte nur die Gruppe Administrator. „Nur für Administratoren zugänglich“ gehört zum Papierkorb (mit Papierkorb aus ohne Bedeutung).
- Snapshot-App: für „erp-sicherung“ täglich, „Einmalig“, 07:00; „Verlauf“ (ab Werk aus) eingeschaltet mit „Nach Aufbewahrungstagen“ 30. Der erste
  Schnappschuss von Hand.
- Benachrichtigungen: Sprechblase oben rechts → Einstellungen; nur an/aus je App, alle an.
- Sync & Backup: Typ „Server sichern“, Modus „Imagesicherung“ -- laut Text in UGOS ein Spiegel. Keine Einstellung für Komprimierung oder Verschlüsselung.

**Merkposten 07.01.2027 -- löscht der Spiegel?** Dass die Imagesicherung im Ziel löscht, was am Server fehlt, sagt bisher nur der Text in UGOS; die Frist der
Datenschutzerklärung (höchstens 13 Monate) hängt daran. Zum ersten Mal löscht backup.sh in der Nacht zum 07.01.2027 Stände nach der Frist: die drei
Sicherungen vom 08.12.2026 (30 Tage alt); `20261207-160648` bleibt als Monatsstand Dezember. Nach der Abholung am 07.01.2027: am Server und in
„erp-sicherung“ dieselbe Zahl Dateien, keine mit „20261208“ (Server-Schritt 10 N-3c). Bleiben sie am NAS stehen, ist NAS-5 F2 nicht erfüllt -- dann eine
eigene Runde.

Offen: Server-Schritt 8 am 09.12.2026 früh; Teil D (NAS-9) frühestens nach der Abholung am 14.12.2026; Schritt 10 am 07.01.2027; danach N-4.

### Neueinrichtung der Abholung am NAS (Stand 08.12.2026)

Für ein neues NAS, ein zurückgesetztes UGOS oder eine neue Aufgabe -- die Reihenfolge, mit den Bezeichnungen aus UGOS; Einzelheiten und Erwartungen in den
Server- und UGOS-Schritten N-3c (Archiv der Berichte):

1. Am Server die Freigabe der Ordnerauswahl (höchstens 30 Minuten) und für die Dauer des Assistenten Lesen auf `/home/tobias` für `nasbackup` (als tobias):

       date -d '+30 min' +%s | sudo tee /etc/dk-sicherung/ordnerauswahl-bis > /dev/null && sudo chmod 644 /etc/dk-sicherung/ordnerauswahl-bis
       setfacl -m u:nasbackup:r-x /home/tobias

2. UGOS: Benachrichtigungen (Sprechblase oben rechts → Einstellungen) alle an; Systemsteuerung → Freigegebene Ordner → „erp-sicherung“ wie oben (im Netzwerk
   und Unterordner ausgeblendet, Papierkorb aus, nicht verschlüsselt, nur Gruppe Administrator); Snapshot-App für diesen Ordner täglich 07:00, „Verlauf“ an,
   „Nach Aufbewahrungstagen“ 30.
3. UGOS: Sync & Backup → neue Aufgabe, Typ „Server sichern“, Modus „Imagesicherung“, rsync über SSH als `nasbackup` (Passwort), Quelle
   `/home/tobias/backups/`, Ziel „erp-sicherung“, täglich 05:30. „Sicherung sofort nach Erstellung“ ist ab Werk an -- die Aufgabe läuft beim Speichern (am
   08.12.2026 ohne Befund).
4. Am Server gleich danach zurück und prüfen:

       sudo rm /etc/dk-sicherung/ordnerauswahl-bis
       setfacl -m u:nasbackup:--x /home/tobias
       getfacl -p /home/tobias | grep nasbackup

   Erwartet: `user:nasbackup:--x`. Seit 1.11.82 meldet `pruefe_einheiten.py` (in update.sh) ein stehengebliebenes `r-x` mit „!!!“ und dem Befehl
   zum Zurückstellen; bis dahin meldete es nichts.
5. Die Aufgabe einmal von Hand starten; im Journal (`sudo journalctl -t dk-nas-abholung`) die Abholung mit rc 0 und keine Ablehnung; die Zahl der Dateien in
   „erp-sicherung“ gleich der Zahl der `.age` am Server; den ersten Schnappschuss von Hand.
6. Eine alte Aufgabe erst danach löschen (UGOS fragt nicht nach den Daten -- sie bleiben); ihren Bestand löschen, sobald nichts mehr von ihm abhängt (wie
   NAS-9).
7. Nach jedem Wechsel des Passworts von `nasbackup` den nächsten geplanten Lauf prüfen (Merkposten vom 03.12.2026).

## Server-Schritt 8 von N-3c (Betreiberangabe 09.12.2026)

Ohne Befund: die Nacht zum 09.12.2026 -- Sicherung mit `art=zeitplan`, rc 0; Abholung durch die neue Aufgabe „Imagesicherung“ um 04:30 UTC, rc 0;
0 Ablehnungen; 15 Dateien am Server und in „erp-sicherung“; der Schnappschuss von 07:00 ist da; „Start“ ohne Hinweis. Die Sicherung
`/home/tobias/backup.sh.vor-1.11.80` ist gelöscht. Offen bleiben Teil D der UGOS-Schritte (NAS-9) frühestens nach der Abholung am 14.12.2026 und Schritt 10
am 07.01.2027; bis dahin bleiben die Server- und UGOS-Schritte N-3c unter `bildgrundlage/`.

## Umsetzung 1.11.82 (`pruefe_einheiten.py`: `nasbackup` auf `/home/tobias`)

Auftrag des Betriebs vom 09.12.2026 (Punkt 1, „Ja, wie angeboten“): „!!!“, wenn `nasbackup` auf `/home/tobias` mehr als `--x` hat, mit dem Befehl zum
Zurückstellen. Anlass: der Assistent von UGOS braucht für die Ordnerauswahl vorübergehend `r-x` (Neueinrichtung am 08.12.2026, oben).

### Was gebaut ist

- `scripts/pruefe_einheiten.py`: `home_pruefen()` liest die Zugriffs-ACL von `/home/tobias` (`_zugriffs_acl()`: `system.posix_acl_access`,
  `follow_symlinks=False`; ENODATA, ENOTSUP und EOPNOTSUPP = keine erweiterte ACL, jeder andere Fehler geht weiter), die uid von `nasbackup` aus pwd
  (`_uid()`), und nimmt die Rechte des benannten Eintrags `user:<uid>` (`rechte_des_benutzers()`). `_acl_eintraege()` zerlegt das Format des Kernels
  (Fassung 2, je Eintrag Art, Rechte, ID) für beide Prüfungen; `andere_in_standard_acl()` (Standard-ACL von backups, 1.11.78) liest darüber, mit denselben
  Antworten, `_standard_acl()` und `_zugriffs_acl()` über `_acl_lesen()`.
- `main()`: die Meldungen nach denen zu age und vor denen zu den Ordnern; die Zusammenfassung ebenso -- „Home: nasbackup auf /home/tobias nur --x.“ oder
  „Home: Befund an der ACL von /home/tobias -- nichts geändert.“; ohne Linux keine Zeile. Rückgabe 1 bei jedem Befund.
- Meldungen (Befehl am Ende, wie bei den übrigen Befunden):
  - mehr als `--x`: „!!! /home/tobias: nasbackup hat r-x statt --x -- mehr als die Abholung braucht (nach dem UGOS-Assistenten zurückstellen); zurückstellen:
    setfacl -m u:nasbackup:--x /home/tobias“
  - weniger: „!!! /home/tobias: nasbackup hat --- statt --x -- so kommt die Abholung nicht bis backups; zurückstellen: setfacl -m u:nasbackup:--x /home/tobias“
  - kein Eintrag (auch keine erweiterte ACL): „!!! /home/tobias: kein Eintrag für nasbackup in der ACL -- eingerichtet ist --x (N-1b), ohne kommt die Abholung
    nicht bis backups; setzen: setfacl -m u:nasbackup:--x /home/tobias“
  - unbekanntes Format, zwei Einträge für `nasbackup`, Lesefehler: „!!! /home/tobias: … -- prüfen mit: getfacl -p /home/tobias“ (ein Lesefehler nur mit dem
    Namen seiner Klasse)
  - Benutzer fehlt: „!!! Benutzer nasbackup fehlt -- die ACL von /home/tobias nicht geprüft.“

### Abweichungen

1. Gemeldet wird nicht nur „mehr als `--x`“, sondern jede Abweichung von genau `--x`: auch ein fehlender Eintrag und `---` (dann scheitert die Abholung
   in der Nacht -- besser schon in update.sh gesehen), mit demselben Befehl; dazu unbekanntes Format, zwei Einträge, Lesefehler und fehlender Benutzer mit
   `getfacl -p`. Eine leise Prüfung dort hielte einen Befund für „alles gut“.

### Festlegungen 1.11.82 (bestätigt am 09.12.2026)

1. Soll: der Eintrag `user:nasbackup` in der ACL von `/home/tobias` ist genau `--x`; mehr (Lesen oder Schreiben) meldet „!!!“ mit
   `setfacl -m u:nasbackup:--x /home/tobias`.
2. Fehlt der Eintrag (auch: keine erweiterte ACL) oder hat er weniger (`---`), ebenfalls „!!!“ mit demselben Befehl (Abweichung 1).
3. Geprüft wird der Eintrag selbst (was `setfacl -m` setzt und getfacl als Eintrag zeigt), nicht die Wirkung nach der Maske: ein `r-x` hinter einer engeren
   Maske wird gemeldet; `setfacl -m` rechnet die Maske beim Zurückstellen neu.
4. Gelesen wird `system.posix_acl_access` von `/home/tobias` selbst, ohne einer Verknüpfung zu folgen; nur der Eintrag der uid von `nasbackup` zählt.
5. Die uid kommt aus pwd für genau `nasbackup`; fehlt der Benutzer, „!!! Benutzer nasbackup fehlt -- die ACL von /home/tobias nicht geprüft.“
6. Unbekanntes Format, zwei Einträge für dieselbe uid oder ein Lesefehler: „!!!“ mit `getfacl -p /home/tobias`, der Lesefehler nur mit dem Namen seiner Klasse.
7. Zusammenfassung „Home: …“ zwischen age und Ordner; ohne Linux weder Meldung noch Zusammenfassung (die Ausgabe der Tests unter Windows bleibt gleich).
8. Der Befehl ohne sudo: tobias ist Eigentümer von `/home/tobias` und setzt die ACL selbst (wie bei der Neueinrichtung am 08.12.2026).
9. Jeder Befund ergibt Rückgabe 1 -- update.sh zeigt dann darunter die zweite Zeile „!!! Einheiten weichen vom Repo ab (oben)“.

### Tests und Prüfung 1.11.82

- Neu `tests/test_v870_nasbackup_home.py` (35 Tests): Format (Eintrag gegen Maske, andere uid, andere Arten, keine erweiterte ACL), unbekanntes Format und zwei
  Einträge, Standard-ACL unverändert über das gemeinsame Zerlegen, Lesen (ENODATA, ENOTSUP, EACCES geht weiter, `follow_symlinks=False`, der Name des
  Attributs), uid aus pwd, `home_pruefen()` je Fall mit genauem Text (liest nur `/home/tobias`, genau einmal, schreibt nichts), Benutzer fehlt, uid genau von
  `nasbackup`, ohne Linux nicht geprüft, `main()` mit Befund, Zusammenfassung und Rückgabe, ohne Linux ohne Zeile „Home“.
- Bestehende Tests der Einheiten (v819, v864, v866, v867) unverändert grün; keine Erwartung angepasst.

### Gegenproben 1.11.82

Je Festlegung `scripts/pruefe_einheiten.py` mit dem Marker `GEGENPROBE` geändert, die genannten Tests FAILED (nicht ERROR), danach die Datei byte-genau zurück
(SHA-256 `911e07c4…` vorher und nachher).

| Nr. | Festlegung | ausgehebelt | rot |
|---|---|---|---|
| 1 | mehr als `--x` meldet | Vergleich `rechte & 1` statt `== 1` | `test_home_pruefen`, `test_main_mit_befund_und_zusammenfassung` |
| 1 | `/home/tobias` | `backups` statt `/home/tobias` gelesen | `test_home_pruefen` |
| 2 | kein Eintrag meldet | kein Eintrag = kein Befund | `test_home_pruefen` |
| 3 | Eintrag, nicht Maske | Rechte mit der Maske verrechnet | `test_format` |
| 4 | nur die uid von nasbackup | jeder benannte Benutzer zählt | `test_format` |
| 4 | ohne Verknüpfung | `follow_symlinks=True` | `test_lesen_ohne_erweiterte_acl_oder_ohne_acl_im_dateisystem`, v867 `test_lesen_ohne_standard_acl_…` |
| 4 | Zugriffs-ACL | Standard-ACL gelesen | `test_lesen_ohne_erweiterte_acl_oder_ohne_acl_im_dateisystem` |
| 5 | uid aus pwd für nasbackup | pwd nach „tobias“ gefragt | `test_uid_des_benutzers_nasbackup` |
| 6 | unbekanntes Format meldet | unbekanntes Format = kein Eintrag | `test_format_unbekannt`, `test_home_pruefen` |
| 6 | zwei Einträge melden | der erste gilt | `test_format_unbekannt`, `test_home_pruefen` |
| 6 | Lesefehler meldet | Lesefehler still | `test_home_pruefen` |
| 7 | Zusammenfassung | Zeile „Home: … nur --x.“ entfällt | `test_main_mit_befund_und_zusammenfassung` |
| 7 | ohne Linux keine Zeile | ohne Linux „geprüft, leer“ | `test_ohne_linux_nicht_geprueft`, `test_main_ohne_linux_ohne_zeile_home` |
| 8 | ohne sudo | Befehl mit `sudo` | `test_home_pruefen` |
| 9 | Rückgabe 1 | Befund ohne Einfluss auf die Rückgabe | `test_main_mit_befund_und_zusammenfassung` |

### Eingespielt am 09.12.2026 (1.11.82 mit 1.11.83, 34eef425)

Eingespielt mit `server_schritte_11182_11183_34eef425.txt` (seitdem im Archiv der Berichte), keine Migration. update.sh ohne „!!!“, im Vergleich neu
„Home: nasbackup auf /home/tobias nur --x.“, Prüfsummen gleich. Schritt 4 (Probe): mit `r-x` „!!!“ und Rückgabe 1, zurück auf `--x` Rückgabe 0.
Bestätigt: die Festlegungen 1.11.82-1 bis -9 (Betreiberangabe 09.12.2026).
