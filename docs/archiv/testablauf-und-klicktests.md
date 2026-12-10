# Testablauf und Klicktest-Werkzeug (ab 1.8.108)

Archiv für Runden, die nur das Werkzeug betreffen: volle Suite, Klicktests (`scripts/klicktest_alle.py`, `scripts/cdp_klicktest.py`),
die lokale PostgreSQL-Testinstanz, der Ablauf vor Commit und Bericht. Seit 1.8.108 (Regel 28) stehen hier auch die Festlegungen, die
nur Klicktest-Werkzeug und Testablauf betreffen -- je in einer Zeile mit "Bitte bestätigen"; der Bericht nennt nur ihre Zahl. Die
Bedienung selbst steht in CLAUDE.md ("Testen", Regeln 15, 24, 26–28).

## Parallele Testläufe (1.8.108)

### Vorgabe vom 14.10.2026 (übernommen wie gegeben)

> Werkzeug-Runde; an der Anwendung unter app/ ändert sich nichts. Ziel: kürzere Wartezeit bei gleicher Prüfstrenge.
> 1. Volle Suite parallel mit dynamischer Verteilung (pytest-xdist o. ä.), PostgreSQL-Tests je Worker in eigenen Schemas, Regel 27
>    bleibt. Ist „Shared Memory aufgebraucht“ eine Einstellung der Testinstanz (max_locks_per_transaction o. ä.), diese erhöhen. Ziel:
>    unter 10 min.
> 2. klicktest_alle mit Option für drei bis vier gleichzeitige Klicktests; zeitkritische laufen allein. Ziel: unter 7 min.
> 3. Klicktests in Gegenproben brechen nach 2 min ab.
> 4. Zu Beginn eines Testlaufs werden liegen gebliebene pgtest_*-Schemas in spielwiese gelöscht, nur solche, deren Lauf nicht mehr
>    läuft, nie public.
> 5. Vor jedem Commit läuft die volle Suite parallel statt gezielter Teilläufe; Regel 26 bleibt unverändert.
> 6. Regel 28: Festlegungen, die nur Klicktest-Werkzeug und Testablauf betreffen, stehen im Archiv; der Bericht nennt ihre Zahl.
>
> Nachweis: Messung vorher und nachher. Die Zahl der gelaufenen Tests und Klicktests stimmt mit dem Lauf nacheinander überein. Danach
> drei volle Läufe von Suite und Klicktests hintereinander ohne Ausreißer; jeder Ausreißer ist ein Befund.
>
> Eigene Festlegungen mit „Bitte bestätigen“, je in einer Zeile. Nebenbefunde nur melden. Commit nach Regel 13, Bericht kurz.

### Umsetzung 1.8.108

#### Was gebaut ist

- **Punkt 1, Suite parallel** (pytest-xdist, `requirements.txt`): `.venv\Scripts\python.exe -m pytest -q -n 16 --dist loadfile`.
  `loadfile` verteilt dynamisch je Datei -- ein freier Arbeitsprozess holt sich die nächste Datei, die mit den meisten Tests zuerst
  (Vorgabe von xdist); innerhalb einer Datei bleibt die Reihenfolge wie nacheinander, Modul-Fixtures laufen einmal. Jeder Arbeitsprozess
  hat seine eigene Wegwerf-Datenbank und seinen eigenen Datenordner (`tests/conftest.py`, je Prozess), die Tests gegen PostgreSQL legen
  wie bisher je Test ein eigenes Schema `pgtest_<name>_<zufall>` an (Regel 27 unverändert). `pytest` ohne `-n` läuft wie bisher
  nacheinander (keine Vorgabe in `pytest.ini`), damit ein einzelner Test nicht 16 Prozesse startet.
- **Punkt 1, Testinstanz**: „Shared Memory aufgebraucht“ war die Sperrtabelle der Spielwiese -- `max_locks_per_transaction` 64 ×
  (100 Verbindungen + 3) = rund 6600 Sperren für alle Transaktionen zusammen; ein `DROP SCHEMA … CASCADE` eines Testschemas (190 Tabellen,
  753 Indizes, 173 Sequenzen) braucht allein über 1100, ein `create_all()` ähnlich viele. Im Serverprotokoll der Spielwiese stehen sechs
  solche Abbrüche (30.09., 02.10., 14.10. 15:44 -- dieser ließ drei Schemas `pgtest_rechnungen_*` liegen). Jetzt
  `max_locks_per_transaction = 1024` in `%LOCALAPPDATA%\pgportable\data\postgresql.conf` (nicht im Repo; Kommentar an der Zeile),
  Neustart über `pg_ctl restart`.
- **Punkt 4, liegen gebliebene Schemas** (`tests/pg_schutz.py`): der Wächter hängt an jedes `CREATE SCHEMA pgtest_…` eines Testprozesses
  im selben Cursor (also in derselben Transaktion) `COMMENT ON SCHEMA … IS 'erp-pytest host=<rechner> pid=<pid> start=<startzeit>'`.
  `liegen_gebliebene_schemas_loeschen()` liest alle `pgtest_*` (`LIKE 'pgtest\_%'`, nur Namen aus `[a-z0-9_]`) über eine Verbindung mit
  `search_path=pg_catalog` und löscht je Schema in eigener Transaktion (`lock_timeout` 10 s) nur, wenn der Prozess der Kennung auf diesem
  Rechner nicht mehr läuft -- PID und Startzeit (Windows: `GetProcessTimes`, sonst `/proc/<pid>/stat`), eine neu vergebene PID zählt
  nicht. Stehen bleiben: Schemas laufender Prozesse, ohne Kennung (Stand vor 1.8.108 oder nicht aus einem Test), mit Kennung eines anderen
  Rechners. `tests/conftest.py::pytest_sessionstart` ruft es zu Beginn jedes Laufs im Hauptprozess auf (nicht in den Arbeitsprozessen von
  xdist) und meldet eine Zeile je Art, wenn es etwas gibt; ist PostgreSQL nicht erreichbar, eine Zeile und der Lauf geht weiter. Die drei
  liegen gebliebenen Schemas vom 14.10. (ohne Kennung) einmal von Hand gelöscht, als kein Lauf ging.
- **Punkt 2, Klicktests zugleich** (`scripts/klicktest_alle.py --gleichzeitig N`, Vorgabe 1 = nacheinander wie bisher): zuerst die
  Klicktests mit `ALLEIN = "<Grund>"` nacheinander, während kein anderer läuft, danach die übrigen zu N zugleich, die längsten zuerst
  (`KLICKTEST_DAUERN`, Laufzeiten nacheinander aus der Messung vorher). Jeder Klicktest hat wie bisher eigene Ports, eigenen Arbeitsordner
  und eigene Wegwerf-Datenbank. Zeitkritisch heißt: ein Fenster, in dem etwas NICHT geschehen darf (`warten("false", …, melden=False)`) --
  unter Last zu kurz, um eine falsche Seite zu erwischen, die Prüfung würde still schwächer --, ein Zeitlimit über `window.__dkZeitlimit`
  oder gedrosseltes Netz: `klicktest_abschliessen`, `klicktest_anmelden`, `klicktest_feierabend`, `klicktest_fremde_seite`,
  `klicktest_hochladen`, `klicktest_veraltete_antworten`. `tests/test_v413_testlauf_parallel.py` verlangt `ALLEIN` für jedes Skript mit
  einem dieser Merkmale.
- **Punkt 3, Gegenprobe** (`scripts/cdp_klicktest.py`): steht `GEGENPROBE` irgendwo unter `app/` (dieselbe Suche wie test_v357), startet
  `klicktest_main()` einen Wachhund (Thread) mit 120 s; läuft er ab, druckt er „ABBRUCH: Zeitlimit …“, beendet die eigenen Kindprozesse
  (Befüllen, Instanz, Chrome) über ihre PID samt Baum und den Prozess mit Rückgabecode 3. Neu dazu `--zeitlimit SEK` für jeden Klicktest;
  in einer Gegenprobe gilt das kleinere. `klicktest_alle.py` führt Rückgabecode 3 als „Zeitlimit“.
- **Punkt 5** steht in Regel 15, **Punkt 6** in Regel 28 (CLAUDE.md); Regel 26 unverändert.

#### Messung

Gleicher Rechner (20 Kerne, 28 Threads, 30 GB), PostgreSQL-Tests eingeschlossen (`ERP_TEST_POSTGRES_URL` gesetzt), jeweils nichts
anderes nebenher.

| Lauf | Stand | Dauer | Ergebnis |
|---|---|---|---|
| Suite nacheinander (vorher) | 1.8.107 `40d878e`, saubere Arbeitskopie | 41:23 | 5258 grün |
| Suite `-n 16 --dist loadfile` | Arbeitsstand 1.8.108 | 7:11 | 5276 grün (5258 + 18 neue in test_v413) |
| Suite `-n 12` | Arbeitsstand 1.8.108 | 7:36 | 5276 grün |
| Suite `-n 24` | Arbeitsstand 1.8.108 | 7:42 | 5276 grün |
| Klicktests nacheinander (vorher) | 1.8.107 `40d878e`, saubere Arbeitskopie | 16:00 | 67 von 68, 1618 Prüfungen (rot `klicktest_anmelden` ohne rote Prüfung, Nebenbefund 1) |
| Klicktests `--gleichzeitig 4` | Arbeitsstand 1.8.108 | 6:20 | 68 von 68, 1618 Prüfungen |

Abgleich (JUnit-XML je Test-ID): die parallelen Läufe haben dieselben 5258 Test-IDs mit demselben Ergebnis wie der Lauf nacheinander,
dazu die 18 neuen; die Klicktests dieselben 68 mit denselben Prüfungen je Test. Mehr als 16 Arbeitsprozesse helfen nicht: unter Last
dauert jeder Test im Mittel länger (Summe der Testzeiten 2471 s nacheinander, 4847 s bei 12, 5845 s bei 16, 8906 s bei 24), bei
PostgreSQL-Tests und den übrigen gleich stark -- der Engpass ist der Rechner, nicht die Spielwiese. Am Ende eines Laufs stehen die
meisten Arbeitsprozesse rund 50 s leer, während die Migrationsproben laufen (wenige Tests je Datei, xdist reiht nach der Zahl der
Tests). Spitze in der Spielwiese bei 16: 34 Verbindungen, 27 814 Sperren, 10 Schemas zugleich (bei 24: 38, 35 795, 10) -- mit der
alten Grenze (rund 6600 Sperren) wäre der Lauf abgebrochen. Die Läufe auf dem Commit nach Regel 26: im Bericht.

#### Festlegungen 1.8.108 (alle bestätigt am 15.10.2026)

Alle betreffen nur Werkzeug und Testablauf (Regel 28 seit 1.8.108: der Bericht nennt ihre Zahl), außer Nr. 1.

1. **`pytest-xdist` steht in `requirements.txt`** wie `pytest` und `httpx` -- `update.sh` installiert es auf dem Server mit (nur Tests, vom Dienst nie geladen).
2. **Parallel heißt `-n 16 --dist loadfile`**: je Testdatei ein Arbeitsprozess (Reihenfolge und Modul-Fixtures in einer Datei wie nacheinander), keine Verteilung einzelner Tests (`worksteal`) -- 16 gemessen als schnellste Zahl auf diesem Rechner.
3. **`pytest` ohne `-n` bleibt nacheinander** (nichts in `pytest.ini`): ein einzelner Test startet keine 16 Prozesse; die volle Suite gibt `-n 16 --dist loadfile` ausdrücklich an.
4. **Spielwiese `max_locks_per_transaction = 1024`** (in `postgresql.conf` der lokalen Instanz, nicht im Repo, Kommentar an der Zeile); `max_connections` bleibt 100 (Spitze 38).
5. **Kennung am Schema** ist ein Kommentar `erp-pytest host=<rechner> pid=<pid> start=<startzeit>` des Prozesses, der `CREATE SCHEMA pgtest_…` ausführt (bei xdist der Arbeitsprozess), gesetzt vom Wächter in derselben Transaktion -- kein Test muss dafür etwas tun.
6. **"Lauf läuft nicht mehr"** heißt: der Prozess der Kennung läuft auf diesem Rechner nicht mehr, verglichen über PID und Startzeit (eine neu vergebene PID zählt nicht); ein Prozess, den dieser Benutzer nicht öffnen darf, gilt als nicht mehr laufend.
7. **Ohne Kennung oder mit Kennung eines anderen Rechners wird nicht gelöscht**, nur genannt -- auch Schemas eines Stands vor 1.8.108, die dann von Hand zu löschen sind (nur, wenn kein Lauf geht).
8. **Aufgeräumt wird zu Beginn jedes Laufs im Hauptprozess**, je Schema in eigener Transaktion mit `lock_timeout` 10 s; Fehlschlag und nicht erreichbare Instanz nur gemeldet, der Lauf geht weiter. Eine Zeile je Art erscheint nur, wenn es etwas gibt (höchstens fünf Namen).
9. **`klicktest_alle.py --gleichzeitig N`, Vorgabe 1** (nacheinander, alphabetisch wie bisher); 4 gemessen und in CLAUDE.md genannt; der Bericht nach Regel 26 nimmt 4.
10. **Zeitkritisch** (`ALLEIN`) ist ein Klicktest mit `warten("false", …)` (Fenster, in dem nichts geschehen darf), `window.__dkZeitlimit` oder gedrosseltem Netz/CPU -- heute sechs; ein Test verlangt es. Kurze feste Pausen vor einem Bildschirmfoto zählen nicht.
11. **Die Klicktests mit `ALLEIN` laufen zuerst**, einzeln, bevor die übrigen zu viert beginnen.
12. **Reihenfolge der übrigen: die längsten zuerst** nach `KLICKTEST_DAUERN` (Laufzeiten nacheinander vom 14.10.2026, fest im Skript); ein neuer Klicktest ohne Eintrag läuft vorn, ein veralteter Wert kostet nur Zeit.
13. **Gegenprobe erkannt am Marker `GEGENPROBE` irgendwo unter `app/`** (dieselbe Suche wie test_v357), Grenze 120 s ab Start des Klicktests einschließlich Befüllen; `--zeitlimit` kann sie nur verkürzen.
14. **Abbruch über einen Wachhund-Thread**: beendet Befüllen, Instanz und Chrome über ihre PID samt Baum (Regel 12), Rückgabecode 3, `klicktest_alle.py` führt 3 als "Zeitlimit"; kein Netzprotokoll beim Abbruch (die Ereignisschleife kann hängen).
15. **`--zeitlimit SEK` gibt es für jeden Klicktest**, ohne Angabe und ohne Gegenprobe kein Limit (wie bisher; `klicktest_alle.py` behält seine 900 s je Test).
16. **Punkt 5 steht in Regel 15** (Testläufe), Regel 26 unverändert; **Punkt 6 in Regel 28**, das Archiv dafür ist diese Datei.

#### Tests und Prüfung

- Neu `tests/test_v413_testlauf_parallel.py` (18, davon 3 gegen PostgreSQL): Startzeit und Kennung eines laufenden und eines beendeten
  Prozesses, dieselbe PID mit anderer Startzeit, anderer Rechner, ungültige Kennung; gegen PostgreSQL ein angelegtes Schema trägt die
  Kennung, das Aufräumen löscht nur das Schema eines beendeten Prozesses (laufend, ohne Kennung, anderer Rechner, `pgtestauf_…` ohne
  Unterstrich und `public` bleiben), und ein Testlauf im Unterprozess räumt zu Beginn auf und nennt es; jeder zeitkritische Klicktest hat
  `ALLEIN`; `ALLEIN` wird gelesen, nicht importiert; Reihenfolge (allein zuerst, dann die längsten); mit Schein-Klicktests höchstens N
  zugleich und die mit `ALLEIN` ohne andere, nacheinander wie bisher, Zeitlimit und Rückgabecode 3 als "Zeitlimit"; die Suche nach dem
  Marker; Ende zu Ende ein hängender Klicktest bricht in der Gegenprobe nach dem Limit ab, beendet sein Befüllen, `--zeitlimit` verkürzt
  und verlängert nicht.
- Gegenproben 14 von 14 rot, jede aus dem erwarteten Grund (Startzeit ignoriert, ohne Kennung bzw. laufende gelöscht, keine Kennung
  angehängt, Muster und Namensprüfung ohne Unterstrich, kein Aufräumen beim Start, einer mehr zugleich, `ALLEIN` nicht gelesen,
  `klicktest_hochladen` ohne `ALLEIN`, Kinder nicht beendet, Wachhund nicht abgewartet, Hand-Limit verlängert die Gegenprobe, Marker nicht
  gesucht, Rückgabecode 3 nicht als Zeitlimit). Jede Datei byte-genau zurück (Prüfsummen). Der erste Durchgang war für acht Fälle wertlos
  (rot an einem fehlenden `--basetemp`-Ordner, nicht an der Prüfung) -- wiederholt, danach mit Grund je Fall.
- Angepasste Erwartungen (Regel 28): keine.
- Volle Suite und alle Klicktests auf dem Commit, nacheinander und dreimal parallel: im Bericht (Regel 26).

#### Nebenbefunde (nur gemeldet)

1. **`klicktest_anmelden` rot ohne rote Prüfung** (Lauf nacheinander auf 1.8.107, 69/69): im Teil "Zwei Faktoren" öffnet der Test
   `/projects`, während `/account` gerade `POST /api/account/2fa/setup/start` sendet -- Chrome fragt "Seite verlassen?", das Werkzeug
   zählt den Dialog als nicht wie erwartet. Ein Wettlauf im Klicktest (vor der Navigation fehlt `warte_auf_ruhe()`), schon auf 1.8.107;
   im parallelen Lauf grün (er läuft dort allein wie nacheinander).
2. **Am Ende eines parallelen Laufs stehen die meisten Arbeitsprozesse rund 50 s leer**: xdist reiht die Dateien nach der Zahl ihrer
   Tests, die Migrationsproben (wenige, lange Tests) kommen zuletzt. Eine Reihung nach Laufzeit bräuchte eine gepflegte Liste je Datei --
   nicht gebaut.
3. **Der Benutzer `erp` darf die Konfiguration der Spielwiese nicht lesen** (`config_file` nur mit `pg_read_all_settings`) und kein
   `ALTER SYSTEM` -- die Einstellung ist deshalb direkt in `postgresql.conf` geändert.

#### Nachtrag 1.8.108: drei Wettläufe in Klicktests (Befund der Endläufe auf `a412761`)

Endläufe nach Regel 26 auf `a412761` (saubere Arbeitskopie): Suite parallel dreimal 5276 grün (7:27, 7:25, 7:10); Klicktests zu viert
Lauf 1 68 von 68 (6:24), Lauf 2 66 von 68 (6:14), Lauf 3 66 von 68 (6:45) -- rot je `klicktest_anmelden` und
`klicktest_behinderungsanzeige_versand`. Der Lauf nacheinander danach wurde abgebrochen (nach der Korrektur ohnehin zu wiederholen).
Die Ursache steckt in den Klicktests selbst, nicht im parallelen Lauf: jedes Mal wartete der Test nicht auf das, was die Seite noch tat,
und las sie zu früh -- unter Last öfter. Befunde (die Ausreißer):

1. **`klicktest_anmelden`, "Zwei Faktoren"** (auch auf 1.8.107 nacheinander, Nebenbefund 1 oben): `/account` startet beim Laden die
   Einrichtung des zweiten Faktors (`POST /api/account/2fa/setup/start` über `speichern()`); der Test öffnete `/projects`, während sie
   unterwegs war -- "Seite verlassen?", das Werkzeug zählt den Dialog als nicht wie erwartet. Jetzt `warte_auf_ruhe()` davor.
2. **`klicktest_anmelden`, "Angriff über das Formular"** (Lauf 3, drei Prüfungen `/login` statt `/projects`): die Wartebedingung nach dem
   Anmelden enthielt `location.href.includes('fremd')` -- "fremd" steht schon in `/login?next=…fremd`, die Bedingung war sofort erfüllt,
   die Prüfung las die Seite, während die Anmeldung noch unterwegs war. Seit 1.8.98 so; nacheinander meist noch rechtzeitig. Jetzt wartet
   sie auf `/projects` oder eine Adresse außerhalb des ERP (`!location.href.startsWith(<ERP>/)`) -- was die Prüfung schon immer meinte.
3. **`klicktest_behinderungsanzeige_versand`, "Wiederaufnahme: Einschreiben nachgetragen"**: nach "Brief erstellen" lädt die Karte den
   Versandverlauf neu, `_dhZeichnen()` zeichnet den Container samt Formular "Zustellung nachtragen" neu; kam das unter Last erst nach dem
   Öffnen des Formulars und dem Eintragen der Notiz, war die Notiz weg, "Zustellung speichern" sendete nichts (keine offene Anfrage), die
   Zeile erschien nie. Jetzt `warte_auf_ruhe()` vor dem Öffnen; dieselbe Stelle in `klicktest_behinderungsanzeige_abschluss` (bisher grün)
   ebenso.

Nachweis unter Überlast (22 CPU-Brenner auf 28 Threads, je Klicktest drei Kopien gleichzeitig): vorher `klicktest_anmelden` 3 von 3 rot
(Dialog und `/login`, wie in den Endläufen); mit der Korrektur `klicktest_anmelden` 3× 69/69, `klicktest_behinderungsanzeige_versand` 3×
42/42, `klicktest_behinderungsanzeige_abschluss` 3× 43/43, in einer zweiten Überlast-Probe ebenso. Prüfungen und Soll unverändert (nur
Warten; Nr. 2 prüft jetzt, was sie vorgab). Angepasste Erwartungen (Regel 28): keine. Endläufe auf dem Nachtrag: im Bericht (Regel 26).

**Nebenbefund 4 (nur gemeldet)**: in der Überlast-Probe mit neun gleichzeitig endenden Klicktests endete einer nach "42 von 42" nicht
mehr (in allen drei Proben mit dieser Mischung, immer die erste Kopie von `klicktest_behinderungsanzeige_versand`; nicht in einer Probe nur mit ihm): der Stapel (faulthandler) zeigt ihn in
`cdp_klicktest.beenden()` -- `subprocess.run(["taskkill", "/PID", …, "/T", "/F"], capture_output=True)` wartet ohne Zeitlimit auf die
Ausgabe von `taskkill` (Chrome). In keinem der Läufe zu viert (rund 200 Klicktests) aufgetreten; `klicktest_alle.py` bricht nach 900 s
ab. Ein Zeitlimit an `taskkill` wäre die Abhilfe -- nicht gebaut.

#### Nachtrag 1.8.108 (2): Verklemmung im Testhelfer `_run` (Befund der Endläufe auf `bc2dcad`)

Der erste Suite-Lauf der Endläufe auf `bc2dcad` blieb bei 99 % stehen. In der Spielwiese wartete ein `INSERT INTO order_revisions` auf
eine Sitzung, die seit 23 min "idle in transaction" war, beide im Schema eines Arbeitsprozesses (Kennung am Schema, PID über den
Client-Port bestätigt). Der Stapel des Arbeitsprozesses (py-spy, nur im Scratchpad) zeigte
`test_v383_nebenforderungen_pg::test_pg_client_change_waits_for_ordering_and_asks_for_a_reason` in `_run` aus
`tests/test_v375_rechnungen_sperren.py`: die erste Aktion (`create_order_from_quote`) committet nach der Freigabe ein zweites Mal
(Revision) und wartete dabei mit der Prüfung des Fremdschlüssels auf die Sperre der Auftragszeile, die die zweite Aktion (Kundenwechsel,
abgelehnt mit "Begründung") noch hielt; `_run` rief zuerst `holder.close()` -- das wartete auf die Verbindung der ersten Aktion --
und hätte die zweite Sitzung erst danach geschlossen. Derselbe Test hing schon am 12.10.2026 (damals zwei Läufe nebeneinander); seit 1.8.87
schließt `_run` die zweite Sitzung, aber in der falschen Reihenfolge. Unter Last trifft die zweite Aktion die Sperre öfter vor dem zweiten
Commit der ersten.

Korrektur in `_run` (von zehn Testdateien benutzt): zuerst die Sitzung der zweiten Aktion schließen, dann auf die erste warten; hängt die
erste trotzdem, wird der Test rot ("die erste Aktion hängt …") statt den Lauf anzuhalten. Prüfungen unverändert. Nachbau (Scratchpad,
kurz unter `tests/` ausgeführt und wieder entfernt): erste Aktion committet zweimal, die zweite sperrt die Auftragszeile und lehnt ab --
mit dem alten `_run` nach 90 s noch hängend, mit dem neuen fertig. Der Endlauf wurde über die eigenen PIDs beendet; das liegen gebliebene
Schema seines Arbeitsprozesses hat der nächste Testlauf beim Start gelöscht (Punkt 4 im Ernstfall).

**Nebenbefund 5 (nur gemeldet)**: `_run` in `tests/test_v363_zweck_abnahme.py` und `tests/test_v365_abnahme_aus_protokoll.py` (eigene
Kopien) schließen die Sitzung der zweiten Aktion gar nicht -- dieselbe Verklemmung wäre dort möglich, wenn die erste Aktion nach der
Freigabe noch eine Sperre der zweiten braucht; nicht beobachtet. Eine Zeitgrenze je Test (pytest-timeout oder `faulthandler_timeout`) gibt
es nicht -- ein hängender Test hält den ganzen Lauf an.

#### Nachtrag 1.8.108 (3): Befunde der Endläufe auf `b8ddb1c` (nachgetragen am 15.10.2026)

Aus den Endläufen auf `b8ddb1c`, im Bericht gemeldet, hier erst mit der nächsten Runde nachgetragen (ein Doku-Commit hätte damals Regel 26
neu ausgelöst -- seit 15.10.2026 nicht mehr, siehe Regel 26):

1. **Wettlauf in der Anwendung**: `app/orders.py::create_order_revision()` vergab `max(revision_number) + 1` ohne Sperre und nach dem
   Commit der Änderung -- zwei gleichzeitige Nachträge, der zweite 500 (`uq_order_revision_number`), sein Nachtrag schon gespeichert.
   Gefunden von `test_v386::test_postgresql_two_addenda_at_once_get_two_numbers` (einer von vier Läufen). Vorgabe vom 15.10.2026 Punkt 5
   (`docs/archiv/befund-vor-echtbetrieb.md`, "Vor dem Abnahmetest").
2. **`klicktest_zeitbuchungen_liste` zwischen 0 und 2 Uhr rot** ("Liste gekürzt" der Monteurin fehlte): das Befüllen legte das
   14-Tage-Fenster relativ zum UTC-Tag an, die Seite rechnet seit 1.8.87 in Berlin. Vorgabe vom 15.10.2026 Punkt 6.
3. Nebenbefunde 4 und 5 oben (taskkill ohne Zeitlimit, `_run`-Kopien, keine Zeitgrenze je Test): Vorgabe vom 15.10.2026 Punkt 7.

Die Festlegungen 1.8.108 Nr. 1–16 sind am 15.10.2026 bestätigt. Regel 26 ist am selben Tag ergänzt: ein Commit, der nur `docs/` ändert,
löst keinen neuen Endlauf aus.

## Vor dem Abnahmetest: Klicktest nachts, Zeitgrenze je Test, `_run`, taskkill (1.8.111)

Vorgabe vom 15.10.2026, Punkte 6 und 7 (Wortlaut der ganzen Vorgabe: `docs/archiv/befund-vor-echtbetrieb.md`, "Vor dem Abnahmetest:
Zahleneingaben, lesbare Fehler, Revisionsnummer, Testablauf"):

> 6. klicktest_zeitbuchungen_liste zwischen 0 und 2 Uhr: mit fester Uhr klären, ob der Test oder die Anwendung falsch rechnet; liegt es
>    an der Anwendung, beheben.
> 7. Testablauf: Zeitgrenze je Test; die _run-Kopien in test_v363 und test_v365 schließen ihre Sitzungen; taskkill in beenden() mit
>    Zeitlimit.

Vorweg (gleiche Vorgabe): alle 16 Festlegungen 1.8.108 bestätigt; Regel 26 ergänzt -- ein Commit, der nur `docs/` ändert, löst keinen
neuen Endlauf aus.

### Umsetzung 1.8.111

#### Punkt 6: der Test rechnete falsch, nicht die Anwendung

- **Geklärt mit fester Uhr**: Instanz und Browser auf heute 00:30 Uhr Berliner Zeit (in UTC noch gestern). Die Monteur-Zeiterfassung
  bildet ihr Fenster `berlinAddDays(berlinToday(), -14)` bis `berlinToday()` (`time_tracking_field.html`, seit 1.8.87, Regel 20), der
  Server liefert genau dieses Fenster. Das Befüllen legte die 501 Buchungen der Monteurin über die letzten 15 Tage relativ zum UTC-Tag an
  und zählte das Soll im UTC-Fenster ("die Monteur-Seite bildet ihr Fenster in UTC" -- seit 1.8.87 veraltet): nachts lag das Fenster des
  Tests einen Tag neben dem der Seite, 467 statt 501 Buchungen, kein "Liste gekürzt". Die übrigen Seiten des Klicktests rechnen ebenfalls
  in Berlin, der Test dort mit `date.today()` (Ortszeit des Rechners, zufällig richtig).
- **Behoben im Test**: alle Daten aus dem Berliner Tag der Instanz (`berlin_today()`), und der Klicktest läuft jetzt immer im Nachtfenster:
  `klicktest_main(…, uhr="00:30")` und der Browser auf derselben Uhr.
- **Browser-Uhr im Werkzeug** (`scripts/cdp_klicktest.py`, Opt-in): `Werkzeug.uhr_versatz_ms()` im Befüllen (Vorsprung der festen Uhr der
  Instanz vor der echten), `Tab.browser_uhr(versatz)` vor dem ersten Laden -- `new Date()` ohne Argument und `Date.now()` laufen um den
  Versatz verschoben weiter (`BROWSER_UHR`, per `Page.addScriptToEvaluateOnNewDocument`). Ohne den Browser sähe der Klicktest einen
  Rückfall einer Seite auf UTC nicht: die echte Uhr am Tag ist in Berlin wie in UTC derselbe Tag.

#### Punkt 7: Testablauf

- **Zeitgrenze je Test** (`tests/zeitgrenze.py`, eingebunden in `tests/conftest.py`): je Test eine Uhr in einem eigenen Thread über Aufbau,
  Test und Abbau (`pytest_runtest_protocol`); läuft sie ab, schreibt sie an der Ausgabe-Umleitung von pytest vorbei "ZEITGRENZE: <Test>
  läuft länger als N s …" und den Stapel aller Threads (faulthandler) und beendet den Testprozess (`os._exit(3)` -- ein Thread, der in C an
  einer Sperre oder einem Socket wartet, lässt sich nicht anders unterbrechen). Vorgabe 300 s, je Test `@pytest.mark.zeitgrenze(n)`, für
  den Lauf `--zeitgrenze SEK`, 0 schaltet ab. Ohne `-n` endet der Lauf dort (Rückgabecode 3); im parallelen Lauf meldet xdist den Test als
  abgestürzt ("worker … crashed while running …") und ersetzt den Arbeitsprozess.
- **Befund dabei**: mit `--dist loadfile` gibt xdist nach dem Absturz die ganze Datei zurück -- einschließlich des abgestürzten Tests. Er
  lief wieder bis zur Grenze, bis xdist keine Arbeitsprozesse mehr ersetzte (gemessen: achtmal in Folge, der übrige Test der Datei lief nie;
  mit 16 Arbeitsprozessen wären es bis zu 64 × 5 min). Deshalb schreibt die Uhr den Test vor dem Beenden in eine Datei des Laufs
  (`%TEMP%/erp_pytest_zeitgrenze_<PYTEST_XDIST_TESTRUNUID>.txt`); `pytest_runtest_setup` meldet ihn beim nächsten Versuch sofort als Fehler
  ("… hat seine Zeitgrenze in diesem Lauf schon überschritten … nicht noch einmal ausgeführt"), der Rest der Datei läuft.
- **`_run` in `tests/test_v363_zweck_abnahme.py` und `tests/test_v365_abnahme_aus_protokoll.py`** (Nebenbefund 5): wie
  `tests/test_v375_rechnungen_sperren.py::_run` seit dem Nachtrag 2 -- die Sitzung der zweiten Aktion wird eigens angelegt und geschlossen,
  sobald die zweite Aktion fertig ist, bevor auf die erste gewartet wird; hängt eine der beiden, wird der Test rot ("die zweite Aktion
  hängt" bzw. "die erste Aktion hängt …") statt den Lauf anzuhalten.
- **taskkill mit Zeitlimit** (Nebenbefund 4): `scripts/cdp_klicktest.py::beenden()` ruft taskkill ohne Ausgabe (`DEVNULL` statt
  `capture_output`) und mit `TASKKILL_SEKUNDEN` = 30; läuft es länger, wird taskkill selbst beendet und eine Hinweiszeile mit der PID
  gedruckt, der Klicktest endet trotzdem. Dasselbe für `scripts/klicktest_alle.py::_baum_beenden()`.

#### Messung

Laufzeiten im parallelen Lauf (`-n 16 --dist loadfile`, Stand `b8ddb1c`, 5276 Tests, 8:00): längster Test 32,3 s
(`test_v380::test_pg_migration_refuses_with_a_list_of_duplicates_and_changes_nothing`), längster Aufbau 24,4 s (Modul-Fixture in
`test_v324`); die zehn längsten Tests alle Migrationsproben gegen PostgreSQL. 300 s je Test ist rund das Neunfache des längsten.

#### Festlegungen 1.8.111 (Bitte bestätigen)

Alle betreffen nur Werkzeug und Testablauf (Regel 28: der Bericht nennt ihre Zahl).

1. **Zeitgrenze 300 s je Test** (Aufbau, Test und Abbau zusammen), für einen Test `@pytest.mark.zeitgrenze(n)`, für den Lauf `--zeitgrenze SEK`, 0 = aus.
2. **Eigene Umsetzung (Thread, faulthandler, `os._exit(3)`) statt pytest-timeout** -- keine neue Abhängigkeit; dieselbe Wirkung wie dessen Methode "thread" unter Windows.
3. **Ein Test, dessen Zeitgrenze im parallelen Lauf abgelaufen ist, läuft im selben Lauf nicht noch einmal** (Datei je Lauf im Temp-Ordner, bleibt dort liegen -- einige Bytes je Lauf mit Abbruch).
4. **taskkill mit 30 s Zeitlimit und ohne Ausgabe**, Hinweiszeile statt Abbruch -- in `beenden()` und ebenso in `klicktest_alle.py::_baum_beenden()`.
5. **`klicktest_zeitbuchungen_liste` läuft immer bei 00:30 Uhr** (Instanz und Browser) -- im Fenster, in dem Berlin und UTC verschiedene Tage haben.
6. **Die Browser-Uhr ist ein Opt-in** (`uhr_versatz_ms()`/`browser_uhr()`); die übrigen Klicktests mit fester Uhr behalten die echte Uhr im Browser.
7. **Die `_run`-Kopien bleiben in ihren Dateien** (sie geben anderes zurück als `test_v375::_run`), mit denselben zwei Regeln: zweite Sitzung zuerst schließen, Hängen als rote Prüfung.

#### Tests und Prüfung

- Neu `tests/test_v416_testablauf.py` (11 und 3 Proben, die nur im Unterprozess laufen; davon 3 gegen PostgreSQL): ein hängender Test beendet
  den Lauf mit Stapel ("ZEITGRENZE: …", der Stapel nennt die Probe) nach 3 s statt zu hängen; im parallelen Lauf ein Absturz, der Test kein
  zweites Mal, der andere läuft ("1 passed"); eigene Grenze je Test; `--zeitgrenze 0` schaltet ab; taskkill, das hängt, bricht nach 1 s ab
  (beide Skripte); **gegen PostgreSQL die Verklemmung vom 15.10.2026 mit allen drei `_run`**: die erste Aktion sperrt Zeile 1, committet
  (angehalten), braucht danach Zeile 2; die zweite sperrt Zeile 2, wartet auf Zeile 1 und wird abgelehnt, ohne zurückzurollen -- jedes `_run`
  endet (bis 1.8.110 hingen die Kopien in v363 und v365).
- Klicktest `klicktest_zeitbuchungen_liste` bei 00:30 Uhr: 24 von 24.
- Gegenproben (Regel 24): 8 von 8 rot -- Klicktest mit dem Fenster der Monteurin in UTC wie bis 1.8.110 ("Liste gekürzt: 500 von 502"
  erwartet, fehlt), Monteur-Zeiterfassung mit "heute" in UTC wie bis 1.8.86 (fehlt -- nur sichtbar, weil der Browser mit auf 00:30
  steht), keine Uhr (der hängende Test läuft durch), Test im parallelen Lauf noch einmal ausgeführt (achtmal abgestürzt, der andere Test
  lief nie), `_run` in v363 und v365 wie bis 1.8.110 (hängt, die Prüfung bricht nach 60 s ab), taskkill ohne Zeitlimit in beiden
  Skripten (60 s statt 1 s). Jede Datei byte-genau zurück (SHA-256).
- **Angepasste Erwartungen** (Regel 28): `klicktest_zeitbuchungen_liste` -- Soll "Monteurin Zeiterfassung: Hinweis" aus dem Berliner Tag statt
  dem UTC-Tag (altes Soll nachts veraltet seit 1.8.87); Aufbau: feste Uhr 00:30 und Browser-Uhr, `heute_utc` entfällt, `anna_tag` nur ≠ heute.


## Verbindungsprotokoll je Instanz, Ausgang hängender Anfragen (1.8.115)

Vorgabe vom 16.10.2026, Punkt 2: Klicktest-Werkzeug -- Verbindungsprotokoll von uvicorn (trace) je Instanz; Ausgang hängender Anfragen
(`loadingFailed`) im Netzprotokoll.

### Umsetzung 1.8.115

- **Verbindungsprotokoll** (`scripts/cdp_klicktest.py::log_konfiguration()`): jede Klicktest-Instanz startet uvicorn mit
  `--log-level trace` und einer eigenen Log-Konfiguration (`uvicorn-log.json` im Arbeitsordner). Die Spur -- „HTTP connection
  made/lost“ aus `uvicorn.error`, jede ASGI-Nachricht aus `uvicorn.asgi` (Start mit Methode und Pfad, Antwort-Kopf mit Status, Körper
  nur als `<n bytes>`, `http.disconnect`, Ende oder Ausnahme) und das Zugriffsprotokoll -- steht mit Zeitstempel in Sekunden seit 1970
  in `verbindungen.log`; Meldungen ab INFO bleiben in `server.err.log`, das Zugriffsprotokoll zusätzlich in `server.out.log`. Kopfzeilen
  (Cookies) und Inhalte ersetzt uvicorn selbst durch Platzhalter. Beide Startwege (mit fester Uhr im eigenen Prozess, sonst
  `python -m uvicorn`) nehmen sie.
- **Abgleich** (`Netzprotokoll.server_stand()`, `verbindungsprotokoll_lesen()`): unter jeder Anfrage eines Berichts (offen, beim
  Wechsel offen geblieben, fehlgeschlagen, Ausgang) steht, wo sie auf dem Server steht -- „Server: [41] angekommen +0,0 s, Antwort-Kopf
  200 +0,2 s, Körper gesendet +0,2 s, fertig +0,2 s“, „noch ohne Antwort-Kopf“, „Browser hat abgebrochen“, „Verbindung beendet“
  (vor dem Ende der Antwort) oder „nicht angekommen“. Zugeordnet wird die erste ASGI-Aufgabe mit derselben Methode und demselben Pfad,
  die frühestens 0,25 s vor dem Start im Browser begann (dieselbe Uhr) und vor dem Start der nächsten gleichen Anfrage im Browser -- im
  ersten Lauf des neuen Klicktests bekam eine nie gesendete, im Netz angehaltene Statusabfrage die Serverzeile der gleichen Abfrage der
  danach geöffneten Seite. Die Datei wird nur neu gelesen, wenn sie gewachsen ist. Am Ende eines nicht erfolgreichen Laufs nennt das
  Werkzeug ihren Pfad.
- **Ausgang** (`Netzprotokoll.ausgang_bericht()`): jede Anfrage, die ein Bericht als offen (oder beim Wechsel offen geblieben) gemeldet
  hat, bekommt ihren Ausgang nachgetragen, sobald der Browser ihn meldet -- „fertig, Status 200 nach 61,2 s“ oder „fehlgeschlagen:
  net::ERR_ABORTED (abgebrochen) nach 3,1 s“ (`Network.loadingFailed`, Dauer aus den Zeitstempeln des Browsers) -- in der nächsten
  Meldung (ein neuer Ausgang gilt als Änderung, die Meldung kommt nicht als „unverändert“) und am Ende jedes Laufs, auch eines
  erfolgreichen, dort mit den bis dahin offenen („noch offen nach …“). Jeder Ausgang einmal.

#### Festlegungen 1.8.115 (Bitte bestätigen)

Alle betreffen nur Werkzeug und Testablauf (Regel 28: der Bericht nennt ihre Zahl).

1. **Die Spur läuft in jedem Klicktest mit** (nicht nur auf Wunsch): `verbindungen.log` je Instanz im Arbeitsordner, mit Zeitstempel in Sekunden seit 1970.
2. **Meldungen ab INFO bleiben in `server.err.log`**, die Spur steht nur in `verbindungen.log`; das Zugriffsprotokoll in beiden.
3. **Zuordnung über Methode und Pfad: die erste ASGI-Aufgabe ab 0,25 s vor dem Start im Browser und vor dem Start der nächsten gleichen Anfrage im Browser** -- bei zwei gleichen Anfragen im selben Augenblick kann sie die andere treffen.
4. **„Verbindung beendet“ nur, wenn die Verbindung vor dem Ende der Antwort endete.**
5. **Ausgang nur für Anfragen, die ein Bericht als offen gemeldet hat** -- nicht für jede fehlgeschlagene; am Ende jedes Laufs (auch eines erfolgreichen) samt der noch offenen.

#### Nebenbefunde (nur gemeldet)

1. **Chrome meldet für eine im Netz angehaltene Anfrage (Fetch, Stufe Request) beim Wechsel des Dokuments kein Ende** -- weder
   `loadingFailed` noch `loadingFinished`; sie bleibt im Netzprotokoll „beim Wechsel offen geblieben“ und heißt am Ende „noch offen“. Das
   Werkzeug sagt das so, statt einen Ausgang zu erfinden.
2. **`klicktest_versandprotokoll` scheiterte im Endlauf von 1.8.114 am Binden seines SMTP-Testservers** („Socketadresse wird schon
   verwendet“): der Port wird beim Befüllen gewählt und erst in `pruefen()` belegt -- dazwischen kann ihn ein anderer Prozess nehmen (dort
   liefen drei Klicktests und ein Testlauf daneben). Einzeln nachgelaufen 45 von 45. Dasselbe Muster haben vermutlich die übrigen Klicktests
   mit SMTP-Empfänger im Skript.

#### Tests und Prüfung

- Neu `tests/test_v420_klicktest_verbindungen.py` (11 Tests): ein echter uvicorn (Kindprozess, kleine ASGI-App) mit der Log-Konfiguration des
  Werkzeugs -- die Spur steht mit Zeitstempel in der Datei, ohne Körper und Kopfzeilen, INFO weiter auf stderr; eine fertige und eine
  nach 0,5 s verlassene Anfrage gelesen; `server_stand()` für fertig, verlassen („Verbindung beendet“) und nicht angekommen; ein Bericht
  mit Serverzeile unter der offenen Anfrage; Ausgang nach `loadingFailed` (einmal), spät fertig mit Status und Dauer, nie gemeldet ohne
  Ausgang, Ende des Laufs mit noch offenen, neuer Ausgang ändert die Meldung; Start der Instanz mit trace auf beiden Wegen.
- Gegenproben (Regel 24): Start ohne trace, ASGI-Spur nicht in der Datei, offene Anfragen nie vorgemerkt -- alle erwarteten Prüfungen
  rot, jede Datei byte-genau zurück (SHA-256).
- Neu Klicktest `scripts/klicktest_verbindungsprotokoll.py` (15 Prüfungen, echter Chrome und uvicorn): `verbindungen.log` im
  Arbeitsordner; Statusabfrage der Kundenakte im Netz angehalten -- im Bericht offen, nicht gesendet, „Server: nicht angekommen“;
  fortgesetzt -- Ausgang „fertig, Status 200“ mit Serverzeile (angekommen, Antwort-Kopf 200, fertig), einmal; am Netz gescheitert
  (`Fetch.failRequest`) -- Ausgang „fehlgeschlagen: net::ERR_CONNECTION_RESET“ (`loadingFailed`), nie angekommen, auch nicht über die
  gleiche Anfrage der nächsten Seite; Seitenwechsel während angehalten -- am Ende „noch offen“. Der erste Lauf fand die falsche Zuordnung
  (oben) und dass Chrome für eine im Netz angehaltene Anfrage beim Seitenwechsel kein Ende meldet (Nebenbefund 1). 15 von 15; dazu
  `klicktest_anmelden` mit dem neuen Werkzeug 69 von 69, `verbindungen.log` mit 2431 Zeilen.
- Ein vierter Gegenprobenfall (Zuordnung ohne Obergrenze) ist rot wie erwartet; zusammen 4 Fälle, 12 erwartete rote Prüfungen.
- **Angepasste Erwartungen** (Regel 28): `test_v400::test_a_document_change_keeps_the_open_requests_of_the_old_document_until_the_next_one`
  -- altes Soll: nach dem späten Ende der beim Wechsel offen gebliebenen Abmeldung nur „keine offenen Anfragen“ und der Fehlschlag; neues
  Soll: dazu einmal „Ausgang zuvor als offen gemeldeter Anfragen: 1 … -> fertig, Status 200 nach 0,6 s“, beim nächsten Bericht wie bisher.


## JS-Ausnahmen in node-Tests, Planungsvorschlag mit echtem Dienst (1.8.116)

Vorgabe vom 16.10.2026, Punkt 5: `test_v405` (Planungsvorschlag) prüft nichts -- Testattrappe wie der echte Dienst, mit Gegenprobe.
Muster: eine JS-Ausnahme in einem node-Test lässt den Test scheitern; was dadurch rot wird, ist ein Befund und wird behoben.

### Befund

`test_namen_im_planungsvorschlag_bleiben_text` war grün, ohne etwas zu prüfen: die Attrappe (`FAKE_DOM` in `tests/test_v334_auswahl_restfaelle.py`)
kannte `element.remove()` nicht; `speichern()` nimmt nach jedem gelungenen Speichern den Hinweis „Anmeldung abgelaufen“ weg
(`_dkAnmeldungAbgelaufen(false)`) und scheiterte mit „TypeError: el.remove is not a function“; `calculateSuggestion()` fing die Ausnahme und
schrieb ihren Text in den Hinweis -- darin stand kein `<img`, der Test war grün. Die Antwort des Dienstes war zudem erfunden.

### Umsetzung 1.8.116

- **Fänger** (`tests/node_lauf.py`): jeder node-Lauf eines Tests bekommt einen Vorspann -- ein Worker-Thread verbindet sich mit dem
  Inspector des Hauptthreads (`inspector.Session.connectToMainThread()`), hält bei jeder Ausnahme an, auch einer gefangenen
  (`Debugger.setPauseOnExceptions` „all“), merkt sie sich in einem gemeinsamen Speicher und lässt weiterlaufen. Am Ende meldet der Vorspann
  jeden Programmfehler (TypeError, ReferenceError, SyntaxError, RangeError, URIError, EvalError) auf stderr, der Test scheitert mit
  `JsAusnahme` (Klasse, Funktion, Zeile, Text). Eine gewollte Ausnahme der Seite ist ein `Error` und bleibt erlaubt; Ausnahmen in node
  selbst zählen nicht. `_node()` (test_v314) und test_v338 laufen darüber; `test_jeder_node_lauf_geht_ueber_node_lauf` hält das per AST fest
  (Ausnahme: die reine Syntaxprüfung in test_v398).
- **Was dadurch rot wurde** (Befunde, behoben): fünf Tests in drei Dateien. (1) Die Attrappe kannte `remove()` nicht (Planungsvorschlag);
  jetzt entfernt `remove()` das Element wie im Browser. (2) `seite()` band immer dieselben sechs Bausteine ein und nie `_fehlertext.html`:
  jede Seite, die `fehlerText()` nutzt, scheiterte im Test bei jeder abgelehnten Antwort an „fehlerText is not defined“ (Kundenakte,
  `test_kunden_kategorie_ohne_still_vorgewaehlte_vorgabe`) -- jetzt genau die Bausteine, die die Seite selbst einbindet (`eingebunden()`,
  auch über Teilvorlagen), wie im Browser. (3) `istLokalesZiel()` fängt bei kaputter Prozentkodierung absichtlich den `URIError` von
  `decodeURIComponent` (Angriffstabelle in test_v401) -- erlaubt mit Grund. (4) Der Netzfehler „TypeError: Failed to fetch“ (so meldet ihn
  `fetch()`, und der Baustein beim Hochladen ebenso) -- erlaubt mit Grund (test_v404). (5) Die Attrappe in test_v338 wirft absichtlich
  einen SyntaxError (Antwort ohne JSON) -- dort erlaubt.
- **Planungsvorschlag** (`test_v405::test_namen_im_planungsvorschlag_bleiben_text`): die Antwort kommt vom echten Dienst
  (`POST /api/planning/suggestion` mit einer abwesenden Mitarbeiterin und einem Feiertag, beide mit `<img onerror>` im Namen); der Test
  setzt die Felder der Seite, prüft, dass die Seite genau diese Werte schickt, dass der Hinweis gezeichnet ist (Name und Feiertag als
  Text), kein `<img`, und dass das vorgeschlagene Ende übernommen ist.

#### Festlegungen 1.8.116 (Bitte bestätigen)

Alle betreffen nur den Testablauf (Regel 28: der Bericht nennt ihre Zahl).

1. **Programmfehler sind TypeError, ReferenceError, SyntaxError, RangeError, URIError, EvalError -- auch gefangen**; ein `Error` (api() bei 4xx/5xx, zahlLesen(), Zeitlimit) bleibt erlaubt.
2. **Erlaubt sind nur Fälle mit Grund**: `istLokalesZiel`/URIError, „TypeError: Failed to fetch“ überall, je Test eine Attrappe, die absichtlich wirft (`erlaubt=`).
3. **`seite()` bindet genau die Bausteine ein, die die Seite einbindet** (auch über Teilvorlagen), aus `BAUSTEINE` samt `_fehlertext.html`.
4. **Die Attrappe entfernt ein Element mit `remove()`**; ein späteres `getElementById` legt es wie bisher neu an.
5. **Der Fänger läuft über den Inspector in einem Worker-Thread**, als Vorspann vor jedem Skript, Rückgabecode 97 -- kein npm-Paket.

#### Nebenbefunde (nur gemeldet)

1. **Planungsvorschlag für Büro – Auftrag zeigt „Name (undefined)“**: der Server entfernt für diese Rolle `type` aus den Abwesenheiten
   (`app/routers/planning.py::_redact_suggestion_absences()`), `planning.html::calculateSuggestion()` hängt ihn trotzdem an.

#### Tests und Prüfung

- Neu `tests/test_v421_node_ausnahmen.py` (9 Tests): gefangener TypeError, ReferenceError im async-Ablauf, ungefangener Fehler scheitern
  mit Klasse, Funktion und Zeile; ein Error bleibt erlaubt, ein URIError außerhalb von `istLokalesZiel` nicht; die erlaubten Fälle mit
  Grund; `require` eines fehlenden Moduls (node intern) zählt nicht; die Ausgabe bleibt unverändert; jeder node-Lauf über
  `tests/node_lauf.py` (AST) samt Probe des Scanners.
- Alle 1158 node-basierten Tests (23 Dateien) mit dem Fänger grün, nachdem die fünf Befunde behoben bzw. mit Grund erlaubt sind.
- Gegenproben (Regel 24): 4 Fälle, alle erwarteten Prüfungen rot, jede Datei byte-genau zurück (SHA-256) -- Attrappe ohne `remove()`
  (Planungsvorschlag rot mit „JS-Ausnahme … TypeError in _dkAnmeldungAbgelaufen“), Planungsvorschlag ohne `esc()` (rot: `<img` im
  Hinweis), Fänger aus (fünf Tests in test_v421 rot), die sechs Bausteine von bisher ohne `_fehlertext.html` (Kundenkategorie rot mit
  „ReferenceError … fehlerText is not defined“).
- **Angepasste Erwartungen** (Regel 28):
  - `test_v405::test_namen_im_planungsvorschlag_bleiben_text` -- altes Soll „kein `<img` im Hinweis“ (mit erfundener Antwort, ohne Felder);
    neues Soll „Antwort vom echten Dienst, die Seite schickt die Werte der Felder, Hinweis gezeichnet mit Name und Feiertag als Text, kein
    `<img`, Ende übernommen“.
  - `test_v334::seite()` -- Aufbau: die eingebundenen Bausteine statt fester sechs; `FAKE_DOM` mit `remove()`.
  - `test_v314::_node()`, `test_v338::_messages()` (node-Lauf) -- Aufbau: über `tests/node_lauf.py`; test_v338 erlaubt den SyntaxError
    seiner Attrappe.

## Strukturtests für Basis-Templates und Makros (1.8.123)

Vorgabe vom 17.10.2026, Stufe 0a des Redesigns (übernommen wie gegeben): „Strukturtests fit machen für Basis-Templates und Makros.
Vorlagen und App-Code bleiben unverändert, nur Tests ändern sich. Die Scanner (vorlagen_js, vorlagen_html, vorlagen_zahlen,
vorlagen_navigation) und die node-Attrappe sollen künftig auch erfassen: 1. Vorlagen in Unterordnern von app/templates/. 2. Seiten mit
{% extends %}: geprüft wird die zusammengesetzte Seite (Basis-Template plus Blöcke der Seite). 3. Makros ({% macro %}, {% import %},
{% from … import %}, {% call %}): das HTML im Makro wird geprüft. 4. Der _speichern-Test akzeptiert das Include auch im Basis-Template
der Seite. 5. Die node-Attrappe bindet auch die Bausteine des Basis-Templates ein, in derselben Reihenfolge wie im Browser. Gegenprobe:
Für jeden Scanner einen Test mit eigenen Fixture-Vorlagen außerhalb von app/templates, der beweist, dass ein Verstoß erkannt wird, wenn
er (a) in einem Makro, (b) in einem Unterordner, (c) in einem Basis-Template steckt. Jede Gegenprobe muss vor der Scanner-Änderung rot
sein. Bestehende Tests bleiben grün ohne geänderte Erwartungen.“ Anlass: der Befund zum Frontend vom selben Tag (kein Basis-Template,
alles CSS und JS inline, 53 Seiten; die Scanner sahen nur die oberste Ebene und nur `{% include %}`).

### Befund

- Die Scanner lasen nur `app/templates/*.html` und setzten nur `{% include "…" %}` ein; `{% extends %}`, `{% import %}` und
  `{{ makro() }}` wurden zu Leerzeichen. Die Listen der Vorlagen in test_v398, test_v399 und test_v400 kamen aus `glob("*.html")`.
- Ein Verstoß, der erst in der zusammengesetzten Seite einer ist, blieb ungesehen: ein Handler im Makro oder im Basis-Template, der eine
  Funktion der Seite ruft; ein Zahlenfeld im Basis-Template, das der Block der Seite roh liest (und umgekehrt); ein Baustein, den nur
  das Basis-Template einbindet (die Attrappe ließ ihn weg -- „fehlerText is not defined“).
- Das Einsetzen las auch Jinja-Kommentare: der Kommentar in `_topbar.html` nennt `{% include "_sidebar.html" %}` wörtlich, die Scanner
  setzten die Seitenleiste dort ein -- in den 42 Seiten mit Topbar stand sie doppelt im Zusammenhang. Jinja setzt in einem Kommentar
  nichts ein. An keinem Fund änderte das etwas (dieselben Stellen, je Stelle einmal gemeldet).
- Die Attrappe ordnete die Bausteine nach der Liste `BAUSTEINE`, nicht nach der Seite.

### Umsetzung 1.8.123

- **Zusammensetzen** (`tests/vorlagen_js.py::zusammensetzen(name, mit_includes=True, wurzel=None)`): die Seite so, wie Jinja sie
  zeichnet -- das Basis-Template (auch über mehrere Stufen) mit den Blöcken der abgeleiteten Vorlagen (nach Namen, verschachtelt,
  `{{ super() }}` über alle Stufen), `{% include %}` (auch ein Include, das selbst erbt), und für `{% import %}`/`{% from … import %}` die
  `{% macro %}`-Blöcke der Datei an der Stelle des Imports (je Datei einmal, ihre eigenen Importe mit). Die Herkunft nennt je Abschnitt
  Datei und Stelle, jede beteiligte Datei mit einer Marke der Länge 0. `vorlage_mit_includes()` und `skript_der_vorlage()` laufen
  darüber. `seitentext()`/`seitenskripte()`: dasselbe ohne eingesetzte Includes -- was die Vorlage selbst samt Basis und Makros
  beiträgt; ohne extends und Import der Dateitext.
- **Was sich nicht auflösen lässt, ist rot** (`VorlagenFehler`): Name aus einer Variablen oder Liste, zweites oder bedingtes extends,
  ein Block zweimal, ein Tag ohne Ende, Schleifen über extends (über include wie bisher `JsFehler` „Include-Schleife“).
- **Listen**: `alle_vorlagen(wurzel)` (auch Unterordner, Namen wie Jinja: „teile/x.html“), `seiten(wurzel)` (keine andere Vorlage
  bindet sie ein, erweitert oder importiert sie, Name nicht mit „_“), `vorlagen_verweise()`, `basis_kette()`, `ort()` (Datei und
  Zeile einer Stelle).
- **vorlagen_html**: `alle_vorlagen()` aus `vorlagen_js`; `zusammenhaenge()` zählt extends und import wie include -- ein
  Basis-Template und eine Makro-Datei werden im Zusammenhang der Seite gelesen, die sie nutzt.
- **vorlagen_zahlen**: der Scanner liest je Vorlage ihren Seitentext (Markup und Skripte samt Basis und Makros), ein Fund nennt die
  Datei und Zeile, in der er steht; `alle_funde()` je Stelle einmal; `ohne_einbindung()` über `seiten()` (neu, auch in test_v414).
- **vorlagen_navigation**: je Vorlage ihr Seitentext; die Stelle eines Handlers in seiner Datei.
- **_speichern-Test** (test_v398): wer `lesen()`/`speichern()` nutzt, bindet den Baustein selbst oder in einem seiner Basis-Templates
  ein; ein Basis-Template darf ihn für eine Vorlage einbinden, die von ihm erbt und ihn nutzt.
- **node-Attrappe** (test_v334): `eingebunden()` aus der zusammengesetzten Seite (ein Include im Kommentar zählt nicht),
  `bausteine_der_seite()` in der Reihenfolge ihrer Skripte in der Seite -- `_links.html` bindet `_weiterleitung.html` vor dem eigenen
  Skript ein, `_weiterleitung.html` läuft zuerst.
- **Wächter** `test_kein_scanner_liest_nur_die_oberste_ebene`: kein `glob("*.html")` in den Scannern und ihren Tests.

#### Festlegungen 1.8.123 (alle bestätigt am 17.10.2026; 1, 6 und 9 mit Ergänzungen, umgesetzt in 1.8.124)

Alle betreffen nur den Testablauf (Regel 28: der Bericht nennt ihre Zahl).

1. **Makros an der Stelle des Imports, nicht je Aufruf**: je importierte Datei einmal ihre `{% macro %}`-Blöcke. Was ein Aufruf
   hineinreicht (`{{ feld(typ="number") }}`), sieht der Scanner nicht (wie jedes `{{ … }}`); geprüft wird das HTML im Makro.
2. **Importe einer abgeleiteten Vorlage außerhalb ihrer Blöcke** stehen vor dem Text des Basis-Templates; was sie sonst außerhalb ihrer
   Blöcke hat, fehlt -- wie bei Jinja.
3. **Jinja-Kommentare zählen nicht**, auch nicht ein Include darin -- wie bei Jinja.
4. **Nicht auflösbar ist rot** (`VorlagenFehler`), nicht still übergangen.
5. **vorlagen_zahlen und vorlagen_navigation lesen den Seitentext** (mit Basis und Makros, ohne Includes -- eine Teilvorlage bleibt wie
   bisher eigene Datei); ein Basis-Template wird zusätzlich für sich gelesen, ein Fund je Stelle einmal gemeldet.
6. **Seite** = keine andere Vorlage bindet sie ein, erweitert oder importiert sie, Name nicht mit „_“; vorlagen_html liest Basis und
   Makro-Datei im Zusammenhang der Seite, die sie nutzt.
7. **_speichern-Test**: Include selbst oder in einem Basis-Template; ein Basis-Template nur, wenn es selbst oder eine Vorlage, die von ihm
   erbt, den Baustein nutzt.
8. **node-Attrappe**: Bausteine in der Reihenfolge ihrer Skripte in der zusammengesetzten Seite, je Baustein einmal.
9. **Die Liste der Vorlagen kommt aus `vorlagen_js.alle_vorlagen()`**, der Wächter in test_v428 verbietet `glob("*.html")` in den
   Scannern und ihren Tests.

#### Nebenbefunde (nur gemeldet)

1. **Weitere Strukturtests lesen nur die oberste Ebene** (`glob("*.html")`): test_v254 (Topbar), test_v313, test_v328 (Links im
   JavaScript), test_v333, test_v390, test_v405, test_v423, test_v424, test_v426 -- eine Vorlage in einem Unterordner prüfen sie nicht.
   **Und Tests, die ein Include wörtlich in der Seite verlangen**: test_v254 (Topbar neben der Seitenleiste), test_v269 und test_v272
   (Monteurs-Kopfzeile), test_v313, test_v333 (`_auswahl.html`), test_v337 (`_unterschrift.html`), test_v390 (`_berlin_date.html`),
   test_v397, test_v401 (`_weiterleitung.html`) -- steht das Include künftig im Basis-Template, melden sie die Seite fälschlich.
   Vorschlag: Stufe 0b vor dem ersten Basis-Template, mit `alle_vorlagen()`, `seiten()` und der Herkunft aus `zusammensetzen()`, je
   mit Gegenprobe.

#### Tests und Prüfung

- Neu `tests/test_v428_strukturtests_basis_und_makros.py` (39 Tests): die Gegenproben unten; das Zusammensetzen gegen echtes Jinja
  (zwei Basis-Templates, verschachtelte Blöcke, `super()` über zwei Stufen, Include im Block, das selbst erbt, Include im Kommentar,
  Text außerhalb der Blöcke -- ohne Kommentare zeichengleich, jede Herkunft zeigt auf ihre Datei); `seitentext()`; Makros an der Stelle
  des Imports (je Datei einmal, Makro ruft Makro einer zweiten Datei, Text außerhalb der Makros fehlt); `seiten()`, Unterordner,
  `basis_kette()`; sieben nicht auflösbare Formen und zwei Schleifen rot.
- **Gegenproben** (je Scanner vier Fälle: „direkt“ in einer Datei -- fand der Scanner schon, die Probe enthält etwas Erkennbares --,
  Makro, Unterordner, Basis-Template; nur Schnittstellen von vor 1.8.123), Lauf vor und nach der Änderung der Scanner:

  | Scanner | direkt | (a) Makro | (b) Unterordner | (c) Basis-Template |
  |---|---|---|---|---|
  | vorlagen_js (Anfrage außerhalb, test_v400) | grün / grün | rot / grün | rot / grün | rot / grün |
  | vorlagen_html (ohne esc(), Jinja im on…) | grün / grün | rot / grün | rot / grün | rot / grün |
  | vorlagen_zahlen (roh, type="number") | grün / grün | rot / grün | rot / grün | rot / grün (beide Richtungen) |
  | vorlagen_navigation | grün / grün | rot / grün | rot / grün | rot / grün (mit `super()`) |

  Dazu, vorher rot und nachher grün: Attrappe mit Baustein nur im Basis-Template („fehlerText is not defined“) und mit Reihenfolge
  („Cannot access 'FEHLER_PRAEFIX' before initialization“); `_speichern.html` im Basis-Template genügt (Seite und Basis); zwei
  Fehlalarme für ein Basis-Template in vorlagen_zahlen (`ohne_einbindung()`, test_v414); der Wächter (sechs Funde: vorlagen_html,
  vorlagen_zahlen, vorlagen_navigation, test_v398, test_v399, test_v400). Vorher und nachher grün (bleiben rot erkannt): Seite ohne
  Include und ohne Basis mit Include, Basis mit Include ohne nutzende Vorlage, Seite im Unterordner ohne Include. Vorher 20 rot und 7 grün,
  nachher 27 grün.
- **Abzug aller Scanner-Ausgaben** über die 74 echten Vorlagen vor und nach dem Umbau (899 Einträge, Skript im Scratchpad): alle Funde
  aller vier Scanner gleich (ungeschützt, Handler, Links, Jinja, Zahlen, ohne Einbindung, Navigationen, Schreibstellen je Stelle,
  Anfragen außerhalb in den Seiten). Unterschiede nur: 43 Vorlagen ohne die zweite Kopie der Seitenleiste aus dem Kommentar (Text,
  Schreibstellen, Elemente -- je Stelle dieselben, nur nicht mehr doppelt); `_topbar.html` für sich ohne `_sidebar.html`; 30 Seiten
  mit anderer Reihenfolge der Bausteine in der Attrappe (dieselbe Menge). Das neue Zusammensetzen gegen das alte: 31 Vorlagen
  zeichengleich, 43 nur ohne den Kommentar-Include anders; `seitentext()` gleich dem Dateitext bei allen 74; `seiten()` = die 53 Seiten.
- **Gegenprobe der Aufbau-Tests** (Plugin im Scratchpad, nichts unter `app/` geändert): `super()` nicht eingesetzt → 2 rot; Kommentare
  nicht ausgeblendet → 1 rot (zuerst grün: der Kommentar stand in der Probe außerhalb der Blöcke, wo Jinja ohnehin nichts zeichnet --
  Test nachgeschärft, Kommentar ins Basis-Template); Makros nicht eingesetzt → 5 rot.
- **Angepasste Tests** (Regel 28) -- nur Aufbau, keine Erwartung:
  - test_v398 `VORLAGEN`, test_v399 `VORLAGEN`, test_v400 `_alle_funde()` -- Aufbau: Liste aus `vorlagen_js.alle_vorlagen()` statt
    `glob("*.html")`.
  - test_v398 `test_templates_using_the_baustein_include_it` -- Aufbau: Include auch im Basis-Template; das Soll für Vorlagen ohne
    extends unverändert (nutzt ⇔ bindet selbst ein), Meldung „… weder selbst noch über ein Basis-Template ein“.
  - test_v334 `eingebunden()`, `seite()` -- Aufbau: aus der zusammengesetzten Seite, Bausteine in Skript-Reihenfolge (neu
    `bausteine_der_seite()`).
  - test_v414 `test_jede_seite_mit_zahlenfeld_bindet_den_baustein_ein` -- Aufbau: über `vorlagen_zahlen.seiten()` statt aller Vorlagen
    ohne „_“.

## Strukturtests, Stufe 0b (1.8.124)

Vorgabe vom 17.10.2026 (übernommen wie gegeben): „Stufe 0b des Redesigns. Nur Tests ändern sich, Vorlagen und App-Code bleiben
unverändert. Festlegungen 1.8.123 sind bestätigt, 1, 6 und 9 mit den Ergänzungen 2 bis 4: 1. Die neun Strukturtests v254, v313, v328,
v333, v390, v405, v423, v424 und v426 auf alle_vorlagen(), seiten() und zusammensetzen() umstellen. Die neun Tests, die ein Include
wörtlich in der Seite verlangen, akzeptieren es auch im Basis-Template (wie bei _speichern). 2. Wächter (zu 9): prüft alle Dateien unter
tests/ statt nur LESER und erkennt jedes Auflisten des Vorlagenordners an alle_vorlagen() vorbei (glob, rglob, iterdir, os.listdir).
3. Seiten-Abgleich (zu 6): Ein Test stellt sicher, dass seiten() genau die Vorlagen enthält, die irgendwo in app/ per TemplateResponse
ausgeliefert werden. 4. Makro-Regel (zu 1): Kein Makro-Parameter darf in type=, on…= oder href= landen. Was die Scanner prüfen, steht
fest im Makro oder wörtlich in der Seite (über {% call %}). Wächter-Test dafür, als neue Festlegung ins Archiv. Gegenprobe: Für 2, 3 und
4 je ein Fixture-Verstoß, der vorher unerkannt blieb und jetzt rot wird. Für 1 ein Vorher/Nachher-Abzug aller Funde der neun Tests an den
echten Vorlagen, der unverändert sein muss. Bestehende Erwartungen bleiben unverändert.“

### Umsetzung 1.8.124

- **Die neun Strukturtests** lesen die Vorlagen über `vorlagen_js.alle_vorlagen()`; je Test liefert eine Hilfsfunktion die Funde, der
  Test prüft dieselbe Erwartung wie bisher: v254 `_seitenleiste_ohne_topbar()` (Seiten aus `seiten()`, Seitenleiste und Topbar in der
  zusammengesetzten Seite), v313 `_seiten_mit_zeitliste()`, v328 `_vorlagen_links()`, v333 `_auswahl_nutzer()`, v390 `_fundstellen()`/
  `_verbotene()`/`_helfer_nutzer()`, v405 `_escaping_funde()`, v423 `_hidden_vorlagen()`, v424 `_vorhanden()`, v426 `_ist_markup()`.
- **Include auch im Basis-Template**: `vorlagen_js.bindet_ein(name, baustein)` -- das Include selbst oder in einem Basis-Template der
  Kette, nach den Tags (ein Include im Kommentar zählt nicht), nicht über eine Teilvorlage (wie bisher). Genutzt in v254 (über die
  zusammengesetzte Seite), v269, v272, v313, v333, v337, v390, v397 und v401 (`_seiten_mit_sicheresziel()`, Vorlagen ohne „_“ im
  Dateinamen).
- **v423**: die Regel `.hidden{display:none}` zählt, wo die Vorlage gezeichnet wird -- in ihrer zusammengesetzten Seite (auch im
  Basis-Template oder einer eingebundenen Teilvorlage), für eine Teilvorlage, ein Basis-Template oder eine Makro-Datei in jeder Seite, die
  sie nutzt. Das CSS wandert mit dem Redesign ins Basis-Template; je Datei hätte der Test dann jede Seite gemeldet.
- **Wächter** (`test_v428::test_kein_scanner_liest_nur_die_oberste_ebene`, `vorlagen_auflistungen()`): jede Datei unter `tests/`, per AST;
  der Vorlagenordner ist ein Text „templates“ bzw. „…/app/templates“, ein Name oder Attribut `TEMPLATES`/`TEMPLATES_DIR`/`templates`
  oder ein Name, dem so etwas zugewiesen wird (in der Datei); gemeldet wird glob, rglob, iterdir, walk, scandir auf ihm oder mit einem
  Muster `*.html`, `os.listdir`/`os.scandir`/`os.walk`, `glob.glob`/`iglob`, `list_templates()` auf ihm -- außer in
  `vorlagen_js.alle_vorlagen()`. Die Liste `LESER` ist weg.
- **Seiten-Abgleich** (`test_v429::test_seiten_sind_genau_die_ausgelieferten_vorlagen`, `ausgelieferte_vorlagen()`): jeder Aufruf von
  `TemplateResponse` unter `app/` per AST, auch als Argument (`run_in_threadpool(templates.TemplateResponse, …)`); der Name aus `name=`,
  sonst das Argument nach `request`; ein Text, `a if b else c`, ein Name über seine Zuweisungen in derselben Funktion -- sonst „nicht
  auflösbar“ (rot). `seiten()` und die ausgelieferten Namen müssen in beide Richtungen gleich sein. Heute 53 = 53.
- **Makro-Regel** (`vorlagen_html.jinja_handler()`, damit in `alle_funde("jinja")` und `test_v407::test_keine_jinja_werte_in_on_attributen`,
  dazu `test_v429::test_kein_makro_parameter_in_type_on_href`): ein kleiner Tag-Leser geht durch den Inhalt jedes Makros (auch
  verschachtelt, `vorlagen_js.makro_bereiche()`).

#### Festlegungen 1.8.124 (alle bestätigt am 17.10.2026)

Alle betreffen nur den Testablauf (Regel 28: der Bericht nennt ihre Zahl).

1. **Makro-Regel** (die neue Festlegung zu 1.8.123 Nr. 1): in einem Makro steht in `type=`, `on…=` und `href=` kein Jinja -- weder
   `{{ … }}` (auch nicht `caller()`) noch `{% … %}` --, an der Stelle eines Attributs kein `{{ … }}` (`<div {{ attrs }}>`), in keinem
   Attributnamen Jinja (`on{{ x }}=`). Ein `{% if %}` um feste Attribute ist erlaubt (sie stehen wörtlich da). Andere Attribute (`id`,
   `class`, `value`, `data-…`) dürfen Parameter tragen. Ein `on…="…{{ … }}…"` meldet wie bisher die Prüfung der on…-Attribute, einmal.
2. **Wächter**: jede Datei unter `tests/`, per AST; Vorlagenordner und gemeldete Aufrufe wie oben; einzige Ausnahme
   `vorlagen_js.alle_vorlagen()`. Ein Name gilt dateiweit als Vorlagenordner, sobald ihm irgendwo einer zugewiesen wird (Über-Annäherung).
3. **Seiten-Abgleich**: die Namen aus `TemplateResponse` wie oben; nicht auflösbar ist rot; Gleichheit in beide Richtungen.
4. **Include auch im Basis-Template** (`bindet_ein()`): selbst oder in der Kette der Basis-Templates, nach den Tags, nicht über eine
   Teilvorlage.
5. **v423**: die Regel `.hidden` zählt, wo die Vorlage gezeichnet wird (zusammengesetzte Seite; für Teilvorlage, Basis und Makro-Datei
   jede Seite, die sie nutzt).
6. **v254**: Seiten aus `seiten()`; Seitenleiste und Topbar in der zusammengesetzten Seite (auch über eine Teilvorlage).
7. **v401**: Vorlagen ohne „_“ im Dateinamen (in Unterordnern der Name der Datei, nicht der Pfad).

#### Nebenbefunde (nur gemeldet)

1. **Vier weitere wörtliche Include-Prüfungen für einzelne Seiten** (die Liste von 1.8.123 war unvollständig): test_v314 (Dashboard →
   `_berlin_date.html`), test_v338 (Auftragsseite → `_fehlertext.html`), test_v340 (Projektmappe → `_fehlertext.html`), test_v418
   (Projektmappe und Kundenakte → `_email_dispatch.html`). Wandert eines dieser Includes ins Basis-Template, werden sie rot -- dann auf
   `bindet_ein()` umstellen.
2. **test_v272** verlangt in den vier Monteursseiten `get_theme().accent_color` im eigenen `:root{`-Block -- wandert der Token-Block ins
   Basis-Template (Stufe 1), ist das eine echte Erwartung, keine Include-Frage.
3. **Zählfehler im Bericht zu 1.8.123, Frage 4**: der Musterabgleich traf in den neun Dateien 11 Stellen, nicht 12 (je eine, in v423 und
   v424 je zwei).

#### Tests und Prüfung

- Neu `tests/test_v429_strukturtests_stufe_0b.py` (27 Tests): Gegenproben Wächter (10 Formen) und Makro-Regel (7 Formen), je ein
  Negativtest; Makro-Regel an den echten Vorlagen; Seiten-Abgleich echt und mit vier Gegenproben samt Negativtest; `bindet_ein()`.
- **Gegenproben** (Fixture-Vorlagen und -Projekte unter tmp_path):
  - Wächter: alle 10 Formen vorher unerkannt (der Wächter von 1.8.123 lief durch: „DID NOT RAISE“), nachher rot mit Datei und Zeile --
    iterdir, os.listdir, rglob, glob außerhalb von LESER, glob über eine Variable, glob.glob, os.scandir, os.walk, list_templates(),
    iterdir in einer LESER-Datei.
  - Makro-Regel: alle 7 Formen vorher unerkannt (`alle_funde("jinja")` leer), nachher gefunden -- type=, href=, on…= mit `{% if %}`,
    `{{ attrs }}`, `on{{ ereignis }}=`, `href="{{ caller() }}"`, type= ohne Anführungszeichen.
  - Seiten-Abgleich: vier Formen (ausgeliefertes Basis-Template, Seite ohne Auslieferung, Name nicht auflösbar, ausgelieferte
    Teilvorlage) nachher rot, je nur dieser eine Befund. Vorher gab es keine solche Prüfung; die volle Suite von 1.8.123 lief in einer
    Wegwerf-Arbeitskopie mit einer verwaisten Seite `app/templates/waise.html` (Marker GEGENPROBE) -- Ergebnis im Bericht --, der neue
    Abgleich an einer Kopie von `app/` mit derselben Seite meldet sie („Seite, die app/ nirgends ausliefert: waise.html“).
- **Abzug aller Funde der neun Tests und der neun Include-Prüfungen** an den echten Vorlagen (Skript im Scratchpad: vorher die
  Berechnungen der Tests von 1.8.123 wörtlich, nachher die neuen Hilfsfunktionen): 16 Einträge, alle gleich. Bei v424 wich zuerst die
  Liste der Leseaufrufe ab -- ein Fehler im Abzugsskript (vorher als Liste mit einer Dublette, der Test nimmt eine Menge); die Menge ist
  gleich (42), die 88 Zahlenfelder ebenso.
- **Wächter am Stand von 1.8.123**: über die neun alten Testdateien findet er die 11 Stellen; über alle Dateien unter `tests/` heute
  keine.
- **Angepasste Tests** (Regel 28) -- nur Aufbau, keine Erwartung:
  - test_v254 `test_every_template_with_sidebar_also_includes_topbar` -- Aufbau: Seiten aus `seiten()`, Seitenleiste und Topbar in der
    zusammengesetzten Seite.
  - test_v313 `test_every_page_listing_time_entries_reads_total_and_shows_truncation_notice` -- Aufbau: `alle_vorlagen()`, Include über
    `bindet_ein()`.
  - test_v328 `_vorlagen_links()`, test_v405 `test_keine_vorlage_und_kein_modul_schaltet_das_escaping_aus`, test_v424
    `test_jedes_feld_und_jeder_leseaufruf_mit_grenzen_steht_genau_einmal_im_abgleich`, test_v426
    `test_keine_ist_menge_hat_eine_untergrenze_ueber_0` -- Aufbau: `alle_vorlagen()` statt `glob("*.html")`.
  - test_v333 `test_jede_seite_mit_auswahloptionen_bindet_den_helfer_ein`, test_v390 (drei Tests über `_vorlagen()`) -- Aufbau:
    `alle_vorlagen()`, Include über `bindet_ein()`.
  - test_v423 `test_jede_vorlage_mit_der_klasse_hidden_blendet_sie_aus` -- Aufbau: `alle_vorlagen()`, Regel in der zusammengesetzten
    Seite bzw. in den nutzenden Seiten.
  - test_v269 (zwei Tests), test_v272, test_v337, test_v397, test_v401 -- Aufbau: Include über `bindet_ein()`.
  - test_v428 `test_kein_scanner_liest_nur_die_oberste_ebene` -- Aufbau: jede Datei unter `tests/`, AST statt Muster über `LESER`.

## Strukturtests, Stufe 0c (1.8.125)

Vorgabe vom 17.10.2026 (übernommen wie gegeben): „Stufe 0c des Redesigns: Restarbeiten am Sicherheitsnetz. Vorlagen und App-Code bleiben
unverändert. 1. Die vier Include-Prüfungen v314, v338, v340 und v418 auf bindet_ein() umstellen. 2. Wächter: Kein Test prüft ein
Include per Textvergleich, nur über bindet_ein(). Gegenprobe mit Fixture; außerdem muss der Wächter die alten Fassungen der vier Tests
finden. 3. Klicktest-Wackler in cdp_klicktest._warte_auf() beheben (TCP-Selbstanschluss, solange Chrome noch nicht lauscht). Nachweis:
Der Fehler lässt sich vorher gezielt erzeugen und tritt danach nicht mehr auf. 4. Am Ende die Festlegungen 1.8.124 wörtlich ausgeben.
Noch nicht als bestätigt markieren.“

### Befund

- Textvergleiche auf ein Include unter `tests/` (der neue Wächter am Stand von 1.8.124): neben den vier genannten drei weitere --
  `test_v398::_bindet_den_baustein_ein()` (`'{% include "_speichern.html" %}' in …`, aus 1.8.123), `test_v269` Zeile 34
  (`_debounce.html` in der Monteurs-Kopfzeile) und `test_v254::test_mobile_header_does_not_include_topbar` (`"_topbar.html" not in …`
  gegen den Text von `_mobile_header.html` und `mobil.html`). Ein Textvergleich sieht ein Include im Basis-Template nicht und hält eines
  in einem Kommentar für echt.
- Klicktest-Wackler: `_freier_port()` band Port 0, das Betriebssystem wählte also aus dem Bereich der kurzlebigen Ports (hier
  49152–65535, `netsh int ipv4 show dynamicport tcp`) -- demselben, aus dem es die Quellports ausgehender Verbindungen nimmt. Fragt
  `_warte_auf()` einen solchen Port ab, solange dort niemand lauscht, und bekommt die Verbindung zufällig ihn als Quellport, verbindet
  sie sich mit sich selbst: die eigene Anfrage kommt als Antwort zurück. Gezielt erzeugt (Quellport = Zielport): roh kommt das Gesendete
  zurück, urllib wirft `http.client.BadStatusLine: GET /json/version HTTP/1.1` -- genau der Fehler aus dem Klicktest; `_warte_auf()` fing
  ihn nicht ab (keine `OSError`).

### Umsetzung 1.8.125

- **Include nur über `bindet_ein()`**: v314 (Dashboard → `_berlin_date.html`), v338 (Auftragsseite → `_fehlertext.html`), v340
  (Projektmappe → `_fehlertext.html`), v418 (Projektmappe und Kundenakte → `_email_dispatch.html`), v269 (`_debounce.html` in der
  Kopfzeile), v254 (keine Topbar: `not bindet_ein(…)` für Kopfzeile und `mobil.html`), v398 (`_bindet_den_baustein_ein()` über
  `bindet_ein(…, nur_selbst=True)`, der Zweig „nutzt“ über `bindet_ein()`). Neu `bindet_ein(…, nur_selbst=True)`: nur die Datei selbst.
- **Wächter** (`test_v430::test_kein_test_prueft_ein_include_per_textvergleich`, `include_textvergleiche()`): jede Datei unter `tests/`,
  per AST -- ein Include-Tag als Text (auch über eine Konstante der Datei) mit `in`/`not in`, als Argument von `count()`, `find()`,
  `index()`, `startswith()` u. a. oder als Muster eines `re`-Aufrufs; ein Vorlagenname („….html“) mit `in`/`not in` gegen eingelesenen
  Text (`read_text()` direkt, über eine Variable der Funktion oder eine Funktion der Datei, die Text aus `read_text()` zurückgibt).
- **Klicktest-Ports** (`scripts/cdp_klicktest.py`): `_kurzlebige_ports()` liest den Bereich (Windows `netsh`, Linux
  `/proc/sys/net/ipv4/ip_local_port_range`, sonst 49152–65535); `_freier_port()` wählt zufällig ab 20000 außerhalb davon und prüft mit
  `bind` (200 Versuche, sonst wählt das Betriebssystem, mit Hinweis). Dort kann eine Verbindung den abgefragten Port nie als Quellport
  bekommen. `_warte_auf()` behandelt `http.client.HTTPException` (BadStatusLine, RemoteDisconnected) als „noch nicht bereit“.

#### Festlegungen 1.8.125 (alle bestätigt am 19.10.2026)

Alle betreffen nur den Testablauf (Regel 28: der Bericht nennt ihre Zahl).

1. **Kein Include per Textvergleich**: was der Wächter als Textvergleich erkennt, wie oben; jede Datei unter `tests/`. Ein Vergleich
   ganzer Ausgaben (`text == '…{% include … %}…'`), Fixture-Vorlagen und Mengen aus der Herkunft sind keiner.
2. **`bindet_ein(…, nur_selbst=True)`** für „die Vorlage selbst bindet ein“ (v398: ein Basis-Template darf den Baustein nur für eine
   nutzende Vorlage einbinden).
3. **v254 „keine Topbar in der Monteursansicht“** heißt jetzt „nicht eingebunden, auch nicht über ein Basis-Template“ statt „nicht
   erwähnt“ (ein Kommentar mit dem Namen zählt nicht mehr).
4. **Klicktest-Ports**: zufällig ab 20000, außerhalb der kurzlebigen Ports, mit `bind` geprüft.
5. **`_warte_auf()`**: eine Antwort, die kein HTTP ist, heißt „noch nicht bereit“.

#### Nebenbefunde (nur gemeldet)

1. **Weitere Ports per Port 0** in Klicktests: `klicktest_anmelden._freier_port()` (auch von `klicktest_fremde_seite` genutzt; dort eine
   „fremde Adresse, an der niemand lauscht“, die Chrome aufruft) und die SMTP-Empfänger in sieben Klicktests (Port gebunden, wieder frei
   gegeben, später neu gebunden). Ein Selbstanschluss ist dort ebenso denkbar (Chrome bzw. die ERP-Instanz als Client), bisher nicht
   beobachtet; nicht geändert (Auftrag: `_warte_auf()`). **Seit 1.8.126 behoben**: alle nehmen `_freier_port()` (Abschnitt
   „Bildgrundlage für das Redesign, Stufe 0d“).

#### Tests und Prüfung

- Neu `tests/test_v430_strukturtests_stufe_0c.py` (18 Tests): Wächter echt, 12 Gegenproben (die vier alten Fassungen wörtlich, `not in`,
  `count()`, Regex, Konstante, Leerraum-Steuerung, Vorlagenname gegen Text direkt, über eine Variable, über eine Hilfsfunktion) und ein
  Negativtest; Selbstanschluss gezielt erzeugt, `_warte_auf()` übersteht ihn, erkennt einen lauschenden Server, `_freier_port()` liegt
  außerhalb der kurzlebigen Ports.
- **Vorher** (vor jeder Änderung): Wächter rot mit acht Stellen -- die sieben oben und sein eigenes Suchmuster (seither zusammengesetzt);
  `test_der_selbstanschluss_laesst_sich_gezielt_erzeugen` grün (der Fehler lässt sich erzeugen), `test_warte_auf_uebersteht_einen_selbstanschluss`
  rot (`http.client.BadStatusLine: GET /json/version HTTP/1.1`), `test_freier_port_liegt_nicht_bei_den_kurzlebigen_ports` rot (Ports
  52550, 52551 … im Bereich 49152–65535). **Nachher**: alle 18 grün.
- **Alte Fassungen** (`a5be287`): der Wächter findet v314:94, v338:430, v340:407, v418:120, dazu v398:320, v269:34, v254:243 und 245; in
  den neuen Fassungen nichts.
- **Vorher/Nachher an den echten Vorlagen**: jeder umgestellte Textvergleich und `bindet_ein()` liefern dasselbe (v398 über alle 74
  Vorlagen, 54 mit Include).
- **Angepasste Tests** (Regel 28) -- nur Aufbau, keine Erwartung:
  - test_v314 `test_dashboard_requests_my_hours_for_the_berlin_month`, test_v338 `test_order_page_includes_the_shared_error_helper`,
    test_v340 `test_reiter_beteiligte_erst_suchen_dann_neu_anlegen`, test_v418 `test_projektmappe_und_kundenakte_zeigen_ihren_versand`,
    test_v269 `test_debounce_helper_included_exactly_once_via_mobile_header` -- Aufbau: Include über `bindet_ein()`.
  - test_v398 `test_templates_using_the_baustein_include_it` -- Aufbau: `bindet_ein()` (selbst: `nur_selbst=True`).
  - test_v254 `test_mobile_header_does_not_include_topbar` -- Aufbau: `not bindet_ein()`; Soll „nicht erwähnt“ wird „nicht eingebunden“
    (Festlegung 3; an den echten Vorlagen dasselbe Ergebnis).

## Bildgrundlage für das Redesign, Stufe 0d (1.8.126)

Vorgabe vom 17.10.2026 (übernommen wie gegeben): „Stufe 0d des Redesigns: Screenshot-Grundlage. Vorlagen und App-Code bleiben
unverändert. Vorab: Festlegungen 1.8.124 sind bestätigt. 1. Werkzeug auf Basis von cdp_klicktest: Testinstanz mit festen Testdaten und
fester Uhr, ganzseitige Screenshots von - jeder Seite aus seiten() (Detailseiten mit Datensätzen aus den Testdaten), dazu Login und
Sperrseite; - Büro-Rolle überall, Monteur-Rolle zusätzlich für die Monteursseiten, die Seiten mit Rollenweiche und den Einsatzbericht;
- je hell und dunkel, je 412 px und 1440 px Breite. Vor jedem Bild: Daten fertig geladen, Schriften bereit, Animationen und Textcursor
aus. 2. Abdeckungstest: Jede Seite aus seiten() steht in der Liste des Werkzeugs. 3. Vergleich zweier Läufe: je Bild die Zahl
abweichender Pixel und ein Differenzbild; Exit-Code ungleich 0 bei Abweichung. 4. Gegenproben: (a) Zwei Läufe auf demselben Commit
ergeben 0 abweichende Pixel. Was wackelt, mit Ursache melden, nicht wegmaskieren. (b) In einer Wegwerfkopie eine winzige CSS-Änderung an
einer einzigen Seite: Der Vergleich meldet genau deren Bilder. 5. Grundlage vom aktuellen Commit erzeugen, außerhalb von Git (Ordner in
.gitignore, Commit im Ordnernamen). Aufruf in CLAUDE.md dokumentieren. 6. klicktest_anmelden._freier_port() auf den Port-Helfer aus
cdp_klicktest umstellen. Bestätigen, dass der Helfer den Port vor der Rückgabe auf Belegung und Windows-Reservierungen prüft; falls
nicht, nachrüsten. Bericht: Anzahl Bilder, Laufzeit, Ordnergröße, Gegenproben, Grenzen (was nicht abgedeckt ist). Am Ende die
Festlegungen 1.8.125 wörtlich ausgeben, nicht als bestätigt markieren. Dann committen.“

### Befund

- **Was zwei Läufe unterscheiden würde**: die Uhr der Klicktests läuft „heute ab HH:MM“ -- jedes Datum auf einer Seite wäre an jedem Tag
  ein anderes; gespeicherte Zeitstempel (`datetime.utcnow()` beim Befüllen) tragen die echte Zeit (Verlauf, „angelegt am“); die
  Versionsnummer in der Seitenleiste und die Changelog-Seite ändern sich mit jedem Commit; `localStorage` (Thema, Seitenleiste);
  Animationen, Übergänge, der blinkende Textcursor, Fokus.
- **Rollenweichen**: `/time-tracking` und `/betriebsmittel/{id}` zeichnen für die Monteurin eine andere Vorlage
  (`time_tracking_field.html`, `operational_asset_field.html`), Checkliste und Checklisten des Auftrags dieselbe Vorlage mit `is_field`,
  `/` leitet sie auf `/mobil` um. Jede Seitenroute mit `_any_role_dep` (Konto, Mobil, Objekt mobil, Stundenzettel, Einsatzbericht,
  Checkliste, Checklisten des Auftrags, Zeiterfassung, Betriebsmittel) öffnet auch die Monteurin. **Nur Admin**: `/address-import`
  (`require_admin`) -- mit der Büro-Rolle wäre das Bild die Sperrseite (so im ersten Lauf, gefunden vom neuen Test).
- **Port-Helfer** (Punkt 6): `_freier_port()` prüfte mit `bind` auf 127.0.0.1. Das erkennt einen an 127.0.0.1 belegten Port (WinError
  10048) und einen von Windows reservierten (10013; hier 2121, 2869, 5357, 8094 und 8884, alle unter 20000 und damit nie Kandidat), aber
  **nicht** einen Port, an dem ein anderer Prozess auf 0.0.0.0 lauscht: daneben gelingt das Binden an 127.0.0.1 unter Windows
  (nachgestellt). `klicktest_anmelden._freier_port()` und die SMTP-Empfänger in sieben Klicktests banden Port 0 wie vor 1.8.125
  (Nebenbefund 1 von 1.8.125).

### Wackelquellen (Gegenprobe a), mit Ursache

Zwei volle Läufe am selben Stand ergaben zuerst 0 abweichende Pixel -- Zufall, wie sich zeigte. Gefunden wurden beide Quellen erst
bei Läufen mit `--nur` und bei Vergleichen über Zwischenstände.

1. **Reihenfolge im Verlauf** (vier Bilder): „Angebot geändert“ und „Projekt geändert“ aus `create_order_from_quote()` tauschten die
   Plätze. Ursache im App-Code: beide Änderungen liegen im selben Flush; `app/audit.py::before_flush` schreibt die Einträge in der
   Reihenfolge von `session.dirty`, das in SQLAlchemy 2.0.52 aus einem `set()` von `InstanceState` kommt (`IdentityMap._modified`) und
   nach Speicheradresse ordnet; der Verlauf ordnet gleich alte Einträge nach ID (`occurred_at desc, id desc`). Nachgestellt nur mit dem
   Befüllen, je Lauf ein neuer Prozess: zufälliger Hash-Seed 6 Läufe, 2:4 verteilt; `PYTHONHASHSEED=0` 6 Läufe, 3:3 -- die
   Adressen (ASLR), nicht der Hash-Seed. **In den Testdaten umgangen, nicht maskiert**: `befuellen()` setzt den Projektstatus vorher in
   einem eigenen Commit, der Flush ändert nur das Angebot (beide Einträge stehen weiter im Verlauf, in fester Reihenfolge); danach
   8 von 8 Läufen dieselbe Folge aller 237 Einträge (Prüfsumme über Art, ID, Aktion und Feld). Die App bleibt, wie sie ist (Vorschlag
   unten); ein künftiger Flush mit zwei geänderten Objekten in den Testdaten brächte die Quelle zurück.
2. **Kantenglättung des Texts** (alle Bilder einer Seite, im ganzen Text): mit `--nur verlauf` wich der Verlauf vom Verlauf eines vollen
   Laufs ab, bei gleichem Layout -- die farbigen Subpixel-Säume (ClearType/LCD-Text) waren anders stark (etwa `(61,154,226)` statt
   `(98,168,226)` an derselben Glyphe). Die Stärke hing davon ab, welche Seiten der Browser vorher gezeichnet hatte: mit dem Kalender
   davor gleich wie im vollen Lauf, als erste Seite anders. Volle Läufe besuchen die Seiten immer in derselben Folge und waren
   untereinander gleich; ein Vergleich mit einem Teillauf (`--nur`) wäre im ganzen Text rot gewesen. **Behoben an der Quelle**: Chrome
   zeichnet für die Bildgrundlage ohne LCD-Text (`--disable-lcd-text`, Graustufen); danach Verlauf allein und Kalender plus Verlauf
   gleich (bis auf Quelle 1, damals noch offen).

### Umsetzung 1.8.126

- **`scripts/bildgrundlage.py`**: `aufnehmen` (Vorgabe) und `vergleichen ALT NEU`. `AUFNAHMEN`: 53 Einträge mit Name, Vorlage, Adresse
  und Rollen -- 48 mit Büro, 10 mit Monteurin, Adressimport mit Admin, Anmeldeseite anonym, Sperrseite als Monteurin auf `/projects`;
  zusammen 60 Bilder je Thema und Breite, 240 je Lauf. Testdaten in `befuellen()`: Kunde mit Objekt und zwei Dachflächen, Projekt mit
  Angebot und Auftrag (Arbeitsvorbereitung, Team, Plantafel heute, Abschlag als Entwurf, Einsatzbericht mit Prüfpunkten und Befund,
  Checkliste, zwei Zeitbuchungen), zweites Projekt mit Angebot, Wartungsvertrag, Prüfvorlage, Betriebsmittel, Leistung, Termin,
  Eingangsrechnung, Betriebskosten, Anfrage, Aufgabe; Projektstatus vor dem Beauftragen (Wackelquelle 1). Danach jeder Zeitstempel
  (Spalte `DateTime`) auf die Uhr, außer `expires_at` (Ablauf der Sitzungen, gegen die echte Zeit geprüft) und Beginn und Ende des
  Termins (`BEWUSST_GESETZT`, aus der stehenden Uhr gesetzt). Chrome mit `--disable-lcd-text` (Wackelquelle 2). Je Bild: Thema über
  `prefers-color-scheme` (Emulation), Fenster 412 px als Mobilgerät bzw. 1440 px, Seite laden, bis keine Anfrage der Seite mehr
  unterwegs ist und seit 0,8 s keine fertig wurde, Schriften geladen; Fokus weg, oben, zwei Frames; Fensterhöhe auf die Seitenhöhe
  (mindestens 900, höchstens 16.000 px), bis sie bleibt; PNG. Bei jedem Laden `localStorage` leer und ein Stil gegen Animationen,
  Übergänge und Textcursor (`Page.addScriptToEvaluateOnNewDocument`). Geprüft je Bild: geladen und Status 200 (Sperrseite 403). Ordner
  `bildgrundlage/<kurzer Hash>` bzw. `…-geaendert`, `bilder.json` mit Seite, Vorlage, Adresse, Rolle, Thema, Breite, Höhe, Status,
  JS-Fehlern, Chrome-Version, Laufzeit.
- **Vergleich**: ein Pixel weicht ab, wenn einer der Kanäle R, G, B, A anders ist (keine Toleranz); bei anderer Größe zählt die Fläche,
  die nur in einem Bild liegt. Differenzbild: das neue Bild blass, Abweichungen rot, in `vergleich_<ALT>_<NEU>` neben NEU (bei gleichen
  Ordnernamen die der übergeordneten Ordner). Fehlende und neue Bilder werden genannt; Rückgabecode 1 bei jeder Abweichung, 0 nur bei
  Gleichheit.
- **Klicktest-Werkzeug** (`scripts/cdp_klicktest.py`): `uhr="JJJJ-MM-TT HH:MM"` ist eine stehende Uhr (Marke `…|fest`,
  `_uhr_einsetzen()` setzt `berlin_time._utc_now` auf den festen Zeitpunkt); `tab.browser_uhr_fest(ms)` lässt `Date` im Browser stehen,
  `k.uhr_ms()` liefert den Zeitpunkt; `KLICKTEST_ANZEIGE` (JSON) gibt der Instanz Versionsnummer und Changelog; `klicktest_main(…,
  zeitlimit_je_schritt=True, umgebung={…}, chrome_argumente=[…])`, `Wachhund.neu_starten()` über `tab.wachhund` -- unter einer
  Gegenprobe gelten die 2 min je Bild statt für den ganzen Lauf. **Port-Helfer**: `_bindbar()` auf 127.0.0.1 und 0.0.0.0,
  `_freier_port()` gibt nur einen Port zurück, der an beiden frei ist; `klicktest_anmelden`, `klicktest_fremde_seite` und die
  SMTP-Empfänger von `klicktest_bedenkenanzeige_versand`, `klicktest_behinderungsanzeige_versand`, `klicktest_protokoll_versand`,
  `klicktest_versandprotokoll`, `klicktest_versandverlauf`, `klicktest_vertrag_abschrift`, `klicktest_vertrag_festschreiben` nehmen ihn.
- `scripts/bildgrundlage_changelog.md` (fester Changelog der Instanz), `.gitignore` `/bildgrundlage/`, CLAUDE.md (Aufruf unter „Testen“).

#### Festlegungen 1.8.126 (alle bestätigt; Nr. 12 und 13 am 19.10.2026, die übrigen am 19.10.2026 mit Runde 1b)

Alle betreffen nur Werkzeug und Testablauf (Regel 28: der Bericht nennt ihre Zahl).

1. **Rollen der Bilder**: Büro – Finanzen für jede Seite mit Büro-Fassung (Büro – Auftrag öffnet die Finanzseiten und den
   Mitarbeiter-Editor nicht); die Monteurin auf jeder Seite, die sie öffnet (vom Test erzwungen, nicht nur Monteursseiten, Rollenweichen
   und Einsatzbericht -- dazu Konto, Checkliste, Checklisten des Auftrags); Admin nur für den Adressimport; anonym die Anmeldeseite; die
   Sperrseite als Monteurin auf `/projects`.
2. **Je Seite eine Fassung**: Detailseiten mit je einem Datensatz der Testdaten, das Stammdaten-Formular als „Mitarbeiterin bearbeiten“,
   die Suche mit `?q=Halle`; Seiten im Zustand nach dem Laden (erster Reiter, nichts aufgeklappt, Entwürfe statt festgeschriebener
   Dokumente).
3. **Feste Zeit**: stehende Uhr 14.10.2026 10:00 (Mittwoch) in Befüllen, Server und Browser; nach dem Befüllen jeder Zeitstempel auf
   diesen einen Zeitpunkt (nicht gestaffelt), außer `expires_at` und den Zeitstempeln, die `befuellen()` bewusst setzt
   (`BEWUSST_GESETZT`: Beginn und Ende des Termins).
4. **Feste Anzeige**: Versionsnummer „Bildgrundlage“ und `scripts/bildgrundlage_changelog.md` statt `VERSION` und `CHANGELOG.md`.
5. **„Fertig“ vor einem Bild**: Dokument geladen, Schriften geladen, keine Anfrage der Seite unterwegs und seit 0,8 s keine fertig, Fokus
   weg, zwei Frames; `localStorage` leer; Animationen, Übergänge und Textcursor per Stil aus. Thema über `prefers-color-scheme`.
6. **Ganzseitig**: Fensterhöhe = Seitenhöhe, mindestens 900, höchstens 16.000 px; 412 px als Mobilgerät, 1440 px als Desktop,
   Pixelfaktor 1.
7. **Abweichung** ohne Toleranz (ein Kanal anders); andere Größe: Fläche außerhalb zählt; fehlende und neue Bilder sind Abweichungen.
8. **Ordner** `bildgrundlage/<kurzer Hash>`, mit geänderter Arbeitskopie `…-geaendert`; ein Zielordner muss leer sein.
9. **Status je Bild**: 200, die Sperrseite 403 -- sonst Rückgabecode 1.
10. **Zeitlimit je Bild** unter einer Gegenprobe (2 min) statt für den ganzen Lauf.
11. **Port-Helfer**: `bind` auf 127.0.0.1 und 0.0.0.0 vor der Rückgabe; jeder Klicktest nimmt ihn, auch für Empfänger im Skript (SMTP),
    kein Klicktest bindet Port 0 selbst (Test).
12. **Text ohne LCD-Kantenglättung** (`--disable-lcd-text`) in der Bildgrundlage -- Graustufen statt farbiger Säume; die Bilder zeigen
    den Text damit etwas anders als ein Browser mit ClearType. **Bestätigt am 19.10.2026.**
13. **Testdaten ohne Flush mit zwei geänderten Objekten**: der Projektstatus wird vor dem Beauftragen gesetzt (Wackelquelle 1); die
    Ursache im App-Code bleibt (siehe Nebenbefunde). **Bestätigt am 19.10.2026.**

#### Nachtrag 1.8.127 (Stufe 1 des Redesigns)

- **Zählung der Aufnahmen**: je Thema und Breite 60 = 48 Büro – Finanzen + 10 Monteurin + 1 Admin (Adressimport) + 1 anonym
  (Anmeldeseite). Die Sperrseite ist eine der 10 Aufnahmen der Monteurin (`/projects`); der Bericht zu 1.8.126 nannte sie zusätzlich als
  eigenen Punkt, daher dort scheinbar 61.
- **Vergleich bricht ab bei verschiedenen Chrome-Versionen** (`bildgrundlage.py vergleichen`, Vorgabe vom 19.10.2026, Punkt 8): stehen
  in beiden `bilder.json` verschiedene Versionen, vergleicht er nicht, sondern endet mit Rückgabecode 2 (`ABBRUCH`) und dem Hinweis, die
  Grundlage auf ihrem Commit mit dem Chrome von heute neu zu erzeugen; fehlt eine `bilder.json`, nur ein Hinweis. Tests in
  `tests/test_v431_bildgrundlage.py` (neu, keine Erwartung geändert). Am 19.10.2026 war Chrome unverändert 155.0.8059.40 -- die Grundlage
  `08b538c` blieb gültig.

#### Grenzen (was die Grundlage nicht abdeckt)

- **Nur der Zustand nach dem Laden**: keine Dialoge, aufgeklappten Menüs, Hover und Fokus, Fehlermeldungen, weiteren Reiter (Projektmappe,
  Einstellungen: nur die erste Ansicht), Zustände per Adresse (`?zweck=`, `?next=`). *Seit 1.8.131 fünf Zustände des Rahmens (Menü,
  eingeklappt, Kontomenü, Leiste ganz unten, Leiste Büro – Auftrag) auf je einer Seite, siehe „Stufe 2a“.*
- **Eine Datenlage**: Rechnung, Checkliste und Einsatzbericht als Entwurf, kein Vertrag, keine Abnahme, keine Mahnung, keine Zahlung --
  Karten, die erst damit erscheinen, sind nicht im Bild; leere Listen nur dort, wo die Testdaten nichts anlegen.
- **Teilläufe** (`--nur`): eine Seite kann davon abhängen, welche Seiten vorher besucht wurden (Wackelquelle 2 war so eine Abhängigkeit,
  über den Browser); verglichen werden sollten volle Läufe.
- **Bereiche mit eigenem Scroll** (Seitenleiste, Zeitachse der Plantafel, breite Tabellen) zeigen nur ihren sichtbaren Teil. *Seit 1.8.131
  die Seitenleiste des Büros auch ganz unten (Startseite, 1440).*
- **Büro – Auftrag** und Büro mit Admin-Rechten (Einstellungen ganz) nicht aufgenommen. *Seit 1.8.131 die Seitenleiste von Büro – Auftrag
  (Startseite, 1440).*
- **Zwei Breiten**: kein Tablet (768/1024 px), kein Querformat. *Seit 1.8.131 die Seiten der Monteurin auch auf dem TerraPad (800 und
  1280 px, hoch und quer); das Büro weiter nur 412 und 1440.*
- **Ein Rechner, ein Browser**: Pixel hängen an Chrome-Version und installierten Schriften (die Seiten nehmen Inter, sonst die
  Systemschrift) -- verglichen wird nur zwischen Läufen auf demselben Rechner mit demselben Chrome (`bilder.json` hält die Version fest).
- **Nicht im Bild**: PDFs, E-Mails, Druckansicht, Seiten über 16.000 px (heute höchstens der Verlauf mit rund 13.000 px).

#### Nebenbefunde (nur gemeldet)

1. **Reihenfolge der Verlaufseinträge eines Flush ist zufällig** (`app/audit.py`, `for obj in list(session.dirty)`): zwei Änderungen im
   selben Commit erscheinen im Verlauf von Lauf zu Lauf in anderer Reihenfolge, auch im Betrieb (für Menschen ohne Folgen, beide haben
   denselben Zeitpunkt). Vorschlag für eine Runde mit App-Code: `session.dirty` vor dem Schreiben fest ordnen (z. B. nach Tabelle und
   Primärschlüssel); dann entfällt die Umgehung in den Testdaten (Festlegung 13).

#### Tests und Prüfung

- Neu `tests/test_v431_bildgrundlage.py` (25 Tests): Abdeckung (genau die Seiten aus `seiten()`), Namen und Rollen, jede Adresse zeichnet
  für jede ihrer Rollen die genannte Vorlage (Sperrseite: 403; mit einem Konto in der Datenbank, sonst öffnet `/users` jeder), jede
  Seitenroute, die die Monteurin öffnet, steht mit ihrer Rolle in der Liste; Vergleich (gleich 0, ein Pixel samt Differenzbild, nur Alpha,
  andere Größe, fehlend und neu, leerer Ordner, Kommandozeile, Name des Differenzordners); Zeitstempel außer `expires_at` und den
  Terminzeiten; stehende Uhr in Server und Browser (node, Regel 36), laufende Uhr unverändert; Wachhund je Schritt; Port-Helfer
  überspringt an 127.0.0.1 und an 0.0.0.0 belegte und reservierte Ports; kein Klicktest mit eigenem Port-Helfer; `/bildgrundlage/` in
  `.gitignore`.
- **Gegenproben der Tests** (Plugin im Speicher, je Variante): Seite aus der Liste genommen → Abdeckung rot; Konto ohne Monteurin →
  Monteur-Test rot; Zeiterfassung der Monteurin mit Büro-Rolle → drei Tests rot; Adressimport mit Büro statt Admin → Namen/Rollen und
  Adressen rot; Zeitstempel samt `expires_at` → Zeitstempel-Test rot; erste Fassung (samt Terminzeiten) → Zeitstempel-Test rot.
  Port-Helfer am Stand 1.8.125: gibt den an 0.0.0.0 belegten Port zurück (danach nicht mehr); der Wächter fände dort
  `klicktest_anmelden` und die sieben SMTP-Klicktests. Statusprüfung im Werkzeug: Adressimport mit Büro-Rolle → vier Bilder „Status 403,
  erwartet 200“, Rückgabecode 1.
- **Gegenprobe (a)**: vor den beiden Korrekturen zwei volle Läufe 0 abweichende Pixel (je 240 Bilder, je 5 min 16 s, 18 MB) -- im
  Nachhinein Zufall (Wackelquelle 1 trifft etwa jeden zweiten Lauf). Nachgestellt und behoben wie oben. Am Commit wiederholt (Bericht).
- **Gegenprobe (b)** vor den Korrekturen -- Wegwerfkopie des Projekts (ohne `.git`, `.venv`, Daten), in `finanzen.html` `.metric` mit
  `padding:12px 17px` statt `16px` (Marker `GEGENPROBE`, das Zeitlimit galt dort je Bild): „236 gleich, 4 abweichend, 0 fehlen, 0 neu“,
  Rückgabecode 1 -- abweichend genau `buero__{hell,dunkel}__{412,1440}__finanzen.png` (4.106 bzw. 5.244 Pixel, die vier Kennzahl-Kästen
  im Differenzbild rot). Am Commit wiederholt über ein Git-Worktree (Bericht).
- **Eigener Fehler, behoben**: die erste Fassung setzte jeden Zeitstempel auf die Uhr, auch Beginn und Ende des Termins (14:00–15:00
  wurde 10:00–10:00 UTC); seither `BEWUSST_GESETZT`, Test und Gegenprobe. Eine Staffelung je Zeile half gegen Wackelquelle 1 nicht (die
  IDs entstehen schon in der Reihenfolge von `session.dirty`) und wurde verworfen.
- **Angepasste Tests** (Regel 28): keine. `test_v413::test_ohne_gegenprobe_und_ohne_angabe_kein_zeitlimit` liest die Zeile
  `wachhund = Wachhund(*min(grenzen)) if grenzen else None` wörtlich -- sie blieb, `je_schritt` wird danach gesetzt.

## Bildgrundlage erweitert, Stufe 2a (1.8.131)

Vorgabe vom 19.10.2026 (Teil B, übernommen wie gegeben): „Teil B – Stufe 2a (Bildgrundlage erweitern) 4. Die Seiten der Monteurin
zusätzlich in 800 und 1280 px Breite (TerraPad hoch und quer), hell und dunkel. 5. Zustände des Rahmens, je hell und dunkel, auf einer
Büro-Seite und, wo es ihn gibt, auf einer Seite der Monteurin: Menü aufgeklappt (412 und 800), Seitenleiste eingeklappt (1440 und 1280),
Kontomenü offen (1440), Seitenleiste ganz nach unten gescrollt (1440), Seitenleiste der Rolle Büro – Auftrag (1440). 6. Abdeckungstest
erweitern. Neue Grundlage auf dem Commit von Teil B, zwei Läufe ohne Abweichung.“

### Befund vor dem Bauen

- **Rahmen**: Seitenleiste `_sidebar.html` und Kopfzeile `_topbar.html`. Unter 1001 px ist die Leiste ausgeblendet und wird über den Knopf
  `#appTopbarMenuBtn` der Kopfzeile geöffnet (`mobile-open`, Hintergrund abgedunkelt); ab 1001 px klappt der Knopf `#appSidebarToggle` unten
  in der Leiste sie ein (`collapsed`, gemerkt in `localStorage`, das die Bildgrundlage vor jedem Laden leert). Das Kontomenü öffnet der
  Knopf mit den Initialen (`#appTopbarAccountBtn`, Menü `#appTopbarAccountMenu`). Die Leiste scrollt selbst, wenn sie nicht ins Fenster passt.
- **Die Monteurin** hat den Rahmen nur auf zwei ihrer Seiten -- Einsatzbericht und Konto; Checkliste und Checklisten des Auftrags wählen für
  sie den Kopf der Monteursansicht (`_mobile_header.html`, ohne Menü und Kontomenü), `/mobil`, Objekt, Stundenzettel, Zeiterfassung und
  Betriebsmittel haben nur ihn, die Sperrseite keinen. Ihre Leiste (Start, Zeiterfassung) passt bei 1440 × 900 ins Fenster -- „ganz nach
  unten gescrollt“ gibt es dort nicht.
- **Ganzseitige Bilder** legen das Fenster auf die Seitenhöhe: die Leiste wird so hoch wie die Seite und scrollt nicht mehr, Menüs am
  Fenster stünden irgendwo -- für die Zustände braucht es das Bild des Fensters.
- **Ein Konto mehr verändert die Verlaufsseite** (AppUser wird protokolliert) -- die bisherigen Bilder blieben nicht gleich.

### Umsetzung 1.8.131

- **`scripts/bildgrundlage.py`**: `TABLET = (800, 1280)`, `GERAETE = (412, 800, 1280)` (als Gerät, `mobile`), `STARTHOEHEN = {800: 1280,
  1280: 800}`. `ZUSTAENDE` (Name, Aktion, Breiten, Rollen): die Aktion klickt den Knopf der Seite und gibt zurück, ob der Zustand
  eingetreten ist; `ZUSTANDSSEITEN`: Büro und Büro – Auftrag die Startseite, die Monteurin der Einsatzbericht. `geplante_bilder()` liefert
  alle Bilder in der Reihenfolge der Aufnahme (zuerst die bisherigen 240 wie bisher, dann 40 TerraPad, dann 24 Zustände = 304);
  `pruefen()` geht sie durch und meldet sich nur beim Wechsel der Rolle neu an. `_bild(…, zustand)`: nach dem Laden die Aktion, Ruhe, Bild
  des Fensters; je Zustand die Prüfung „eingetreten“, beim Kontomenü der Monteurin zusätzlich „Leiste ohne Bildlauf“
  (`LEISTE_OHNE_BILDLAUF`). Dateiname `<rolle>__<thema>__<breite>__<seite>--<zustand>.png`, in `bilder.json` dazu `zustand`. Testdaten: Konto
  „Berta Auftrag“ (Büro – Auftrag) per Core-Insert, ohne Verlaufseintrag.

#### Festlegungen 1.8.131 (Bitte bestätigen)

Alle betreffen nur Werkzeug und Testablauf (Regel 28).

1. **TerraPad**: jede Aufnahme mit der Monteurin (alle zehn, auch die Sperrseite) zusätzlich in 800 px (hoch, Fenster 800 × 1280) und
   1280 px (quer, 1280 × 800), je hell und dunkel; Büro, Admin und anonym bleiben bei 412 und 1440.
2. **Als Gerät**: 412, 800 und 1280 mit `mobile` (Viewport wie auf dem Gerät, Bildlaufleisten über dem Inhalt), Pixelfaktor 1, ohne
   Touch-Emulation; 1440 als Desktop. Ganzseitig wie bisher, Mindesthöhe die Fensterhöhe.
3. **Zustände als Bild des Fensters**, nicht der ganzen Seite (die Leiste und die Menüs hängen am Fenster; ganzseitig gäbe es „ganz unten“
   nicht). Fenster 412 × 900, 800 × 1280, 1280 × 800, 1440 × 900.
4. **Seiten der Zustände**: Büro – Finanzen und Büro – Auftrag auf der Startseite `/`; die Monteurin auf dem Einsatzbericht (eine ihrer
   zwei Seiten mit Seitenleiste und Kopfzeile; Konto wäre die andere).
5. **Zustände**: Menü aufgeklappt 412 und 800 (Knopf ☰ der Kopfzeile), Seitenleiste eingeklappt 1280 und 1440 (Knopf unten in der Leiste),
   Kontomenü offen 1440 (Knopf mit den Initialen), Seitenleiste ganz unten 1440 nur für das Büro (bei der Monteurin passt die Leiste ins
   Fenster -- beim Aufnehmen geprüft), Seitenleiste von Büro – Auftrag 1440 (Startseite nach dem Laden); je hell und dunkel. Herbeigeführt
   per Klick auf den Knopf der Seite, vor dem Bild geprüft, danach Fokus weg.
6. **Konto Büro – Auftrag** in den Testdaten ohne Verlaufseintrag (Core-Insert), damit die bisherigen Bilder gleich bleiben.
7. **Reihenfolge und Namen**: zuerst die bisherigen 240 Bilder in der bisherigen Reihenfolge, dann die TerraPad-Bilder, dann die Zustände;
   `<rolle>__<thema>__<breite>__<seite>--<zustand>.png`; 304 Bilder je Lauf.
8. **Abdeckungstest**: TerraPad-Breiten für jede Seite der Monteurin; Zustände mit genau den vorgegebenen Breiten und Rollen; die Seite
   jeder Rolle zeichnet für sie Seitenleiste, Kopfzeile und die Knöpfe der Aktionen; die Monteurin hat den Rahmen genau auf Einsatzbericht
   und Konto; Dateinamen eindeutig, die bisherigen zuerst; ein Konto je Rolle in den Testdaten.

#### Tests und Prüfung

- `tests/test_v431_bildgrundlage.py`: neu 7 Tests (34 statt 27) -- TerraPad, Zustände wie vorgegeben (24), Dateinamen und Reihenfolge (304,
  die bisherigen 240 zuerst), Teilauswahl, Rahmen je Rolle auf der Seite der Zustände (gerendert, mit den Kennungen aus den Aktionen),
  Monteurin mit Rahmen genau auf Einsatzbericht und Konto, ein Konto je Rolle in den Testdaten. `ROLLE_IM_TEST` um Büro – Auftrag ergänzt.
- **Eigener Fehler, behoben**: die erste Fassung des Tests erwartete 26 Zustandsbilder (306 je Lauf) -- „ganz unten“ zählte für die
  Monteurin mit; richtig 24 (304).
- Probe vor den vollen Läufen (`--nur start --nur einsatzbericht`): 40 Bilder, 66 Prüfungen wie erwartet; angesehen: Menü auf 800 px,
  ganz unten dunkel, Kontomenü der Monteurin, eingeklappt bei 1280 dunkel.
- **Neue Grundlage `bildgrundlage/2d4c37b`** (Commit von Teil B, saubere Arbeitskopie, Chrome 155.0.8059.40): zwei volle Läufe, je 304
  Bilder und 330 Prüfungen wie erwartet (406 bzw. 405 s), Vergleich **304 gleich, 0 abweichend**. Gegen den Lauf von Teil A
  (`teil-a-2`, Stand `d10cdb2`): **240 gleich, 0 abweichend, 64 neu** -- die bisherigen Bilder bleiben gleich. Größe 22 MB.
- **Angepasste Tests** (Regel 28): keine Erwartung geändert (die Teil-A-Anpassung von `_mit_konto()` steht unter 1.8.130).

## Klicktest Anmelden wartet auf das Skript der Seite (19.10.2026, 1.8.156 Nachtrag)

`klicktest_anmelden` tippte, sobald `#u` im DOM stand; das Skript der Seite wartet aber auf das Stylesheet im Kopf. Seit die erste
Design-Datei nach dem Serverstart rund 500 ms brauchte (Ursache offen, Herleitung in `docs/archiv/redesign.md`, „Nachtrag (Endlauf der
Stufe „Grundlage“)“), lief Enter ins Leere. `_anmelden_formular()` wartet jetzt auf `typeof login==='function'`.

#### Festlegungen (Bitte bestätigen)

1. **Formular-Klicktests warten auf das Skript der Seite, nicht nur auf das Feld** -- ein Feld im DOM ist noch kein bedienbares Feld,
   solange ein Stylesheet im Kopf das Skript aufhält (ein Nutzer sieht die Seite dann noch nicht).

## Festlegungen zum Testablauf, Stufe 2 „Rahmen“ Runde 1 (1.8.162–1.8.164, Bitte bestätigen)

1. Bildgrundlage: Zustände des Rahmens je Rolle -- Menü aufgeklappt und Leiste eingeklappt nur fürs Büro, Kontomenü offen für Büro und Monteurin, neu „Objektsuche offen“ der Monteurin (800/1280); „Leiste ganz unten“ entfällt (seit 1.8.162), beim Aufnehmen wird geprüft, dass die Leiste ohne Bildlauf passt. 298 Bilder je Lauf. (Bitte bestätigen)
2. `klicktest_rahmen.py` nutzt die Testdaten der Bildgrundlage (`bg.befuellen`) statt eigener -- dieselben Konten, Seiten und die stehende Uhr. (Bitte bestätigen)
3. `klicktest_rahmen.py --nur TEIL`: Gegenproben laufen nur den betroffenen Teil, damit sie unter dem 2-Minuten-Abbruch bei gesetztem Marker bleiben (Regel 24). (Bitte bestätigen)
4. Gegenproben einer Oberflächenregel prüfen pytest UND den passenden Klicktest-Teil (Werkzeug `gegenprobe_klick.py` im Scratchpad); eine Probe, die im Klicktest grün bleibt, wird verschärft und nicht als Beleg gezählt. (Bitte bestätigen)
5. Bildvergleich bei Umbauten des Rahmens: Rahmen in beiden Läufen einfärben, im alten Lauf die neuen Maße erzwingen, nur die Bilder ohne Zustände vergleichen -- dann muss jedes Bild pixelgleich sein. (Bitte bestätigen)
6. `klicktest_monteur_navigation` und `klicktest_neue_ordnung` halten die Uhr fest (10:00), seit sie den Reiter Einsätze (`/mobil`) abrufen. (Bitte bestätigen)

## Befund: Anfragen, die im Klicktest-Gesamtlauf nie beim Server ankommen (21.10.2026, Runde 6 Punkt 2, nur Befund)

Auftrag: Warum kommen im Gesamtlauf unter vier gleichzeitigen Instanzen einzelne Anfragen nie beim Server an (customer-balances,
ds-alte-namen.css)? Testaufbau oder Programm? Kann das im Betrieb (gunicorn hinter nginx) passieren? Nichts ändern -- geändert wurde
nichts, die Versuche liefen im Scratchpad.

### Die Fälle

Beide im ersten Gesamtlauf auf `440828e` (Runde 5, `kt_r5_440828e`, 11 780 Anfragen); der zweite Gesamtlauf auf demselben Stand lief
80 von 80. In allen aufbewahrten Gesamtläufen mit Verbindungsprotokoll (2 030 Instanzen, 269 128 Anfragen) sind es genau diese zwei --
`klicktest_verbindungsprotokoll` erzeugt „nicht angekommen“ absichtlich und zählt nicht.

| | `klicktest_rahmen` (Startseite) | `klicktest_objekt_anderer_kunde` (Wartungsliste) |
|---|---|---|
| Anfrage | `GET /api/payments/customer-balances` (Fetch), 12:56:03.283 | `GET /static/ds/ds-alte-namen.css` (Stylesheet), 13:00:43.587 |
| Chrome | gesendet (requestWillBeSentExtraInfo), keine Antwort | gesendet, keine Antwort |
| Server | 12:56:03.287 neue Verbindung `:52499` angenommen („HTTP connection made“), nie ein Byte gelesen; geschlossen 45,3 s später, genau als der Klicktest zur nächsten Seite ging | 13:00:44.034 neue Verbindung `:59433` angenommen, nie gelesen, nie geschlossen |
| Umfeld | Chrome öffnete binnen 17 ms vier neue Verbindungen (Startseite mit vielen gleichzeitigen Anfragen); die drei anderen bekamen ihre Anfrage sofort | erste Seite der frisch gestarteten Instanz, drei Stylesheets zugleich; die Ereignisschleife stand rund 450 ms (`ds.css` 478 ms, `ds-basis.css` auf einer schon offenen Verbindung erst nach 444 ms gelesen), danach angenommen |

Beim Wechsel zur nächsten Seite schloss Chrome genau diese eine Verbindung, keine andere -- Chrome bricht dabei offene Anfragen ab und
schließt ihre Verbindung, unbenutzte bleiben für die nächste Seite offen; die Anfrage lag also auf `:52499`. Alle übrigen „angenommen, ohne Anfrage“ im Protokoll schließen nach 0 bis 21 s
-- Verbindungen, die Chrome vorab öffnet und unbenutzt wieder zumacht, normal.

### Programm ausgeschlossen

Die Anfrage erreichte das ERP nie: uvicorn schreibt „ASGI [n] Started scope“, bevor es die App aufruft (Anmeldeschranke, Router, jeder
Code unter `app/`) -- für beide Anfragen gibt es diese Zeile nicht, auch kein Zugriffsprotokoll und keine 4xx/5xx. Dass die Schleife
zeitweise stand, ist Last auf dem Rechner (vier Instanzen, vier Chrome, die Klicktest-Prozesse), nicht Datenbank auf der Schleife
(Regel 35; statische Dateien liest Starlette im Threadpool). Ein Ausgabestau ist es auch nicht: Server und Klicktests schreiben in
Dateien, nicht in Pipes (`cdp_klicktest.py`, `klicktest_alle.py`).

### Versuch: uvicorn allein unter Last

Auf diesem Rechner, derselbe Stapel wie im Klicktest (Python 3.13.15, uvicorn 0.52.4, httptools 0.8.0, ohne uvloop; uvicorn wählt unter
Windows den Proactor-Loop), eine kleine ASGI-App mit Arbeit im Threadpool, vier Server und vier Clients mit rohen Sockets gleichzeitig;
der Server zählt jede angenommene Verbindung, die ohne ein einziges Byte endet:

| Versuch | Proactor (wie im Klicktest) | Selector |
|---|---|---|
| Stau: eine Anfrage hält die Schleife 0,5 s an, währenddessen sechs neue Verbindungen mit je einer Anfrage (wie im Objekt-Fall), 4 × 240 s | 10 296 Anfragen, 0 verloren | 10 296 Anfragen, 0 verloren |
| Dauerlast: je Runde sechs neue Verbindungen zugleich, je fünf Anfragen, 4 × 120 s | 289 120 Anfragen, 0 verloren | 250 015 Anfragen, 0 verloren |

Jede angenommene Verbindung bekam ihre Daten (außer der Bereitschaftsprobe des Versuchs, die absichtlich nichts sendet). In der Dauerlast
scheiterten zehntausende Verbindungsaufbauten mit WinError 10048 (kurzlebige Ports erschöpft, rund 39 000 Verbindungen in TIME_WAIT) --
der Client sieht dort einen Fehler beim Verbinden, keine angenommene Verbindung ohne Anfrage; ein anderes Bild als im Klicktest.
**Eigene Fehler im Versuch, benannt**: der erste Anlauf scheiterte an einem fehlenden Import (`anyio.to_thread`), der zweite daran, dass
die Server ihren Bericht jede Sekunde in eine Pipe schrieben, die erst am Ende gelesen wurde -- nach einigen KB blockierte `print()` die
Schleife, alle Server standen gleichzeitig nach 36 bzw. 48 s (Proactor wie Selector). Zuerst als Erschöpfung der Ports gedeutet, das war
falsch; mit dem Bericht in eine Datei verschwand es. Die Zahlen oben stammen aus dem dritten Anlauf.

### Ergebnis

**Testaufbau, nicht das Programm.** Das ERP ist ausgeschlossen (die Anfragen kamen nie bis zur App), uvicorn mit asyncio unter Windows
für sich lässt sich mit denselben Mustern nicht dazu bringen (über 550 000 Anfragen, auch genau im Stau). Übrig bleibt der Weg
Chrome headless -> Loopback -> uvicorn auf einem Rechner mit vier Instanzen unter Last: Chrome meldet die Kopfzeilen als gesendet, beim
Server kommen auf der angenommenen Verbindung keine Bytes an. Ob Chrome die Anfrage auf diese Verbindung schrieb oder sie intern
festhielt, oder ob das Betriebssystem (Loopback, Filtertreiber) sie zurückhielt, lässt sich ohne Netzprotokoll von Chrome (NetLog) nicht
entscheiden; nachgestellt ist es nicht. Häufigkeit: zwei von 269 128 Anfragen, beide im selben Gesamtlauf.

### Im Betrieb

Der beobachtete Weg existiert dort nicht: der Browser spricht nur mit nginx (TLS), nginx öffnet eigene Verbindungen zu gunicorn; die
Arbeitsprozesse laufen unter Linux (epoll, mit `uvicorn[standard]` uvloop statt des Proactor-Loops von Windows; die Worker-Klasse steht
nicht im Repo, laut `docs/archiv/ki-fundament.md` asyncio-Ereignisschleifen je Prozess). Käme dort doch eine Anfrage bei gunicorn nie an
oder nie zur Bearbeitung, bliebe sie nicht still hängen: nginx beendet sie nach `proxy_read_timeout` (Vorgabe 60 s) mit 504, der
Baustein `_speichern.html` bricht nach 60 s ab und meldet den Bereich „unklar“ mit „Seite neu laden“ (Regel 29); eine schreibende Anfrage,
die das ERP nie erreichte, hat nichts geschrieben, Doppelversand verhindert der Versandschlüssel (Regel 21); ein hängender Arbeitsprozess
wird nach 120 s neu gestartet (`--timeout 120`). Von hier nicht prüfbar: die Einstellungen von nginx (`proxy_read_timeout`, keepalive zum
upstream) -- Betreiberprüfung, falls gewünscht.

### Vorschläge (nicht gebaut)

1. Chrome im Klicktest mit `--log-net-log=<Arbeitsordner>/netlog.json`, damit ein nächster Fall zeigt, auf welche Verbindung Chrome die
   Anfrage schrieb (Datei groß, nur bei Bedarf einschalten).
2. `klicktest_alle.py` wiederholt einen Klicktest einmal, wenn seine einzige Abweichung eine Anfrage „nicht angekommen“ ist, und nennt das
   im Bericht -- heute von Hand gemacht (Runde 5: einzeln 21 von 21 und 811 von 811).

## Wiederholung bei „Anfrage nicht angekommen“ (1.9.19, Runde 7 Punkt 6)

Zum Befund oben (zwei von 269 128 Anfragen kamen im Gesamtlauf nie beim Server an; Testaufbau, nicht das Programm): `scripts/klicktest_alle.py`
wiederholt einen Klicktest genau einmal, wenn seine einzige Abweichung solche Anfragen sind.

- `nur_nicht_angekommen(protokoll)`: jede Zeile „XX  …“ trägt unmittelbar das Netzwerkprotokoll des Werkzeugs; „Netzwerk: N offen“ zählt,
  wenn jede offene Anfrage „Server: nicht angekommen“ heißt und der Bericht sonst nichts meldet (fehlgeschlagen, beim Seitenwechsel offen
  geblieben); „unverändert seit der letzten Meldung“ zählt nur nach einem solchen Bericht. Keine Abweichung, eine ohne Netzwerkprotokoll,
  „keine offenen Anfragen“, eine angekommene Anfrage: nicht wiederholt. Rückgabe: die betroffenen Anfragen („GET /api/… [Fetch]“).
- `Lauf.wiederholen()`: nur der erste Lauf, nur Rückgabecode 1 oder das Zeitlimit von `klicktest_alle`; nie 2 (Aufbau gescheitert) oder 3
  (eigenes Zeitlimit, Gegenprobe). Der zweite Lauf startet als nächster seiner Gruppe (ein Klicktest mit `ALLEIN` bleibt allein), mit
  `<name>.wiederholt.log` und Arbeitsordner `<name>_wiederholt`; das erste Protokoll bleibt.
- Ausweisen: Zeile „[wiederholt] <name> -- 1. Lauf ROT (1) 810/811, Anfrage nicht angekommen: …“ beim Neustart, die Ergebniszeile mit
  „(wiederholt -- …)“, Kopfzeile „N von M Klicktests wie erwartet (…), davon K wiederholt (nur Anfrage nicht angekommen)“ und je Wiederholung
  eine Zeile mit beiden Protokollen (`zusammenfassung()`, auch in `zusammenfassung.txt`). Der Bericht nennt jede Wiederholung (Regel 26).
- Test `tests/test_v452_klicktest_wiederholung.py`: die zwei echten Fälle aus Runde 5 erkannt, sieben Gegenbeispiele nicht, Ablauf mit
  Schein-Klicktests (wiederholt, echte Abweichung, Rückgabecode 2, zweimal nicht angekommen -> nur einmal wiederholt), Zusammenfassung --
  alle 11 gegen den Stand vor 1.9.19 rot. Gegenproben (Marker, byte-genau zurück): Wiederholung auch bei Rückgabecode 2, beliebig oft,
  angekommene Anfrage zählt mit -- je rot (die letzte zuerst mit einem Syntaxfehler, ERROR statt FAILED; berichtigt und wiederholt).

### Festlegungen zum Testablauf 1.9.19 (Bitte bestätigen)

1. Wiederholt wird nur bei Rückgabecode 1 oder dem Zeitlimit von `klicktest_alle`, nie bei 2 oder 3. (Bitte bestätigen)
2. Erkennung streng: jede Abweichung braucht ein Netzwerkprotokoll mit ausschließlich nicht angekommenen Anfragen; ein Fehlschlag oder eine
   beim Seitenwechsel offen gebliebene Anfrage schließt aus. (Bitte bestätigen)
3. Genau eine Wiederholung; gezählt wird der zweite Lauf, das erste Protokoll bleibt daneben. (Bitte bestätigen)
4. Die Wiederholung läuft als nächster Klicktest derselben Gruppe. (Bitte bestätigen)
5. Jede Wiederholung steht in Zeile, Kopfzeile und Zusammenfassung, auch wenn der zweite Lauf wie erwartet war. (Bitte bestätigen)

## Testdaten der Bildgrundlage hängen nicht am Lauftag (1.9.20, Runde 8 Punkt 1)

- **Befund**: das PDF des Angebots aus den Testdaten zeigte „Datum 21.10.2026“ (Tag des Laufs), die Uhr der Instanz steht auf 14.10.2026.
  Ursache: Spaltenvorgaben `default=datetime.utcnow` (321 Vorgaben mit Funktion in den Modellen, die meisten `utcnow`) lesen die echte
  Uhr; `app.berlin_time._utc_now` -- die eine Uhr der App, im Klicktest gesetzt -- erreichen sie nicht. Beim Befüllen bekam das Angebot so
  `created_at` vom Lauftag, `_default_quote_meta()` legte daraus `quote_date` und `valid_until` an (Date-Spalten); `_zeitstempel_festsetzen()`
  setzt danach nur DateTime-Spalten auf die Uhr.
- **Suche** (Skript im Scratchpad, dann als Test): Testdaten in einer Wegwerf-Instanz befüllt, zuerst mit der stehenden Uhr der Bildgrundlage
  (Suche nach dem echten Tag in jeder Date-, DateTime- und Textspalte und in den abgelegten Dateien, PDF dekodiert), dann mit einer fernen
  stehenden Uhr (2030-01-15) -- was der Uhr folgt, wandert nach 2030, was bei 2026 bleibt, hängt an der echten Zeit oder ist ein fester Wert.
  Gefunden: `quote_document_meta.quote_date` und `valid_until`, `order_revisions.snapshot_json` (`created_at` des Auftrags) samt ihrer Kopie
  in `audit_logs.details`. Fest und unbedenklich: die Nummern der Testdaten (P-/A-/AN-2026-…, ihre Echos in Labels und Details). Bewusst
  echt: `user_sessions.expires_at` (Ablauf gegen die echte Zeit, `app/sitzungen.py`), `data/erp.log` (Protokoll der App, keine Seite).
- **Änderung**: `scripts/bildgrundlage.py::_vorgaben_auf_die_uhr()` -- am Anfang von `befuellen()` (Kindprozess des Befüllens) jede
  Spaltenvorgabe mit Funktion `utcnow` (default und onupdate) auf `app.berlin_time._utc_now()` ohne Zeitzone umgelegt. Vorgaben aus
  `berlin_today()` folgen der Uhr schon; die Sitzungen setzen ihren Ablauf selbst. Wirkt für alles, was `befuellen()` nutzt
  (Bildgrundlage, `klicktest_rahmen`, Belege).
- **Test** `tests/test_v453_bildgrundlage_lauftag.py`: befüllt mit der fernen Uhr; kein Datum vor 2029 in Date/DateTime (außer
  `expires_at`), kein Datum 2026–2028 in Textspalten und abgelegten Dateien (nach Abzug der festen Nummern), Vergleichsfall „die ferne Uhr
  wirkt“ (Kopfzeile des Angebots 15.01.2030 / 14.02.2030). Gegen den Stand vor 1.9.20: drei von vier rot, mit genau den Fundstellen.

### Festlegungen 1.9.20 zu Werkzeug und Testablauf (Bitte bestätigen)

1. **Spaltenvorgaben `datetime.utcnow` laufen beim Befüllen der Bildgrundlage auf der stehenden Uhr** -- nur im Kindprozess des Befüllens
   (`_vorgaben_auf_die_uhr()`), die App selbst bleibt unverändert; wirkt für alles, was `befuellen()` nutzt (Bildgrundlage, `klicktest_rahmen`,
   Belege).
2. **Bewusst bei der echten Zeit**: der Ablauf der Sitzungen (`user_sessions.expires_at`, gegen die echte Zeit geprüft) und das Protokoll der
   App (`data/erp.log`, keine Seite).
3. **Prüfung mit ferner Uhr (2030) als Test** (`test_v453`): Date/DateTime vor 2029, ein Datum 2020–2028 in Text oder abgelegter Datei ist
   ein Befund; die festen Nummern der Testdaten (P-/A-/AN-2026-…) sind ausgenommen.

## Klicktest Mahnwesen: Frist im Format der Seite (1.9.26, gefunden in Runde 9)

- **Befund**: `klicktest_veraltete_antworten`, Teil Mahnwesen, rot am 22.10.2026 („wieder geöffnet zeigt der Editor 40 Tage und die Frist
  dazu: ['40', False]“), auch auf `4527b7c` (Stand vor Runde 9, am 21.10. noch 80 von 80). Die Frist (heute + 40 Tage) fiel auf den
  01.12.2026: der Test suchte „01.12.2026“ (`strftime("%d.%m.%Y")` beim Befüllen), das Mahnwesen schreibt `toLocaleDateString('de-DE')`
  ohne Optionen, also „1.12.2026“. Die Rechnungsseite schreibt mit `day:'2-digit'` -- dort stimmte der Vergleich weiter.
- **Änderung**: das Befüllen liefert zusätzlich `frist_kurz` (Tag und Monat ohne führende Null), der Teil Mahnwesen vergleicht damit; die
  Prüfungen der Rechnungsseite bleiben bei `frist`. Danach 27 von 27.
- **Festlegung zu Werkzeug und Testablauf 1.9.26 (Bitte bestätigen)**: ein Klicktest vergleicht ein Datum in der Schreibweise der Seite,
  die er prüft (nicht in einer festen eigenen) -- sonst hängt sein Ergebnis am Kalendertag.

## Bildgrundlage: abgeschnittener Text wechselt die Kantenglättung (Runde 9)

- **Befund**: im Endlauf von Runde 9 wich das Angebot (Büro, hell, 1440 px) in einem Rechteck von 73 × 15 px ab, ohne dass die Seite
  geändert war. Je zwei weitere Aufnahmen beider Stände (`bildgrundlage.py --nur angebot`, abwechselnd) zeigen zwei Varianten desselben
  Rechtecks, unabhängig vom Stand, hell wie dunkel: der Text des Knopfs „+ Übernehmen“ ragt über den Knopf hinaus und wird abgeschnitten;
  an genau dieser Kante wechselt die Kantenglättung zwischen den Läufen.
- **Folge für den Vergleich**: eine Abweichung nur an abgeschnittenem Text einer nicht geänderten Seite wird durch Wiederholung geklärt
  (beide Stände je zweimal), nicht als Befund der Runde gewertet. Der abgeschnittene Knopf selbst ist ein alter Darstellungsfehler des
  Angebots (siehe `docs/archiv/redesign.md`, „Runde 9 abgeschlossen“); mit seiner Behebung verschwindet auch die Unruhe im Bild.

## Testschemas: kein anderer Lauf räumt das Schema eines Tests weg (1.9.31, Nachtrag Stufe 2, Punkt A3)

- **Befund**: `tests/test_v413_testlauf_parallel.py::test_pg_ein_testlauf_raeumt_zu_beginn_auf` scheiterte in Runde 9 einmal in einem
  kleinen parallelen Lauf (vor dem Commit von 1.9.26) und lief sonst immer grün. Der Test legt ein Schema `pgtest_lauf_…` mit der Kennung
  eines **beendeten Prozesses dieses Rechners** an, startet dann pytest im Unterprozess und verlangt, dass dessen Aufräumen beim Start
  (`tests/conftest.py::pytest_sessionstart`) genau dieses Schema löscht und nennt.
- **Ursache**: jeder pytest-Hauptprozess räumt beim Start auf, nicht nur der Unterprozess des Tests. Im selben parallelen Lauf starten
  `tests/test_v416_testablauf.py` (Zeitgrenze, `_lauf()`) mehrere pytest-Unterprozesse; startet einer davon zwischen dem Anlegen des Schemas
  und dem Unterprozess des Tests, löscht er das Schema -- es ist ja das eines beendeten Prozesses. Der Unterprozess findet es dann nicht
  mehr, seine Meldung nennt es nicht (oder fehlt), der Test wird rot. Ebenso ein gleichzeitiger zweiter Testlauf (eine Gegenprobe, ein
  Klicktest-Lauf mit pytest). Dasselbe Fenster hatte `test_pg_aufraeumen_loescht_nur_schemas_beendeter_prozesse` (Schema „beendet“
  zwischen Anlegen und eigenem Aufräumen). Deterministisch nachgestellt: ein Aufräumen mit dem echten Rechnernamen zwischen Anlegen und
  Unterprozess löscht das Schema (Gegenprobe A3-1 unten).
- **Änderung** (nur Tests): `ERP_TEST_RECHNER` ersetzt den Rechnernamen in der Kennung (`tests/pg_schutz.py::_rechner()`). Beide Tests geben
  ihren Schemas einen eigenen Namen (`pgtest-<zufall>`): für jeden anderen Lauf sind es Schemas eines anderen Rechners („Kennung eines
  anderen Rechners“, stehen gelassen), nur ein Lauf mit demselben Namen räumt sie auf -- der Unterprozess des Tests bekommt ihn. Jeder der
  beiden Tests stellt den anderen Lauf ausdrücklich nach (Aufräumen ohne `ERP_TEST_RECHNER`) und verlangt, dass alle seine Schemas stehen
  bleiben; der Unterprozess muss genau eines löschen („gelöscht: 1 (<schema>)“ statt „enthält es oder ist abgeschnitten“). Kein Warten,
  kein Zeitfenster.
- **Gegenproben** (in `tests/`, byte-genau zurück): `ERP_TEST_RECHNER` wirkungslos -- der Stand vor 1.9.31 (A3-1): **beide Tests rot**,
  das nachgestellte Aufräumen eines anderen Laufs löscht ihre Schemas (die Ursache des Fehlschlags, jetzt ohne Zufall nachgestellt);
  Unterprozess ohne den eigenen Rechnernamen (A3-2): `test_pg_ein_testlauf_raeumt_zu_beginn_auf` rot (er löscht das Schema nicht mehr). Eine
  erste Fassung von A3-1 hatte einen Syntaxfehler (Kommentar mitten im Ausdruck) und lief nicht -- wiederholt mit gültigem Code.
- **Angepasste Erwartung** (Regel 28): `test_pg_ein_testlauf_raeumt_zu_beginn_auf`: alt „die Meldung nennt das Schema oder ist nach fünf
  Namen abgeschnitten“; neu „gelöscht: 1 (<schema>)“ -- mit eigenem Rechnernamen löscht der Unterprozess genau dieses eine.
- **Festlegung zu Werkzeug und Testablauf 1.9.31 (Bitte bestätigen)**: ein Test, der ein liegen gebliebenes Testschema nachstellt, gibt ihm
  einen eigenen Rechnernamen (`ERP_TEST_RECHNER`) und stellt den gleichzeitigen anderen Lauf nach -- nie die Kennung eines beendeten
  Prozesses dieses Rechners.

## Commit nur nach grünem Lauf, Befehle mit && (1.9.32, Nachtrag Stufe 2, Punkt A2)

- **Anlass**: in Runde 9 lief vor dem Commit von 1.9.26 nur ein Teillauf, und der hatte einen roten Test (`test_v413`, siehe 1.9.31). Die
  Befehle standen mit `;` hintereinander (`pytest …; git add …; git commit …`) -- der Commit lief trotzdem.
- **Regel** (CLAUDE.md, Regel 15; Betreibervorgabe 22.10.2026): ein Commit nur nach einem grünen Lauf der vollen Suite auf genau dem Stand,
  der committet wird (auch nach einer Änderung an `VERSION`, `CHANGELOG.md` oder Doku läuft die Suite noch einmal); ein roter Test wird
  zuerst geklärt. Befehle hintereinander mit `&&`, nie mit `;`. Regel 13 verweist darauf.

## Klicktest „echter Tag“ mit stehender Uhr (1.9.53)

`scripts/klicktest_echter_tag.py` braucht einen Tag mit drei Zeitpunkten (07:00, Wechsel um 12:00, Feierabend um 16:15); die Uhr einer
Instanz lässt sich nicht vorstellen. Die Instanz steht deshalb auf 23.10.2026 16:15 (Instanz und Browser), das Befüllen startet die Baustelle
um 07:00 und wechselt um 12:00 über `app/time_tracking.py::zeitart_wechseln()` -- dieselbe Funktion, die der Knopf „Zeitart wechseln“ über
`POST /api/time-entries/{id}/zeitart-wechseln` aufruft --, im Browser wird „Feierabend“ um 16:15 geklickt.

- **Festlegung zu Werkzeug und Testablauf 1.9.53 (Bitte bestätigen)**: der Wechsel um 12:00 im Klicktest „echter Tag“ geschieht im Befüllen
  über die Funktion hinter dem Knopf, nicht per Klick (die stehende Uhr steht auf dem Feierabend); geklickt wird der Feierabend.

## Unterschrift im Klicktest erst nach dem Speichern (1.9.55)

Befund (Endlauf 1.9.52, 1. Lauf): `klicktest_behinderungsanzeige_versand` trug „beendet am“ und „wieder aufgenommen am“ ein (je ein Speichern,
danach zeichnet die Checkliste neu) und rief gleich `_unterschreiben()` -- `getBoundingClientRect()` der Zeichenfläche kam nicht zurück
(TypeError im Klicktest), einzeln und im zweiten vollen Lauf grün. `_unterschreiben()` in `scripts/klicktest_checkliste_unterschrift.py` (von
sieben weiteren Klicktests importiert) wartet seit 1.9.55 zuerst über `Tab.warte_auf_ruhe()` (Anfragenzähler des Werkzeugs, zurückgehaltene
Antworten ausgenommen). `klicktest_abschliessen` hat eine eigene Fassung (hält Anfragen absichtlich zurück) und bleibt. Wächter
`tests/test_v482_klicktest_unterschreiben.py` (AST: das erste Warten vor dem ersten `tab.js`; wer die Funktion importiert). Gegenprobe (ohne
Warten): der Wächter rot. Die acht betroffenen Klicktests laufen danach grün.

- **Festlegung zu Werkzeug und Testablauf 1.9.55 (Bitte bestätigen)**: eine Hilfsfunktion eines Klicktests, die nach Eingaben misst oder
  zeichnet, wartet vorher auf Ruhe (`warte_auf_ruhe()`) statt auf eine feste Zeit.

## Test mit laufender fester Uhr prüft keine Sekunde (1.9.56)

Befund: im vollen Lauf vor dem Commit von 1.9.55 einmal rot `tests/test_v471_heute_server.py::test_zeitart_wechseln_ohne_luecke_und_ueberschneidung`
(einzeln dreimal grün, der volle Lauf danach grün). Die Fixture `feste_uhr` (`tests/uhr.py`) lässt die Uhr ab 10:00 *weiterlaufen*,
`berlin_now()` ist sekundengenau -- der Test verglich den Übergang mit genau 10:00:00; vergeht unter Last zwischen Aufbau und Anfrage mehr als
eine Sekunde, steht dort 10:00:01. Seit 1.9.56 prüft er: Ende der alten = Beginn der neuen Zeit, 10:00 <= Übergang <= `berlin_now()`, gebuchte
Stunden = `anwesend_stunden(06:15, Übergang)` (3,75 <= h < 3,77). Durchgesehen: keine andere Stelle vergleicht einen Zeitpunkt der laufenden
festen Uhr auf die Sekunde. Gegenprobe (neue Zeit eine Sekunde später, `app/time_tracking.py::zeitart_wechseln()`): rot an „keine Lücke“
(Ende 10:00:00, Beginn 10:00:01) -- von Hand nachgesehen, aus dem richtigen Grund.

- **Festlegung zu Werkzeug und Testablauf 1.9.56 (Bitte bestätigen)**: ein Test mit laufender fester Uhr vergleicht keinen Zeitpunkt auf die
  Sekunde, sondern Reihenfolge und Grenzen (ab der festen Uhrzeit, höchstens jetzt).
- Angepasste Erwartung: `test_v471::test_zeitart_wechseln_ohne_luecke_und_ueberschneidung` alt Übergang == 10:00:00 und 3,75 h, neu Übergang
  == Beginn der neuen Zeit, zwischen 10:00 und jetzt, gebucht = Anwesenheit 06:15 bis zum Übergang.

## Zeichnen erst, wenn die Fläche ruhig liegt (1.9.64, Stufe 4, R4 Punkt 7)

Befund (Endlauf der R3-Nachrunde auf 49089bb): `klicktest_unterzeichner` 16 von 19 -- Petras Unterschrift wurde nie gesendet (keine Anfrage im
Netzprotokoll), einzeln dreimal 19 von 19. Sein `_zeichnen()` scrollte, wartete fest 0,2 s und maß; anders als `_unterschreiben()` in
`klicktest_checkliste_unterschrift` (seit 1.9.55, `warte_auf_ruhe()`) wartete er nicht, bis das Speichern der Seite zurück war -- die
Checkliste zeichnet danach neu, ein Strich auf der alten Fläche geht verloren.

Umsetzung: `Tab.ruhig_im_bild(element)` (Ruhe im Netz über `warte_auf_ruhe()`, Scrollen in die Mitte, zwei gleiche Messungen im Abstand von
100 ms, sonst „XX“ und `nicht_geladen`) und `Tab.strich(fläche, schritte, weite, hub)` (danach der Strich mit Mausereignissen, dann die Tinte:
deckende dunkle Pixel auf dem canvas; ohne Tinte „XX“ und `nicht_geladen`). Umgestellt: `klicktest_unterzeichner`,
`klicktest_checkliste_unterschrift` (`_unterschreiben()`, von sieben Klicktests genommen), `klicktest_abschliessen`, `klicktest_vertrag_unterschrift`;
`klicktest_zeichenflaeche` zeichnet per Touch auf eine absichtlich gedrehte Fläche und bleibt. Wächter `tests/test_v490_zeichnen_ruhig.py`
(AST: kein Klicktest schickt `mouseMoved` mit `buttons=1`; die vier nehmen den Helfer; der Helfer wartet auf Ruhe und Lage und prüft die Tinte;
Gegenprobe des Wächters über eine Datei in `tmp_path`). Gegenproben: Klicktest zeichnet wieder selbst -> 2 rot; ruhige Lage ohne Warten auf
Ruhe -> 1 rot; Strich ohne Prüfung auf Tinte -> 1 rot. Die vier Klicktests laufen danach grün (19, 26, 19, 43).

- **Festlegung zu Werkzeug und Testablauf 1.9.64 (Bitte bestätigen)**: ein Klicktest zeichnet nur über `Tab.strich()` -- Ruhe, ruhige Lage,
  danach Prüfung auf Tinte; eine feste Pause vor dem Messen einer Zeichenfläche gibt es nicht mehr.
- Angepasste Erwartung: `test_v482::test_unterschreiben_wartet_erst_auf_ruhe` alt erste Anweisung `tab.warte_auf_ruhe`, neu `tab.strich` (das
  Warten steckt im Helfer, geprüft in `test_v490`).
- Regel 15 bleibt: Suite und Klicktests werden nie mit „;“ verkettet (im Endlauf der R3-Nachrunde geschehen, dort benannt).

## Befund 24.10.2026: Port-Wettlauf zweier gleichzeitig startender Klicktests (behoben in 1.9.85, siehe unten)

Beim Lauf der berührten Klicktests vor dem Commit von 1.9.73 (`klicktest_alle.py --gleichzeitig 4`) war `klicktest_heute` rot, ohne eine
Prüfung zu erreichen: der Server der Instanz konnte seinen Port nicht binden (`[Errno 10048] … ('127.0.0.1', 21198)` in `server.err.log`,
uvicorn beendete sich gleich nach dem Start), die ersten Seitenaufrufe endeten mit „Seite nicht bereit“, der nächste mit
`net::ERR_CONNECTION_REFUSED` („Server: nicht angekommen“), danach brach `_ansehen()` an seiner `assert` ab. Einzeln auf demselben Stand
sofort grün (55/55).

- Ursache: das bekannte Restrisiko aus dem Docstring von `scripts/cdp_klicktest.py::_freier_port()` -- zwischen der Probe (Binden auf
  127.0.0.1 und 0.0.0.0) und dem Start der Instanz hat ein anderer Prozess den Port genommen, hier wahrscheinlich ein gleichzeitig
  startender Klicktest (ERP oder Chrome). `_warte_auf()` nimmt jede HTTP-Antwort als „bereit“ (auch einen Fehlerstatus) -- so galt die
  Instanz als gestartet, obwohl unter dem Port ein fremder Server antwortete.
- Die Wiederholung seit 1.9.19 griff nicht: die Abweichung war nicht nur eine nie angekommene Anfrage, sondern ein Abbruch im Klicktest.
- Vorschlag (nicht gebaut): nach `_warte_auf()` prüfen, dass der eigene Serverprozess noch läuft (`poll() is None`), und `/health` mit
  einer Kennung der Instanz beantworten lassen (z. B. Wert aus der Umgebung des Kindprozesses), die `_warte_auf()` vergleicht; scheitert
  das, die Instanz mit einem neuen Port neu starten. Bitte bestätigen.

## Umsetzung 1.9.85: Port-Wettlauf behoben (Stufe 4, R5, Teil 1 Punkt 4)

Vorgabe vom 26.10.2026: „den Port-Wettlauf aus dem Befund vom 24.10. beheben (Vorschlag im Archiv)“.

- ERP-Instanz (`scripts/cdp_klicktest.py::_ablauf()`): je Start eine Kennung (`secrets.token_hex(8)`) in der Umgebung `ERP_INSTANZ`;
  `/health` nennt sie (`app/routers/pages.py::health()`, nur mit `ERP_ENV=development` oder `test`, im Betrieb nie gesetzt).
  `_eigene_instanz_bereit()` fragt `/health`, bis die eigene Kennung kommt („bereit“), der eigene Prozess endet („beendet“, der Port war
  belegt) oder 60 s um sind („zeitlimit“, dort antwortet ein anderer). `_mit_eigenem_port()` beendet einen nicht bereiten Prozess über
  seine PID (Regel 12) und startet auf einem neuen Port aus `_freier_port()`, höchstens `START_VERSUCHE` = 3; mit `--app-port` kein
  neuer Versuch. Die Logs der Versuche stehen hintereinander in `server.out.log`/`server.err.log`.
- Chrome: der Vorschlag (Kennung vergleichen) ging nicht -- eine Kennung in der Startseite (`about:blank#<kennung>`) erscheint in
  `/json/list` erst später (headless=new zeigt zuerst `chrome://newtab/`), und `DevToolsActivePort` schreibt Chrome nur ohne festen Port
  (beides nachgestellt am 26.10.2026). Jetzt `--remote-debugging-port=0`: Chrome wählt den Port beim Lauschen selbst und nennt ihn samt
  Pfad des Browsers in `DevToolsActivePort` seines eigenen Profils; `_chrome_port()` liest ihn und bestätigt den Pfad über
  `/json/version`. Verbunden wird erst nach der Datei -- kein Selbstanschluss wie vor 1.8.125, obwohl der Port im kurzlebigen Bereich
  liegen kann. Mit `--cdp-port` wie bisher (`_warte_auf()`), dazu die Prüfung, dass der eigene Prozess läuft.
- Tests: neu `tests/test_v506_port_wettlauf.py` (8 Tests: `/health` nennt die Kennung nur in Entwicklung und Test; fremder Server unter
  dem Port nie bereit, eigener Prozess beendet -> „beendet“; eigene Kennung bereit; neuer Versuch auf neuem Port mit neuer Kennung, der
  alte über die PID beendet; fester Port ohne neuen Versuch, höchstens drei; Chrome-Port aus dem eigenen Profil, fremder Browser oder
  beendeter Prozess nicht; Struktur von `_ablauf()`). Keine angepassten Erwartungen.
- Gegenproben (je rot, FAILED): jede Antwort gilt -> 1; eigener Prozess nicht geprüft -> 1; kein neuer Versuch -> 2; Chrome ohne
  Pfadvergleich -> 1; `/health` ohne Umgebungsprüfung -> 1.

**Festlegungen 1.9.85 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. Die ERP-Instanz weist sich über die Kennung an `/health` aus; `/health` nennt sie nur mit `ERP_ENV=development`/`test` -- die einzige
   Änderung an `app/` für das Werkzeug.
2. Höchstens drei Startversuche mit neuem Port; mit fest vorgegebenem `--app-port` keiner.
3. Chrome wählt seinen Port selbst (`--remote-debugging-port=0`, `DevToolsActivePort`) statt einer Kennung -- abweichend vom Vorschlag,
   der für Chrome nicht ging.

## Breitenprüfung gegen das Gerät (1.9.138, Stufe 5, R4, Punkt 1)

`tab.ueberlauf()` statt `scrollWidth<=innerWidth`: in der Mobil-Emulation wächst `innerWidth` mit dem Inhalt. Herleitung, Ergebnis je Seite und Gegenproben: `docs/archiv/redesign.md`, „Stufe 5, R4“.

**Festlegungen 1.9.138 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. Ein Element in einem Behälter mit `overflow-x` ungleich `visible` zählt nicht als Überlauf: eine Tabelle, die im eigenen Rahmen rollt, ist gewollt; das Protokoll nennt sie („rollt im Rahmen“), rot wird sie nicht.
2. Über die 15 Klicktests aus dem Bericht R3 hinaus auch `klicktest_lv_ueberlauf` und `klicktest_zahlungen_kleinkram` umgestellt (dieselbe Schwäche), `klicktest_kundenakte` auf denselben Helfer.
3. „Zeiten“ und die Akte messen bei 412 px jeden Reiter, wie `klicktest_kundenakte`; die Akte in `klicktest_lv_ueberlauf`, weil dort ein Auftrag mit allen Reitern vorliegt.
4. Die Klicktests mit `scrollWidth<=documentElement.clientWidth+1` bleiben: `clientWidth` ist in der Emulation fest, die Gegenprobe macht sie rot.
5. Die Gegenprobe läuft über `_ds_kopf.html`, weil jede Seite ihn einbindet; die Hinweisseite ohne Konto eigens über `_ersteinrichtung_seite()`.

## Offen: `test_v419_verbindungen_unter_last::test_viele_gleichzeitige_seiten_und_abfragen` (R2 Outlook, 31.10.2026)

Rot in 2 von 23 vollen Läufen (Lauf für 1.9.163, erster Endlauf auf 72cc155): 503 nach rund 8 s (Pool 2, 3 s Wartezeit, 70 Anfragen zugleich). Gemessen: längste Anfrage des Schubs 3–4 s ohne Last, 5–6 s unter 40 Rechenprozessen. Grün auf dem Stand vor R2 und dem Endstand, einzeln (8 von 8), unter Rechenlast (8 von 8), neben Migrationsketten auf derselben PostgreSQL (16 von 16). Der Test hat wenig Luft; den Auslöser in der vollen Suite konnte ich nicht nachstellen, ein Zusammenhang mit 1.9.163 ist nicht belegt und nicht ausgeschlossen. Test nicht geändert, damit ein möglicher echter Befund nicht abgeschaltet wird. Tritt er auf: einzeln wiederholen, dann die Suite; bleibt er in der Suite rot, ist es ein Befund.

## Feste Tage für Tests der Zeitregeln (1.9.166, Lohn L1a)

`tests/uhr.py::uhr_festhalten(tag=…)` lässt die Uhr an einem festen Tag beginnen, die Fixture `fester_tag` (`tests/conftest.py`) am Dienstag 10.11.2026, 10:00 Uhr. Anlass: Entscheidung Tobias E2 (Tests mit festen Tagen, nicht relativ zu heute) und der Fund L0 (`klicktest_monteurin_regeln` am Monatsersten rot).

**Festlegungen 1.9.166 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. Neue Tests der Zeitregeln nehmen `fester_tag`; bestehende stellen um, wenn sie ohnehin angefasst werden (diesmal `test_v474`). Die übrigen geänderten Dateien behalten ihren Aufbau und bekommen nur die neuen Zahlen.

## `klicktest_monteurin_regeln` an einem festen Tag (1.9.173, Lohn L1a, Punkt 8)

Bis 1.9.172 lief der Klicktest mit fester Uhrzeit (10:00) am Lauftag, die Daten relativ dazu. An einem Monatsersten lag die offene Zeit „von gestern“ im Vormonat; „Meine Zeiten“ zeigt den laufenden Monat (`app/meine_zeiten.py::meine_zeiten()`, Grenzen des Monats), der am Ersten keine Tage hat -- die Bereitschaft `D.tage.length>0` wurde nie wahr (Fund 01.11.2026, `reference_klicktest_monatserster`). Seit 1.9.173 stehende Uhr Mi 11.11.2026 10:00 (`uhr="2026-11-11 10:00"`, `tab.browser_uhr_fest(seed["uhr_ms"])`). Gegenprobe: dieselbe Datei mit `uhr="2026-12-01 10:00"` -> Rückgabe 1, 30 von 31, „/mobil/zeiten: Seite nicht bereit“; mit dem 11.11. 31 von 31.

Offen, nicht gebaut (Entscheidung Tobias): „Meine Zeiten“ zeigt am Monatsersten eine noch laufende Zeit aus dem Vormonat nicht; „Heute“ zeigt sie (Signalkarte „Deine Zeit von gestern läuft noch“) und sperrt den Start, bis das Ende nachgetragen ist. Soll „Meine Zeiten“ sie zusätzlich im neuen Monat nennen?

Entschieden und gebaut mit 1.9.186 (Vorgabe Tobias 03.11.2026): angeheftet mit Startdatum und „Beenden“, Test mit stehender Uhr am 01.12.2026 (`tests/test_v598_meine_zeiten_angeheftet.py`, `scripts/klicktest_meine_zeiten_angeheftet.py`); `klicktest_monteurin_regeln` bleibt auf dem 11.11.2026 -- Archiv „Zeiterfassung und Abwesenheit“, „Lohn L1a, Stufe 2“.

**Festlegung 1.9.173 zu Werkzeug und Testablauf (Bitte bestätigen)**

Angepasste Erwartungen (Regel 28): `klicktest_monteurin_regeln`, nur der Aufbau -- stehende Uhr Mi 11.11.2026 10:00 in Instanz und Browser
statt 10:00 am Lauftag; alle 31 Prüfungen mit demselben Soll.

1. Ein Klicktest, dessen Daten an „heute“ und „gestern“ hängen, läuft mit stehender Uhr an einem festen Tag in Instanz und Browser, nicht am Lauftag (wie die Tests der Zeitregeln seit 1.9.166); bestehende Klicktests stellen um, wenn sie rot werden oder ohnehin angefasst werden.

## Wackler `test_v564::test_alte_einsaetze_kosten_nichts` (gesehen 03.11.2026, L1a-Nachtrag)

Im ersten vollen Lauf von 1.9.177 rot: `AssertionError: (30, 28)` -- der erste Aufruf von `GET /api/planning` zählte zwei Abfragen mehr als
der zweite (der Test verlangt gleich viele). Geklärt, soweit möglich: 1.9.177 berührt die Plantafel nicht; derselbe Test war in den vollen
Läufen von 1.9.174 bis 1.9.176 grün; auf dem Stand von 1.9.177 einzeln 5 von 5 grün; kein Zwischenspeicher auf Modulebene in den beteiligten
Modulen; eine Probe mit erzwungener Speicherbereinigung vor dem ersten Zählen ergab gleich viele Abfragen (31/31) -- die Vermutung
„Speicherbereinigung räumt Objekte der Sitzung ab“ trifft so nicht zu. Im Fehlerbericht stand eine abgeräumte Verbindung einer anderen
Engine (`SingletonThreadPool`, „created in a thread …“), die nicht über die gezählte Verbindung läuft. Die volle Suite auf demselben,
unveränderten Stand danach grün (8474 passed); erst dann committet. Ursache offen -- tritt er wieder auf, die Abfragen beider Aufrufe
mitschreiben (Text der Anweisungen), statt nur zu zählen.

## Wackler `test_v564` geklärt, Reihenfolge je Testprozess (1.9.183, L1a-Korrekturen, Punkt 4)

**Ursache.** Im roten Lauf von 1.9.177 stand im Fehlerbericht während des gezählten Aufrufs „SingletonThreadPool: Exception during reset or similar … SQLite objects created in a thread can only be used in that same thread“: die Speicherbereinigung räumte im Thread der Anfrage die Verbindung eines früheren Tests ab (eine Engine mit `SingletonThreadPool`, im Thread eines TestClient angelegt, nie abgeräumt), das Zurücksetzen scheiterte, und SQLAlchemy protokollierte den Fehler samt Traceback. pytest hält protokollierte Einträge bis zum Ende des Tests; der Traceback hält über seine Rahmen die laufende Anfrage fest -- auch die Planungseinstellungen, die `load_region_settings()` liest. Die späteren Zugriffe (`db.get()`) fanden sie dann in der Sitzung und schickten keine Abfrage: im ersten Aufruf weniger (30 statt 31), im zweiten erst recht (28, der Eintrag lebte weiter). Wann die Speicherbereinigung läuft, hängt an allem, was der Prozess davor angelegt hat -- daher selten und nur im vollen Lauf.

**Nachweise.** Die Anweisungen beider Aufrufe mitgeschrieben (Text, nicht nur die Zahl): allein und im vollen Lauf je 31 und 31, darunter `planning_region_settings` viermal. Eine erzwungene Speicherbereinigung allein ändert nichts (31/31 -- so 1.9.177 geprüft). Ein protokollierter Fehler mit Traceback mitten im ersten Aufruf, an der Stelle des dritten `load_region_settings()`: genau (30, 28) wie im roten Lauf; beim ersten: (28, 28), beim zweiten: (29, 28).

**Behoben.** `Zaehler` räumt vor jedem gezählten Aufruf ab (`gc.collect()`) und schaltet die Speicherbereinigung währenddessen aus -- was ein früherer Test liegen ließ, wird dann vor dem Zählen abgeräumt, nicht mittendrin. Dazu, wie verlangt, ein Leeraufruf vor dem ersten Zählen in `test_alte_einsaetze_kosten_nichts`; allein reicht er nicht: die Speicherbereinigung kann ebenso im ersten gezählten Aufruf, zwischen beiden oder im zweiten laufen. Die Erwartung bleibt `mit == ohne`. Neu `test_abraeumen_mitten_im_zaehlen_verfaelscht_nichts` (Müll mit einem Fehler beim Abräumen liegt bereit, die Speicherbereinigung läuft mitten in der Anfrage); Gegenprobe ohne Abräumen vor dem Zählen -> rot mit (31, 30).

**Reihenfolge je Testprozess.** `tests/reihenfolge.py`, eingehängt in `tests/conftest.py`: jeder Testprozess schreibt je Test eine Zeile (Beginn, Ergebnis, Knoten-ID) -- im parallelen Lauf `gw0.txt` … `gw15.txt`, ohne `-n` `haupt.txt`, in `.pytest_cache/reihenfolge` oder `ERP_TEST_REIHENFOLGE` (eine Option kennen die Arbeitsprozesse nicht). Der Hauptprozess leert den Ordner zu Beginn, schreibt im parallelen Lauf selbst nichts; ein pytest, das ein Test selbst startet (`tests/test_v416_testablauf.py`), und seine Arbeitsprozesse schreiben und leeren nichts (im ersten Versuch leerte es den Ordner mitten im Lauf: von rund 8480 Zeilen blieben 1981). Nachstellen: `.venv\Scripts\python.exe -m tests.reihenfolge ORDNER [--arbeitsprozess gw5] [--bis TEIL]` -- ohne `--arbeitsprozess` alle Prozesse zugleich, je einer mit genau seinen Dateien in seiner Reihenfolge. Test: `tests/test_v596_reihenfolge.py` (4 Tests). Gegenproben: ein verschachtelter Lauf nicht ausgenommen -> 1 rot (seine Zeilen landen in gw0.txt); der Hauptprozess eines parallelen Laufs schreibt -> 1 rot (haupt.txt).

**Versuch, den Wackler über die Reihenfolge nachzustellen.** Nicht gelungen -- nach der Ursache erwartbar. Die Reihenfolge des roten Laufs von 1.9.177 gibt es nicht (mitgeschrieben wird sie erst seit 1.9.183). Versucht auf dem alten Stand (71d7f52, test_v564 ohne Korrektur, die Zahlen und jeder Fehler beim Abräumen mitgeschrieben): voller Lauf -- test_v564 lief in gw9, 31/31, grün; im ganzen Lauf 79 Fehler beim Abräumen einer fremden Verbindung, verteilt auf 24 Tests, einer davon in test_v564 selbst (im ersten Test der Datei, dessen Zählung er nicht berührt). Danach gw9 allein in genau seiner Reihenfolge bis test_v564 (16 Dateien, `python -m tests.reihenfolge … --arbeitsprozess gw9 --bis test_v564`): grün, 31/31, 10 Fehler beim Abräumen, keiner in test_v564. Alle 16 Prozesse zugleich in ihrer Reihenfolge: alle grün, 31/31, 78 Fehler beim Abräumen in 28 Tests -- nur 3 davon dieselben wie im vollen Lauf. Die Reihenfolge der Dateien legt nicht fest, wann die Speicherbereinigung läuft (sie hängt an jeder Zuteilung im Prozess, auch an Threads und an pytest-xdist selbst); die Ursache ist deshalb gezielt im Test nachgestellt (`test_abraeumen_mitten_im_zaehlen_verfaelscht_nichts`, und im Versuch mit genau den Zahlen 30 und 28), nicht über die Reihenfolge.

### Festlegungen 1.9.183 zu Werkzeug und Testablauf (Bitte bestätigen)

1. Abräumen vor dem Zählen und keine Speicherbereinigung währenddessen gilt für jede Zählung in `test_v564` (`Zaehler`), nicht nur für den einen Test; der Leeraufruf steht nur dort, wo die Vorgabe ihn nennt.
2. Die Reihenfolge wird immer mitgeschrieben (keine Option), nur der letzte Lauf bleibt -- nach einem roten Lauf den Ordner kopieren, bevor der nächste beginnt.
3. Nachgestellt wird die Reihenfolge der Dateien (`--dist loadfile` verteilt ganze Dateien), nicht die Zeit dazwischen und nicht die Last der übrigen Prozesse außer durch gleichzeitiges Nachstellen aller.

## Ordner der Klicktests unter `%TEMP%\erp-klicktests` (1.9.185, L1a-Korrekturen, Punkt 6)

Die Läufe des L1a-Nachtrags lagen unter `C:\kt_nach_…` (mit `--ausgabe` so gewählt, kurz wegen MAX_PATH); Löschen direkt unter `C:\` lehnt die Sicherheitsprüfung ab, 13 Ordner blieben liegen. Seit 1.9.185: `scripts/cdp_klicktest.py::klicktest_ordner()` -- ohne Angabe ein neuer Ordner unter `KLICKTEST_ORDNER` (`%TEMP%\erp-klicktests`, `ERP_KLICKTEST_ORDNER` ändert ihn), ein Name ohne Pfad dort (`--ausgabe end_185` -> `%TEMP%\erp-klicktests\end_185`), ein voller Pfad bleibt, aber nicht direkt unter einem Laufwerk (Abbruch mit Meldung). Gilt für `--arbeitsordner` jedes Klicktests und `--ausgabe` von `klicktest_alle.py`. Kurz genug für die Ablage einer Instanz (`%TEMP%\erp-klicktests` hier 47 Zeichen; im Scratchpad wurden es über 260). Einen Lauf löscht man als Ordner unter `%TEMP%\erp-klicktests`, alle zusammen mit dem Ordner selbst; geprüft: Löschen dort geht.

### Festlegungen 1.9.185 zu Werkzeug und Testablauf (Bitte bestätigen)

1. Ein Name ohne Pfad bei `--arbeitsordner`/`--ausgabe` landet unter `%TEMP%\erp-klicktests` (bis 1.9.184 relativ zum Projektordner).
2. Ein Ordner direkt unter einem Laufwerk wird abgelehnt, jeder tiefere bleibt erlaubt (auch außerhalb von `%TEMP%`).
3. Die Ordner bleiben nach dem Lauf liegen (Bilder für den Bericht); aufgeräumt wird von Hand.

Test: `tests/test_v597_klicktest_ordner.py` (3 Tests: ohne Angabe und Name unter dem Ordner, direkt unter einem Laufwerk abgelehnt -- es entsteht nichts --, ein tieferer Pfad bleibt; beide Werkzeuge nehmen die Regel). Gegenprobe: Prüfung „direkt unter einem Laufwerk“ aus -> 1 rot. Angepasste Erwartungen: keine.

## Zähler in test_v564: Speicherbereinigung in jedem Fall zurück (1.9.190)

Vorgabe Tobias (03.11.2026, L1a Stufe 2, Punkt 5): prüfen, ob `Zaehler` (seit 1.9.183: Speicherbereinigung während des Zählens aus) sie auch dann wieder einschaltet, wenn ein Test mitten im Zählen scheitert; wenn nicht, mit try/finally absichern.

Befund: mitten im Zählen ja -- der Test zählt in einem `with`, das `__exit__` auch bei einer Ausnahme aufruft (nachgestellt: Fehler im Rumpf, danach an). Nicht abgesichert waren zwei Fälle: scheiterte `event.remove()` in `__exit__`, wurde `gc.enable()` übersprungen; scheiterte `event.listen()` in `__enter__` nach `gc.disable()`, lief `__exit__` nie. Danach liefen alle weiteren Tests dieses Arbeitsprozesses ohne Speicherbereinigung (mehr Speicher, andere Zeitpunkte des Abräumens -- genau die Art Unterschied, die 1.9.183 klären musste). Dazu schaltete der Zähler sie immer ein, auch wenn sie vorher aus war.

Umsetzung: `__enter__` merkt den Zustand (`gc.isenabled()`), meldet den Zähler in try an und stellt bei einem Fehler den Zustand wieder her; `__exit__` meldet ihn in try ab, `finally` stellt den Zustand von vorher her (`_zurueck()`). Neu in `tests/test_v564_plantafel_leistung.py`: `test_zaehler_stellt_die_speicherbereinigung_wieder_her` (Fehler mitten im Zählen, beim Abmelden, beim Anmelden -- danach an; der Test räumt selbst in `finally` auf, damit eine Gegenprobe den Arbeitsprozess nicht ohne Speicherbereinigung zurücklässt) und `test_zaehler_laesst_eine_ausgeschaltete_speicherbereinigung_aus`. Gegenprobe: der Zähler von 1.9.183 -> 3 rot (beim Abmelden, beim Anmelden, vorher aus), „mitten im Zählen“ grün wie im Befund.

**Festlegung 1.9.190 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. Ein Testhelfer, der einen Zustand des ganzen Prozesses ändert (Speicherbereinigung, Uhr, Umgebung), stellt in `finally` den Zustand von vorher her -- nicht einen festen Wert --, auch wenn sein eigenes An- oder Abmelden scheitert.

## Laufende Liste der Wackler (seit 1.9.185)

Ein Test oder Klicktest, der rot war und auf demselben Stand ohne Änderung grün wurde. Ein neuer kommt hier hinein: Datum, Lauf und Stand, Abweichung, Arbeitsprozess und seine Reihenfolge (seit 1.9.183 in `.pytest_cache/reihenfolge`, vor dem nächsten Lauf kopieren), Ursache und Stand. Eine Wiederholung durch `klicktest_alle.py` (seit 1.9.19) gehört ebenso hierher.

- **`test_v564_plantafel_leistung.py::test_alte_einsaetze_kosten_nichts`** -- 03.11.2026, erster voller Lauf von 1.9.177 (gw13), `AssertionError: (30, 28)`; normal 31 und 31. Ursache geklärt mit 1.9.183: die Speicherbereinigung räumte mitten im ersten gezählten Aufruf eine Verbindung eines früheren Tests ab (`SingletonThreadPool`, „SQLite objects created in a thread …“), deren Fehler samt Traceback die Objekte der Anfrage festhielt -- spätere Zugriffe fanden sie in der Sitzung. Nachgestellt mit genau diesen Zahlen; behoben in 1.9.183 (Abschnitt „Wackler test_v564 geklärt“). Stand: behoben.
- **`klicktest_rahmen`** -- 03.11.2026, Endlauf auf 71d7f52 (L1a-Nachtrag): `GET /api/project-pipeline-columns` kam laut Verbindungsprotokoll nie beim Server an; `klicktest_alle.py` wiederholte ihn einmal, zweiter Lauf 1435 von 1435. Bekannte Art „Anfrage nicht angekommen“ (Befund Runde 6 Punkt 2, Wiederholung seit 1.9.19): Testaufbau, nicht das Programm. Stand: abgefangen durch die Wiederholung, Ursache im Browser offen. Erneut 14.11.2026 vor dem Commit von 1.9.341 (Klicktests der Wartungsverträge, zu viert zugleich): `GET /api/checklists?property_id=1` nicht angekommen, zweiter Lauf 1435 von 1435.
- **`klicktest_bericht_schritte`** -- 04.11.2026, Lauf vor dem Commit von 1.9.192 (Arbeitskopie auf b596ab4 mit 1.9.192, Klicktests zu viert neben fünf Gegenproben-Läufen in eigenen Arbeitskopien): „„Nicht OK“: Befund direkt unter dem Punkt, „Noch offen“ nennt ihn“ [True, False] statt [True, True]; im Netzprotokoll `GET /api/service-reports/1/noch-offen` offen, „Antwort-Kopf: nein“. Ursache: die Prüfung las „Noch offen“, sobald das Formular des Befunds dastand -- die Liste kommt erst mit der Antwort; die übrigen Prüfungen der Datei warten vorher auf Ruhe, diese nicht. Auf demselben Stand 3 von 3 grün. Nachgestellt mit einer um 1,5 s verzögerten Antwort: die alte Fassung rot in genau dieser Prüfung, die neue grün. Stand: behoben in 1.9.196 (`tab.warte_auf_ruhe()` vor der Prüfung).
- **`test_v399_teil_updates_geld.py::test_postgresql_eingangsrechnung_speichern_und_loeschen_ohne_deadlock`** -- 05.11.2026, zweiter voller Lauf vor dem Commit von 1.9.224 (Arbeitskopie auf 37a5866 mit 1.9.224, gw7): das Speichern endete mit `ObjectDeletedError`, das Löschen mit `{'deleted': True}`; allein dreimal grün, im nächsten vollen Lauf grün. Ursache aus dem Code (nicht nachgestellt): `app/incoming_invoices.py::update_invoice()` committet und liest die Rechnung danach für die Antwort neu (`_load(db, invoice.id)`, nach dem Commit abgelaufen) -- das Löschen, das an der Sperre der Rechnung wartete, bekommt sie mit dem Commit und kann vor diesem Neulesen löschen; unter Last gewinnt es. Kein Deadlock und kein Datenverlust (beides prüft der Test); im Betrieb hieße das: ein Speichern gleichzeitig mit dem Löschen derselben Eingangsrechnung antwortet mit 500 statt mit dem gespeicherten Stand. Dazu wartet der Test eine feste Zeit (1,5 s) statt, bis das Löschen nachweislich an der Sperre wartet (`_wartet_auf_sperre()` wie in `test_v375`). Stand: offen, ohne Zusammenhang mit Lohn L1b (eingetragen mit 1.9.229). **Behoben mit 1.9.232** (Stufe 6, R3a, Punkt 0c): die Antwort entsteht vor dem
  Commit unter der Sperre; der Test wartet, bis das Löschen nachweislich an der Sperre wartet, und erzwingt die alte Reihenfolge, falls jemand wieder
  nach dem Commit liest (dann immer rot statt manchmal) -- `docs/archiv/modul-buchhaltung.md`, „Umsetzung 1.9.232“.
- **`klicktest_abnahme_aus_protokoll`** -- 07.11.2026, Endlauf von Stufe 6, R4b auf 83594fe (1.9.258, frische Arbeitskopie, zu viert): die vier Stylesheets
  der Seite (`ds.css`, `ds-basis.css`, `ds-alte-namen.css`, `ds-gesperrt.css`) kamen laut Verbindungsprotokoll nie beim Server an, alle 13 Prüfungen sonst wie
  erwartet; `klicktest_alle.py` wiederholte ihn einmal, zweiter Lauf 13 von 13. Bekannte Art „Anfrage nie angekommen“ (wie `klicktest_rahmen` am
  03.11.2026); die Runde änderte an der Seite und an `/static/` nichts.
- **`test_v596_reihenfolge.py::test_parallel_je_arbeitsprozess_eine_datei`** -- 10.11.2026, zweimal im vollen Lauf der Hauptarbeitskopie vor dem
  Festhalten (Geräte-Runde, Stand von 1.9.296 und von 1.9.298; die Läufe in den Arbeitskopien der Commits blieben grün): das innere pytest des Tests
  brach beim Sammeln ab -- `FileNotFoundError` beim `lstat` auf `%TEMP%\erp-vorprobe-…`, danach „Different tests were collected between gw1 and gw0“.
  Ursache: die Probedateien liegen in `tmp_path` unter `%TEMP%`, das Sammeln des inneren Laufs (Pfade außerhalb von `--rootdir`) listet dabei auch
  `%TEMP%` selbst auf; `test_v630_vorprobe_time4` (`scripts/vorprobe_time4.py`, `tempfile.mkdtemp(prefix="erp-vorprobe-")`) löschte seinen Ordner
  zwischen Auflisten und `lstat`. Allein auf demselben Stand grün (4 von 4). Stand: behoben mit 1.9.300 (Nachrunde der Geräte-Runde, Punkt 0).
  Genauer als vermutet: pytest 9 sammelt eine Datei außerhalb von `--confcutdir` (Vorgabe: der Ordner der `pytest.ini`) über jeden Ordner ihres Wegs, der
  nicht über dem Projekt liegt -- hier ab `C:\Users`, über `AppData\Local\Temp` (dort jeder Eintrag einzeln geprüft) bis `tmp_path`; `--collect-only`
  zeigte den Baum ab `<Dir Users>`. Behoben über `--confcutdir` auf `tmp_path` im inneren Lauf (`tests/test_v596_reihenfolge.py::_lauf()`): der Baum beginnt
  beim Ordner der Probedateien. Neu `test_sammelt_nur_im_eigenen_ordner` (der Baum hat genau einen Ordner, `tmp_path`); Gegenprobe ohne `--confcutdir`: rot.
  Die übrigen Tests mit innerem pytest (`test_v413`, `test_v416`) sammeln Dateien im Projekt und sind davon nicht betroffen.
- **`klicktest_checkliste_unterschrift`** -- 12.11.2026, Endlauf von Lohn L2c-3 auf ed2472b (1.9.337, frische Arbeitskopie, zu viert): 16 von 26 -- nach der
  zweiten Unterschrift der Monteurin (nach „Nein“ bei „Freigegeben“) erschien die Karte „Unterschrieben“ nicht binnen 10 s, alle weiteren Prüfungen folgten
  daraus. Die Rückfrage vor der ersten Unterschrift war gestellt und bestätigt (`window.__confirms`), das Netzprotokoll des Browsers hatte keine offene
  Anfrage, und im Verbindungsprotokoll von uvicorn kam zwischen dem `PUT …/answers/1` (200) und dem Wechsel zum Büro nichts an -- die Seite hat die
  Unterschrift nicht gesendet (kein „Anfrage nie angekommen“). Auf demselben Stand dreimal einzeln 26 von 26; in den beiden vollen Läufen davor (1.9.336,
  1.9.337) grün. Die Runde änderte an Checkliste, `_speichern.html`, `_unterschrift.html` und dem Klicktest nichts. Ursache offen -- Verdacht: unter
  Last zeichnet die Checkliste nach dem Speichern von „Nein“ neu, während `_unterschreiben()` schon klickt (das Muster von 1.9.55/1.9.64); nicht nachgestellt.
  Stand: offen.
- **`test_v369_protokoll_versand.py::test_postgresql_send_waits_for_a_running_discard_and_sends_nothing`** -- 17.11.2026, voller Lauf vor dem Commit
  von 1.9.344 (Hauptarbeitskopie, 16 Prozesse): der Versand wartete nicht auf das Verwerfen, sondern versandte (`newly_sent=True` nach 1,6 s statt
  „überholt“). Ursache: `_run` aus `tests/test_v365_abnahme_aus_protokoll.py` (auch von v369 benutzt) gibt die erste Aktion nach einer festen Sekunde
  frei (`time.sleep(1.0)`), nicht erst, wenn die zweite nachweislich an der Sperre wartet -- unter Last war die zweite noch nicht so weit, las nach dem
  Commit den neuen Stand und versandte die gültige Fassung 1. Dasselbe Muster, das 1.9.8 in `tests/test_v375_rechnungen_sperren.py::_run()` über
  `_wartet_auf_sperre()` behob; die Kopien in v363 und v365 haben es noch. Einzeln auf demselben Stand dreimal grün; die Runde änderte an Checklisten,
  Versand und Abnahme nichts. Stand: behoben mit 1.9.348 (Abschnitt „Umsetzung 1.9.348“ am Ende) -- beide Kopien warten jetzt an der Sperre.
- **`klicktest_maengel_monteur`** -- 17.11.2026, Klicktests vor dem Commit von 1.9.355 (Hauptarbeitskopie, zu viert): 21 von 27 -- beim Wechsel der
  Büro-Ansicht auf die Akte (`/orders/1#abnahme` -> `/projects/1?auftrag=1`) kam `GET /api/project-participant-roles` laut Verbindungsprotokoll nie beim
  Server an, die Mängelliste blieb bei „Lädt“; die übrigen fünf Abweichungen folgten daraus (Elemente fehlten, Freigabe zurücknehmen 409). Bekannte Art
  „Anfrage nie angekommen“; `klicktest_alle.py` wiederholte ihn nicht, weil das Netzprotokoll auch die beim Seitenwechsel offen gebliebenen (schon
  beantworteten) Anfragen der Monteurin meldete und die Folgeabweichungen kein eigenes Netzprotokoll haben (`nur_nicht_angekommen()` verlangt beides
  nicht). Einzeln auf demselben Stand 27 von 27; die Runde änderte an Akte, Mängeln und Beteiligten nur die Reihenfolge bei Gleichstand. Stand: Wackler.
- **`klicktest_protokoll_maengel`, `klicktest_ueberzahlung`, `klicktest_vertragsgrundlage`, `klicktest_abgleich_sperre`** -- 17.11.2026, Endlauf von
  Runde V2c auf 9db0660 (1.9.359, frische Arbeitskopie, zu viert): alle vier, die gerade zugleich liefen, endeten nach rund 16 s mit
  `FileNotFoundError` beim Speichern ihres ersten Bildes -- der Ordner `shots` ihres Arbeitsordners fehlte. Angelegt wird er beim Start
  (`cdp_klicktest._ablauf()`), gelöscht nirgends im Projekt (kein rmtree/unlink unter `scripts/`). Zwischen 22:21:53 und 22:22:03 verschwanden
  leere Unterordner (`shots`, Teile von `chrome-profile`) auch in den Ordnern zweier Klicktests, die Minuten vorher fertig waren
  (`klicktest_daten_im_html`, `klicktest_verbindungsprotokoll`, ohne Bilder, grün) -- ein Vorgang außerhalb des Projekts, der leere Ordner unter
  `%TEMP%` aufräumt. Auf demselben Stand die vier 4 von 4, danach alle Klicktests noch einmal (siehe Bericht). Stand: Umgebung, kein Fund im Code;
  fällt es wieder auf, legt `cdp_klicktest` den Ordner vor jedem Bild an.
- Älter, mit eigenem Abschnitt: `test_v419_verbindungen_unter_last::test_viele_gleichzeitige_seiten_und_abfragen` (31.10.2026, 2 von 23 vollen Läufen, 503 nach rund 8 s) -- offen, siehe „Offen: test_v419 …“ oben. Erneut 27.11.2026, zweiter voller Lauf vor dem Commit von 1.11.36 (Arbeitskopie auf 00f6f82 mit 1.11.36): 34 Anfragen 503 nach rund 3,5 s -- während dieses Laufs liefen in der Hauptkopie zugleich 407 Tests mit 6 Prozessen (meine Last); allein auf demselben Stand 4 von 4, der dritte volle Lauf ohne Parallellast grün. Lehre: neben einem vollen Lauf nichts anderes gegen die Spielwiese.
- **`klicktest_plantafel_konflikte`** -- 21.11.2026, Klicktests vor dem Commit von 1.10.18 (Hauptarbeitskopie, alle zu viert): 47 von 58 -- nach „Abbrechen:
  zurück im Dialog“ wurde das zweite `saveNew()` („Trotzdem planen“) in 15 s nicht fertig, ohne offene Anfrage im Netzprotokoll; die übrigen zehn Abweichungen
  folgten daraus (die Tafel blieb einen Einsatz zurück). Einzeln auf demselben Stand 58 von 58; die Version änderte an Plantafel und Planung nichts (Suche,
  Akte, Objekt, Angebot, Anfragen). Stand: Wackler.
- **`test_v800_portal_funktionen.py::test_pg_code_anfordern_auftrag_und_notify_beim_commit`** -- 24.11.2026, zweiter voller Lauf vor dem Commit von 1.11.17
  (Arbeitskopie, gw5): `[m.channel for m in meldungen] == ['portal_post']` bekam drei Weckrufe. Ursache: NOTIFY gilt für die ganze Datenbank, nicht je Schema;
  `test_v802_portal_sitzung.py` und `test_v805_portal_postbote.py` fordern in ihren eigenen Wegwerf-Schemas derselben Spielwiese zugleich Codes an, und
  `notifies(stop_after=1)` liefert alles, was in einem Schub ankommt. Grün im ersten Lauf (vor der Anpassung von `test_v393`) und im dritten Lauf (derselbe
  Stand wie im zweiten). Behoben in 1.11.18 (Abschnitt unten). Stand: behoben.
- **`test_v352_vertrag_gewaehrleistung.py::test_postgresql_duration_waits_for_a_running_freeze`** -- 25.11.2026, voller Lauf vor dem Commit von 1.11.20
  (Arbeitskopie auf f574f51 mit 1.11.20, gw2): `IllegalStateChangeError: Method 'close()' can't be called here; method 'commit()' is already in progress`,
  im Thread daneben `InvalidRequestError … is not persistent` beim `refresh()` in `freeze_contract()`. Ursache: der Test schließt die haltende Sitzung nach
  einer festen Pause (`time.sleep(0.2)`, dann `holder.close()`), ohne auf ihren Thread zu warten -- unter Last steckt das Festschreiben dort noch in Commit
  und refresh, wenn der Hauptthread schließt. Dasselbe Muster im Nachbartest `test_postgresql_freeze_waits_for_a_running_duration_change`; dazu prüfen
  beide die Dauer gegen eine feste Schranke (`seconds >= 0.9`, über `_waits_for()` aus `tests/test_v349_abnahme_und_gewaehrleistung.py`, das nach einer
  festen Sekunde freigibt) -- beides gegen „Gleichzeitigkeit in Tests“ in CLAUDE.md. Einzeln auf demselben Stand dreimal 17 von 17. Die Reihenfolge von gw2
  ist verloren (die Einzelläufe in derselben Arbeitskopie überschrieben `.pytest_cache/reihenfolge`). 1.11.20 ändert nur `nginx-kunde.conf` und Doku.
  Stand: Ursache geklärt, nicht behoben (1.11.20 sollte nur nginx ändern) -- Vorschlag: den Thread der haltenden Sitzung abwarten (`join`) statt der
  Pause, freigeben erst, wenn die zweite Aktion nachweislich an der Sperre wartet (wie 1.9.348), keine Dauer gegen eine feste Schranke. **Behoben mit
  1.11.25** an der gemeinsamen Hilfe `_waits_for()` für alle neun Tests in v349, v351, v352, v354, v356 (Abschnitt „Umsetzung 1.11.25“ unten).
- **`klicktest_kennzeichen_entziehen`** -- 25.11.2026, Endlauf von 1.11.21 auf b96a7b8 (frische Arbeitskopie, zu viert): 2 von 8, `GET /api/resources` kam
  laut Verbindungsprotokoll nie beim Server an; `klicktest_alle.py` wiederholte ihn einmal, zweiter Lauf 8 von 8. Bekannte Art „Anfrage nie angekommen“ (wie
  `klicktest_rahmen`); 1.11.21 änderte nur `scripts/portal_rechte.py`, nichts an Kennzeichen, Geräten oder Plantafel. Stand: abgefangen durch die Wiederholung,
  Ursache im Browser offen. Befund mit 1.11.25: der Server nahm die Verbindung an (`HTTP connection made` im
  Verbindungsprotokoll, im selben Augenblick wie der Start der Anfrage im Browser), auf ihr kam aber nie eine Anfrage an -- sie blieb still, bis der Test
  endete (46 s). Dasselbe bei `klicktest_nach_dem_versand_pruefen` (unten). Abschnitt „Stille Verbindungen (1.11.25)“.
- **`klicktest_nach_dem_versand_pruefen`** -- 25.11.2026, Endlauf von 1.11.22 auf 5e5b6d7 (frische Arbeitskopie, zu viert): alle 14 Prüfungen wie
  erwartet, aber `/zeiten` nicht bereit -- `GET /static/ds/ds-gesperrt.css` kam laut Verbindungsprotokoll nie beim Server an („gesendet: ja, Antwort-Kopf:
  nein“, 35 s offen); `klicktest_alle.py` wiederholte ihn einmal, zweiter Lauf 14 von 14. Im Verbindungsprotokoll: die vier Stylesheets der Seite auf vier
  Verbindungen, drei bedient, die vierte angenommen, aber ohne Anfrage, still bis zum Verlassen der Seite (30 s). 1.11.22 änderte nur die Einheit des
  Portals. Stand: abgefangen durch die Wiederholung, Ursache offen (Abschnitt „Stille Verbindungen (1.11.25)“).
- **`test_v413_testlauf_parallel.py::test_pg_ein_testlauf_raeumt_zu_beginn_auf`** -- 25.11.2026, voller Lauf vor dem Commit von 1.11.26 (Arbeitskopie
  auf 542f2d6 mit 1.11.26): `psycopg.errors.ConnectionTimeout` -- die Verbindung `pgtest-aufraeumen` zur Spielwiese kam nicht in 5 s zustande. Einzeln
  auf demselben Stand dreimal grün; 1.11.26 berührt weder Testlauf noch PostgreSQL. Die Systemkataloge der Spielwiese waren nach acht vollen Läufen an
  diesem Tag aufgebläht (Datenbank 185 MB, `pg_attribute` 45 MB); nach `VACUUM FULL` 77 MB, der Endlauf danach grün. Die Reihenfolge ist verloren (die
  Arbeitskopie war schon entfernt). **Ich habe 1.11.26 trotz dieses roten Tests committet** (der Befehl zeigte das Ergebnis nur an) -- gegen Regel 15;
  seitdem hängt der Commit am geprüften Ergebnis. Stand: Last der Spielwiese, kein Fund im Code; nach vielen vollen Läufen eines Tages die Kataloge
  aufräumen.
- **`klicktest_rechnungen_sperren`** -- 25.11.2026, Endlauf von 1.11.27 auf 8c3c0b8 (frische Arbeitskopie, zu viert, Python 3.14.10): alle 23 Prüfungen
  wie erwartet, aber „Anfrage nicht angekommen: GET /api/projects/1/akte?auftrag=1“; `klicktest_alle.py` wiederholte ihn einmal, zweiter Lauf 23 von 23.
  Im Verbindungsprotokoll wieder eine stille Verbindung (angenommen, keine Anfrage, 29,6 s) -- die dritte nach 1.11.21 und 1.11.22, die erste unter Python
  3.14; drei der letzten vier Endläufe hatten genau eine (b96a7b8, 5e5b6d7, 8c3c0b8; 0ddaa83 keine). 1.11.27 änderte nur die Python-Version. Stand:
  abgefangen durch die Wiederholung, Ursache offen (Abschnitt „Stille Verbindungen (1.11.25)“).
- **29 Klicktests „Befüllen fehlgeschlagen“** -- 27.11.2026, Endlauf von 1.11.46 auf 6662aea4 (frische Arbeitskopie, zu viert): `sqlite3.OperationalError:
  disk I/O error` bei `CREATE INDEX …` in `create_all()`, vor der ersten Prüfung; Wiederholung auf demselben Stand zu viert 27 der 29 grün, 5 wieder rot (davon 3,
  die im ersten Lauf grün waren), diese 5 nacheinander grün. Ursache gefunden mit dem Protokoll von SQLite (`SQLITE_CONFIG_LOG`): `winDelete(…\erp.db-journal)`
  mit Windows-Fehler 32 -- der Virenscanner hielt das eben geschlossene Journal offen. Am Nachmittag traf es auch die Suite (alembic-Kette in `test_v800`) und die
  Datei der Reihenfolge („Permission denied“, INTERNALERROR). Stand: behoben mit 1.11.47 (Abschnitt „Journal von SQLite im Speicher (1.11.47)“).
- **`klicktest_kontakt_vermerken`** -- 27.11.2026, erster Endlauf von 1.11.47 auf dc8dfadb (frische Arbeitskopie, zu zweit): hing 15 min bis zum Zeitlimit von
  `klicktest_alle.py`, noch vor der ersten Prüfung. Der Server hatte jede Anfrage beantwortet (Verbindungsprotokoll), Chrome antwortete auf einen Befehl des
  Werkzeugs nicht mehr; kein Absturzbericht. 1.11.47 berührt die Seite nicht; der zweite Endlauf auf demselben Stand war in einem Durchgang grün (168 von 168).
  Stand: Ursache in Chrome offen; seit 1.11.48 endet ein solcher Lauf nach 60 s mit „Chrome antwortet nicht“ statt nach 15 min (Abschnitt „Grenze je Befehl
  an Chrome (1.11.48)“).
- **`klicktest_mahnen_endrechnung`** -- 28.11.2026, Endlauf von 1.11.48 auf 8c99ad2c (frische Arbeitskopie, zu zweit): „Anfrage nicht angekommen: GET
  /api/reminder-levels“, im Verbindungsprotokoll eine stille Verbindung (angenommen, keine Anfrage, nach 29,8 s geschlossen); `klicktest_alle.py` wiederholte
  ihn einmal, zweiter Lauf 18 von 18. Stand: abgefangen durch die Wiederholung, Ursache offen (Abschnitt „Stille Verbindungen (1.11.25)“).
- **`klicktest_fremde_seite`** -- 28.11.2026, Endlauf von 1.11.53 auf 3f9dbe17 (zu zweit, in der Gruppe ALLEIN): „Rahmen nicht angezeigt: []“ (erwartet eine
  Fehlerseite im Rahmen). Kein Wackler: danach dreimal einzeln auf 3f9dbe17 und einmal auf 8c99ad2c -- dort im Endlauf um 10:48 grün -- jedes Mal rot;
  Chrome 158.0.8127.38 seit 24.11. unverändert (Dateiversion). Der Schutz griff: das Dokument des Rahmens endete mit `net::ERR_BLOCKED_BY_RESPONSE`, das
  Bild zeigte den abgewiesenen Rahmen; nur `Page.getFrameTree` listete ihn nicht mehr. Ursache in Chrome offen. Stand: behoben mit 1.11.54 (Abschnitt
  „Klicktest fremde Seite am Netzprotokoll (1.11.54)“).
- **`klicktest_plantafel_auftraege`** -- 28.11.2026, Endlauf von 1.11.54 auf c0c77f00 (frische Arbeitskopie, zu zweit): „Anfrage nicht angekommen: GET
  /api/planning“, im Verbindungsprotokoll eine stille Verbindung (angenommen, keine Anfrage, nach 44,7 s geschlossen); `klicktest_alle.py` wiederholte ihn
  einmal, zweiter Lauf 71 von 71. Stand: abgefangen durch die Wiederholung, Ursache offen (Abschnitt „Stille Verbindungen (1.11.25)“).
- **`klicktest_monteurin_regeln`** -- 01.12.2026, Endlauf von 1.11.63 auf 15cadb86 (frische Arbeitskopie, zu zweit): „Anfrage nicht angekommen: GET
  /api/service-reports/1/zeiten“ (seit 30,2 s gesendet, kein Antwort-Kopf; im Verbindungsprotokoll keine passende Anfrage), danach „Seite nicht bereit“ und
  zwei Folgeprüfungen rot (29 von 31); `klicktest_alle.py` wiederholte ihn einmal, zweiter Lauf 31 von 31. Die Seite (Einsatzbericht) berührt N-2 nicht.
  Stand: abgefangen durch die Wiederholung, Ursache offen (Abschnitt „Stille Verbindungen (1.11.25)“).
- **`klicktest_schlechtwetter`** -- 09.12.2026, Endlauf von 1.11.83 auf 63b518d4 (frische Arbeitskopie, zu zweit): „Fin: Uwe am 09.12. mit Stunden
  (Sollzeit minus gebucht), am 10.12. die volle Sollzeit“ [False, True] statt [True, True] (29 von 30). Kein Wackler: rot an genau diesem Kalendertag.
  Die Prüfung wählte die Zeile über „09.12.2026“ irgendwo im Text; „beantragt von … am“ nennt das Datum der echten Uhr (die stehende Uhr der Instanz gilt
  für diesen Zeitpunkt nicht), und am 09.12.2026 trug auch die Zeile vom 10.12. dieses Datum. Stand: behoben mit 1.11.83 (Nachtrag), Abschnitt
  „klicktest_schlechtwetter am 09.12.2026 (1.11.83, Nachtrag vom 09.12.2026)“.
- **`klicktest_bericht_schritte`** -- 10.12.2026, Endlauf von 1.11.90 auf 5fb993d9 (frische Arbeitskopie, zu zweit): „Anfrage nicht angekommen: POST
  /api/service-reports/1/inspection-items/sync“, danach „Seite nicht bereit“ und eine rote Prüfung („Büro: Pfad ab Projekte bis Einsatzberichte“, 51 von 52);
  im Verbindungsprotokoll eine stille Verbindung (angenommen 5 ms nach dem Senden, keine Anfrage, nach 46,1 s geschlossen); `klicktest_alle.py` wiederholte
  ihn einmal, zweiter Lauf 52 von 52. 1.11.90 ändert im Baustein nur das Hochladen und die Antwort 413 -- dieser POST trägt JSON. Stand: abgefangen durch
  die Wiederholung, Ursache offen (Abschnitt „Stille Verbindungen (1.11.25)“).
- **`klicktest_benutzer_deaktivieren`** -- 10.12.2026, Endlauf von 1.11.96 auf 95462837 (frische Arbeitskopie, zu zweit): „Anfrage nicht angekommen: GET
  /api/users“ (seit 30,2 s gesendet, kein Antwort-Kopf), danach „Seite nicht bereit“ und die Prüfungen dahinter rot (7 von 12); im Verbindungsprotokoll eine
  stille Verbindung (angenommen 2 ms nach dem Senden, keine Anfrage, erst beim Seitenwechsel nach 80,8 s geschlossen); `klicktest_alle.py` wiederholte ihn
  einmal, zweiter Lauf 12 von 12. 1.11.96 ändert nur nginx-erp.conf -- die Klicktests sprechen ohne nginx mit dem ERP. Stand: abgefangen durch die
  Wiederholung, Ursache offen (Abschnitt „Stille Verbindungen (1.11.25)“).

## Umsetzung 1.11.25: `_waits_for()` wartet an der Sperre und auf beide Fäden

`tests/test_v349_abnahme_und_gewaehrleistung.py::_waits_for()` (benutzt von neun Tests in v349, v351, v352, v354, v356) gab die erste Aktion nach einer
festen Sekunde frei; die Tests schlossen danach die Sitzung der ersten Aktion nach einer festen Pause (0,2 bzw. 0,3 s) und prüften „zweite Aktion ≥ 0,9 s“.
Unter Last schloss der Test die Sitzung mitten in ihrem Commit (Wackler test_v352, 25.11.2026: `IllegalStateChangeError`). Jetzt wie
`tests/test_v365_abnahme_aus_protokoll.py::_run()` seit 1.9.348:

- freigegeben wird erst, wenn eine Verbindung des Tests nachweislich an einer Sperre wartet -- `pg_blocking_pids()` über alle Verbindungen mit dem Schema
  als `application_name` (jede pg-Fixture der fünf Dateien setzt ihn), Sicherheitsnetz `_bis()` (120 s, keine erwartete Dauer);
- `first_holds_lock()` gibt den Faden der ersten Aktion zurück, `_waits_for()` wartet auf beide Fäden (`join`), bevor ein Test die Sitzung schließt oder
  ein Ergebnis der ersten Aktion liest;
- dass die zweite Aktion gewartet hat, prüft `_waits_for()` selbst; „≥ 0,9 s“ und die festen Pausen in den Tests entfallen.

Gegenproben: `gegenproben-portal.md`, „1.11.25“ (die Version gehört zu den Nacharbeiten von P1f).

## Stille Verbindungen (1.11.25)

Beide Wiederholungen von 1.11.21 und 1.11.22 (`klicktest_kennzeichen_entziehen`, `klicktest_nach_dem_versand_pruefen`) zeigen im Verbindungsprotokoll
dasselbe: der Browser startet eine Anfrage auf einer neuen Verbindung (laut Netzprotokoll „gesendet: ja“), der Server nimmt die Verbindung im selben
Augenblick an (`HTTP connection made`), auf ihr beginnt aber nie eine ASGI-Aufgabe -- sie bleibt still, bis der Test die Seite verlässt oder endet. Jede
andere Verbindung derselben Seite wird bedient. Prüfen lässt sich das in `verbindungen.log` des Klicktests: je Adresse `HTTP connection made` ohne
`Started scope` auf derselben Adresse.

- Vermutung, nicht belegt: die Ereignisschleife von uvicorn unter Windows (Proactor) -- auf dem Server läuft uvloop. Nachgestellt habe ich es nicht: über
  10 000 neue Verbindungen gleichzeitig gegen uvicorn mit der Proactor-Schleife (32 Fäden, GET sofort oder bis 50 ms nach dem Verbinden), keine blieb still.
- Keine Änderung am Werkzeug: die Meldung „nicht angekommen“ vergleichen ein Klicktest und zwei Tests wörtlich, und die Wiederholung (seit 1.9.19) fängt
  den Fall ab. Kommt er gehäuft, ist der nächste Schritt ein Vergleich über mehrere Endläufe mit der Selector-Schleife für die Instanz.

## Engines der Tests schließen sich selbst (1.9.195, L1a Stufe 3, Punkt 4)

Vorgabe Tobias (04.11.2026): die Testaufbauten schließen ihre Engine am Ende selbst (`engine.dispose()`), statt sie der Speicherbereinigung zu überlassen; die rund 79 Fehler beim Abräumen je vollem Lauf (1.9.183) gehen auf 0, Zahl vorher und nachher im Bericht.

**Messung.** Ein Plugin außerhalb des Repos (`-p abraeumen_zaehlen`, im Scratchpad der Runde) schreibt je Arbeitsprozess jede Zeile, die ein Pool von SQLAlchemy ab ERROR protokolliert, mit Test, Thread und Art der Ausnahme; eine zweite Fassung (`abraeumen_herkunft`) merkt sich je Verbindung beim Anlegen (Ereignis `connect` am Pool) Test, Thread und die Rahmen unter `tests/`, und nennt sie beim Fehler. Je abgeräumter Verbindung zwei Zeilen: „Exception during reset or similar“ (das Zurücksetzen scheitert) und „Exception terminating connection“ (das Schließen danach), beide `ProgrammingError` („SQLite objects created in a thread can only be used in that same thread“). Dazu kommt in jedem Lauf eine nachgestellte Zeile aus `test_v564::test_abraeumen_mitten_im_zaehlen_verfaelscht_nichts` (`RuntimeError`, absichtlich protokolliert, kein Abräumen) -- sie bleibt und ist unten nicht mitgezählt.

| Stand | Lauf | Zeilen (ProgrammingError) | abgeräumte Verbindungen |
|---|---|---|---|
| 71d7f52 (1.9.183, Versuch) | voller Lauf | 79 | -- |
| b596ab4 (1.9.191) | voller Lauf 1 | 196 | 98 |
| b596ab4 (1.9.191) | voller Lauf 2 (Herkunft) | 146 | 73 |
| 1.9.195, erste Fassung (nur dispose()) | voller Lauf | 0 | 0 |
| 1.9.195 | voller Lauf | 0 | 0 |

Herkunft im Lauf 2 (angelegt je im Hauptthread, abgeräumt im Thread eines späteren TestClient): `test_v153_mahnwesen.py::db_session` 34, `test_v133_invoices.py::db_session` 23, `test_v289` 3, `test_v083`, `test_v069`, `test_v285`, `test_v286` je 2, `test_v051`, `test_v105`, `test_v294`, `test_v325::_pre_migration_engine`, `test_v382::_db` je 1 -- Hilfsfunktionen, die `sessionmaker(bind=engine)()` zurückgeben; die Sitzung wird nie geschlossen, ihre Verbindung bleibt ausgeliehen, bis die Speicherbereinigung sie findet. Welche es trifft, hängt daran, wann sie läuft -- deshalb schwankt die Zahl von Lauf zu Lauf (79, 196, 146).

**Umsetzung.** `tests/aufraeumen.py`: `wegwerf_engine(*args, **kwargs)` = `create_engine()` und merken; `marke()`, `schliessen(ab)` (jede ab der Marke gemerkte Engine, die jüngste zuerst: erst jede noch offene Sitzung auf ihr schließen -- aus derselben Liste lebender Sitzungen, die `close_all_sessions()` nimmt --, dann `dispose()`). `tests/conftest.py`: drei autouse-Fixtures `_engines_des_laufs` (session), `_engines_des_moduls` (module), `_engines_des_tests` (function) -- je Marke beim Anlaufen, `schliessen()` beim Ablaufen; autouse-Fixtures eines Umfangs laufen vor dessen übrigen Fixtures an und als letzte ab, so schließt das Ende eines Tests nur, was in ihm entstand, und eine Engine einer Fixture des Moduls lebt bis zum Ende des Moduls. `dispose()` schließt bei `SingletonThreadPool` auch eine noch ausgeliehene Verbindung (im Thread, in dem sie entstand); räumt die Speicherbereinigung die Sitzung später ab, findet sie keine Verbindung mehr. Umgestellt mechanisch über den AST (Skript im Scratchpad): jede `create_engine()`, deren innerste Funktion kein `.dispose()` enthält, heißt jetzt `wegwerf_engine()` -- 145 Aufrufe in 123 Dateien, Import ergänzt, `create_engine` aus dem Import genommen, wo nicht mehr gebraucht; die Fixtures `db_session` und `threaded_db_session` von Hand. Funktionen mit eigenem `dispose()` (rund 90) bleiben.

**Fund im ersten Lauf.** Die erste Fassung schloss nur die Engine. Im vollen Lauf danach waren 4 Tests rot und 41 mit Fehler beim Aufbau, alle gegen PostgreSQL: `tests/befund_vor_echtbetrieb.py::pg_sitzung()` ruft am Ende `close_all_sessions()` -- das schließt jede lebende Sitzung des Prozesses, auch die nie geschlossenen eines früheren Tests, deren Verbindung die erste Fassung schon geschlossen hatte; deren Zurückrollen warf „Cannot operate on a closed database“ (45-mal). Seitdem schließt `schliessen()` die Sitzungen vor der Engine; die betroffenen Dateien danach 147 von 147 grün, Abräumfehler in diesem ersten Lauf trotzdem schon 0.

**Festlegungen 1.9.195 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. Eine Engine unter `tests/` schließt entweder die Funktion, die sie anlegt (`dispose()` in derselben Funktion), oder sie entsteht über `wegwerf_engine()` und wird am Ende des Umfangs geschlossen, in dem sie entstand (Test, Modul, Lauf). Keine Engine auf Modulebene.
2. Umgestellt wird nur der Name des Aufrufs, nicht die Aufbauten selbst (keine Fixtures statt der Hilfsfunktionen, keine geänderten Aufrufer) -- so bleibt jeder bestehende Test, wie er ist.
3. Gezählt werden die Fehler mit dem Plugin außerhalb des Repos; ein Wächter im Lauf (Lauf scheitert bei einem Fehler beim Abräumen) ist nicht gebaut -- `test_v603` prüft die Regel am Code, und eine Engine, die sich daran hält, kann nicht mehr liegen bleiben.

**Tests und Prüfung.** Neu `tests/test_v603_engines_aufraeumen.py` (5 Tests): jede `create_engine()` unter `tests/` mit `dispose()` in derselben Funktion, sonst `wegwerf_engine()` (mindestens 140 bzw. 80 Fundstellen, damit der Wächter nicht ins Leere läuft); `schliessen()` schließt ab der Marke, was davor gemerkt wurde, bleibt offen; eine Sitzung mit offener Transaktion, die erst eine Speicherbereinigung in einem anderen Thread abräumt, hinterlässt nach `schliessen()` keinen Fehler im Protokoll; eine liegen gebliebene Sitzung ist danach geschlossen, `close_all_sessions()` wirft nicht; die drei Fixtures laufen. Gegenproben: `schliessen()` ohne `dispose()` -> 1 rot; ohne das Schließen der Sitzungen -> 1 rot (dazu ein Test gegen PostgreSQL mit dem Fehler aus dem ersten Lauf); beides weg -> 3 rot (auch die Sitzung, die im fremden Thread abgeräumt wird, protokolliert dann genau die beiden Zeilen); `_engines_des_tests` nicht autouse -> 1 rot; `db_session()` in `test_v133` wieder mit `create_engine()` -> 1 rot (der Wächter nennt Datei und Zeile).

Angepasste Erwartungen (Regel 28), altes Soll -> neues Soll: `test_v384_pg_nicht_public::test_every_pg_engine_in_tests_has_its_own_schema_or_only_administers`, nur der Aufbau -- der Wächter erkennt eine Engine auf PostgreSQL jetzt an `create_engine()` und `wegwerf_engine()` (sonst sähe er die umgestellten nicht mehr); das Soll (eigenes Schema oder nur Verwaltung, mindestens 20 gesehen) bleibt.

## Klicktests lesen erst nach der Antwort (1.9.207, L1a Stufe 4, Punkt 6)

Vorgabe Tobias (04.11.2026): die Klicktests durchsehen auf Prüfungen, die einen vom Server gefüllten Wert lesen, ohne auf die Antwort zu warten -- dasselbe Muster wie bei `klicktest_bericht_schritte` (1.9.196) und `klicktest_rahmen`; gefundene Stellen auf `warte_auf_ruhe()` umstellen, die Zahl in den Bericht.

**Suche von Hand zu breit.** Ein Durchgang über den Quelltext (AST, Skript im Scratchpad: Lesen nach einem Klick, einem Ereignis oder einer Eingabe ohne `warte_auf_ruhe()`/`warte_auf_neu_geladene_liste()`/`oeffnen()` dazwischen) fand 1031 Kandidaten in 94 Dateien -- die meisten lesen, was die Seite ohne Server zeichnet (ein Dialog geht auf), oder warten über `tab.warten()` genau auf den gelesenen Wert. Von Hand nicht sinnvoll zu sichten.

**Gemessen statt geraten.** Eine Hülle außerhalb des Repos (`sitecustomize.py` über `PYTHONPATH`, nur in Prozessen, die `cdp_klicktest` laden) verzögert im Browser jede Antwort an die Seite (innerste Hülle um `fetch`, Zähler und Rückhalt sehen das späte Ende) und schreibt jedes `tab.js()` aus einer `klicktest_*.py` mit, das läuft, während eine Anfrage der Seite unterwegs ist (Datei, Zeile, Ausdruck, offene Adressen). Liest eine Prüfung einen Wert, bevor seine Antwort da ist, wird sie unter der Verzögerung rot. Zwei volle Läufe auf 5535a94:

| Lauf | Verzögerung | Ergebnis | Lesungen während einer offenen Anfrage |
|---|---|---|---|
| A | jede Antwort 600 ms, zu 4 zugleich | 111 von 116 | 1206 an 1019 Stellen in 94 Dateien |
| B | jede Antwort zufällig 0–1,5 s (auch die Reihenfolge paralleler Antworten), zu 2 zugleich | 109 von 116 | 1406 an 1196 Stellen in 98 Dateien |

Dass eine Stelle während einer offenen Anfrage liest, heißt noch nichts (meist hängt der gelesene Wert an einer anderen Antwort); rot unter der Verzögerung heißt: sie hängt an dieser. Rot waren:

| Klicktest | Lauf | Prüfung | Ursache |
|---|---|---|---|
| `klicktest_bericht_schritte` | A, B | „Büro: Pfad ab Projekte bis Einsatzberichte“ | nach `oeffnen()`: den Pfad füllt erst `GET /api/orders/{id}`, „bereit“ wartet nicht darauf |
| `klicktest_meine_zeiten` | A, B | „Abwesenheit und Monat“ („1 offener Antrag“ fehlt) | nach `oeffnen()` im Helfer `_ansehen()`: die Anträge kommen mit einer eigenen Anfrage |
| `klicktest_behinderungsanzeige_versand` | A | „Dunkel: … Link im Versandverlauf in der Farbe des Bausteins“ | nach `oeffnen()`: der Versandverlauf kommt mit einer eigenen Anfrage (davor auch Überlauf und Bild) |
| `klicktest_rechnungen_sperren` | A | „E Liste: Entwurf gelistet, kein „Löschen““ | nach `oeffnen()`: die Rechnungsliste der Akte kommt mit einer eigenen Anfrage |
| `klicktest_vertragsgrundlage` | B | „Auftrag: ohne Begründung abgelehnt“ und fünf Folgeprüfungen | nach `oeffnen()`: die Auswahl der Grundlagen füllt eine eigene Anfrage -- der Test setzte einen Wert, den es noch nicht gab |
| `klicktest_abschliessen` | B | Dialog „Seite verlassen?“ (19 von 19, nicht geladen) | nach dem Neuladen eine feste Sekunde, dann `oeffnen()`: die neu geladene Seite gleicht beim Laden ihre Prüfpunkte ab (`POST …/inspection-items/sync`, ein Speichern) -- lief das noch, fragte der Browser |
| `klicktest_verbindungsprotokoll` | A, B | „Seitenwechsel: am Ende 'noch offen' …“ | kein Fund: prüft das Netzprotokoll des Werkzeugs mit angehaltenen Anfragen; die Verzögerung im Browser verschiebt genau das, was er misst |
| `klicktest_heute` | B | „Feierabend: Ergebnis mit Tag zusammen“ | anderes Muster: die Uhr der Instanz läuft, die Prüfung erwartet „Tag zusammen 3:15 h“ -- unter der Verzögerung lag zwischen Wechsel und Feierabend über eine halbe Minute (Bild: 3:16 h). Nicht geändert, gemeldet |
| `klicktest_rahmen` | B | Zeitlimit 15 min | kein Fund: allein mit 90 min Zeitlimit unter derselben Verzögerung 1435 von 1435 (19:40) -- nur die Laufzeit |

**Umgestellt: 6 Stellen in 6 Klicktests** -- 5 lesen nach `oeffnen()` und warten jetzt mit `tab.warte_auf_ruhe()` (`klicktest_bericht_schritte`, `klicktest_meine_zeiten` im Helfer `_ansehen()` -- wirkt auf seine 7 Aufrufe --, `klicktest_behinderungsanzeige_versand`, `klicktest_rechnungen_sperren`, `klicktest_vertragsgrundlage`); 1 navigiert nach dem Neuladen (`klicktest_abschliessen`: statt `asyncio.sleep(1.0)` warten, bis das neue Dokument da ist -- Merker `window.__dkVorDemNeuladen` am alten --, dann `warte_auf_ruhe()`). Zuerst hatte ich in `klicktest_abschliessen` `warte_auf_ruhe()` vor den Klick auf „Seite neu laden“ gesetzt; gemessen (Zustand von `window.__dkSpeichern` vor dem Klick, viermal): davor wartet nichts -- die Stelle kam wieder heraus. `klicktest_rahmen` (in der Vorgabe genannt) hat keine solche Stelle: sein Wackler vom 03.11. war „Anfrage nicht angekommen“ (Liste unten), unter Verzögerung ist er grün.

**Nach der Umstellung** dieselben Klicktests (mit Treffern über `--nur` acht) mit verzögerten Antworten: 600 ms 8 von 8; zufällig 0–1,5 s 8 von 8; `klicktest_abschliessen` danach sechsmal zufällig verzögert 19 von 19, ohne Verzögerung 19 von 19. Die alten Fassungen sind die Gegenprobe: rot in den Läufen A und B oben.

**Festlegungen 1.9.207 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. Nach `oeffnen()` liest ein Klicktest nur, worauf `bereit` wartet; was eine weitere Anfrage der Seite füllt (Pfad, Listen, Auswahl, Zähler, Verlauf), erst nach `tab.warte_auf_ruhe()` oder einer Bedingung genau auf den gelesenen Wert -- auch Bilder und Messungen der Seite (Überlauf, Höhe).
2. Nach einem Neuladen wartet ein Klicktest auf das neue Dokument und Ruhe, nie eine feste Zeit, bevor er weiter navigiert.
3. Das Muster wird mit verzögerten Antworten im Browser geprüft (gleichmäßig 600 ms und zufällig 0–1,5 s, alle Klicktests); die Hülle liegt außerhalb des Repos (wie das Zähl-Plugin von 1.9.195), die Methode steht hier. Ein Klicktest, der nur unter Verzögerung rot wird, ist ein Fund wie ein Wackler; eine Stelle, die nur während einer offenen Anfrage liest, ohne davon abzuhängen, wird nicht umgestellt.

**Nachtrag 1.9.211 (L1a Stufe 5, Punkt 4): eine Stelle, die die Messung nicht finden konnte.** Beim Vorher-Bild der Plantafel zeigte `klicktest_plantafel_kalender` noch die Woche ab 14.12. mit „Lädt …“: nach `movePeriod(7)` wartete er auf `iso(periodStart)==='2026-12-21'&&board.slots.length===1` -- `periodStart` setzt die Seite sofort, und die alte Tafel (zwei Wochen ab 14.12.) hatte denselben einen Einsatz. Prüfungen und Bild liefen also vor der neuen Woche; die Prüfungen blieben grün, weil die alte Tafel an den geprüften Tagen dieselben Werte zeigte. **Lücke der Methode:** verzögerte Antworten machen eine solche Stelle nur rot, wenn alter und neuer Stand sich im gelesenen Wert unterscheiden -- hier taten sie es nicht, deshalb fehlte sie in der Tabelle oben. Dasselbe Muster (Wechsel der Woche, danach eine Bedingung, die die alte Tafel schon erfüllt) stand an fünf Stellen in `klicktest_plantafel_konflikte`. Alle sieben warten jetzt mit `warte_auf_neu_geladene_liste("movePeriod(…)", "#planner")`, in `klicktest_plantafel_kalender` zusätzlich auf `board.start_date`. Keine neue Festlegung: die Stellen verletzten Festlegung 1.9.207 Nr. 1 sinngemäß (gelesen, bevor die Anfrage, die den Wert füllt, zurück ist). Mit den sechs Stellen von 1.9.207 sind es 13 umgestellte Stellen in 8 Klicktests.

**Grenze der Methode (festgehalten 1.9.221, L1a Stufe 7, Punkt 4).** Die Messung mit verzögerten Antworten findet nur Stellen, an denen sich alter
und neuer Stand im gelesenen Wert unterscheiden: sie verschiebt das Eintreffen einer Antwort, und rot wird eine Prüfung erst, wenn sie in dieser Zeit
einen anderen Wert liest als nach der Antwort. Liest ein Klicktest nach einem Wechsel der Ansicht (Woche, Monat, Filter, Reiter) zu früh, zeigt die
alte Fassung aber an den geprüften Stellen dieselben Werte, bleibt er unter jeder Verzögerung grün -- die sieben Stellen der Plantafel aus 1.9.211
(`klicktest_plantafel_kalender`, `klicktest_plantafel_konflikte`, Nachtrag oben) fehlten deshalb in der Tabelle von 1.9.207 und fielen erst am Bild
auf. Ein grüner Lauf unter der Verzögerung ist also kein Nachweis, dass jede Stelle auf ihre Antwort wartet. Was die Grenze ausgleicht, steht schon in
Festlegung 1.9.207 Nr. 1 und im Nachtrag 1.9.211: nach einem Wechsel auf eine Bedingung warten, die die alte Fassung ausschließt (eine Kennung des neuen
Stands wie `board.start_date`, oder `warte_auf_neu_geladene_liste()` mit der Aktion), und die Bilder eines Laufs ansehen.

**Festlegung 1.9.221 zu Werkzeug und Testablauf (bestätigt am 05.11.2026)**

1. Die Messung mit verzögerten Antworten (1.9.207) findet nur Stellen, an denen sich alter und neuer Stand im gelesenen Wert unterscheiden; ein grüner Lauf darunter belegt nicht, dass jede Stelle wartet. Bei einem Wechsel der Ansicht mit gleichem Inhalt ergänzen die Wartebedingung auf den neuen Stand und das Ansehen der Bilder die Messung. Gegenprobe: keine -- die Festlegung beschreibt eine Grenze der Methode (Arbeitsweise), es gibt nichts, das sich aushebeln ließe.

## Stehende Uhr, vom Klicktest weitergestellt (1.9.209, L1a Stufe 5, Punkt 2)

Vorgabe Tobias (04.11.2026): `klicktest_heute` hält die Uhr an -- stehende Uhr in Instanz und Browser wie `klicktest_monteurin_regeln` seit 1.9.173 --, damit „Tag zusammen 3:15 h“ unter Last nicht zu 3:16 h wird (Fund der Messung 1.9.207); die Erwartung bleibt auf genau einem Wert.

**Warum nicht einfach anhalten.** `klicktest_heute` wechselt die Zeitart (Ende der Baustellenzeit, Beginn der Fahrzeit „jetzt“) und bucht danach Feierabend („jetzt“); später stoppt Kai die Gruppenzeit und startet sie neu. `berlin_now()` ist sekundengenau: bei ganz stehender Uhr fielen beide Schritte in dieselbe Sekunde, der Server lehnt ab („Endzeit muss nach der Startzeit liegen.“ -- nachgestellt als Gegenprobe 209a). Bis 1.9.208 wartete der Test deshalb über eine Sekunde auf die laufende Uhr -- genau das ließ die Dauer an der Laufzeit des Tests hängen.

**Werkzeug.** `Tab.uhr_stellen(ms)` (`scripts/cdp_klicktest.py`) stellt die stehende Uhr auf einen Zeitpunkt: die Instanz liest ihn bei jedem Blick auf die Uhr aus einer Datei im Arbeitsordner (`KLICKTEST_UHR_DATEI`, gesetzt nur bei stehender Uhr; ohne Datei oder unlesbar der Startpunkt aus `KLICKTEST_UHR`), der Browser aus `window.__dkUhrFest` (`BROWSER_UHR_FEST` liest den Wert jetzt bei jedem Aufruf; das geladene Dokument wird sofort gestellt, für danach geladene ersetzt `uhr_stellen()` das Skript von `browser_uhr_fest()`). Ohne stehende Uhr `RuntimeError`. **`klicktest_heute`**: stehende Uhr Mi 11.11.2026 10:00 (`k.uhr_ms()` in den Seed, `tab.browser_uhr_fest()` zu Beginn); vor dem Feierabend `uhr_stellen(+10 s)`, vor dem Neustart der Kolonne `uhr_stellen(+20 s)`. Ergebnis genau „Feierabend gebucht: anwesend 0:00 h · Tag zusammen 3:15 h · Pause nach Zeitregel − 0:00 h · gebucht 0,00 h“; die Fahrzeit beginnt genau um 10:00:00.

**Festlegungen 1.9.209 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. Eine stehende Uhr stellt nur der Klicktest weiter, mit `tab.uhr_stellen()` in Instanz und Browser zugleich; ein Klicktest mit stehender Uhr wartet nie auf die echte Uhr.
2. `klicktest_heute` steht auf Mi 11.11.2026 10:00 und stellt die Uhr zweimal um 10 s weiter; jede Prüfung mit Uhrzeit oder Dauer erwartet genau einen Wert.

**Tests und Prüfung.** Neu `tests/test_v614_stehende_uhr_stellen.py` (7 Tests): die Instanz folgt der Datei (ohne Datei und unlesbar der Startpunkt), ohne `KLICKTEST_UHR_DATEI` wie bisher, der Browser folgt `__dkUhrFest`, `uhr_stellen()` schreibt die Datei, ersetzt das Skript und stellt das Dokument, nur mit stehender Uhr; `klicktest_heute` steht an einem festen Tag, ruft `browser_uhr_fest()` und zweimal `uhr_stellen()`, ohne `performance.now()`, und vergleicht „Tag zusammen“ mit genau einem Text. `klicktest_heute` 55 von 55. Gegenproben: die Instanz liest die Datei nicht -> 1 rot, Klicktest 51 von 55 („Endzeit muss nach der Startzeit liegen.“); der Browser liest den festen Wert -> 1 rot; das alte Skript bleibt -> 1 rot (der Klicktest bleibt grün, keine seiner Prüfungen liest nach dem Weiterstellen eine Zeit des Browsers in einem neuen Dokument); `klicktest_heute` mit laufender Uhr -> 1 rot; ein Muster statt des Werts -> 1 rot.

Angepasste Erwartungen (Regel 28) zu 1.9.209, `klicktest_heute`: „zwei Buchungen ohne Lücke und ohne Überschneidung“ altes Soll: Beginn der Fahrzeit = der gelesene Wert, neues Soll genau `<heute>T10:00:00`; „Feierabend: Ergebnis mit Tag zusammen“ altes Soll das Muster „… gebucht 0,0\d h“, neues Soll genau „… gebucht 0,00 h“; Aufbau: stehende Uhr an einem festen Tag statt laufend ab heute 10:00. 55 Prüfungen wie bisher.

## Testdaten mit Einsätzen wie ein Bestand (1.9.233/1.9.234, Stufe 6, R3a)

Seit 1.9.233 tragen Einsätze ihre Personen (`PlanningSlotEmployee`), seit 1.9.234 ihre Geräte (`PlanningSlotResource`). Testdaten, die Einsätze direkt
anlegen (`PlanningSlot(...)` mit Kolonnen-Zuweisung und Schnappschuss, wie ein Bestand von vor 1.9.233), geben ihnen danach die Besetzung und die Geräte,
die die Migrationen ihnen gäben: in Klicktests und der Bildgrundlage `scripts/cdp_klicktest.py::besetzung_wie_migration(db)`, in pytest
`tests/besetzung.py::wie_migration()`/`alle_wie_migration()` -- dieselbe Regel. Ohne sie hatten die Einsätze keine Personen; im ersten Gesamtlauf von
1.9.233 waren dadurch fünf Klicktests rot (Einsätze fehlten auf „Heute“). Ein neuer Klicktest legt Einsätze besser über `app/planning.py::create_slot()` an.

### Festlegungen 1.9.233 zu Werkzeug und Testablauf (bestätigt am 06.11.2026)

1. Testdaten mit direkt angelegten Einsätzen rufen danach `besetzung_wie_migration()` bzw. `wie_migration()`; die Regel steht zweimal (Werkzeug und Tests),
   weil kein Skript aus `tests/` importiert.

## Gegenprobe zu jeder neuen Festlegung in derselben Runde (stehende Regel seit 1.9.210, L1a Stufe 5, Punkt 3)

Vorgabe Tobias (04.11.2026): jede neue Festlegung bekommt in derselben Runde ihre eigene Gegenprobe; wo keine möglich ist, mit Begründung in der Tabelle. Anlass: Stufe 4 hatte für 1.9.202 Nr. 2 und Nr. 3 keine (die Tests gab es, die Gegenprobe nicht); die Durchsicht aller Festlegungen von Stufe 4 fand weitere Teilaussagen ohne eigene Gegenprobe, drei davon auch ohne Test.

**Die Regel.**
1. Je Festlegung, die eine Runde trifft (Regel 28, „Bitte bestätigen“), je Aussage eine Gegenprobe nach Regel 24 (Nr. 1a, 1b … für die Teile einer Festlegung) -- in derselben Runde, vor dem Commit der Version, die die Festlegung trifft; auch Werkzeug-Festlegungen und neu gefasste ältere.
2. Zuerst gegen die Tests, die es vor der Version gab, dann mit den neuen. Rot schon vorher: die Festlegung war geprüft, nur die Gegenprobe fehlte. Grün vorher, rot mit den neuen: der neue Test trägt die Aussage. Grün auch mit den neuen: Befund -- Test nachziehen, dieselbe Gegenprobe noch einmal (wie 1.9.169 Nr. 2, Nachtrag 1.9.173).
3. Keine Gegenprobe nur, wo es nichts gibt, das sie aushebeln könnte: eine Arbeitsweise (wie geprüft oder gearbeitet wird), reine Doku, eine Anzeige ohne Prüfung, ein Stand des Servers, eine offene Frage. Dann steht die Aussage mit diesem Grund in der Tabelle -- keine erfundene Gegenprobe.
4. Bei Werkzeug-Festlegungen über Klicktests ist die Gegenprobe die alte Fassung unter derselben Messung (z. B. verzögerte Antworten, 1.9.207) oder ein Strukturtest über die Datei.
5. Die Tabelle steht im Archiv des Themas (Lohnrunde: `docs/archiv/gegenproben-lohn-l1a.md`), der Bericht der Runde enthält sie: Festlegung -- Gegenprobe -- Ergebnis oder Grund.

**Festlegungen 1.9.210 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. Die Regel oben gilt ab Stufe 5 für jede Runde; für Stufe 4 ist sie nachgeholt (Tabelle „Stufe 4 und 5“ in `docs/archiv/gegenproben-lohn-l1a.md`).
2. Je Aussage eine Gegenprobe, auch wenn ein Test mehrere Aussagen zugleich trägt -- sonst bleibt unbemerkt, welche Aussage nur nebenbei geprüft ist.
3. Die Gegenproben dieser Regel selbst: keine (Arbeitsweise) -- geprüft wird sie daran, dass die Tabelle der Runde jede Festlegung nennt.

## test_v224 auf den Tag der App-Uhr (1.9.246, Stufe 6, R4, Punkt 0d)

In der Samstags-Probe von 1.9.242 (`--wanduhr "2026-11-07 10:00"`) waren sechs Tests von `tests/test_v224_field_view.py` rot: sie legten den Einsatz auf
`date.today()` (die Uhr des Rechners), `list_todays_assignments_for_employee()` und `GET /api/field-view/today` lesen „heute“ aus `berlin_today()` (die Uhr
der App, die `--wanduhr` verstellt). Seit 1.9.246 nehmen die Tests `berlin_today()`; mit einem anderen Lauftag (`--wanduhr "2026-11-10 10:00"`) vorher 6 rot,
jetzt 23 grün. Am echten Lauftag ist es nicht nachzustellen (beide Uhren zeigen denselben Tag) -- die Gegenprobe läuft deshalb mit `--wanduhr` auf einen
anderen Tag.

**Festlegungen 1.9.246 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. Ein Test, der Daten auf „heute“ der App legt, nimmt `berlin_today()` (die Uhr der App, die `--wanduhr` und `feste_uhr` verstellen), nicht `date.today()`.

**Festlegungen 1.9.249 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. Ziehen mit der Maus im Klicktest nur über `Tab.ziehen()` (`scripts/cdp_klicktest.py`: drücken, Bewegungen mit gedrückter Taste, loslassen oder nicht),
   wie Zeichnen nur über `Tab.strich()`; der Wächter `test_v490` bleibt, wie er ist (eine Bewegung mit gedrückter Taste nur im Werkzeug). Gegenprobe: die
   Fassung davor (Bewegungen im Klicktest selbst) -- `test_v490::test_kein_klicktest_zeichnet_an_strich_vorbei` rot (erster Suitenlauf 1.9.249).

**Festlegungen 1.9.252 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. `klicktest_plantafel_aus_der_akte` läuft allein (`ALLEIN`): er prüft in einem Fenster von 1 s, dass ohne Rücksprung keine Navigation beginnt -- unter Last
   wäre die Prüfung still schwächer (Regel aus 1.8.108). Gegenprobe: ohne `ALLEIN` -- `test_v413::test_jeder_zeitkritische_klicktest_laeuft_allein` und `test_echte_reihenfolge_mit_vier_zugleich` rot (Strukturtests
   über die Datei).

## Silbentrennung im Klicktest (seit 1.9.258)

headless Chrome mit frischem Profil trennt nicht: `hyphens:auto` braucht die Trenndaten, eine Komponente („hyphen-data“), die Chrome erst nachlädt. Am
07.11.2026 geprüft (Wegwerf-Profil, eine Seite mit „Wasserturm“ in 52 px): ohne die Daten eine Zeile, die überragt; mit den Daten des installierten Chrome
(`%LOCALAPPDATA%\Google\Chrome\User Data\hyphen-data`, 1,8 MB) im Profil sofort zwei Zeilen. `klicktest_main(…, silbentrennung=True)` legt sie über
`trenndaten_einlegen()` vor dem Start von Chrome ins Profil des Klicktests -- nur lesend kopiert, die Sitzung des Nutzers bleibt unberührt (Regel 12);
`Tab.silbentrennung` sagt, ob es sie gab. Ohne sie meldet der Klicktest „keine Trenndaten“ und lässt nur die Prüfung der Trennung aus.

- Festlegung 1.9.258 W1 (Bitte bestätigen): ein Klicktest, der Silbentrennung prüft, nimmt `silbentrennung=True` -- die Trenndaten des installierten Chrome im
  eigenen Profil; fehlen sie, entfällt nur diese Prüfung, mit Hinweis im Protokoll.

## Festlegung 1.9.300 (Nachrunde der Geräte-Runde, Punkt 0; nachgetragen mit 1.9.304)

Mit 1.9.300 fehlte hier die Zeile zum Bestätigen (Regel 28) -- die Regel stand nur in CLAUDE.md („Testen“) und beim Wackler `test_v596` oben.

#### Festlegungen 1.9.300 (Bitte bestätigen)

1. Ein Test, der ein inneres pytest auf Dateien außerhalb des Projekts startet (`tmp_path`), gibt `--confcutdir` auf deren Ordner mit -- sonst liest das
   Sammeln jeden Ordner darüber, auch `%TEMP%`, und ein dort gleichzeitig gelöschter Ordner bricht es ab. Geprüft am Sammelbaum
   (`tests/test_v596_reihenfolge.py::test_sammelt_nur_im_eigenen_ordner`).

## Umsetzung 1.9.348: `_run` in v363 und v365 wartet an der Sperre (Runde ab 1.9.346, Punkt 4)

Entscheidung Tobias (17.11.2026): die beiden Kopien von `_run` auf das Warten an der Sperre umstellen wie 1.9.8 in `tests/test_v375_rechnungen_sperren.py`;
Wackler-Liste nachtragen (Eintrag `test_v369` oben, Stand jetzt „behoben mit 1.9.348“).

- `_run` in `tests/test_v363_zweck_abnahme.py` und `tests/test_v365_abnahme_aus_protokoll.py` (v365 benutzen auch v368 und v369) gibt die erste Aktion nicht
  mehr nach einer festen Sekunde frei, sondern sobald nachweislich eine Verbindung auf ihre Sperre wartet (`_bis()` aus v375 als Sicherheitsnetz); danach
  prüft `_run`, dass gewartet wurde. Das Sicherheitsnetz in `_held()` steht jetzt wie in v375 auf 300 s.
- **Abweichung von v375:** beobachtet wird von der Seite der Sperre aus -- `_wartet_auf_halter()` (v363, von v365 benutzt): `_held()` merkt sich die
  Verbindung der ersten Aktion (`backend_pid`), gefragt wird `pg_blocking_pids()` über `pg_stat_activity`, je Frage eine Verbindung aus dem Pool.
  `_wartet_auf_sperre()` aus v375 sieht nur die Verbindung, die die zweite Sitzung zu Beginn hatte. Erster Versuch damit: v369 rot -- die zweite Aktion
  wartete 30 s bis zum Sicherheitsnetz, gesehen wurde nichts. Ursache: der Versand des Protokolls committet vor dem Senden seinen Eintrag ins
  Versandprotokoll und wartet danach auf einer anderen Verbindung aus dem Pool an der Sperre der Checkliste.
- Die sieben Tests prüften bisher „zweite Aktion ≥ 0,9 s“ -- das hing an der festen Sekunde. Jetzt prüft `_run`, dass die zweite gewartet hat; die Prüfung
  der Dauer entfällt (angepasste Erwartungen unten).
- Laufzeit der acht PostgreSQL-Tests der vier Dateien: 32 s statt 56 s (keine feste Sekunde je Test, kein Ablauf eines Sicherheitsnetzes).

**Festlegungen 1.9.348 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. `_run` in v363 und v365 gibt die erste Aktion erst frei, wenn eine Verbindung nachweislich auf ihre Sperre wartet, und prüft danach, dass gewartet wurde --
   keine feste Wartezeit, keine Prüfung der Dauer im Test.
2. Beobachtet wird an der Sperre der ersten Aktion (`pg_blocking_pids()`), nicht an der Verbindung der zweiten Sitzung -- eine Aktion kann nach einem
   Commit auf einer anderen Verbindung weiterlaufen.

**Tests und Prüfung 1.9.348.** Angepasste Erwartungen (Regel 28), je „zweite Aktion ≥ 0,9 s“ -> „hat an der Sperre gewartet“ (in `_run`):
v363::test_postgresql_signature_waits_for_the_discard_and_is_rejected, v363::test_postgresql_discard_waits_for_the_signature_and_stays_in_the_copy,
v365::test_postgresql_concurrent_follow_ups_give_one_acceptance, v365::test_postgresql_discard_waits_for_the_follow_up_and_is_rejected,
v365::test_postgresql_follow_up_waits_for_the_discard_and_creates_nothing, v368::test_postgresql_two_signatures_at_once_give_two_numbered_versions,
v369::test_postgresql_send_waits_for_a_running_discard_and_sends_nothing. Gegenprobe (`348_1a`, `348_1b`): `_run` gibt frei, ohne zu warten -- alle sieben
rot („die zweite Aktion hat nicht auf die Sperre der ersten gewartet“), Dateien danach byte-gleich. Unter Last: vier Läufe der vier Dateien nebeneinander,
je fünfmal hintereinander -- 20 von 20 grün (8 Tests je Lauf, 44–55 s).

## Weckrufe in Tests gegen PostgreSQL nur von der eigenen Verbindung (1.11.18)

NOTIFY/LISTEN wirkt je Datenbank, nicht je Schema: ein Test, der in seinem Wegwerf-Schema auf einen Weckruf wartet, hört im parallelen Lauf auch die Weckrufe
anderer Testprozesse derselben Spielwiese (Wackler oben, `test_v800`). `test_pg_code_anfordern_auftrag_und_notify_beim_commit` fordert den Code jetzt auf einer
eigenen Verbindung an, merkt deren `pg_backend_pid()` und zählt nur die Weckrufe mit dieser `pid` (genau einer, ohne Inhalt); zur Probe schickt der Test vorher
selbst einen fremden Weckruf (`NOTIFY portal_post` auf der hörenden Verbindung) und prüft, dass er ankam. Andere Tests mit `notifies(` gibt es nicht
(gesucht über `tests/`); der Postbote selbst nimmt jeden Weckruf nur als Anlass nachzusehen, ein fremder schadet dort nicht.

Festlegung 1.11.18 (bestätigt am 25.11.2026): Ein Test, der auf einen Weckruf von PostgreSQL wartet, zählt nur die Weckrufe der Verbindung, die er selbst auslöst
(über `pg_backend_pid()`), und prüft mit einem fremden Weckruf, dass er filtert.

Gegenprobe: der Filter nach `pid` heraus -- `test_pg_code_anfordern_auftrag_und_notify_beim_commit` rot (zwei Weckrufe: der fremde und der eigene).

## Journal von SQLite im Speicher, Reihenfolge offen gehalten (1.11.47)

**Befund.** Im Endlauf vom 27.11.2026 scheiterten 29 von 168 Klicktests beim Befüllen mit „disk I/O error“ (Wackler oben). Gleiche Namen der Wegwerf-Datenbanken
waren es nicht (jeder Klicktest hat seinen Arbeitsordner, `erp.db` darin). Das Protokoll von SQLite, über ein `sitecustomize` außerhalb des Repos an jeden
Prozess gehängt (`sqlite3_config(SQLITE_CONFIG_LOG)` über die `sqlite3.dll` von Python), nannte bei jedem Fehler `SQLITE_IOERR_DELETE` (2570):
`os_win.c: (32) winDelete(<Arbeitsordner>\erp.db-journal) - Der Prozess kann nicht auf die Datei zugreifen, da sie von einem anderen Prozess verwendet wird.`
SQLite legt im Modus DELETE je Transaktion ein Journal an und löscht es danach; `create_all()` legt jede Tabelle und jeden Index in einer eigenen Transaktion an,
über tausend Journale in Sekunden. Auf diesem Rechner läuft G DATA (im Sicherheitscenter gemeldet, Defender aus); er prüft eben geschlossene Dateien und hielt
sie dabei offen -- SQLite gab nach seinen Wiederholungen auf. Ohne Chrome und Server (96 gleichzeitige `create_all()`) trat es nicht auf, neben echten
Klicktests zu viert in drei Runden je zwei- bis dreimal. Am Nachmittag traf es auch die Suite (alembic-Kette auf einer Datei in `tmp_path`) und die Datei der
Reihenfolge der Tests (`PermissionError` beim Anhängen, der ganze Lauf brach mit INTERNALERROR ab). Nebenbei gemessen: der Speicherpool des Kerns stand nach drei
Wochen Laufzeit bei 3,7 GB (nicht auslagerbar) bzw. 3,9 GB (auslagerbar), keinem Prozess zugeordnet -- bei rund 32 GB Arbeitsspeicher ungewöhnlich hoch; der
Fehler 1450 von PostgreSQL am 25.11. passt dazu. Abhilfe am Rechner (Sache des Betriebs): Ausnahmen im Virenscanner für `C:\DACHKONZEPTE-ERP\`,
`%TEMP%\erp-klicktests`, `%TEMP%\pytest-of-User` und `%LOCALAPPDATA%\pgportable`, gelegentlich neu starten. **Antwort des Betriebs (28.11.2026): keine Ausnahmen
im Virenscanner, die Lösung im Code reicht** -- nicht wieder vorschlagen.

**Umsetzung.**
- `app/database.py::journal_im_speicher()`: `ERP_TEST_JOURNAL_SPEICHER=1` mit `ERP_ENV` development oder test legt unter SQLite das Journal in den Speicher
  (`PRAGMA journal_mode=MEMORY`) -- nie im Betrieb. Das Klicktest-Werkzeug setzt den Schalter für Befüllen und Instanz (`_isolierte_umgebung()`, auch
  Bildgrundlage); `alembic/env.py` folgt ihm; `tests/conftest.py` setzt ihn für Kindprozesse und hält jede SQLite-Verbindung des Testprozesses selbst im Speicher
  (`_journal_im_speicher`, Ereignis „connect“ an jeder Engine). Die Sperren sind dieselben wie mit Datei (alle Modi mit Rücksetz-Journal teilen sie); verloren
  ginge nur eine Wegwerf-Datenbank bei einem Absturz mitten im Schreiben.
- `tests/reihenfolge.py::_schreiben()`: die Datei bleibt für den ganzen Lauf offen (jede Zeile mit flush); scheitert das Öffnen, wartet der Prozess und versucht
  es bis zu zwanzigmal, danach endet nur die Reihenfolge dieses Prozesses (Meldung auf stderr), nie der Lauf; ebenso beim Leeren des Ordners zu Beginn.
- Gemessen: dieselben 13 Klicktests zu viert -- vorher in drei Runden je 2–3 rot, mit dem Schalter dreimal 13 von 13.

**Festlegungen 1.11.47 zu Werkzeug und Testablauf (bestätigt am 28.11.2026)**

1. Klicktests, Bildgrundlage, Suite und alembic in Tests halten das Journal von SQLite im Speicher (`ERP_TEST_JOURNAL_SPEICHER`, nur development/test).
2. Die Datei der Reihenfolge bleibt für den Lauf offen; ein gesperrtes Öffnen wartet und beendet notfalls nur die Reihenfolge, nie den Lauf.
3. Der Endlauf läuft zu zweit (`klicktest_alle.py --gleichzeitig 2`), bis der Betrieb wieder zu viert freigibt; er muss in einem Durchgang grün sein.

**Gegenproben** (`gegenprobe_11147.py`, Dateien danach byte-gleich): Schalter liefert immer False -- `test_v836::test_schalter_nur_fuer_test_instanzen[1-development-memory]`
und `test_befuellen_ohne_journal_datei` rot; das Werkzeug setzt ihn nicht -- `test_das_werkzeug_setzt_den_schalter` rot; der Hook in conftest setzt DELETE --
`test_testprozess_journal_im_speicher` rot; `alembic/env.py` ohne Hook -- `test_alembic_mit_schalter_ohne_journal_datei` rot (Journal gesehen); die Reihenfolge fängt
den Fehler nicht -- `test_reihenfolge_wartet_auf_eine_gesperrte_datei` rot. Festlegung 3 ist Arbeitsweise (keine Gegenprobe).

## Testdaten ohne Silvester (1.11.47, Nachtrag vom 28.11.2026)

**Fund.** Im Lauf vor dem Commit von 1.11.48 (28.11.2026, Samstag) waren 30 Tests beim Aufbau rot: die Welt von `test_v326_monteur_datengrenze.py` (genutzt
auch von v403, v409, v411, v412, v510, v762) legt mit `create_request()` einen Urlaub heute + 30/31 Tage an. Die Uhr der Tests stand auf Montag, 30.11.
(`arbeitstag_ab()`), der Urlaub damit auf 30./31.12. -- Silvester fragt seit 1.9.176 nach „ganzer Urlaubstag oder frei“ (`KalendertagFrage`), ohne Antwort kein
Antrag. Rot vom 28.11. bis 1.12. jedes Jahres, unabhängig vom Code. Gesucht nach derselben Falle (Urlaub über `create_request()` oder die API relativ zu
heute): `test_v519_zeiten_abwesenheiten_monat.py::test_antrag_fuer_andere_admin_und_finanzen` legt einen eintägigen Urlaub „heute“ an -- am 31.12. rot (Silvester
ist für `arbeitstag_ab()` ein Arbeitstag). Urlaub, der direkt als Zeile entsteht (`EmployeeAbsenceRequest(…)`, `EmployeeAbsence(…)`), fragt nicht.

**Umsetzung.** `tests/uhr.py::ohne_silvester(von, bis)`: enthält der Zeitraum einen 31.12., rückt er um ganze Wochen (der Wochentag bleibt), bis er keinen mehr
enthält. v326 und v519 nehmen ihn. Neu `tests/test_v839_testdaten_ohne_silvester.py` (8 Fälle, unabhängig vom Datum). Gegenprobe: der Helfer gibt den Zeitraum
unverändert zurück -- 4 der 8 rot (Datei danach byte-gleich). Am Lauftag selbst: v326 vorher 30 Fehler beim Aufbau, mit dem Helfer grün.

**Festlegung 1.11.47 (Nachtrag) zum Testablauf (bestätigt am 28.11.2026):** Testdaten, die einen Urlaub relativ zu heute über `create_request()` oder die API anlegen,
nehmen `tests/uhr.py::ohne_silvester()`.

## Grenze je Befehl an Chrome (1.11.48)

**Anlass.** Im ersten Endlauf auf dc8dfadb (27.11.2026) hing `klicktest_kontakt_vermerken` 15 min (Wackler oben): `Tab.cmd()` wartete ohne Grenze auf die
Antwort von Chrome. Vorgabe des Betriebs vom 28.11.2026: eine Grenze von 60 s je Befehl mit klarer Meldung, als eigene kleine Version.

**Umsetzung** (`scripts/cdp_klicktest.py`).
- `CMD_SEKUNDEN = 60`: `Tab.cmd()` liest höchstens so lange ab dem Senden (`asyncio.wait_for` je `recv()` mit der Restzeit -- Ereignisse dazwischen verlängern
  nicht; das Abbrechen von `recv()` ist in websockets 17 ohne Verlust). Kein Befehl der Klicktests braucht so lange: das Warten auf einen Zustand (`warten()`,
  `oeffnen()`, `warte_auf_…`) besteht aus vielen kurzen Befehlen; ein `tab.js()` auf eine Funktion der Seite wartet höchstens auf deren Anfragen, und der
  Baustein `_speichern.html` bricht nach 60 s ab (in den Klicktests mit Zeitlimit nach 2 s).
- Danach `ChromeAntwortetNicht` (eigene Ausnahme, keine Unterklasse von `RuntimeError` -- `warten()` und `oeffnen()` fangen `RuntimeError` für eine laufende
  Navigation und warteten sonst bis zu ihrer eigenen Grenze weiter) mit der Zeile `XX  Chrome antwortet nicht: <Befehl> ohne Antwort nach 60 s (Ausdruck: <die
  ersten 100 Zeichen>), Seite <zuletzt mit oeffnen() geladen> -- der Klicktest endet hier`, darunter das Netzprotokoll. Der Tab ist danach stumm: jeder weitere
  Befehl endet sofort mit derselben Meldung (auch das Nachlesen am Ende des Laufs). `klicktest_main()` schließt mit „Klicktest abgebrochen (Chrome antwortet
  nicht, siehe die Zeile XX oben) -- nicht wie erwartet.“ und Rückgabecode 1 statt eines Tracebacks; Instanz und Chrome beendet es wie immer über die PID.
- `klicktest_alle.py::nur_nicht_angekommen()`: eine Abweichung „Chrome antwortet nicht“ ist nie ein Fall für die Wiederholung, auch wenn darunter nur Anfragen
  stehen, die nie beim Server ankamen -- die Meldung soll im Bericht stehen. `CHROME_STUMM` kommt in einer eigenen Zeile aus `cdp_klicktest`:
  `test_v597::test_beide_werkzeuge_nehmen_die_regel` prüft die Zeile `from cdp_klicktest import klicktest_ordner` wörtlich (im ersten Lauf vor dem Commit
  rot, weil ich beide Namen in eine Zeile gesetzt hatte -- dazu der Nachtrag 1.11.47, „Testdaten ohne Silvester“ oben). Mit dem neuen Werkzeug liefen in diesem
  Lauf 168 von 168 Klicktests wie erwartet.
- Von Hand mit echtem Chrome (Probe-Klicktest außerhalb des Repos, `CMD_SEKUNDEN = 5`, ein Ausdruck `new Promise(()=>{})` auf `/login`): Rückgabecode 1 nach
  13 s samt Befüllen, die Zeile `XX  Chrome antwortet nicht: Runtime.evaluate ohne Antwort nach 5 s (Ausdruck: new Promise(()=>{})), Seite /login -- …`, „Netzwerk:
  keine offenen Anfragen“, die Schlusszeile, kein Traceback.

**Festlegungen 1.11.48 zu Werkzeug und Testablauf (bestätigt am 28.11.2026)**

1. Jeder Befehl an Chrome wartet höchstens 60 s auf die Antwort, gezählt ab dem Senden; Ereignisse dazwischen verlängern nicht.
2. Danach endet der Klicktest: Zeile „XX  Chrome antwortet nicht: …“ mit Befehl, Anfang des Ausdrucks und Seite, darunter das Netzprotokoll; kein weiterer Befehl
   geht hinaus; Rückgabecode 1 mit einer Schlusszeile statt eines Tracebacks.
3. `ChromeAntwortetNicht` ist keine `RuntimeError` -- `warten()` und `oeffnen()` lassen sie durch.
4. `klicktest_alle.py` wiederholt einen Lauf mit „Chrome antwortet nicht“ nie.

**Gegenproben** (`gegenproben.py` außerhalb des Repos, Dateien danach byte-gleich; alle rot aus dem geprüften Grund, FAILED, kein ERROR): G1 ohne Grenze (`recv()`
ohne `wait_for`) -- `test_v838::test_grenze_mit_meldung` und `test_danach_geht_nichts_mehr_hinaus` rot (die Grenze des Tests, 5 s, griff); G2 die Grenze nach jedem
Ereignis neu -- `test_ereignisse_verlaengern_die_grenze_nicht` rot; G3 ohne „stumm“ -- `test_danach_geht_nichts_mehr_hinaus` rot (zweiter Befehl gesendet); G4 als
`RuntimeError` -- `test_geht_durch_warten_und_oeffnen[warten]` und `test_vorgabe_sechzig_sekunden` rot (`[oeffnen]` bleibt grün: `Page.navigate` steht dort außerhalb
des `try`); G5 Meldung ohne Seite -- `test_grenze_mit_meldung` und `[oeffnen]` rot; G5b ohne Ausdruck -- `test_grenze_mit_meldung` rot; G6 `klicktest_alle.py` ohne die
Prüfung -- `test_keine_wiederholung` rot; G7 900 s statt 60 -- `test_vorgabe_sechzig_sekunden` rot; G8 (echtes Chrome) `klicktest_main()` ohne das `except` -- Traceback
`cdp_klicktest.ChromeAntwortetNicht: …` statt der Schlusszeile. 9 von 9 rot.

## Klicktest fremde Seite am Netzprotokoll (1.11.54)

**Anlass.** Wackler-Liste oben, `klicktest_fremde_seite` (28.11.2026): seit dem Nachmittag listet Chrome den abgewiesenen Rahmen nicht mehr in
`Page.getFrameTree` (bis dahin als `chrome-error://chromewebdata/`), bei unveränderter Version. Vorgabe des Betriebs vom 28.11.2026: die Blockade am
Netzprotokoll prüfen.

**Umsetzung** (`scripts/klicktest_fremde_seite.py`). `_dokument_des_rahmens()` wartet (über `tab.nachlesen()`, höchstens 15 s), bis jede Anfrage an `/account`
geendet hat, und gibt je Anfrage Art und Fehler zurück; geprüft wird `[("Document", "net::ERR_BLOCKED_BY_RESPONSE")]` -- „blockiert durch die Antwort“ heißt:
der Server hat geantwortet, der Browser hat das Dokument wegen der Kopfzeilen (X-Frame-Options, frame-ancestors) abgewiesen. Dazu „kein Rahmen mit einer Seite des
ERP“ (`Page.getFrameTree` ohne Adresse des ERP) -- ob Chrome den abgewiesenen Rahmen listet oder nicht. Das feste Fenster von 1,5 s entfällt (gewartet wird auf
das Ende des Dokuments), mit ihm `ALLEIN`. Klicktest danach 10 von 10 (bis 1.11.53: 9 Prüfungen).

**Festlegungen 1.11.54 zu Werkzeug und Testablauf (Bitte bestätigen)**

1. `klicktest_fremde_seite` prüft die Blockade am Netzprotokoll: das Dokument des Rahmens endet mit `net::ERR_BLOCKED_BY_RESPONSE`; dazu zeigt kein Rahmen
   eine Seite des ERP.
2. Ohne festes Fenster ist der Klicktest nicht mehr zeitkritisch -- kein `ALLEIN`, er läuft in der Gruppe zu zweit.

**Tests und Prüfung.** Angepasste Erwartungen: `test_v413::test_jeder_zeitkritische_klicktest_laeuft_allein` -- alt enthielt die Menge der zeitkritischen
Klicktests `klicktest_fremde_seite`, neu nicht; `test_v413::test_echte_reihenfolge_mit_vier_zugleich` -- alt stand `klicktest_fremde_seite` in der Gruppe
ALLEIN, neu nicht. Klicktest `klicktest_fremde_seite` alt „Rahmen nicht angezeigt“ (Rahmen als `chrome-error://` in `Page.getFrameTree`), neu „Rahmen
abgewiesen (Netzprotokoll)“ und „kein Rahmen mit einer Seite des ERP“. Gegenprobe (`gegenprobe_11154.py` außerhalb des Repos, Datei danach byte-gleich): in
`app/anmeldeschranke.py::_schutzkoepfe()` ohne X-Frame-Options und frame-ancestors -- der Rahmen lädt, beide neuen Prüfungen rot (`[("Document", None)]`,
`['http://127.0.0.1:…/account']`), dazu die alte „Anmeldeseite ohne Rahmen“; 7 von 10.

## Schnittstelle der Sicherung mit fester Uhr (1.11.64, Nachtrag vom 03.12.2026)

**Fund.** Im Lauf vor dem Commit der Doku zum Einspielen von N-2 (03.12.2026, 08:48 Uhr) war `test_v852_sicherung_hinweis.py::test_schnittstelle` rot,
13094 andere grün. Die Testdaten (`basis`) stehen fest auf dem 02.12.2026 -- Sicherung 03:05 Uhr, Abholung 05:31 Uhr --, alle anderen Tests der Datei rufen
`app/sicherung.py` mit `JETZT` auf. Dieser eine ruft die Schnittstelle `GET /api/betrieb/sicherung`, und die liest die Uhr selbst (`utc_jetzt()`): seit dem
03.12., 05:05 Uhr in Berlin, war die Sicherung der Testdaten „seit über 26 Stunden“ alt, die Antwort hatte den Grund `sicherung-alt` vor `mail-adresse`. Grün
war der Test nur bis zu diesem Zeitpunkt (geschrieben am 01.12.). Gesucht nach derselben Falle: kein anderer Test setzt `DK_SICHERUNG_STATUS` mit Testdaten
eines festen Tages; `klicktest_sicherung_hinweis.py` läuft mit stehender Uhr (`uhr="2026-12-02 11:00"`).

**Umsetzung.** Der Test setzt `app.berlin_time._utc_now` auf `JETZT` (wie `tests/test_v316_berlin_time.py`) und rechnet die Erwartung mit `JETZT`. Gegenprobe:
der Lauf vom 03.12. selbst -- ohne die feste Uhr rot (`sicherung-alt` zusätzlich), mit ihr 50 von 50 grün.

**Festlegung 1.11.64 (Nachtrag) zum Testablauf (bestätigt vom Betrieb am 03.12.2026):** Ein Test, dessen Testdaten an einem festen Tag stehen, hält auch die
Uhr fest, die der aufgerufene Code selbst liest (`app.berlin_time._utc_now`) -- sonst ist er nur bis zu einem Tag grün.

## klicktest_schlechtwetter am 09.12.2026 (1.11.83, Nachtrag vom 09.12.2026)

**Fund.** Im Endlauf von 1.11.83 auf 63b518d4 (09.12.2026) war `klicktest_schlechtwetter` rot, 174 andere Klicktests und die volle Suite grün. Die
Prüfung „Fin: Uwe am 09.12. mit Stunden …“ (seit 1.9.216) nahm aus „Zeiten → Abwesenheiten“ die Zeilen von Uwe und unterschied sie mit
`t.includes('09.12.2026')`: die Zeile vom 09.12. muss „Ausfall 5,50 h (Sollzeit 7,50 h − gebucht 2,00 h)“ tragen, jede andere „Ausfall 7,50 h“. Jede Zeile
nennt aber auch „beantragt von Fin Finanzen am <Tag>“ -- der Zeitpunkt des Antrags kommt aus der echten Uhr, die stehende Uhr der Instanz (07.12.2026 10:00)
gilt für ihn nicht. Am 09.12.2026 trug deshalb auch die Zeile vom 10.12. „09.12.2026“, landete im Zweig des 09.12. und war False. „Monat & Lohn“ rechnete
richtig (Uwe 13,00 h = 5,50 + 7,50). Mit 1.11.82/1.11.83 hat das nichts zu tun: dieselbe Prüfung wäre auf jedem Stand an diesem Tag rot gewesen.
Gesucht nach derselben Falle: kein anderer Klicktest wählt eine Zeile über ein bloßes Datum (`includes('TT.MM.JJJJ')`, Suche über `scripts/klicktest_*.py`).

**Umsetzung.** Die Prüfung wählt die Zeile über den Ausfalltag mit Wochentag am Anfang ihrer zweiten Zeile (`Mi 09.12.2026 ·`, `Do 10.12.2026 ·` -- „beantragt
… am“ nennt keinen Wochentag), und die Zeile vom 10.12. muss ihren Tag ausdrücklich tragen. Gegenprobe: der Endlauf selbst (die alte Fassung am 09.12.2026
rot); die neue Fassung am selben Tag 30 von 30.

**Festlegung 1.11.83 (Nachtrag) zum Testablauf (bestätigt am 09.12.2026):** Ein Klicktest wählt eine Zeile über ein Merkmal, das nur sie trägt (der Tag mit
Wochentag, die Kennung) -- nie über ein bloßes Datum irgendwo in ihrem Text: ein Zeitpunkt aus der echten Uhr (angelegt, beantragt, gesendet) kann an
jedem Tag dasselbe Datum tragen.

## Kopfzeilen auf der Leitung im Klicktest (seit 1.11.86)

`klicktest_schutzkoepfe.py` muss sehen, was wirklich hinausging und hereinkam: `Network.requestWillBeSent` nennt nicht jede Kopfzeile (`Origin` und
`Sec-Fetch-*` setzt Chrome erst danach), `responseReceived` fasst gleichnamige Zeilen zusammen. Das Netzprotokoll (`scripts/cdp_klicktest.py`) hält deshalb
je Anfrage die Kopfzeilen aus `requestWillBeSentExtraInfo` und `responseReceivedExtraInfo` fest (`kopf_gesendet`, `kopf_erhalten`, Namen klein, je
Schritt der letzte). Der Rundgang in `tests/test_v403_kein_cache.py` hält jede Antwortzeile fest (`kopf`, `multi_items()`), damit
`tests/test_v874_schutzkoepfe.py` doppelte Zeilen sieht. Eine Anfrage, deren Körper der Klicktest nicht liest, bleibt im Netzprotokoll „offen“ (kein
`loadingFinished`) -- ein fetch im Klicktest liest den Körper (`r.text()`).

**Festlegungen 1.11.86 zu Werkzeug und Testablauf (bestätigt am 10.12.2026)**

1. Ein Klicktest, der Kopfzeilen prüft, liest sie aus `kopf_gesendet`/`kopf_erhalten` des Netzprotokolls (auf der Leitung), nicht aus
   `requestWillBeSent`/`responseReceived`.
2. Ein Rundgang, der Kopfzeilen prüft, hält jede Zeile fest (`multi_items()`), nicht nur den zusammengefassten Wert -- sonst bleibt eine doppelte Zeile
   unsichtbar.

## Meldungen von Chrome im Klicktest (seit 1.11.89)

Was Chrome selbst über eine Seite meldet -- etwa „Error with Permissions-Policy header: Unrecognized feature: …“ (Betreiberangabe 10.12.2026 für
interest-cohort; Chrome 158 headless meldet es für ein erfundenes Merkmal, source security) --, kommt nicht über `console.error` und nicht als Ausnahme,
sondern als `Log.entryAdded`, und nur nach `Log.enable`. Das Werkzeug
(`scripts/cdp_klicktest.py`, `Tab.cmd()`) schreibt diese Einträge seit 1.11.89 in `tab.browser_meldungen` (Wörterbuch wie von Chrome: level, source, text,
url …); anders als `tab.fehler` setzt `oeffnen()` sie nicht zurück. `klicktest_schutzkoepfe.py` ruft `Log.enable` und prüft über alle seine Seiten keine
Meldung zur Permissions-Policy, dazu, dass eine bekannte Meldung ankam -- „Failed to load resource“ der Probe-Anfragen auf `/api/probe-ursprung`
(404/403, source network); ohne `Log.enable` bliebe „keine Meldung“ sonst still grün.

**Festlegungen 1.11.89 zu Werkzeug und Testablauf (bestätigt am 10.12.2026)**

1. Meldungen von Chrome selbst liest ein Klicktest aus `tab.browser_meldungen` nach `Log.enable`; eine Prüfung „keine Meldung zu …“ prüft daneben, dass
   eine bekannte Meldung ankommt (nicht nur „irgendeine“).
