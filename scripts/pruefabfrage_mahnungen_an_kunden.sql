-- Prüfabfrage Mahnungen per E-Mail an eine andere Adresse (seit 1.11.55, Nebenbefund N2). NUR LESEN -- ändert nichts.
--
-- Aufruf auf dem Server (PostgreSQL) nach dem Einspielen von 1.11.55, z. B.:
--     psql -d dachkonzepte -f scripts/pruefabfrage_mahnungen_an_kunden.sql
--
-- Seit 1.11.55 gilt eine Mahnung per E-Mail nur als hinausgegangen (Mahnstufe erreicht), wenn unter An eine Adresse des Kunden aus
-- dem Kundenstamm stand -- festgehalten beim Versand (email_dispatches.delivered_to_client). Mails von vor 1.11.55 tragen nichts und
-- zählen wie bisher. Diese Abfrage zeigt, ob es im Bestand Mails von Mahnungen gibt, unter deren An die Adresse des Kunden HEUTE nicht
-- steht -- eine Näherung: verglichen wird mit der Adresse von heute (die beim Versand kennt niemand mehr) und als Teiltext.
-- Ist die zweite Zahl 0, ist nichts zu tun. Sonst entscheidet der Betrieb, ob es dabei bleibt (die Liste darunter nennt die Mahnungen).
--
-- Ergebnis 1: Mails von Mahnungen ohne Vermerk (vor 1.11.55) | davon ohne die Adresse des Kunden von heute unter An.
-- Ergebnis 2: diese Mahnungen mit Nummer, Stufe und Tag des Versands -- ohne Namen und Adressen.

SELECT COUNT(*) AS mails_vor_1_11_55,
       SUM(CASE WHEN c.email IS NULL OR TRIM(c.email) = ''
                     OR LOWER(d.to_recipients) NOT LIKE '%' || LOWER(TRIM(c.email)) || '%' THEN 1 ELSE 0 END) AS ohne_adresse_des_kunden
FROM email_dispatches d
JOIN reminders r ON r.id = d.document_id
JOIN invoices i ON i.id = r.invoice_id
LEFT JOIN orders o ON o.id = i.order_id
LEFT JOIN customers c ON c.id = COALESCE(i.customer_id, o.customer_id)
WHERE d.document_type = 'mahnung' AND d.status = 'gesendet' AND d.channel IN ('smtp', 'graph_oauth2')
  AND d.delivered_to_client IS NULL;

SELECT r.reminder_number AS mahnung, r.level AS stufe, d.finished_at AS versendet_utc
FROM email_dispatches d
JOIN reminders r ON r.id = d.document_id
JOIN invoices i ON i.id = r.invoice_id
LEFT JOIN orders o ON o.id = i.order_id
LEFT JOIN customers c ON c.id = COALESCE(i.customer_id, o.customer_id)
WHERE d.document_type = 'mahnung' AND d.status = 'gesendet' AND d.channel IN ('smtp', 'graph_oauth2')
  AND d.delivered_to_client IS NULL
  AND (c.email IS NULL OR TRIM(c.email) = '' OR LOWER(d.to_recipients) NOT LIKE '%' || LOWER(TRIM(c.email)) || '%')
ORDER BY d.finished_at, d.id;
