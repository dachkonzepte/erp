-- Prüfabfrage Rechnungen per E-Mail ohne Zugang (seit 1.11.57, Entscheidung 30.11.2026). NUR LESEN -- ändert nichts.
--
-- Aufruf auf dem Server (PostgreSQL) nach dem Einspielen, z. B.:
--     sudo -u postgres psql -d dachkonzepte -tAX < /home/tobias/erp/scripts/pruefabfrage_rechnungen_an_kunden.sql
--
-- Seit 1.11.57 gilt eine Rechnung (auch ein Storno) per E-Mail als beim Kunden zugegangen, wenn unter An eine Adresse des Kunden (Feld „E-Mail“
-- oder „E-Mail 2“) oder eines empfangsbevollmächtigten Beteiligten des Projekts stand -- festgehalten beim Versand -- , sonst ab „Empfang
-- bestätigt“. Der Zugang zählt für die 30-Tage-Regel des Verzugsbeginns und die Freigabe im Kundenportal. Mails von vor 1.11.57 tragen keinen
-- Vermerk und zählen wie bisher. Eine Näherung: verglichen wird mit den Adressen von HEUTE und als Teiltext. Als unzustellbar vermerkte Mails fehlen.
--
-- Ergebnis 1: Mails von Rechnungen ohne Vermerk (vor 1.11.57) | davon ohne eine dieser Adressen von heute unter An und ohne „Empfang bestätigt“.
-- Ergebnis 2: diese Rechnungen mit Nummer, Art und Versand (UTC) -- ohne Namen und Adressen.
-- Ist die zweite Zahl 0, ist nichts zu tun. Sonst entscheidet der Betrieb, ob es dabei bleibt.

WITH m AS (
  SELECT d.id, d.delivered_to_client, d.finished_at, i.invoice_number, i.invoice_type, LOWER(d.to_recipients) AS an,
         c.email AS e1, c.email_2 AS e2, o.project_id
  FROM email_dispatches d
  JOIN invoices i ON i.id = d.document_id
  LEFT JOIN orders o ON o.id = i.order_id
  LEFT JOIN customers c ON c.id = COALESCE(i.customer_id, o.customer_id)
  WHERE d.document_type = 'rechnung' AND d.status = 'gesendet' AND d.channel IN ('smtp', 'graph_oauth2')
    AND NOT EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = d.id AND eo.outcome = 'unzustellbar')
), z AS (
  SELECT m.id, m.delivered_to_client, m.finished_at, m.invoice_number, m.invoice_type,
    CASE WHEN TRIM(COALESCE(m.e1, '')) <> '' AND m.an LIKE '%' || LOWER(TRIM(m.e1)) || '%' THEN 1 ELSE 0 END AS mit_e1,
    CASE WHEN TRIM(COALESCE(m.e2, '')) <> '' AND m.an LIKE '%' || LOWER(TRIM(m.e2)) || '%' THEN 1 ELSE 0 END AS mit_e2,
    CASE WHEN EXISTS (
      SELECT 1 FROM project_participants pp JOIN contacts ct ON ct.id = pp.contact_id
      LEFT JOIN customers cu ON cu.id = ct.customer_id LEFT JOIN suppliers su ON su.id = ct.supplier_id
      WHERE pp.project_id = m.project_id AND pp.authorized_recipient = TRUE
        AND TRIM(COALESCE(CASE WHEN ct.customer_id IS NOT NULL THEN cu.email WHEN ct.supplier_id IS NOT NULL THEN su.email ELSE ct.email END, '')) <> ''
        AND m.an LIKE '%' || LOWER(TRIM(CASE WHEN ct.customer_id IS NOT NULL THEN cu.email WHEN ct.supplier_id IS NOT NULL THEN su.email ELSE ct.email END)) || '%'
    ) THEN 1 ELSE 0 END AS mit_vollmacht,
    CASE WHEN EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = m.id AND eo.outcome = 'empfangen') THEN 1 ELSE 0 END AS bestaetigt
  FROM m
)
SELECT COUNT(*) AS mails_vor_1_11_57,
       COALESCE(SUM(CASE WHEN mit_e1 + mit_e2 + mit_vollmacht + bestaetigt = 0 THEN 1 ELSE 0 END), 0) AS ohne_zugangsadresse
FROM z WHERE delivered_to_client IS NULL;

WITH m AS (
  SELECT d.id, d.delivered_to_client, d.finished_at, i.invoice_number, i.invoice_type, LOWER(d.to_recipients) AS an,
         c.email AS e1, c.email_2 AS e2, o.project_id
  FROM email_dispatches d
  JOIN invoices i ON i.id = d.document_id
  LEFT JOIN orders o ON o.id = i.order_id
  LEFT JOIN customers c ON c.id = COALESCE(i.customer_id, o.customer_id)
  WHERE d.document_type = 'rechnung' AND d.status = 'gesendet' AND d.channel IN ('smtp', 'graph_oauth2')
    AND NOT EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = d.id AND eo.outcome = 'unzustellbar')
), z AS (
  SELECT m.id, m.delivered_to_client, m.finished_at, m.invoice_number, m.invoice_type,
    CASE WHEN TRIM(COALESCE(m.e1, '')) <> '' AND m.an LIKE '%' || LOWER(TRIM(m.e1)) || '%' THEN 1 ELSE 0 END AS mit_e1,
    CASE WHEN TRIM(COALESCE(m.e2, '')) <> '' AND m.an LIKE '%' || LOWER(TRIM(m.e2)) || '%' THEN 1 ELSE 0 END AS mit_e2,
    CASE WHEN EXISTS (
      SELECT 1 FROM project_participants pp JOIN contacts ct ON ct.id = pp.contact_id
      LEFT JOIN customers cu ON cu.id = ct.customer_id LEFT JOIN suppliers su ON su.id = ct.supplier_id
      WHERE pp.project_id = m.project_id AND pp.authorized_recipient = TRUE
        AND TRIM(COALESCE(CASE WHEN ct.customer_id IS NOT NULL THEN cu.email WHEN ct.supplier_id IS NOT NULL THEN su.email ELSE ct.email END, '')) <> ''
        AND m.an LIKE '%' || LOWER(TRIM(CASE WHEN ct.customer_id IS NOT NULL THEN cu.email WHEN ct.supplier_id IS NOT NULL THEN su.email ELSE ct.email END)) || '%'
    ) THEN 1 ELSE 0 END AS mit_vollmacht,
    CASE WHEN EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = m.id AND eo.outcome = 'empfangen') THEN 1 ELSE 0 END AS bestaetigt
  FROM m
)
SELECT invoice_number AS rechnung, invoice_type AS art, finished_at AS versendet_utc
FROM z WHERE delivered_to_client IS NULL AND mit_e1 + mit_e2 + mit_vollmacht + bestaetigt = 0
ORDER BY finished_at, id;
