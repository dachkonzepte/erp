-- Prüfabfrage Mahnungen per E-Mail ohne Zugang (seit 1.11.55, Nebenbefund N2; angepasst 1.11.56). NUR LESEN -- ändert nichts.
--
-- Aufruf auf dem Server (PostgreSQL) nach dem Einspielen, z. B.:
--     sudo -u postgres psql -d dachkonzepte -tAX < /home/tobias/erp/scripts/pruefabfrage_mahnungen_an_kunden.sql
--
-- Seit 1.11.56 gilt eine Mahnung per E-Mail als hinausgegangen (Mahnstufe erreicht), wenn unter An eine Adresse des Kunden (Feld „E-Mail“ oder
-- „E-Mail 2“) oder eines empfangsbevollmächtigten Beteiligten des Projekts stand -- festgehalten beim Versand (email_dispatches.delivered_to_client,
-- die Vollmacht in dispatch_authorizations) --, sonst ab „Empfang bestätigt“. Mails von vor 1.11.55 tragen keinen Vermerk und zählen wie bisher; Mails
-- aus 1.11.55 tragen den Vermerk nach der Regel von 1.11.55 (nur „E-Mail“, keine Vollmacht) und behalten ihn.
-- Eine Näherung: verglichen wird mit den Adressen von HEUTE (die beim Versand kennt niemand mehr) und als Teiltext. Als unzustellbar vermerkte Mails
-- zählen ohnehin nicht und fehlen hier.
--
-- Ergebnis 1: Mails ohne Vermerk (vor 1.11.55) | davon ohne eine dieser Adressen von heute unter An und ohne „Empfang bestätigt“.
-- Ergebnis 2: diese Mahnungen mit Nummer, Stufe und Versand (UTC) -- ohne Namen und Adressen.
-- Ergebnis 3: Mails mit dem Vermerk „nicht an den Kunden“ (aus 1.11.55, ohne Vollmacht) | davon mit „E-Mail 2“ oder einem Empfangsbevollmächtigten von
--             heute unter An und ohne „Empfang bestätigt“ -- nach der Regel von 1.11.56 hätten sie gezählt, ihr Vermerk bleibt.
-- Ergebnis 4: diese Mahnungen mit Nummer, Stufe und Versand (UTC).
-- Sind die zweite Zahl in Ergebnis 1 und in Ergebnis 3 je 0, ist nichts zu tun. Sonst entscheidet der Betrieb, ob es dabei bleibt.

WITH m AS (
  SELECT d.id, d.delivered_to_client, d.finished_at, r.reminder_number, r.level, LOWER(d.to_recipients) AS an,
         c.email AS e1, c.email_2 AS e2, o.project_id
  FROM email_dispatches d
  JOIN reminders r ON r.id = d.document_id
  JOIN invoices i ON i.id = r.invoice_id
  LEFT JOIN orders o ON o.id = i.order_id
  LEFT JOIN customers c ON c.id = COALESCE(i.customer_id, o.customer_id)
  WHERE d.document_type = 'mahnung' AND d.status = 'gesendet' AND d.channel IN ('smtp', 'graph_oauth2')
    AND NOT EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = d.id AND eo.outcome = 'unzustellbar')
), z AS (
  SELECT m.id, m.delivered_to_client, m.finished_at, m.reminder_number, m.level,
    CASE WHEN TRIM(COALESCE(m.e1, '')) <> '' AND m.an LIKE '%' || LOWER(TRIM(m.e1)) || '%' THEN 1 ELSE 0 END AS mit_e1,
    CASE WHEN TRIM(COALESCE(m.e2, '')) <> '' AND m.an LIKE '%' || LOWER(TRIM(m.e2)) || '%' THEN 1 ELSE 0 END AS mit_e2,
    CASE WHEN EXISTS (
      SELECT 1 FROM project_participants pp JOIN contacts ct ON ct.id = pp.contact_id
      LEFT JOIN customers cu ON cu.id = ct.customer_id LEFT JOIN suppliers su ON su.id = ct.supplier_id
      WHERE pp.project_id = m.project_id AND pp.authorized_recipient = TRUE
        AND TRIM(COALESCE(CASE WHEN ct.customer_id IS NOT NULL THEN cu.email WHEN ct.supplier_id IS NOT NULL THEN su.email ELSE ct.email END, '')) <> ''
        AND m.an LIKE '%' || LOWER(TRIM(CASE WHEN ct.customer_id IS NOT NULL THEN cu.email WHEN ct.supplier_id IS NOT NULL THEN su.email ELSE ct.email END)) || '%'
    ) THEN 1 ELSE 0 END AS mit_vollmacht,
    CASE WHEN EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = m.id AND eo.outcome = 'empfangen') THEN 1 ELSE 0 END AS bestaetigt,
    CASE WHEN EXISTS (SELECT 1 FROM dispatch_authorizations da WHERE da.dispatch_id = m.id) THEN 1 ELSE 0 END AS festgehalten
  FROM m
)
SELECT COUNT(*) AS mails_vor_1_11_55,
       COALESCE(SUM(CASE WHEN mit_e1 + mit_e2 + mit_vollmacht + bestaetigt = 0 THEN 1 ELSE 0 END), 0) AS ohne_zugangsadresse
FROM z WHERE delivered_to_client IS NULL;

WITH m AS (
  SELECT d.id, d.delivered_to_client, d.finished_at, r.reminder_number, r.level, LOWER(d.to_recipients) AS an,
         c.email AS e1, c.email_2 AS e2, o.project_id
  FROM email_dispatches d
  JOIN reminders r ON r.id = d.document_id
  JOIN invoices i ON i.id = r.invoice_id
  LEFT JOIN orders o ON o.id = i.order_id
  LEFT JOIN customers c ON c.id = COALESCE(i.customer_id, o.customer_id)
  WHERE d.document_type = 'mahnung' AND d.status = 'gesendet' AND d.channel IN ('smtp', 'graph_oauth2')
    AND NOT EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = d.id AND eo.outcome = 'unzustellbar')
), z AS (
  SELECT m.id, m.delivered_to_client, m.finished_at, m.reminder_number, m.level,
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
SELECT reminder_number AS mahnung, level AS stufe, finished_at AS versendet_utc
FROM z WHERE delivered_to_client IS NULL AND mit_e1 + mit_e2 + mit_vollmacht + bestaetigt = 0
ORDER BY finished_at, id;

WITH m AS (
  SELECT d.id, d.delivered_to_client, d.finished_at, r.reminder_number, r.level, LOWER(d.to_recipients) AS an,
         c.email_2 AS e2, o.project_id
  FROM email_dispatches d
  JOIN reminders r ON r.id = d.document_id
  JOIN invoices i ON i.id = r.invoice_id
  LEFT JOIN orders o ON o.id = i.order_id
  LEFT JOIN customers c ON c.id = COALESCE(i.customer_id, o.customer_id)
  WHERE d.document_type = 'mahnung' AND d.status = 'gesendet' AND d.channel IN ('smtp', 'graph_oauth2')
    AND d.delivered_to_client = FALSE
    AND NOT EXISTS (SELECT 1 FROM dispatch_authorizations da WHERE da.dispatch_id = d.id)
    AND NOT EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = d.id)
), z AS (
  SELECT m.id, m.finished_at, m.reminder_number, m.level,
    CASE WHEN TRIM(COALESCE(m.e2, '')) <> '' AND m.an LIKE '%' || LOWER(TRIM(m.e2)) || '%' THEN 1 ELSE 0 END AS mit_e2,
    CASE WHEN EXISTS (
      SELECT 1 FROM project_participants pp JOIN contacts ct ON ct.id = pp.contact_id
      LEFT JOIN customers cu ON cu.id = ct.customer_id LEFT JOIN suppliers su ON su.id = ct.supplier_id
      WHERE pp.project_id = m.project_id AND pp.authorized_recipient = TRUE
        AND TRIM(COALESCE(CASE WHEN ct.customer_id IS NOT NULL THEN cu.email WHEN ct.supplier_id IS NOT NULL THEN su.email ELSE ct.email END, '')) <> ''
        AND m.an LIKE '%' || LOWER(TRIM(CASE WHEN ct.customer_id IS NOT NULL THEN cu.email WHEN ct.supplier_id IS NOT NULL THEN su.email ELSE ct.email END)) || '%'
    ) THEN 1 ELSE 0 END AS mit_vollmacht
  FROM m
)
SELECT COUNT(*) AS mails_mit_vermerk_nicht_an_den_kunden,
       COALESCE(SUM(CASE WHEN mit_e2 + mit_vollmacht > 0 THEN 1 ELSE 0 END), 0) AS haetten_nach_1_11_56_gezaehlt
FROM z;

WITH m AS (
  SELECT d.id, d.finished_at, r.reminder_number, r.level, LOWER(d.to_recipients) AS an, c.email_2 AS e2, o.project_id
  FROM email_dispatches d
  JOIN reminders r ON r.id = d.document_id
  JOIN invoices i ON i.id = r.invoice_id
  LEFT JOIN orders o ON o.id = i.order_id
  LEFT JOIN customers c ON c.id = COALESCE(i.customer_id, o.customer_id)
  WHERE d.document_type = 'mahnung' AND d.status = 'gesendet' AND d.channel IN ('smtp', 'graph_oauth2')
    AND d.delivered_to_client = FALSE
    AND NOT EXISTS (SELECT 1 FROM dispatch_authorizations da WHERE da.dispatch_id = d.id)
    AND NOT EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = d.id)
), z AS (
  SELECT m.id, m.finished_at, m.reminder_number, m.level,
    CASE WHEN TRIM(COALESCE(m.e2, '')) <> '' AND m.an LIKE '%' || LOWER(TRIM(m.e2)) || '%' THEN 1 ELSE 0 END AS mit_e2,
    CASE WHEN EXISTS (
      SELECT 1 FROM project_participants pp JOIN contacts ct ON ct.id = pp.contact_id
      LEFT JOIN customers cu ON cu.id = ct.customer_id LEFT JOIN suppliers su ON su.id = ct.supplier_id
      WHERE pp.project_id = m.project_id AND pp.authorized_recipient = TRUE
        AND TRIM(COALESCE(CASE WHEN ct.customer_id IS NOT NULL THEN cu.email WHEN ct.supplier_id IS NOT NULL THEN su.email ELSE ct.email END, '')) <> ''
        AND m.an LIKE '%' || LOWER(TRIM(CASE WHEN ct.customer_id IS NOT NULL THEN cu.email WHEN ct.supplier_id IS NOT NULL THEN su.email ELSE ct.email END)) || '%'
    ) THEN 1 ELSE 0 END AS mit_vollmacht
  FROM m
)
SELECT reminder_number AS mahnung, level AS stufe, finished_at AS versendet_utc
FROM z WHERE mit_e2 + mit_vollmacht > 0
ORDER BY finished_at, id;
