"""einsaetze_im_kalender -- Einsätze der Plantafel im Kalender einer Person, Schalter je Konto (seit 1.11.74, W2; K-6 vom 30.11.2026)

app_users.einsaetze_im_kalender (Boolean, Pflicht, Vorgabe aus -- Regel 1, server_default): steht er an, trägt app/kran_kalender.py die Einsätze des
verknüpften Mitarbeiters in das Outlook-Postfach dieses Kontos ein (je Folge seiner Tage ein Termin, Besitzer das Konto). Der Bestand bleibt aus: nach
dem Einspielen ändert sich nichts, bis ein Admin den Schalter an einem Konto setzt.

downgrade(): zuerst die Termine der Plantafel in Kalendern von Konten -- ihre Kopie in Outlook bekommt einen Löschauftrag (den arbeitet 1.11.73 im
nächsten Lauf ab, wie jeden), im ERP fallen sie weg; danach die Spalte. So steht nach dem Rückweg in keinem Kalender einer Person ein Einsatz, wie vorher.

Revision ID: b7d4f2a8c6e3
Revises: e9c3b5a7d1f4
Create Date: 2026-12-04

"""
import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = 'b7d4f2a8c6e3'
down_revision = 'e9c3b5a7d1f4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('app_users', sa.Column('einsaetze_im_kalender', sa.Boolean(), nullable=False, server_default='0'))


def downgrade() -> None:
    op.execute(
        "INSERT INTO outlook_delete_orders (postfach, outlook_event_id, created_at) "
        "SELECT DISTINCT e.outlook_postfach, e.outlook_event_id, CURRENT_TIMESTAMP FROM calendar_events e "
        "WHERE e.planning_slot_id IS NOT NULL AND e.owner_user_id IS NOT NULL AND e.outlook_event_id IS NOT NULL AND e.outlook_postfach IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM outlook_delete_orders o WHERE o.postfach = e.outlook_postfach AND o.outlook_event_id = e.outlook_event_id)"
    )
    op.execute("DELETE FROM calendar_events WHERE planning_slot_id IS NOT NULL AND owner_user_id IS NOT NULL")
    if op.get_bind().dialect.name == "sqlite":  # ohne Neuaufbau der Tabelle (auf app_users zeigen viele Tabellen, vgl. a2c6e8f1d4b7)
        op.execute("ALTER TABLE app_users DROP COLUMN einsaetze_im_kalender")
    else:
        op.drop_column('app_users', 'einsaetze_im_kalender')
