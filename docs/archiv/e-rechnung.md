# E-Rechnung (ab 1.12.0)

Ab 01.01.2027 gehen Rechnungen an Unternehmer als E-Rechnung nach EN 16931 hinaus. Diese Datei hält Befund, Antworten des Betriebs, Stufenplan und je
Stufe die Umsetzung mit Festlegungen und Gegenproben fest. Vor jeder Änderung an Rechnung, Kunde (umsatzsteuerlich), Steuerschlüssel oder Einheiten
lesen (Regel 14).

## Befund (11.12.2026)

Bericht im Archiv der Berichte: `befund_e_rechnung_b8799ddd.txt` (nur gelesen, nichts am Code geändert). Kernpunkte:

- Im ERP gab es nichts zur E-Rechnung (kein XML, kein PDF/A, keine Codes). Die Daten sind größtenteils da, an einigen Stellen nur als Freitext: Anschrift
  des Kunden nur als Text an Auftrag und Rechnung, Einheiten als Text, Steuerschlüssel ohne Kategorie, kein Ländercode.
- `Customer.is_consumer` (Verbraucher nach § 13 BGB) reicht nicht, um „Unternehmer → E-Rechnung“ zu erkennen: ein privater Vermieter ist umsatzsteuerlich
  Unternehmer, es hängt auch an der Leistung (privates Dach eines Unternehmers), und ein neuer Kunde ist ab Werk Verbraucher.
- Format: ZUGFeRD 2.x / Factur-X, Profil EN 16931, als PDF/A-3 mit eingebettetem XML (CII). XRechnung (reines XML) nur für öffentliche Auftraggeber.
- Cent-Risiko bei der Schlussrechnung mit Abzügen (USt je abgezogener Rechnung gerundet gegen BR-CO-17) -- erst nach der Antwort des Steuerbüros (S3).
- Fragen an den Betrieb B1–B12 und ans Steuerbüro S1–S12 stehen im Bericht.

## Antworten des Betriebs (11.12.2026)

| Nr. | Antwort |
|---|---|
| B1 | Pflicht ab 01.01.2027 (Umsatz 2026 über 800.000 €). |
| B2 | Öffentliche Auftraggeber nicht bekannt, möglich: Feld für die Leitweg-ID in E1; XRechnung (E5) erst bei Bedarf. |
| B3 | ZUGFeRD-Hybrid für alle Rechnungen, auch an Verbraucher. |
| B4 | Kleinbeträge bis 250 € auch als E-Rechnung. |
| B5 | § 13b und Photovoltaik 0 % kommen regelmäßig vor -- E4 vollständig nötig. |
| B6 | Keine Teilschlussrechnung. |
| B7 | Schrift Liberation Sans, nur für die Rechnung. |
| B8 | Fester Kontakt „Buchhaltung“ mit Telefon und E-Mail der Firma. |
| B9 | Steuernummer, USt-IdNr, IBAN und E-Mail sind in den Einstellungen gefüllt; BIC leer; Land als Text „Deutschland“. |
| B10 | Java portabel am Entwicklungsrechner, nur für Tests (KoSIT, veraPDF); am Server kein Java. |
| B11 | Versionsnummer 1.12.0. |
| B12 | Alle Positionen strukturiert, keine Bau-Erleichterung (Gewerke plus LV-Anlage). |
| -- | WEG und Hausverwaltung wie Gewerbekunden. |

Ablauf laut Betrieb: E1 als 1.12.0, danach E2/E3 (ohne Abzüge), E4 nach den Antworten des Steuerbüros (Fragen gingen am 11.12.2026 hinaus).

## Stufenplan

- **E1** Stammdaten und Schnappschuss -- 1.12.0, siehe unten.
- **E2** XML (CII, EN 16931) aus einer Funktion für Abschlag (beide Arten), Aufwand und Schlussrechnung ohne Abzüge; Kontakt „Buchhaltung“ (B8);
  Prüfung mit XSD und Schematron in der Suite, KoSIT mit Java am Entwicklungsrechner (B10).
- **E3** Hybrid-PDF/A-3 (Liberation Sans eingebettet, OutputIntent, XMP, XML angehängt), beim Festschreiben abgelegt, XML zusätzlich in der Ablage;
  Prüfung vor dem Festschreiben -- ab hier sperrt die Prüfliste, wo die E-Rechnung Pflicht ist; veraPDF in Tests; Speicher am Server messen.
- **E4** Schlussrechnung mit Abzügen, Erstattung, Storno, § 13b, Photovoltaik -- nach den Antworten S2–S6.
- **E5** XRechnung für öffentliche Auftraggeber -- nur bei Bedarf (B2).
- **E6** Probe vor dem ersten echten Versand: je Art eine Rechnung, das Steuerbüro liest die Muster ein.

## Umsetzung 1.12.0 (Stufe E1)

### Gebaut

- **Regeln an einer Stelle**: `app/e_rechnung.py` -- Werte „umsatzsteuerlich“ (`UST_STATUS`), Vorschlag (`vorschlag()`, Kategorien
  `KATEGORIEN_UNTERNEHMER`), Pflicht (`pflicht()` -> `Pflicht(wert, grund)`), Ländercode (`laendercode()`, Liste `LAENDER`), USt-IdNr (`ust_id_normal()`),
  Leitweg-ID mit Prüfziffer nach ISO/IEC 7064 Mod 97-10 (`leitweg_normal()`, `leitweg_pruefziffer()`), Kategorie der Umsatzsteuer (`UST_KATEGORIEN`,
  `kategorie_grund()`), Codes der Einheiten (`VORGABE_EINHEITEN`, `einheit_code_normal()`, `einheit_codes()`), was eine Rechnung einfriert bzw. der Entwurf zeigt
  (`fuer_rechnung()`), Stand und Prüfliste der Rechnung (`stand()`, `pruefliste()`).
- **Kunde** (`Customer.ust_status` nur mit server_default „ungeklaert“, `ust_id`, `leitweg_id`): geprüft und normalisiert im Schema (`UstStatus`, `UstId`,
  `LeitwegId` in `app/schemas.py`), PUT als Teil-Update (`ust_status` in `NOT_NULL`); Kundenakte (Dialog „Stammdaten“, Anzeige) und „Kunde anlegen“
  (`master_data_form.html`).
- **Auftrag** (`Order.fuer_unternehmen`, Anschrift einzeln `customer_street`/`_postal_code`/`_city`/`_country`): die Anschrift einzeln kommt aus
  `app/orders.py::customer_snapshot()` -- dieselbe Stelle wie der Text, beim Beauftragen und beim Kundenwechsel; `order_to_dict()` nennt `fuer_unternehmen`,
  `kunde_ust_status` und `e_rechnung` (Pflicht mit Text und Grund). Akte: Feld im Dialog „Auftragsdaten“ (`data-dokument`, nach der Schlussrechnung gesperrt
  wie alles, was aufs Dokument geht) und Zeile „E-Rechnung“.
- **Rechnung** (Anschrift einzeln, `e_rechnung`, `e_rechnung_grund`, `kunde_ust_id`, `kunde_leitweg_id`): der Entwurf übernimmt die Anschrift vom Auftrag
  (`_snapshot_order_fields()`), das Festschreiben noch einmal von dort und friert für jede Art Pflicht, Grund, USt-IdNr und Leitweg-ID ein
  (`app/invoices.py::_e_rechnung_einfrieren()` über `fuer_rechnung()`); der Storno übernimmt Anschrift und Angaben der stornierten Rechnung.
  `GET /api/invoices/{id}/e-rechnung`, Karte „E-Rechnung“ der Rechnungsseite (nur textContent).
- **Steuerschlüssel** (`TaxKey.ust_kategorie`): Vorgaben S, S, AE, Z (`DEFAULT_UST_KATEGORIEN`), im Editor als Auswahl, in der Tabelle als Spalte; im Schema
  geprüft gegen den Satz; PUT bleibt volles Formular (die Kategorie ist Pflichtfeld, leer = noch nicht festgelegt).
- **Einheiten** (Tabelle `einheit_codes`, Text -> Code, UNIQUE je Text): 15 Vorgaben (Grunddaten und Migration); Einstellungen → E-Rechnung listet jede Einheit
  aus Codes, Auswahlliste „Mengeneinheiten“ und Positionen von Auftrag und Rechnung; Codes ändern Admin und Büro – Finanzen (`require_geld_einstellung`).
- **Kunden ungeklärt** in Einstellungen → E-Rechnung: Liste mit Vorschlag, „Vorschlag übernehmen“ für die markierten (`POST /api/e-rechnung/kunden-vorschlag`,
  jedes Büro, nur solange ungeklärt, unbekannt 404, im Archiv 409, nichts gespeichert).
- **Migration** `0e20e19f780d`: Spalten, Tabelle mit Vorgaben, Kategorien des Bestands (Satz über 0 -> S, „13b“ -> AE, „solar“ -> Z, sonst leer), Anschrift
  einzeln am Auftrag nur, wo der Text genau der Anschrift des Kunden entspricht (`anschrift_uebernehmen()`); festgeschriebene Rechnungen bleiben ohne.
- Tests `tests/test_v889_e_rechnung_e1.py`, Klicktest `scripts/klicktest_e_rechnung_e1.py`.

### Festlegungen 1.12.0 (Bitte bestätigen)

1. „Umsatzsteuerlich“ am Kunden: unternehmer | kein_unternehmer | ungeklaert. Jeder bestehende Kunde und jeder neue (auch über „Kunde anlegen“) beginnt
   „ungeklärt“; im Teil-Update darf der Wert fehlen, aber nicht leer sein (422).
2. Vorschlag: kein Verbraucher oder Kategorie Gewerbekunde, Hausverwaltung, WEG, Architekt / Planer, Öffentlicher Auftraggeber, Versicherung -> Unternehmer,
   sonst kein Unternehmer. Gilt nur nach einem Klick (Kundenakte einzeln, Einstellungen gesammelt) und nur, solange der Kunde ungeklärt ist.
3. USt-IdNr: Leerzeichen und Punkte fallen weg, groß geschrieben; zwei Buchstaben und 2–12 Zeichen, mit DE genau 9 Ziffern; sonst 422. Keine Abfrage beim BZSt.
4. Leitweg-ID: Grob-, wahlweise Fein-Adressierung und Prüfziffer, die Prüfziffer nach ISO/IEC 7064 Mod 97-10 nachgerechnet; nur am Kunden, nicht am Auftrag.
5. Am Auftrag „Leistung für das Unternehmen des Kunden“: leer = wie der Kunde, ja, nein -- der Auftrag geht vor. Nach der Schlussrechnung gesperrt wie die
   übrigen Auftragsdaten.
6. Pflicht: Unternehmer (bzw. Auftrag „ja“) mit Land Deutschland -> Pflicht; kein Unternehmer bzw. Auftrag „nein“ -> keine; Sitz im Ausland -> keine; Land ohne
   bekannten Code oder Kunde ungeklärt -> ungeklärt. Maßgeblich ist das Land im Kundenstamm. Kleinbeträge zählen mit (B4).
7. Beim Festschreiben friert jede Rechnung -- jede Art, auch Abschläge -- Anschrift einzeln (vom Auftrag), Pflicht mit Grund (höchstens 255 Zeichen),
   USt-IdNr und Leitweg-ID des Kunden ein.
8. Ein Storno übernimmt Anschrift und E-Rechnungs-Angaben der stornierten Rechnung (er korrigiert genau sie); ist sie vor 1.12.0 festgeschrieben (ohne
   Angabe), gilt ihr Kunde von jetzt.
9. Die Anschrift einzeln am Auftrag entsteht an derselben Stelle wie der Text (Beauftragen, Kundenwechsel). Bestand: nur wo der Text genau der Anschrift des
   Kunden entspricht, sonst leer (die Prüfliste sagt „nur als Text“). Festgeschriebene Rechnungen von vor 1.12.0 bleiben ohne.
10. Kategorie je Steuerschlüssel nach UNTDID 5305 (S, Z, E, AE, K, G, O); S nur über 0 %, jede andere nur mit 0 %; leer = noch nicht festgelegt. Vorgaben und
    Bestand: Satz über 0 -> S, „13b“ im Namen -> AE, „solar“ -> Z, sonst leer. AE und Z bestätigt das Steuerbüro (S5, S6).
11. Steuerschlüssel ändern bleibt ein volles Formular: die Kategorie ist Pflichtfeld des PUT (fehlt sie, 422; leer erlaubt). Anlegen ohne Kategorie = leer.
12. Codes der Einheiten in einer eigenen Tabelle (Text wie in den Positionen -> Code), 15 Vorgaben; Code 2–3 Großbuchstaben oder Ziffern (klein wird groß, keine
    Prüfung gegen die Liste von Rec 20), leer entfernt ihn. Ändern Admin und Büro – Finanzen, lesen jedes Büro.
13. Die Liste der Einheiten zeigt jede mit Code, aus der Auswahlliste „Mengeneinheiten“ und aus den Positionen von Aufträgen und Rechnungen.
14. Prüfliste im Entwurf: Firmendaten (Name, Straße, PLZ, Ort, E-Mail, Telefon, IBAN, Land mit Code, USt-IdNr oder Steuernummer; BIC nicht, B9), Kunde ungeklärt
    (nur wenn der Auftrag nicht entscheidet), Anschrift, Kategorie, § 13b ohne USt-IdNr, Einheit ohne Code. In E1 nur ein Hinweis, das Festschreiben sperrt nicht.
15. Karte „E-Rechnung“ an jeder Rechnung: festgeschrieben das Eingefrorene, vor 1.12.0 „ohne Angabe“; im Entwurf der Stand jetzt und die Prüfliste.
16. „Vorschlag übernehmen“ in den Einstellungen: jedes Büro (wie die Stammdaten in der Kundenakte); unbekannt 404, im Archiv 409, je für die ganze Anfrage; Kunden
    im Archiv stehen nicht in der Liste.
17. Karte und Prüfliste nur als Text (textContent), nie als HTML.
18. Zu lange Eingaben (USt-IdNr, Leitweg-ID, Status, Kategorie, Code) lehnt der Server wie jedes Feld mit Feld und Grenze ab, vor der fachlichen Prüfung.
19. Keine Abfrage der USt-IdNr beim BZSt und kein Kontakt „Buchhaltung“ in E1 -- der Kontakt kommt mit dem XML (E2).

### Tests und Prüfung (angepasste Erwartungen)

- `test_v144_tax_keys` (zwei Aufrufe von `update_tax_key()`): alt ohne Kategorie; neu mit `ust_kategorie` („S“ bzw. „AE“), dazu die Prüfung, dass sie gespeichert ist.
- `test_v540_einstellungen_mit_geld` (PUT eines Steuerschlüssels): alt `{"label", "vat_rate"}`; neu dazu `"ust_kategorie": "S"`.
- `test_v325_quote_order_copy_fields`: neu eingeordnet die Anschrift einzeln und `fuer_unternehmen` (je `eigen`).
- `test_v364_feste_werte_spaltenlaenge`: neu `customers.ust_status`, `invoices.e_rechnung`, `tax_keys.ust_kategorie` (feste Werte), `einheit_codes.*` (Vorgaben),
  PLZ an Auftrag und Rechnung.
- `test_v373_zugehoerigkeit_struktur`: `ust_id`, `leitweg_id` als Text (STAMMDATEN), `customer_ids` von „Vorschlag übernehmen“ in FREI.
- `tests/vorlagen_html.py::TEXT_IDS`: neu `ust_id`, `kunde_ust_id`, `leitweg_id`, `kunde_leitweg_id`.
- `test_v799_portal_rechte`: `einheit_codes` in KEIN_ZUGRIFF.
- `klicktest_kundenakte`: alt „Kundennummer, Kategorie, Verbraucher, Zahlungsbedingung, Rechnungen an, Interne Notiz“; neu nach „Verbraucher“ „Umsatzsteuerlich“.
- `test_v417_neue_ordnung::test_menue_der_einstellungen_je_rolle` und `klicktest_neue_ordnung` (Menü, Überschriften): alt Finanzen „Nummernkreise, Steuer,
  Zahlungsbedingungen, Mahnwesen“; neu nach „Steuer“ „E-Rechnung“, im Klicktest dazu die Überschrift des Bereichs `e-rechnung`.
- `test_v333_auswahl_inaktiv::test_auftrag_speichern_mit_unveraendertem_inaktivem_sachbearbeiter`: die Werte der Oberfläche neu mit `fuer_unternehmen: None`
  (der Test schickt genau die Schlüssel, die `saveOrder()` schickt).
- `test_v381_zahlungen_migration` (SQLite und PostgreSQL): nur der Aufbau -- die Rechnung lädt auf dem Stand BIS ohne die Spalten der E-Rechnung
  (`tests/bestand_alt.py::rechnung_vor_1_12_0()`); Soll unverändert.
- `test_v861_portal_freigabe_auftrag::test_migration_auf_einem_bestand_*`: nur der Aufbau -- Kunde, Projekt, Angebot und Auftrag als Core-Insert
  (`tests/bestand_alt.py::auftrag_mit_nummer()`), weil das ORM von heute die neuen Spalten schreibt; Soll unverändert.
- Die Historie nennt „umsatzsteuerlich“ und „E-Rechnung“ lesbar (`app/verlauf_namen.py`, „Unternehmer“, „Pflicht“ …) -- `test_v436` war ohne das rot
  (`customers.ust_status`, `invoices.e_rechnung` roh), Soll unverändert.

### Gegenproben 1.12.0

| Nr. | Festlegung | Gegenprobe | Ergebnis |
|---|---|---|---|
| G1 | 1 | Vorgabe beim Anlegen „kein_unternehmer“ | test_v889 rot |
| G1b | 1 | Migration mit server_default „unternehmer“ | test_v889 (PostgreSQL) rot |
| G1c | 1 | `ust_status` nicht in NOT_NULL | test_v889 rot |
| G2 | 2 | WEG nicht in der Liste | test_v889 rot |
| G2b | 2 | Vorschlag auch für festgelegte Kunden | test_v889 rot |
| G3 | 3 | DE ohne Prüfung der 9 Ziffern | test_v889 rot (3) |
| G4 | 4 | Prüfziffer nicht verglichen | test_v889 rot (2) |
| G5 | 5 | Auftrag zählt nicht | test_v889 rot (4) |
| G5b | 5 | Akte sendet `fuer_unternehmen` nicht | test_v889 rot |
| G6 | 6 | ohne Prüfung des Lands | test_v889 rot |
| G7 | 7 | Festschreiben friert nichts ein | test_v889 rot |
| G8 | 8 | Storno nach dem Kunden von jetzt | test_v889 rot |
| G8b | 8 | Storno ohne Anschrift der stornierten Rechnung | test_v889 rot |
| G9 | 9 | Schnappschuss ohne Straße | test_v889 rot |
| G9b | 9 | Migration ohne Vergleich mit dem Text | test_v889 rot |
| G10 | 10 | S auch mit 0 % | test_v889 rot (2) |
| G10b | 10 | Migration ohne „13b“ -> AE | test_v889 rot |
| G11 | 11 | Kategorie im PUT mit Vorgabe | test_v889 rot |
| G12 | 12 | Code ohne Format | test_v889 rot (2) |
| G12b | 12 | Codes ändern jedes Büro | test_v889 rot |
| G13 | 13 | Positionen zählen nicht | test_v889 rot |
| G14 | 14 | ohne „Kunde ungeklärt“ | test_v889 rot |
| G14b | 14 | BIC verlangt | test_v889 rot |
| G14c | 14 | Prüfliste sperrt das Festschreiben | test_v889 rot |
| G15 | 15 | festgeschrieben vor 1.12.0 ohne Text | test_v889 rot |
| G16 | 16 | Archiv nicht geprüft | test_v889 rot |
| G16b | 16 | Liste mit Kunden im Archiv | test_v889 rot |
| G17 | 17 | Prüfliste über innerHTML | test_v889 rot |
| G18 | 18 | Prüfung vor der Länge (BeforeValidator, der erste Entwurf) | test_v750 rot (9 Fälle) |
| – | 19 | keine Gegenprobe: Entscheidung, nichts gebaut | – |
| G19 | – | Historie ohne die Bezeichnungen von „umsatzsteuerlich“ und „E-Rechnung“ (so im ersten Lauf vor dem Commit) | test_v436 rot (6 Werte) |
| K1 | 1, 2 | Kundenakte sendet `ust_status` aus dem Dialog nicht | klicktest_e_rechnung_e1 rot (7 Prüfungen) |
| K2 | 5 | Akte sendet `fuer_unternehmen` nicht | klicktest_e_rechnung_e1 rot (2) |
| K3 | 14, 17 | Karte ohne die Zeilen der Prüfliste | klicktest_e_rechnung_e1 rot |
| K4 | 12 | Codes für Büro – Auftrag nicht gesperrt | klicktest_e_rechnung_e1 rot |
| K5 | 10, 11 | Editor des Steuerschlüssels zeigt die Kategorie nicht | klicktest_e_rechnung_e1 rot |

Jede Gegenprobe mit Marker GEGENPROBE in einer eigenen Arbeitskopie, danach byte-genau zurück (SHA-256 verglichen). G15 lief zuerst mit dem Marker als
Kommentar mitten in einer Zeile -- das war ein Syntaxfehler (ERROR, nicht rot) und zählt nicht; wiederholt mit dem Marker als Text in derselben Zeile: rot.
