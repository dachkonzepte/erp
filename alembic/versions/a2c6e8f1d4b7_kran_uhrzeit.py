"""kran_uhrzeit -- Uhrzeit von–bis an der Kranvermietung, showAs der Termine der Plantafel (seit 1.11.67, W1 Variante A; K-1, K-7 vom 30.11.2026)

planning_slots.zeit_von, planning_slots.zeit_bis (Time, leer erlaubt): nur an einer Kranvermietung mit genau einem Tag, beide oder keine
(app/kran_uhrzeit.py); der Bestand bleibt leer = ganztägig wie bisher.
calendar_events.show_as (String(20), leer erlaubt): „tentative“ bei vorläufig, „busy“ bei fest -- nur an Terminen der Plantafel (app/kran_kalender.py); der
Bestand bleibt leer, der nächste Abgleich der Kran-Kalender setzt ihn (app/kran_kalender.py::nachziehen()).

Kein server_default nötig (alle drei Spalten dürfen leer sein, Regel 1). downgrade(): die drei Spalten weg.

Revision ID: a2c6e8f1d4b7
Revises: f6b1d8e3a925
Create Date: 2026-12-03

"""
import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = 'a2c6e8f1d4b7'
down_revision = 'f6b1d8e3a925'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('planning_slots', sa.Column('zeit_von', sa.Time(), nullable=True))
    op.add_column('planning_slots', sa.Column('zeit_bis', sa.Time(), nullable=True))
    op.add_column('calendar_events', sa.Column('show_as', sa.String(length=20), nullable=True))


def downgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":  # ohne Neuaufbau der Tabellen (auf beide zeigen andere Tabellen, vgl. f6b1d8e3a925)
        op.execute("ALTER TABLE calendar_events DROP COLUMN show_as")
        op.execute("ALTER TABLE planning_slots DROP COLUMN zeit_bis")
        op.execute("ALTER TABLE planning_slots DROP COLUMN zeit_von")
    else:
        op.drop_column('calendar_events', 'show_as')
        op.drop_column('planning_slots', 'zeit_bis')
        op.drop_column('planning_slots', 'zeit_von')
