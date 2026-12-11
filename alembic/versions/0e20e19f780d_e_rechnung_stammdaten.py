"""e_rechnung_stammdaten -- E-Rechnung Stufe E1: Stammdaten und Schnappschuss (seit 1.12.0)

- customers: ust_status (Unternehmer | kein Unternehmer | ungeklärt, Vorgabe ungeklärt -- der Bestand bleibt ungeklärt, den Vorschlag übernimmt
  das Büro per Klick), ust_id, leitweg_id.
- orders: fuer_unternehmen (leer = wie der Kunde) und die Anschrift des Kunden einzeln (Straße, PLZ, Ort, Land) neben dem Text customer_address.
  Der Bestand bekommt sie aus dem Kunden nur, wo der Text des Auftrags genau der Anschrift des Kunden von heute entspricht ("Straße, PLZ Ort", wie
  app/orders.py::_address()) -- sonst bleibt sie leer, die Prüfliste nennt es.
- invoices: dieselbe Anschrift einzeln, dazu e_rechnung (Pflicht | keine Pflicht | ungeklärt) mit Grund, kunde_ust_id, kunde_leitweg_id -- gesetzt beim
  Festschreiben; festgeschriebene Rechnungen des Bestands bleiben leer (vor 1.12.0).
- tax_keys: ust_kategorie (UNTDID 5305). Bestand: Satz über 0 % -> S; 0 % mit „13b“ in der Bezeichnung -> AE; 0 % mit „Solar“ -> Z; sonst leer.
- einheit_codes (neu): Code je Einheit (UN/ECE Rec 20/21), angelegt für die 15 Einheiten der Vorgabe (app/e_rechnung.py::VORGABE_EINHEITEN).

downgrade(): Spalten und Tabelle weg -- vorher gab es sie nicht.

Revision ID: 0e20e19f780d
Revises: b3d7f1a9c5e2
Create Date: 2026-12-11

"""
import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = '0e20e19f780d'
down_revision = 'b3d7f1a9c5e2'
branch_labels = None
depends_on = None

ANSCHRIFT = (('customer_street', 255), ('customer_postal_code', 20), ('customer_city', 120), ('customer_country', 120))

VORGABE_EINHEITEN = {
    "Stück": "H87", "Stck": "H87", "m": "MTR", "m²": "MTK", "m³": "MTQ", "kg": "KGM", "g": "GRM", "t": "TNE", "l": "LTR", "h": "HUR",
    "Tag": "DAY", "Psch": "LS", "Rolle": "XRO", "Paket": "XPK", "Set": "SET",
}


def _text(*teile):
    """Wie app/orders.py::_address() -- die Fassung von heute, hier eingefroren."""
    werte = [str(x).strip() for x in teile if x and str(x).strip()]
    return ", ".join(werte) if werte else None


def anschrift_uebernehmen(bind) -> int:
    """Die Anschrift einzeln für jeden Auftrag, dessen Text genau der Anschrift seines Kunden entspricht. Gibt die Zahl der Aufträge zurück."""
    kunden = {k.id: k for k in bind.execute(sa.text("SELECT id, street, postal_code, city, country FROM customers ORDER BY id"))}
    zahl = 0
    for auftrag in bind.execute(sa.text("SELECT id, customer_id, customer_address FROM orders ORDER BY id")).all():
        kunde = kunden.get(auftrag.customer_id)
        if kunde is None:
            continue
        ort = " ".join(x for x in (kunde.postal_code, kunde.city) if x)
        if _text(kunde.street, ort) != auftrag.customer_address:
            continue
        bind.execute(sa.text("UPDATE orders SET customer_street = :s, customer_postal_code = :p, customer_city = :o, customer_country = :l "
                             "WHERE id = :id"),
                     {"s": kunde.street, "p": kunde.postal_code, "o": kunde.city, "l": kunde.country, "id": auftrag.id})
        zahl += 1
    return zahl


def kategorien_setzen(bind) -> None:
    for schluessel in bind.execute(sa.text("SELECT id, label, vat_rate FROM tax_keys ORDER BY id")).all():
        satz, label = schluessel.vat_rate, (schluessel.label or "")
        if satz is not None and satz > 0:
            kategorie = "S"
        elif "13b" in label:
            kategorie = "AE"
        elif "solar" in label.lower():
            kategorie = "Z"
        else:
            continue
        bind.execute(sa.text("UPDATE tax_keys SET ust_kategorie = :k WHERE id = :id"), {"k": kategorie, "id": schluessel.id})


def upgrade() -> None:
    op.add_column('customers', sa.Column('ust_status', sa.String(length=20), server_default='ungeklaert', nullable=False))
    op.add_column('customers', sa.Column('ust_id', sa.String(length=20), nullable=True))
    op.add_column('customers', sa.Column('leitweg_id', sa.String(length=50), nullable=True))
    op.add_column('orders', sa.Column('fuer_unternehmen', sa.Boolean(), nullable=True))
    for tabelle in ('orders', 'invoices'):
        for name, laenge in ANSCHRIFT:
            op.add_column(tabelle, sa.Column(name, sa.String(length=laenge), nullable=True))
    op.add_column('invoices', sa.Column('e_rechnung', sa.String(length=20), nullable=True))
    op.add_column('invoices', sa.Column('e_rechnung_grund', sa.String(length=255), nullable=True))
    op.add_column('invoices', sa.Column('kunde_ust_id', sa.String(length=20), nullable=True))
    op.add_column('invoices', sa.Column('kunde_leitweg_id', sa.String(length=50), nullable=True))
    op.add_column('tax_keys', sa.Column('ust_kategorie', sa.String(length=2), nullable=True))
    einheiten = op.create_table(
        'einheit_codes',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('einheit', sa.String(length=50), nullable=False),
        sa.Column('code', sa.String(length=3), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('einheit', name='uq_einheit_codes_einheit'),
    )
    bind = op.get_bind()
    op.bulk_insert(einheiten, [{"einheit": e, "code": c} for e, c in VORGABE_EINHEITEN.items()])
    kategorien_setzen(bind)
    anschrift_uebernehmen(bind)


def _spalte_weg(tabelle, name) -> None:
    if op.get_bind().dialect.name == "sqlite":  # ohne Neuaufbau der Tabelle (auf customers, orders, invoices zeigen viele), wie f6b1d8e3a925
        op.execute(f"ALTER TABLE {tabelle} DROP COLUMN {name}")
    else:
        op.drop_column(tabelle, name)


def downgrade() -> None:
    op.drop_table('einheit_codes')
    _spalte_weg('tax_keys', 'ust_kategorie')
    for name in ('kunde_leitweg_id', 'kunde_ust_id', 'e_rechnung_grund', 'e_rechnung'):
        _spalte_weg('invoices', name)
    for tabelle in ('invoices', 'orders'):
        for name, _ in reversed(ANSCHRIFT):
            _spalte_weg(tabelle, name)
    _spalte_weg('orders', 'fuer_unternehmen')
    for name in ('leitweg_id', 'ust_id', 'ust_status'):
        _spalte_weg('customers', name)
