"""portal_unterlagen_storniert -- der Hinweis „Auftrag storniert am …“ an der Gruppe im Kundenportal (seit 1.11.99, Arbeitsliste Nr. 9)

Entscheidung des Betriebs vom 11.12.2026 (Befund Arbeitsliste, Nr. 9): die Unterlagen eines später stornierten Auftrags bleiben im Portal sichtbar; an
ihrer Gruppe steht „Auftrag storniert am TT.MM.JJJJ“. portal_unterlagen() gibt dafür je Zeile zwei Spalten mehr zurück: storniert (der Auftrag der Gruppe
ist heute storniert) und storniert_am (Tag des jüngsten Übergangs nach „storniert“ in order_status_changes, in Europe/Berlin; leer ohne Historie -- vor
1.9.124 storniert). Wer was sieht, bleibt unverändert (die Kette prüft den Status eines Auftrags nirgends).

Die Rückgabe ändert sich, deshalb DROP FUNCTION vor dem CREATE (CREATE OR REPLACE darf die Rückgabe nicht ändern). Mit der Funktion geht das Recht des
Benutzers des Portals, sie aufzurufen -- scripts/portal_rechte.py --setzen gibt es neu (update.sh nach jeder Migration, vor dem Neustart). Der Text steht
wörtlich wie in app/portal/unterlagen.py (ANWEISUNGEN; tests/test_v821_portal_unterlagen.py vergleicht). Nur unter PostgreSQL; unter SQLite gibt es die
Funktionen nicht.

downgrade(): wieder DROP, dann die Fassung von vorher (VORHER, aus e9c3b5a7d1f4) -- danach ebenso scripts/portal_rechte.py --setzen.

Revision ID: b3d7f1a9c5e2
Revises: c4a8e2f6b9d1
Create Date: 2026-12-11

"""
import re

from alembic import op


# revision identifiers, used by Alembic.
revision = 'b3d7f1a9c5e2'
down_revision = 'c4a8e2f6b9d1'
branch_labels = None
depends_on = None

DROP_VORHER = "DROP FUNCTION IF EXISTS portal_unterlagen(text)"

ANWEISUNGEN = (
    "CREATE OR REPLACE FUNCTION portal_unterlagen(p_sitzung text)\nRETURNS TABLE (ergebnis text, minuten integer, freigabe integer, art text, titel text, datum date, typ text, groesse integer, auftrag text,\n  betreff text, objekt text, storniert boolean, storniert_am date) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, @SCHEMA@, pg_temp AS $$\n#variable_conflict use_column\nDECLARE\n  v_zugang integer;\n  v_sitzung integer;\n  v_kunde integer;\n  v_rest integer;\nBEGIN\n  SELECT k.zugang, k.sitzung, k.kunde INTO v_zugang, v_sitzung, v_kunde FROM portal_kunde_der_sitzung(p_sitzung) k;\n  IF v_sitzung IS NULL THEN\n    RETURN QUERY SELECT 'ungueltig'::text, NULL::integer, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text, NULL::boolean, NULL::date;\n    RETURN;\n  END IF;\n  v_rest := portal_bremse('liste:s:' || v_sitzung, 120, interval '1 hour');\n  IF v_rest > 0 THEN\n    PERFORM portal_protokoll(v_zugang, v_sitzung, 'unterlagen', 'bremse');\n    RETURN QUERY SELECT 'bremse'::text, v_rest, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text, NULL::boolean, NULL::date;\n    RETURN;\n  END IF;\n  PERFORM portal_protokoll(v_zugang, v_sitzung, 'unterlagen', 'ok');\n  RETURN QUERY SELECT 'ok'::text, NULL::integer, f.id, f.art::text, f.titel::text, f.datum, f.kopie_typ::text, f.kopie_groesse,\n           coalesce(q.auftrag, fa.order_number::text),\n           (SELECT nullif(btrim(ob.title), '') FROM orders ob WHERE ob.order_number = coalesce(q.auftrag, fa.order_number::text))::text, q.objekt,\n           os.id IS NOT NULL,\n           (SELECT max(c.changed_at AT TIME ZONE 'UTC' AT TIME ZONE 'Europe/Berlin')::date FROM order_status_changes c\n             WHERE c.order_id = os.id AND c.new_status = 'storniert')\n    FROM portal_freigaben f CROSS JOIN LATERAL portal_quelle(f.quelle, f.quelle_id) q\n    LEFT JOIN orders fa ON fa.id = f.auftrag_id AND f.quelle = 'project_documents'\n      AND fa.project_id = (SELECT d.project_id FROM project_documents d WHERE d.id = f.quelle_id)\n    LEFT JOIN orders os ON os.order_number = coalesce(q.auftrag, fa.order_number::text) AND os.status = 'storniert'\n    WHERE f.customer_id = v_kunde AND f.zurueckgenommen_am IS NULL AND f.kopie_bereit_am IS NOT NULL AND f.kopie_name IS NOT NULL\n      AND q.kunde = v_kunde\n    ORDER BY f.datum DESC, f.id DESC;\n  IF NOT FOUND THEN\n    RETURN QUERY SELECT 'leer'::text, NULL::integer, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text, NULL::boolean, NULL::date;\n  END IF;\nEND\n$$",
    'REVOKE ALL ON FUNCTION portal_unterlagen(text) FROM PUBLIC',
)
VORHER = (
    "CREATE OR REPLACE FUNCTION portal_unterlagen(p_sitzung text)\nRETURNS TABLE (ergebnis text, minuten integer, freigabe integer, art text, titel text, datum date, typ text, groesse integer, auftrag text,\n  betreff text, objekt text) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, @SCHEMA@, pg_temp AS $$\n#variable_conflict use_column\nDECLARE\n  v_zugang integer;\n  v_sitzung integer;\n  v_kunde integer;\n  v_rest integer;\nBEGIN\n  SELECT k.zugang, k.sitzung, k.kunde INTO v_zugang, v_sitzung, v_kunde FROM portal_kunde_der_sitzung(p_sitzung) k;\n  IF v_sitzung IS NULL THEN\n    RETURN QUERY SELECT 'ungueltig'::text, NULL::integer, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text;\n    RETURN;\n  END IF;\n  v_rest := portal_bremse('liste:s:' || v_sitzung, 120, interval '1 hour');\n  IF v_rest > 0 THEN\n    PERFORM portal_protokoll(v_zugang, v_sitzung, 'unterlagen', 'bremse');\n    RETURN QUERY SELECT 'bremse'::text, v_rest, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text;\n    RETURN;\n  END IF;\n  PERFORM portal_protokoll(v_zugang, v_sitzung, 'unterlagen', 'ok');\n  RETURN QUERY SELECT 'ok'::text, NULL::integer, f.id, f.art::text, f.titel::text, f.datum, f.kopie_typ::text, f.kopie_groesse,\n           coalesce(q.auftrag, fa.order_number::text),\n           (SELECT nullif(btrim(ob.title), '') FROM orders ob WHERE ob.order_number = coalesce(q.auftrag, fa.order_number::text))::text, q.objekt\n    FROM portal_freigaben f CROSS JOIN LATERAL portal_quelle(f.quelle, f.quelle_id) q\n    LEFT JOIN orders fa ON fa.id = f.auftrag_id AND f.quelle = 'project_documents'\n      AND fa.project_id = (SELECT d.project_id FROM project_documents d WHERE d.id = f.quelle_id)\n    WHERE f.customer_id = v_kunde AND f.zurueckgenommen_am IS NULL AND f.kopie_bereit_am IS NOT NULL AND f.kopie_name IS NOT NULL\n      AND q.kunde = v_kunde\n    ORDER BY f.datum DESC, f.id DESC;\n  IF NOT FOUND THEN\n    RETURN QUERY SELECT 'leer'::text, NULL::integer, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text;\n  END IF;\nEND\n$$",
    'REVOKE ALL ON FUNCTION portal_unterlagen(text) FROM PUBLIC',
)


def _schema() -> str:
    schema = op.get_bind().exec_driver_sql("SELECT current_schema()").scalar()
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema or ""):
        raise RuntimeError("Ungültiges Schema für die Funktionen des Kundenportals.")
    return schema


def _ausfuehren(anweisungen: tuple[str, ...]) -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    schema = _schema()
    bind.exec_driver_sql(DROP_VORHER)
    for anweisung in anweisungen:
        bind.exec_driver_sql(anweisung.replace("@SCHEMA@", schema))


def upgrade() -> None:
    _ausfuehren(ANWEISUNGEN)


def downgrade() -> None:
    _ausfuehren(VORHER)
