"""portal_freigabe_auftrag -- der Auftrag einer Projektdatei im Kundenportal (seit 1.11.72, P2g Punkt 14)

Entscheidung des Betriebs vom 03.12.2026 (Liste P2g, Punkt 14), Bauplan bestätigt am 04.12.2026: beim Freigeben einer Projektdatei wählt das Büro den
Auftrag, unter dem der Kunde sie im Portal sieht. Neu die Spalte portal_freigaben.auftrag_id (leer erlaubt, Fremdschlüssel auf orders.id ohne Kaskade --
Aufträge werden nicht gelöscht) mit der Prüfung ck_portal_freigabe_auftrag: ein Auftrag nur an einer Freigabe der Quelle project_documents (PORTAL_FREIGABE_AUFTRAG
aus app/models.py, wörtlich). portal_unterlagen() nimmt bei einer Projektdatei den Auftrag der Freigabe als Gruppe -- nur, wenn er zum Projekt der Datei
gehört; die Kette (wer die Datei sieht) bleibt. Die Rückgabe ändert sich nicht, deshalb CREATE OR REPLACE ohne DROP (ANWEISUNGEN, wörtlich aus
app/portal/unterlagen.py).

F1 (Betrieb 04.12.2026): bestehende Freigaben von Projektdateien bekommen einmal ihren Auftrag wie die Vorbelegung im Dialog -- hat das Projekt der Datei
genau einen nicht stornierten Auftrag, diesen; sonst bleibt die Freigabe „ohne bestimmten Auftrag“. Auch zurückgenommene (der Reiter „Im Portal“ der
Kundenakte zeigt sie unter derselben Gruppe). Die Migration nennt die Zahlen (print, wie a3f61c8d2b95).

downgrade(): die Fassung von vorher (VORHER, aus f8b2d6a4c9e1), dann Prüfung, Fremdschlüssel und Spalte weg -- die Zuordnung geht dabei verloren.

Revision ID: e9c3b5a7d1f4
Revises: a2c6e8f1d4b7
Create Date: 2026-12-04

"""
import re

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = 'e9c3b5a7d1f4'
down_revision = 'a2c6e8f1d4b7'
branch_labels = None
depends_on = None

CHECK = "auftrag_id IS NULL OR quelle = 'project_documents'"

ANWEISUNGEN = (
    "CREATE OR REPLACE FUNCTION portal_unterlagen(p_sitzung text)\nRETURNS TABLE (ergebnis text, minuten integer, freigabe integer, art text, titel text, datum date, typ text, groesse integer, auftrag text,\n  betreff text, objekt text) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, @SCHEMA@, pg_temp AS $$\n#variable_conflict use_column\nDECLARE\n  v_zugang integer;\n  v_sitzung integer;\n  v_kunde integer;\n  v_rest integer;\nBEGIN\n  SELECT k.zugang, k.sitzung, k.kunde INTO v_zugang, v_sitzung, v_kunde FROM portal_kunde_der_sitzung(p_sitzung) k;\n  IF v_sitzung IS NULL THEN\n    RETURN QUERY SELECT 'ungueltig'::text, NULL::integer, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text;\n    RETURN;\n  END IF;\n  v_rest := portal_bremse('liste:s:' || v_sitzung, 120, interval '1 hour');\n  IF v_rest > 0 THEN\n    PERFORM portal_protokoll(v_zugang, v_sitzung, 'unterlagen', 'bremse');\n    RETURN QUERY SELECT 'bremse'::text, v_rest, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text;\n    RETURN;\n  END IF;\n  PERFORM portal_protokoll(v_zugang, v_sitzung, 'unterlagen', 'ok');\n  RETURN QUERY SELECT 'ok'::text, NULL::integer, f.id, f.art::text, f.titel::text, f.datum, f.kopie_typ::text, f.kopie_groesse,\n           coalesce(q.auftrag, fa.order_number::text),\n           (SELECT nullif(btrim(ob.title), '') FROM orders ob WHERE ob.order_number = coalesce(q.auftrag, fa.order_number::text))::text, q.objekt\n    FROM portal_freigaben f CROSS JOIN LATERAL portal_quelle(f.quelle, f.quelle_id) q\n    LEFT JOIN orders fa ON fa.id = f.auftrag_id AND f.quelle = 'project_documents'\n      AND fa.project_id = (SELECT d.project_id FROM project_documents d WHERE d.id = f.quelle_id)\n    WHERE f.customer_id = v_kunde AND f.zurueckgenommen_am IS NULL AND f.kopie_bereit_am IS NOT NULL AND f.kopie_name IS NOT NULL\n      AND q.kunde = v_kunde\n    ORDER BY f.datum DESC, f.id DESC;\n  IF NOT FOUND THEN\n    RETURN QUERY SELECT 'leer'::text, NULL::integer, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text;\n  END IF;\nEND\n$$",
    'REVOKE ALL ON FUNCTION portal_unterlagen(text) FROM PUBLIC',
)
VORHER = (
    "CREATE OR REPLACE FUNCTION portal_unterlagen(p_sitzung text)\nRETURNS TABLE (ergebnis text, minuten integer, freigabe integer, art text, titel text, datum date, typ text, groesse integer, auftrag text,\n  betreff text, objekt text) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, @SCHEMA@, pg_temp AS $$\n#variable_conflict use_column\nDECLARE\n  v_zugang integer;\n  v_sitzung integer;\n  v_kunde integer;\n  v_rest integer;\nBEGIN\n  SELECT k.zugang, k.sitzung, k.kunde INTO v_zugang, v_sitzung, v_kunde FROM portal_kunde_der_sitzung(p_sitzung) k;\n  IF v_sitzung IS NULL THEN\n    RETURN QUERY SELECT 'ungueltig'::text, NULL::integer, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text;\n    RETURN;\n  END IF;\n  v_rest := portal_bremse('liste:s:' || v_sitzung, 120, interval '1 hour');\n  IF v_rest > 0 THEN\n    PERFORM portal_protokoll(v_zugang, v_sitzung, 'unterlagen', 'bremse');\n    RETURN QUERY SELECT 'bremse'::text, v_rest, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text;\n    RETURN;\n  END IF;\n  PERFORM portal_protokoll(v_zugang, v_sitzung, 'unterlagen', 'ok');\n  RETURN QUERY SELECT 'ok'::text, NULL::integer, f.id, f.art::text, f.titel::text, f.datum, f.kopie_typ::text, f.kopie_groesse, q.auftrag,\n           (SELECT nullif(btrim(ob.title), '') FROM orders ob WHERE ob.order_number = q.auftrag)::text, q.objekt\n    FROM portal_freigaben f CROSS JOIN LATERAL portal_quelle(f.quelle, f.quelle_id) q\n    WHERE f.customer_id = v_kunde AND f.zurueckgenommen_am IS NULL AND f.kopie_bereit_am IS NOT NULL AND f.kopie_name IS NOT NULL\n      AND q.kunde = v_kunde\n    ORDER BY f.datum DESC, f.id DESC;\n  IF NOT FOUND THEN\n    RETURN QUERY SELECT 'leer'::text, NULL::integer, NULL::integer, NULL::text, NULL::text, NULL::date, NULL::text, NULL::integer, NULL::text, NULL::text, NULL::text;\n  END IF;\nEND\n$$",
    'REVOKE ALL ON FUNCTION portal_unterlagen(text) FROM PUBLIC',
)

# Die Zuordnung nach F1: genau ein nicht stornierter Auftrag im Projekt der Datei
_AUFTRAEGE_DER_DATEI = ("FROM orders o JOIN project_documents d ON d.project_id = o.project_id "
                        "WHERE d.id = portal_freigaben.quelle_id AND o.status <> 'storniert'")
ZUORDNEN = ("UPDATE portal_freigaben SET auftrag_id = (SELECT min(o.id) " + _AUFTRAEGE_DER_DATEI + ") "
            "WHERE quelle = 'project_documents' AND auftrag_id IS NULL AND (SELECT count(*) " + _AUFTRAEGE_DER_DATEI + ") = 1")
ZAHLEN = ("SELECT count(*), count(auftrag_id), count(*) FILTER (WHERE zurueckgenommen_am IS NULL), "
          "count(auftrag_id) FILTER (WHERE zurueckgenommen_am IS NULL) FROM portal_freigaben WHERE quelle = 'project_documents'")
ZAHLEN_SQLITE = ("SELECT count(*), count(auftrag_id), sum(CASE WHEN zurueckgenommen_am IS NULL THEN 1 ELSE 0 END), "
                 "sum(CASE WHEN zurueckgenommen_am IS NULL AND auftrag_id IS NOT NULL THEN 1 ELSE 0 END) "
                 "FROM portal_freigaben WHERE quelle = 'project_documents'")


def _schema() -> str:
    schema = op.get_bind().exec_driver_sql("SELECT current_schema()").scalar()
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema or ""):
        raise RuntimeError("Ungültiges Schema für die Funktionen des Kundenportals.")
    return schema


def upgrade() -> None:
    with op.batch_alter_table('portal_freigaben') as batch_op:
        batch_op.add_column(sa.Column('auftrag_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_portal_freigaben_auftrag_id', 'orders', ['auftrag_id'], ['id'])
        batch_op.create_check_constraint('ck_portal_freigabe_auftrag', CHECK)
    bind = op.get_bind()
    bind.exec_driver_sql(ZUORDNEN)
    alle, zugeordnet, aktiv, aktiv_zugeordnet = bind.exec_driver_sql(ZAHLEN if bind.dialect.name == "postgresql" else ZAHLEN_SQLITE).one()
    print(f"Freigaben von Projektdateien: {alle}, davon einem Auftrag zugeordnet: {zugeordnet}, ohne bestimmten Auftrag: {alle - zugeordnet} "
          f"(im Portal, nicht zurückgenommen: {aktiv or 0}, davon zugeordnet: {aktiv_zugeordnet or 0})")
    if bind.dialect.name != "postgresql":
        return
    schema = _schema()
    for anweisung in ANWEISUNGEN:
        bind.exec_driver_sql(anweisung.replace("@SCHEMA@", schema))


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        schema = _schema()
        for anweisung in VORHER:
            op.get_bind().exec_driver_sql(anweisung.replace("@SCHEMA@", schema))
    with op.batch_alter_table('portal_freigaben') as batch_op:
        batch_op.drop_constraint('ck_portal_freigabe_auftrag', type_='check')
        batch_op.drop_constraint('fk_portal_freigaben_auftrag_id', type_='foreignkey')
        batch_op.drop_column('auftrag_id')
