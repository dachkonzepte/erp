"""nas_meldungen_erledigt -- Hinweis „Meldungen des NAS ansehen“ je Woche erledigt (seit 1.11.81, NAS-Sicherung N-3c, NAS-7)

Neue Tabelle, leer: je Woche (ihr Montag, UNIQUE) höchstens eine Zeile mit dem Zeitpunkt des „Erledigt“. Am Bestand ändert sich nichts; nach dem Einspielen
zeigt „Start“ den Admins den Hinweis für die laufende Woche, bis einer „Erledigt“ klickt.

downgrade(): die Tabelle weg -- vorher gab es sie nicht (wer wann erledigte, bleibt in der Änderungshistorie).

Revision ID: c4a8e2f6b9d1
Revises: b7d4f2a8c6e3
Create Date: 2026-12-07

"""
import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = 'c4a8e2f6b9d1'
down_revision = 'b7d4f2a8c6e3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'nas_meldungen_erledigt',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('woche', sa.Date(), nullable=False),
        sa.Column('erledigt_am', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('woche'),
    )


def downgrade() -> None:
    op.drop_table('nas_meldungen_erledigt')
