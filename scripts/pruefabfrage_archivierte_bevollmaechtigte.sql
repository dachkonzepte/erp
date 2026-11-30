-- Prüfabfrage festgehaltene Vollmachten archivierter Beteiligter (seit 1.11.58, Entscheidung 30.11.2026). NUR LESEN -- ändert nichts.
--
-- Aufruf auf dem Server (PostgreSQL) nach dem Einspielen, z. B.:
--     sudo -u postgres psql -d dachkonzepte -tAX < /home/tobias/erp/scripts/pruefabfrage_archivierte_bevollmaechtigte.sql
--
-- Seit 1.11.58 zählt ein archivierter Beteiligter nicht als empfangsbevollmächtigt -- per E-Mail und bei der nachgetragenen Zustellung, maßgeblich der
-- Stand beim Versand bzw. beim Nachtragen. Eine schon festgehaltene Vollmacht bleibt (Versandprotokoll und Ablage sind unveränderlich, Regel 21); ein
-- späteres Archivieren ändert keinen festgehaltenen Zugang. Diese Abfrage zählt den Bestand: Einträge mit einer festgehaltenen Vollmacht eines Kontakts,
-- der beim Versand bzw. Nachtragen schon archiviert war (archived_at nicht nach dem Anlegen des Eintrags; heute archiviert). Eine Näherung: wer zwischendurch
-- zurückgeholt und wieder archiviert wurde, trägt das spätere Datum; ein inzwischen entfernter Beteiligter fehlt.
--
-- Ergebnis 1: Einträge mit einer solchen Vollmacht | davon solche, die nur durch sie beim Auftraggeber ankamen (nicht an den Auftraggeber bzw. seine
--             Adresse, keine Vollmacht eines nicht archivierten Beteiligten, per E-Mail kein „Empfang bestätigt“) -- nach der Regel von 1.11.58 wären sie
--             nicht zugegangen.
-- Ergebnis 2: diese Einträge mit Art, Nummer, Weg und Anlage (UTC) -- ohne Namen und Adressen.
-- Ist die zweite Zahl 0, ist nichts zu tun. Sonst entscheidet der Betrieb, ob es dabei bleibt.

WITH v AS (
  SELECT DISTINCT d.id, d.document_type, d.document_number, d.channel, d.created_at, d.delivered_to_client
  FROM dispatch_authorizations da
  JOIN email_dispatches d ON d.id = da.dispatch_id
  JOIN project_participants pp ON pp.id = da.participant_id
  JOIN contacts ct ON ct.id = pp.contact_id
  WHERE d.status = 'gesendet' AND ct.archived = TRUE AND (ct.archived_at IS NULL OR ct.archived_at <= d.created_at)
    AND NOT EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = d.id AND eo.outcome = 'unzustellbar')
), z AS (
  SELECT v.*,
    CASE WHEN v.delivered_to_client = FALSE
      AND NOT EXISTS (
        SELECT 1 FROM dispatch_authorizations da2
        JOIN project_participants pp2 ON pp2.id = da2.participant_id
        JOIN contacts ct2 ON ct2.id = pp2.contact_id
        WHERE da2.dispatch_id = v.id AND NOT (ct2.archived = TRUE AND (ct2.archived_at IS NULL OR ct2.archived_at <= v.created_at)))
      AND NOT (v.channel IN ('smtp', 'graph_oauth2')
               AND EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = v.id AND eo.outcome = 'empfangen'))
    THEN 1 ELSE 0 END AS nur_durch_sie
  FROM v
)
SELECT COUNT(*) AS eintraege_mit_vollmacht_archivierter, COALESCE(SUM(nur_durch_sie), 0) AS nur_durch_sie_zugegangen
FROM z;

WITH v AS (
  SELECT DISTINCT d.id, d.document_type, d.document_number, d.channel, d.created_at, d.delivered_to_client
  FROM dispatch_authorizations da
  JOIN email_dispatches d ON d.id = da.dispatch_id
  JOIN project_participants pp ON pp.id = da.participant_id
  JOIN contacts ct ON ct.id = pp.contact_id
  WHERE d.status = 'gesendet' AND ct.archived = TRUE AND (ct.archived_at IS NULL OR ct.archived_at <= d.created_at)
    AND NOT EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = d.id AND eo.outcome = 'unzustellbar')
)
SELECT v.document_type AS art, v.document_number AS nummer, v.channel AS weg, v.created_at AS angelegt_utc
FROM v
WHERE v.delivered_to_client = FALSE
  AND NOT EXISTS (
    SELECT 1 FROM dispatch_authorizations da2
    JOIN project_participants pp2 ON pp2.id = da2.participant_id
    JOIN contacts ct2 ON ct2.id = pp2.contact_id
    WHERE da2.dispatch_id = v.id AND NOT (ct2.archived = TRUE AND (ct2.archived_at IS NULL OR ct2.archived_at <= v.created_at)))
  AND NOT (v.channel IN ('smtp', 'graph_oauth2')
           AND EXISTS (SELECT 1 FROM dispatch_outcomes eo WHERE eo.dispatch_id = v.id AND eo.outcome = 'empfangen'))
ORDER BY v.created_at, v.id;
