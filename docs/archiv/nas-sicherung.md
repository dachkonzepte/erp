# NAS-Sicherung (Bauplan NAS, ab 28.11.2026; Runde N-1b ab 1.11.59)

Das NAS des Betriebs (UGOS) holt die Sicherungen des Servers ab: täglich um 05:30 Berlin meldet es sich als `nasbackup` mit Passwort per SSH an und
liest mit rsync `/home/tobias/backups` (dort legt `backup.sh` um 02:00 UTC Datenbank, `erp-data` und Plantafel ab, 14 Tage). Der Bauplan „NAS-Sicherung
absichern und überwachen“ liegt in Fassungen im Archiv der Berichte (`C:\DACHKONZEPTE-ERP\Archiv\berichte\`): Fassung 1 (28.11.2026), Fassung 2
(29.11.2026), Fassung 3 (01.12.2026, nur die Änderungen gegenüber Fassung 2) -- bis zur Bestätigung in `bildgrundlage/`. Frühere Notizen (W3, Antworten
NAS-1 bis NAS-10): Archiv „Webseite und Kundenportal“, „Server-Schritte S2-0 und Antworten zu 1.11.54 und zum Bauplan NAS“.

Runden: N-1a Beobachtung (erledigt), N-1b Regeln (diese Runde), N-2 Überwachung (Status von `backup.sh` und der Abholung, Warnung auf „Start“, Mail),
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
