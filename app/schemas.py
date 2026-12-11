import re
from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, ClassVar, Literal
from urllib.parse import urlparse
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StrictBool, computed_field, create_model, field_validator, model_validator

from .berlin_time import berlin_today
from .kran_uhrzeit import UHRZEIT_PAAR, paar_pruefen, uhrzeit_pruefen


class PartialUpdate(BaseModel):
    """Teil-Update (seit 1.8.25): jedes Feld darf fehlen, der Handler übernimmt nur die gesendeten
    (model_dump(exclude_unset=True)). Ein Aufrufer, der ein Feld nicht kennt, lässt es damit stehen,
    statt dass Pydantic den Vorgabewert einsetzt und der Handler ihn speichert -- so gingen
    Zugangshinweise, Pause, Schlusstext 2 u. a. verloren (siehe CHANGELOG.md 1.8.25).
    Felder in NOT_NULL dürfen fehlen, aber nicht ausdrücklich null sein (NOT-NULL-Spalte)."""
    NOT_NULL: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _keine_null_in_pflichtfeldern(self):
        leer = sorted(f for f in self.NOT_NULL if f in self.model_fields_set and getattr(self, f) is None)
        if leer:
            raise ValueError("Darf nicht leer sein: " + ", ".join(leer))
        return self


def _ohne_rand(wert):
    """Seit 1.9.356 (Runde V2c, B2): Leerzeichen am Rand eines Pflicht-Textfelds weg, bevor min_length prüft -- ein Wert nur aus Leerzeichen (auch
    Tabulator, Zeilenumbruch) ist danach leer und wird mit 422 abgelehnt; gespeichert wird der Text ohne Rand. Bis 1.9.355 zählte das Leerzeichen als
    Zeichen: ein Nachname " " ging durch, der Kunde hatte keinen Namen."""
    return wert.strip() if isinstance(wert, str) else wert


# Jedes Textfeld eines Eingabeschemas mit min_length >= 1 hat einen dieser Typen (Wächter tests/test_v756_pflichttext.py) -- außer Passwörtern: dort
# zählt jedes Zeichen, auch ein Leerzeichen am Rand. PflichttextWennDa für ein Feld, das fehlen oder null sein darf (Teil-Update), aber nicht leer:
# der Validator liegt um die ganze Union -- `Pflichttext | None` hieße für Pydantic eine Länge der Union („too_long“, „hat zu viele Einträge“)
# statt der des Texts („string_too_long“).
Pflichttext = Annotated[str, BeforeValidator(_ohne_rand)]
PflichttextWennDa = Annotated[str | None, BeforeValidator(_ohne_rand)]


# Seit 1.9.357 (Runde V2c, Punkt 2; Befund Abschnitt 3 G): Grenzen der Zahlenspalten. SQLite speichert jede Zahl, PostgreSQL lehnt einen Wert ab, der
# nicht in seine Spalte passt (NumericValueOutOfRange, live 500). Jedes Eingabefeld, das in eine Spalte Numeric(p,s) oder Integer geht, hat deshalb
# le und ge bis zur Spalte (eine engere Grenze, die schon da war, bleibt) -- Wächter tests/test_v757_zahlenbereiche.py. NUMERIC_p_s ist der größte Wert
# von Numeric(p,s); bei mehr als 15 Stellen (Numeric(18,…)) ZAHL_12 = 999.999.999.999: die Grenze steht in der Antwort als JSON-Zahl und in der Meldung,
# 18 Stellen kämen dort gerundet an.
INT4_MIN, INT4_MAX = -2_147_483_648, 2_147_483_647


# --- E-Rechnung, Stufe E1 (seit 1.12.0, app/e_rechnung.py) ------------------------------------------------------------------------------------
def _ust_status(value):
    from .e_rechnung import UST_STATUS
    if value is not None and value not in UST_STATUS:
        raise ValueError("„Umsatzsteuerlich“: unternehmer, kein_unternehmer oder ungeklaert.")
    return value


def _ust_id(value):
    from .e_rechnung import ust_id_normal
    return ust_id_normal(value) if isinstance(value, str) else value


def _leitweg(value):
    from .e_rechnung import leitweg_normal
    return leitweg_normal(value) if isinstance(value, str) else value


def _einheit_code(value):
    from .e_rechnung import einheit_code_normal
    return einheit_code_normal(value) if isinstance(value, str) else value


def _ust_kategorie(value):
    from .e_rechnung import UST_KATEGORIEN
    text = (value or "").strip().upper() if isinstance(value, str) else value
    if text and text not in UST_KATEGORIEN:
        raise ValueError("Kategorie der Umsatzsteuer: " + ", ".join(UST_KATEGORIEN) + ".")
    return text or None


# AfterValidator: erst Typ und Länge (zu lang = 422 mit Feld und Grenze wie jedes Feld, tests/test_v750_laengen.py), dann Prüfung und Normalform
UstStatus = Annotated[str, AfterValidator(_ust_status)]
UstId = Annotated[str | None, AfterValidator(_ust_id)]
LeitwegId = Annotated[str | None, AfterValidator(_leitweg)]
UstKategorie = Annotated[str | None, AfterValidator(_ust_kategorie)]
NUMERIC_4_1 = Decimal("999.9")
NUMERIC_5_1 = Decimal("9999.9")
NUMERIC_5_2 = Decimal("999.99")
NUMERIC_6_2 = Decimal("9999.99")
NUMERIC_6_3 = Decimal("999.999")
NUMERIC_9_4 = Decimal("99999.9999")
NUMERIC_12_2 = Decimal("9999999999.99")
ZAHL_12 = 999_999_999_999


def _felder_ohne_pruefung(eingabe: type[BaseModel], name: str) -> type[BaseModel]:
    """Seit 1.9.265 (Stufe 6, R5b, Punkt 0a): die Felder eines Eingabeschemas ohne seine Prüfung -- gleicher Name, Typ und Vorgabe, aber ohne Grenzen
    (min_length, ge, pattern …) und ohne Validatoren. Für eine Antwort: was gespeichert ist, wird gezeigt, auch wenn das Formular es heute ablehnen würde.
    Seit 1.9.273 auch für Funktion, Abwesenheit, Konto und Position einer Eingangsrechnung, seit 1.9.356 für alle (Kunde, Zusatzinfo, Gerät, Feiertag,
    Objekt, Angebotskopf, Option, Lieferant) -- kein Antwortschema prüft mehr (tests/test_v673_antworten_ohne_pruefung.py). Ohne Prüfung heißt auch
    ohne das Abschneiden der Pflichttexte (der Validator steht in den Metadaten, der Typ bleibt str): ein gespeicherter Nachname aus Leerzeichen
    erscheint, wie er ist. Seit 1.9.357 bleibt eine Vorgabe über default_factory (z. B. die Zusatzinfos des Kunden) -- ohne sie war das Feld in der
    Basis Pflicht, und CustomerOut, das es neu setzt, gab beim Import eine UserWarning („shadows an attribute in parent“)."""
    felder = {n: (f.annotation, Field(default_factory=f.default_factory) if f.default_factory is not None else (... if f.is_required() else f.default))
              for n, f in eingabe.model_fields.items()}
    return create_model(name, **felder)


def _require_http_url(value: str) -> str:
    """Lehnt alles außer echten http(s)-Adressen ab -- u. a. javascript:/data:-Schemata, die
    sonst als anklickbarer Link ausgegeben würden. Geteilt zwischen OperationalAssetCreate
    (Produktlink) und GeneralSettingsUpdate (öffentliche Basis-Adresse für QR-Codes)."""
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Bitte eine vollständige http(s)-Adresse angeben (z. B. https://…).")
    return value


class MaterialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    article_number: str | None
    quantity: Decimal
    unit: str
    waste_raw: Decimal
    purchase_price: Decimal
    price_basis: Decimal


class ServiceListOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    external_id: str
    source_type: str
    short_text: str
    unit: str
    site_time_raw: Decimal
    sale_price: Decimal
    activity_code: str | None
    material_count: int
    catalog_id: int | None = None
    catalog_name: str | None = None
    calculated_sale_price: Decimal | None = None
    calculation_delta: Decimal | None = None


class ServiceDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_type: str
    catalog_id: int | None
    service_type: str | None
    external_id: str
    title_name: str | None
    short_text: str
    long_text: str
    quantity: Decimal
    unit: str
    site_time_raw: Decimal
    workshop_time_raw: Decimal
    time_unit: str | None
    sale_price: Decimal
    activity_code: str | None
    materials: list[MaterialOut]


class ImportSummary(BaseModel):
    filename: str
    source_name: str
    source_version: str | None
    title_count: int
    position_count: int
    material_item_count: int
    inserted_services: int
    replaced_services: int


class CalculationSettingsOut(BaseModel):
    labor_rate: Decimal
    material_markup_pct: Decimal
    overhead_pct: Decimal
    risk_profit_pct: Decimal
    use_source_time_as_minutes: bool


class CalculationSettingsUpdate(BaseModel):
    labor_rate: Decimal = Field(ge=0, le=ZAHL_12)
    material_markup_pct: Decimal = Field(ge=-100, le=NUMERIC_9_4)
    overhead_pct: Decimal = Field(ge=-100, le=NUMERIC_9_4)
    risk_profit_pct: Decimal = Field(ge=-100, le=NUMERIC_9_4)
    use_source_time_as_minutes: bool = True


class MaterialOverrideIn(BaseModel):
    material_id: int
    quantity_override: Decimal | None = None
    waste_pct: Decimal = Field(default=Decimal("0"), ge=-100)
    purchase_price_override: Decimal | None = Field(default=None, ge=0)
    price_basis_override: Decimal | None = Field(default=None, gt=0)


class ServiceCalculationUpdate(PartialUpdate):
    """Teil-Update: das Leistungsformular hat kein Notizfeld und schickt notes nicht mit (bis
    1.8.24 dadurch beim Speichern geleert). material_overrides fehlt = Überschreibungen bleiben."""
    site_time_minutes: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    workshop_time_minutes: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    labor_rate_override: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    material_markup_pct_override: Decimal | None = Field(default=None, ge=-100, le=NUMERIC_9_4)
    equipment_cost: Decimal = Field(default=Decimal("0"), ge=0, le=ZAHL_12)
    subcontractor_cost: Decimal = Field(default=Decimal("0"), ge=0, le=ZAHL_12)
    other_cost: Decimal = Field(default=Decimal("0"), ge=0, le=ZAHL_12)
    overhead_pct_override: Decimal | None = Field(default=None, ge=-100, le=NUMERIC_9_4)
    risk_profit_pct_override: Decimal | None = Field(default=None, ge=-100, le=NUMERIC_9_4)
    manual_sale_price: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    notes: str | None = None
    material_overrides: list[MaterialOverrideIn] = Field(default_factory=list)


class MaterialCalculationOut(BaseModel):
    material_id: int
    name: str
    article_number: str | None
    unit: str
    source_quantity: Decimal
    effective_quantity: Decimal
    source_purchase_price: Decimal
    effective_purchase_price: Decimal
    source_price_basis: Decimal
    effective_price_basis: Decimal
    waste_pct: Decimal
    base_cost: Decimal
    quantity_override: Decimal | None
    purchase_price_override: Decimal | None
    price_basis_override: Decimal | None


class ServiceCalculationOut(BaseModel):
    service_id: int
    external_id: str
    service_name: str
    unit: str

    source_site_time_raw: Decimal
    source_workshop_time_raw: Decimal
    source_sale_price: Decimal

    site_time_minutes: Decimal
    workshop_time_minutes: Decimal
    uses_source_site_time: bool
    uses_source_workshop_time: bool

    labor_rate: Decimal
    material_markup_pct: Decimal
    overhead_pct: Decimal
    risk_profit_pct: Decimal

    labor_amount: Decimal
    material_base_cost: Decimal
    material_markup_amount: Decimal
    material_amount: Decimal
    equipment_cost: Decimal
    subcontractor_cost: Decimal
    other_cost: Decimal
    subtotal_before_overhead: Decimal
    overhead_amount: Decimal
    subtotal_before_risk_profit: Decimal
    risk_profit_amount: Decimal
    calculated_sale_price: Decimal
    effective_sale_price: Decimal
    manual_sale_price: Decimal | None
    delta_to_source: Decimal
    delta_to_source_pct: Decimal | None
    notes: str | None

    labor_rate_override: Decimal | None
    material_markup_pct_override: Decimal | None
    overhead_pct_override: Decimal | None
    risk_profit_pct_override: Decimal | None

    materials: list[MaterialCalculationOut]


class CustomerExtraInfoCreate(BaseModel):
    info_type: Pflichttext = Field(min_length=1, max_length=30)
    label: str | None = Field(default=None, max_length=120)
    value: Pflichttext = Field(min_length=1)


class CustomerExtraInfoOut(_felder_ohne_pruefung(CustomerExtraInfoCreate, "_CustomerExtraInfoCreateFelder")):
    model_config = ConfigDict(from_attributes=True)
    id: int


class CustomerCreate(BaseModel):
    customer_number: str | None = Field(default=None, max_length=50)
    salutation: str | None = Field(default=None, max_length=50)
    title: str | None = Field(default=None, max_length=80)
    first_name: str | None = Field(default=None, max_length=120)
    # last_name ist das eigentliche Pflichtfeld -- name (siehe CustomerOut) wird daraus
    # serverseitig zusammengesetzt und nicht mehr direkt entgegengenommen, siehe
    # CLAUDE.md "Adressimport aus dem Altsystem" für die Begründung dieser Aufteilung.
    last_name: Pflichttext = Field(min_length=1, max_length=255)
    category: Pflichttext = Field(default="Privatkunde", min_length=1, max_length=80)
    contact_person: str | None = Field(default=None, max_length=255)
    street: str | None = Field(default=None, max_length=255)
    country: str = Field(default="Deutschland", max_length=120)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=255)
    email_2: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=80)
    mobile: str | None = Field(default=None, max_length=80)
    fax: str | None = Field(default=None, max_length=80)
    notes: str | None = None
    default_payment_term_id: int | None = None
    # Verbraucher nach § 13 BGB (seit 1.8.21), Vorgabe ja -- steuert die Vertragsgrundlage neuer Angebote.
    is_consumer: bool = True
    # E-Rechnung (seit 1.12.0, Stufe E1): umsatzsteuerlich (Vorgabe ungeklärt), USt-IdNr und Leitweg-ID -- geprüft und normalisiert (app/e_rechnung.py)
    ust_status: UstStatus = Field(default="ungeklaert", max_length=20)
    ust_id: UstId = Field(default=None, max_length=20)
    leitweg_id: LeitwegId = Field(default=None, max_length=50)
    extra_infos: list[CustomerExtraInfoCreate] = Field(default_factory=list)


class CustomerOut(_felder_ohne_pruefung(CustomerCreate, "_CustomerCreateFelder")):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    # Seit 1.8.76 leer möglich: ein Altkunde ohne Profil -- das Lesen legt keins mehr an (keine Nummer beim Anzeigen).
    customer_number: str | None = None
    extra_infos: list[CustomerExtraInfoOut] = Field(default_factory=list)
    archiviert_am: datetime | None = None  # seit 1.10.11 (Archiv): leer = nicht im Archiv

    @computed_field
    @property
    def listen_name(self) -> str:
        """Seit 1.9.360: der Name in der Kundenliste -- „Nachname, Vorname“, ohne Anrede und Titel (app/telefonbuch.py::listen_name())."""
        from .telefonbuch import listen_name
        return listen_name(self.last_name, self.first_name)


class CustomerUpdate(PartialUpdate):
    """Seit 1.9.136 ein Teil-Update (Regel 22): jedes Feld darf fehlen und bleibt dann stehen; Name, Kategorie, Land und „Verbraucher“ dürfen
    nicht ausdrücklich leer sein. Bis 1.9.135 Pflicht last_name und Vorgaben „Privatkunde“/„Deutschland“ für weggelassene Felder."""
    NOT_NULL = frozenset({"last_name", "category", "country", "is_consumer", "ust_status"})
    customer_number: str | None = Field(default=None, max_length=50)
    salutation: str | None = Field(default=None, max_length=50)
    title: str | None = Field(default=None, max_length=80)
    first_name: str | None = Field(default=None, max_length=120)
    last_name: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    category: PflichttextWennDa = Field(default=None, min_length=1, max_length=80)
    contact_person: str | None = Field(default=None, max_length=255)
    street: str | None = Field(default=None, max_length=255)
    country: str | None = Field(default=None, max_length=120)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=255)
    email_2: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=80)
    mobile: str | None = Field(default=None, max_length=80)
    fax: str | None = Field(default=None, max_length=80)
    notes: str | None = None
    default_payment_term_id: int | None = None
    is_consumer: bool | None = None  # weggelassen = unverändert (seit 1.8.21), ausdrücklich null 422 (seit 1.9.136)
    ust_status: Annotated[str | None, AfterValidator(_ust_status)] = Field(default=None, max_length=20)  # seit 1.12.0
    ust_id: UstId = Field(default=None, max_length=20)
    leitweg_id: LeitwegId = Field(default=None, max_length=50)


class CustomerExtraInfoUpdate(CustomerExtraInfoCreate):
    pass


class PropertyCreate(BaseModel):
    customer_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    name: Pflichttext = Field(min_length=1, max_length=255)
    street: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    # Seit "Rechtekonzept" (siehe CLAUDE.md): das, was ein Monteur über den Einsatzbericht
    # lesen soll, ohne die Kundenakte zu öffnen -- Zugang (Schlüssel, Codes, Hunde, Parken) und
    # Ansprechpartner VOR ORT, bewusst getrennt von Customer.contact_person (siehe app/models.py).
    access_notes: str | None = None
    site_contact_name: str | None = Field(default=None, max_length=160)
    site_contact_phone: str | None = Field(default=None, max_length=60)


class PropertyOut(_felder_ohne_pruefung(PropertyCreate, "_PropertyCreateFelder")):
    model_config = ConfigDict(from_attributes=True)
    id: int
    # Read-only -- wird nie über das normale Objektformular gesetzt, siehe Property.is_primary_address.
    is_primary_address: bool = False
    kunde_im_archiv: bool = False  # seit 1.10.11: GET /api/properties?archivierte=true setzt es (der Kunde ist im Archiv), seit 1.10.18 auch GET …/{id}


class PropertyAccessOut(BaseModel):
    """Rechtekonzept (seit 1.3.53, siehe CLAUDE.md): feldsicheres Gegenstück zu PropertyOut für
    GET /api/orders/{order_id}/property -- exakt die Felder, die service_reports.html's
    "Objekt & Zugang"-Karte tatsächlich anzeigt (Name/Anschrift/Zugang/Ansprechpartner vor Ort).
    Bewusst OHNE `notes` (allgemeines, büro-internes Freitextfeld, nicht für den Einsatzbericht
    gedacht) und OHNE `customer_id`/`is_primary_address` (Kundenkontext, den ein Monteur laut
    Docstring von get_property_context_for_order() gerade NICHT über diesen Weg erreichen soll)
    -- PropertyOut selbst trug bisher alle diese Felder mit, obwohl der Endpunkt ausdrücklich
    dafür gebaut wurde, den Kundenkontext NICHT zu zeigen (echter Befund, kein Design-Fehler
    dieser Version)."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    street: str | None
    postal_code: str | None
    city: str | None
    access_notes: str | None
    site_contact_name: str | None
    site_contact_phone: str | None


class PropertyUpdate(PartialUpdate):
    """Teil-Update: die Kundenseite bearbeitet Zugang und Ansprechpartner vor Ort nicht und schickt
    sie nicht mit (bis 1.8.24 dadurch beim Speichern geleert)."""
    NOT_NULL = frozenset({"customer_id", "name"})
    customer_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    name: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    street: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    access_notes: str | None = None
    site_contact_name: str | None = Field(default=None, max_length=160)
    site_contact_phone: str | None = Field(default=None, max_length=60)
    # Seit 1.11.30 (Nebenbefund N1): Pflicht, wenn customer_id einen anderen Kunden nennt; keine Spalte -- sie steht in der Änderungshistorie
    # (app/objekt_kundenwechsel.py)
    kundenwechsel_grund: str | None = Field(default=None, max_length=500)


PROJEKTSTATUS_ABGELEITET = ("Der Projektstatus ergibt sich aus Angebot und Auftrag (Anfrage, Angebot, Phase des Auftrags) und wird nicht von Hand "
                            "gesetzt.")


class ProjectCreate(BaseModel):
    customer_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    property_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    name: Pflichttext = Field(min_length=1, max_length=255)
    # Seit 1.9.125 (Stufe 5, R2, Punkt 1): der Status ergibt sich aus den Daten (app/akte.py) -- mitgeschickt 422, statt still gespeichert.
    status: str | None = Field(default=None, max_length=50)
    category: str | None = Field(default=None, max_length=100)
    description: str | None = None

    @field_validator("status")
    @classmethod
    def _kein_status(cls, value):
        raise ValueError(PROJEKTSTATUS_ABGELEITET)


class ProjectUpdate(BaseModel):
    customer_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    property_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    name: Pflichttext = Field(min_length=1, max_length=255)
    status: str | None = Field(default=None, max_length=50)  # seit 1.9.125 abgeleitet, mitgeschickt 422 (wie ProjectCreate)
    category: str | None = Field(default=None, max_length=100)
    description: str | None = None

    @field_validator("status")
    @classmethod
    def _kein_status(cls, value):
        raise ValueError(PROJEKTSTATUS_ABGELEITET)
    # Seit 1.8.80 (Vorgabe Z2b "Vorweg" 1): Begründung, wenn der Kunde wechselt und am Projekt ein Auftrag hängt -- der wechselt
    # dann mit (Vertragspartner). Wird nur für den Wechsel gebraucht, nicht gespeichert am Projekt (Historie am Auftrag).
    customer_change_reason: str | None = Field(default=None, max_length=2000)


class ProjectListOut(BaseModel):
    id: int
    project_number: str
    name: str
    status: str  # seit 1.9.125 abgeleitet (app/akte.py::PROJEKTSTATUS), nicht mehr Project.status
    status_label: str | None = None
    customer_id: int
    customer_name: str
    property_id: int | None
    property_name: str | None
    category: str | None = None
    pipeline_column_id: int
    quote_count: int
    order_count: int = 0
    document_count: int = 0
    archived: bool = False
    is_template: bool = False


class ProjectDuplicateRequest(BaseModel):
    as_template: bool = False


class ProjectPipelineColumnMove(BaseModel):
    """Payload für PUT /api/projects/{id}/pipeline-column -- ändert ausschließlich die
    Kanban-Spalte eines Projekts, nie Project.status. Siehe CLAUDE.md 'Umbau der
    Projektliste' für die Begründung der Trennung."""
    pipeline_column_id: int


class ProjectDetailOut(ProjectListOut):
    archiviert_am: datetime | None = None  # seit 1.10.18: im Archiv seit (Hinweis in der Akte, nur ohne Auftrag)
    description: str | None = None
    customer_number: str | None = None
    customer_phone: str | None = None
    customer_email: str | None = None
    property_street: str | None = None
    property_postal_code: str | None = None
    property_city: str | None = None
    document_count: int = 0


class ProjectDocumentOut(BaseModel):
    id: int
    project_id: int
    category: str
    subfolder: str | None = None
    original_filename: str
    content_type: str | None = None
    file_size: int
    description: str | None = None
    document_date: date | None = None
    uploaded_at: datetime
    is_image: bool = False
    can_preview: bool = False


class ProjectDocumentUpdate(BaseModel):
    category: Pflichttext = Field(min_length=1, max_length=100)
    subfolder: str | None = Field(default=None, max_length=150)
    description: str | None = None
    document_date: date | None = None


class CustomerDocumentOut(BaseModel):
    id: int
    customer_id: int
    category: str
    subfolder: str | None = None
    original_filename: str
    content_type: str | None = None
    file_size: int
    description: str | None = None
    document_date: date | None = None
    uploaded_at: datetime
    is_image: bool = False
    can_preview: bool = False


class CustomerDocumentUpdate(BaseModel):
    category: Pflichttext = Field(min_length=1, max_length=100)
    subfolder: str | None = Field(default=None, max_length=150)
    description: str | None = None
    document_date: date | None = None


class PropertyDocumentOut(BaseModel):
    """Einzelnes PropertyDocument (Büro-Sicht, app/routers/property_documents.py) -- anders als
    Customer-/ProjectDocumentOut ohne `category`-Freitext, siehe PropertyDocument-Klassendocstring
    in app/models.py für die Begründung (keine Altbestands-Freitexte zu erhalten)."""
    id: int
    property_id: int
    category_id: int
    category_key: str
    category_label: str
    original_filename: str
    content_type: str | None = None
    file_size: int
    description: str | None = None
    uploaded_at: datetime
    uploaded_by_employee_id: int | None = None
    is_image: bool = False
    can_preview: bool = False


class PropertyDocumentListItemOut(BaseModel):
    """Eine Zeile der zusammengeführten Objekt-Dokumentliste (list_merged_documents_for_property(),
    app/property_documents.py) -- source unterscheidet, über welchen Einzel-Endpunkt eine Zeile
    angesehen/heruntergeladen wird (source="property" -> /api/property-documents/{id}/...,
    source="project" -> das bereits bestehende /api/project-documents/{id}/... bzw., für die
    Monteursansicht, /api/field-view/properties/{property_id}/documents/{source}/{id}/...)."""
    source: str
    id: int
    property_id: int
    project_id: int | None = None
    category_key: str
    category_label: str
    original_filename: str
    content_type: str | None = None
    file_size: int
    description: str | None = None
    uploaded_at: datetime
    is_image: bool = False
    can_preview: bool = False


class FieldDocumentCategoryOut(BaseModel):
    """Für die Kategorie-Auswahl beim Monteur-Upload (GET /api/field-view/document-categories) --
    nur die für Monteure freigegebenen Kategorien, keine der beiden Schloss-Felder selbst."""
    id: int
    key: str
    label: str


class PropertySearchHitOut(BaseModel):
    """Ein Vorschlag der Monteurs-Objektsuche (siehe app/search.py) -- Objektname, Ort UND
    Kundenname zur Identifikation (seit 1.3.65: ein Objekt ist ohne Kundenname schwer einzuordnen,
    besonders bei mehreren Objekten desselben Kunden; der Name selbst ist nicht sensibel -- ein
    Monteur, der zum Objekt fährt, kennt den Kunden ohnehin). Weiterhin NICHT enthalten: Kundennummer,
    interne Notizen, volle Adresse über den Ort hinaus, alles Finanzielle. Als response_model auf
    dem Such-Endpunkt eine zusätzliche, strukturelle Sperre: selbst ein künftiger Programmierfehler
    in search_properties_for_field(), der versehentlich mehr Felder zurückgäbe, würde von Pydantic
    vor der Auslieferung wieder auf genau diese vier Felder gekappt."""
    id: int
    name: str
    city: str | None
    customer_name: str


class OfficeSearchHitOut(BaseModel):
    """Ein einzelner Treffer der Büro-Suche (siehe app/search.py, Etappe 1 seit 1.3.66) --
    bewusst nur vier Felder, unabhängig von der Datensatzart: id (zum Verlinken innerhalb der
    jeweiligen Datensatzart, nicht global eindeutig über alle 17 Arten), title/subtitle (bereits
    von der jeweiligen row_fn zusammengesetzter Anzeigetext, z. B. "AUF-2026-0012 · Dacheindeckung"),
    url (Zielseite). KEIN Preis-/Lohn-/Einkaufsfeld -- die row_fn jeder Quelle liefert das
    strukturell nie, response_model ist hier zusätzliche, strukturelle Absicherung, kein
    Ersatz dafür."""
    id: int
    title: str
    subtitle: str | None
    url: str
    # seit 1.10.15 nur in der Gruppe „im Archiv“: was „Zurückholen und öffnen“ zurückholt (POST /api/aufbewahrung/{art}/{id}/zurueckholen)
    zurueckholen_art: str | None = None
    zurueckholen_id: int | None = None


class OfficeSearchGroupOut(BaseModel):
    """Eine Datensatzart-Gruppe der Büro-Suche-Ergebnisseite -- `total` ist die REALE
    Trefferzahl (Entscheidung 4, siehe CLAUDE.md "Büro-Suche"), `hits` die auf limit_per_type
    gekappte Liste; `total > len(hits)` ist der Fall, in dem die Oberfläche (Etappe 2)
    "weitere anzeigen" statt Seitenzahlen zeigt."""
    key: str
    label: str
    total: int
    hits: list[OfficeSearchHitOut]


class QuoteCreate(BaseModel):
    title: Pflichttext = Field(min_length=1, max_length=255)
    vat_rate: Decimal = Field(default=Decimal("19.00"), ge=0, le=100)
    intro_text: str | None = None
    outro_text: str | None = None


class QuoteUpdate(BaseModel):
    title: Pflichttext = Field(min_length=1, max_length=255)
    status: str = Field(default="entwurf", max_length=50)
    vat_rate: Decimal = Field(default=Decimal("19.00"), ge=0, le=100)
    intro_text: str | None = None
    outro_text: str | None = None
    outro_text_2: str | None = None


class QuoteDocumentMetaUpdate(BaseModel):
    quote_date: date
    valid_until: date | None = None
    contact_person: str | None = Field(default=None, max_length=255)
    contact_person_employee_id: int | None = None
    payment_terms: str | None = None
    execution_period: str | None = Field(default=None, max_length=255)
    internal_note: str | None = None
    # Seit 1.8.21: vob_b / bgb_vob_c_4_5 / bgb (app/contract_basis.py). None = unverändert.
    contract_basis: str | None = Field(default=None, max_length=30)


class QuoteDocumentMetaOut(_felder_ohne_pruefung(QuoteDocumentMetaUpdate, "_QuoteDocumentMetaUpdateFelder")):
    id: int | None  # seit 1.8.84 leer: Kopfzeile noch nicht gespeichert, Vorgabe (app/projects.py::quote_structure())
    quote_id: int
    contract_basis_label: str | None = None
    contract_basis_clause_reviewed: bool | None = None


class QuoteSectionCreate(BaseModel):
    title: Pflichttext = Field(min_length=1, max_length=255)
    description: str | None = None
    parent_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


class QuoteSectionUpdate(QuoteSectionCreate):
    pass


class QuoteSectionOut(BaseModel):
    id: int
    quote_id: int
    parent_id: int | None
    title: str
    description: str | None
    sort_order: int
    section_number: str | None


class QuoteFreeItemCreate(BaseModel):
    short_text: Pflichttext = Field(min_length=1)
    long_text: str = ""
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    unit: Pflichttext = Field(default="Stück", min_length=1, max_length=50)
    unit_price: Decimal = Field(default=Decimal("0"), ge=0)
    position_type: str = Field(default="normal", max_length=30)
    section_id: int | None = None
    include_in_total: bool = True


class QuoteItemLayoutUpdate(PartialUpdate):
    """Seit 1.8.96 Teil-Update (Regel 22): das Verschieben per Drag-and-drop schickt nur den Titel -- vorher ging "in Summe"
    mit dem beim Laden gemerkten Stand mit. section_id null = ohne Titel."""
    NOT_NULL = frozenset({"include_in_total"})
    section_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    include_in_total: bool | None = None


class QuoteReorderSection(BaseModel):
    id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    parent_id: int | None = None
    sort_order: int


class QuoteReorderItem(BaseModel):
    id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    section_id: int | None = None
    sort_order: int


class QuoteItemMove(BaseModel):
    """Seit 1.8.99: moveItemBefore im Angebots-Editor schickt nur, vor welche Position die verschobene kommt (Teil-Update) -- Titel
    und Reihenfolge rechnet der Server (app/projects.py::move_quote_item_before())."""
    before_item_id: int


class QuoteReorderRequest(BaseModel):
    sections: list[QuoteReorderSection] = Field(default_factory=list)
    items: list[QuoteReorderItem] = Field(default_factory=list)


class QuoteItemCreate(BaseModel):
    service_id: int
    quantity: Decimal = Field(default=Decimal("1"), gt=0, le=ZAHL_12)
    section_id: int | None = None


class QuoteItemUpdate(PartialUpdate):
    """Seit 1.8.96 Teil-Update (Regel 22): die Inline-Felder der LV-Liste schicken nur Menge bzw. Einheit -- vorher ging der
    beim Laden gemerkte Stand aller Felder mit, zwei schnelle Änderungen derselben Position schrieben den alten Wert zurück."""
    NOT_NULL = frozenset({"quantity", "short_text", "long_text", "unit", "unit_price", "position_type"})
    quantity: Decimal | None = Field(default=None, ge=Decimal("0.001"), le=ZAHL_12)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    short_text: PflichttextWennDa = Field(default=None, min_length=1)
    long_text: str | None = None
    unit: PflichttextWennDa = Field(default=None, min_length=1, max_length=50)
    unit_price: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    position_type: str | None = Field(default=None, max_length=30)
    gaeb_oz: str | None = Field(default=None, max_length=100)


class QuoteItemOut(BaseModel):
    id: int
    source_service_id: int | None
    source_external_id: str | None
    position_number: str
    gaeb_oz: str | None
    position_type: str
    short_text: str
    long_text: str
    quantity: Decimal
    unit: str
    unit_price: Decimal
    source_unit_price: Decimal | None
    line_total: Decimal
    has_project_calculation: bool = False
    section_id: int | None = None
    layout_sort_order: int = 10
    include_in_total: bool = True


class QuoteItemMaterialCalculationUpdate(PartialUpdate):
    """Seit 1.8.96 Teil-Update je Materialzeile (Regel 22): die Kalkulation zeigt die Preiseinheit nicht und schickt sie nicht
    mehr -- vorher ging sie aus dem beim Laden gemerkten Stand mit, eine fehlende wurde 1."""
    NOT_NULL = frozenset({"quantity", "waste_pct", "purchase_price", "price_basis"})
    id: int | None = Field(ge=INT4_MIN, le=INT4_MAX)  # seit 1.8.84: ohne ID aus der Vorschau einer noch nicht gespeicherten Kalkulation
    quantity: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    waste_pct: Decimal | None = Field(default=None, ge=-100, le=NUMERIC_9_4)
    purchase_price: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    price_basis: Decimal | None = Field(default=None, gt=0, le=ZAHL_12)


class QuoteItemCalculationUpdate(PartialUpdate):
    """Seit 1.8.96 Teil-Update (Regel 22): nur gesendete Felder; der Einheitspreis der Position folgt dem Ergebnis aus
    gespeichertem Stand und gesendeten Werten (unter der Sperre der Position, app/routers/quotes.py). manual_sale_price null =
    berechneter VK gilt. Fehlt materials, bleiben die Materialzeilen."""
    NOT_NULL = frozenset({"site_time_minutes", "workshop_time_minutes", "labor_rate", "material_markup_pct", "equipment_cost",
                          "subcontractor_cost", "other_cost", "overhead_pct", "risk_profit_pct", "materials"})
    site_time_minutes: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    workshop_time_minutes: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    labor_rate: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    material_markup_pct: Decimal | None = Field(default=None, ge=-100, le=NUMERIC_9_4)
    equipment_cost: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    subcontractor_cost: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    other_cost: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    overhead_pct: Decimal | None = Field(default=None, ge=-100, le=NUMERIC_9_4)
    risk_profit_pct: Decimal | None = Field(default=None, ge=-100, le=NUMERIC_9_4)
    manual_sale_price: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    notes: str | None = None
    materials: list[QuoteItemMaterialCalculationUpdate] | None = None


class QuoteItemMaterialCalculationOut(BaseModel):
    id: int | None  # seit 1.8.84: ohne ID in der Vorschau (GET ohne gespeicherte Kalkulation)
    source_material_id: int | None
    name: str
    article_number: str | None
    unit: str
    source_quantity: Decimal
    quantity: Decimal
    waste_pct: Decimal
    source_purchase_price: Decimal
    purchase_price: Decimal
    price_basis: Decimal
    effective_quantity: Decimal
    base_cost: Decimal


class QuoteItemCalculationOut(BaseModel):
    quote_item_id: int
    quote_id: int
    position_number: str
    service_external_id: str | None
    service_name: str
    unit: str
    site_time_minutes: Decimal
    workshop_time_minutes: Decimal
    labor_rate: Decimal
    material_markup_pct: Decimal
    equipment_cost: Decimal
    subcontractor_cost: Decimal
    other_cost: Decimal
    overhead_pct: Decimal
    risk_profit_pct: Decimal
    manual_sale_price: Decimal | None
    notes: str | None
    labor_amount: Decimal
    material_base_cost: Decimal
    material_markup_amount: Decimal
    material_amount: Decimal
    subtotal_before_overhead: Decimal
    overhead_amount: Decimal
    subtotal_before_risk_profit: Decimal
    risk_profit_amount: Decimal
    calculated_sale_price: Decimal
    effective_sale_price: Decimal
    materials: list[QuoteItemMaterialCalculationOut]


class QuoteOut(BaseModel):
    id: int
    quote_number: str
    project_id: int
    project_number: str
    project_name: str
    project_is_template: bool = False  # seit 1.9.117: Angebot eines Mustervorgangs -- nicht beauftragbar
    projekt_im_archiv: bool = False  # seit 1.10.18: das Projekt (ohne Auftrag) ist im Archiv -- Hinweis im Editor
    customer_id: int
    customer_name: str
    property_name: str | None
    title: str
    status: str
    vat_rate: Decimal
    intro_text: str | None
    outro_text: str | None
    outro_text_2: str | None = None
    tax_key_id: int | None = None
    tax_notice_text: str | None = None
    source_format: str
    gaeb_exchange_phase: str | None
    document_meta: QuoteDocumentMetaOut | None = None
    sections: list[QuoteSectionOut] = Field(default_factory=list)
    items: list[QuoteItemOut]
    net_total: Decimal
    optional_total: Decimal = Decimal("0")
    vat_total: Decimal
    gross_total: Decimal
    email_sent_at: datetime | None = None
    email_sent_to: str | None = None
    recipient_email: str | None = None  # aktuell hinterlegte Kunden-E-Mail, für die Versand-Oberfläche


class QuoteEmailSend(BaseModel):
    to_email: str | None = None  # None = automatisch aus Kundenstammdaten; mehrere mit Komma
    cc_email: str | None = None  # seit 1.8.17, mehrere mit Komma
    dispatch_key: Pflichttext = Field(min_length=8, max_length=80)  # seit 1.8.17: Schlüssel des Versandauftrags


class QuoteListOut(BaseModel):
    id: int
    quote_number: str
    project_id: int
    title: str
    status: str
    net_total: Decimal
    gross_total: Decimal


class InquiryCreate(BaseModel):
    customer_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    property_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    title: Pflichttext = Field(min_length=1, max_length=255)
    description: str | None = None
    status: str = Field(default="neu", max_length=50)
    priority: str = Field(default="normal", max_length=30)
    source: str = Field(default="sonstiges", max_length=80)
    contact_person: str | None = Field(default=None, max_length=255)
    assigned_to: str | None = Field(default=None, max_length=255)
    visit_at: datetime | None = None
    follow_up_at: datetime | None = None
    lost_reason: str | None = None


class InquiryUpdate(InquiryCreate):
    pass


class InquiryOut(BaseModel):
    id: int
    inquiry_number: str
    customer_id: int
    customer_name: str
    property_id: int | None
    property_name: str | None
    property_address: str | None
    project_id: int | None
    project_number: str | None
    title: str
    description: str | None
    status: str
    priority: str
    source: str
    contact_person: str | None
    assigned_to: str | None
    visit_at: datetime | None
    follow_up_at: datetime | None
    lost_reason: str | None
    created_at: datetime
    updated_at: datetime
    webseite_nummer: str | None = None  # seit 1.10.5
    webanfrage_id: int | None = None
    archiviert_am: datetime | None = None  # seit 1.10.11 (Archiv)


class InquiryConvertRequest(BaseModel):
    project_name: str | None = Field(default=None, max_length=255)
    quote_title: Pflichttext = Field(default="Angebot Dacharbeiten", min_length=1, max_length=255)
    create_quote: bool = True
    vat_rate: Decimal = Field(default=Decimal("19.00"), ge=0, le=100)


class InquiryConvertOut(BaseModel):
    inquiry: InquiryOut
    project: ProjectListOut
    quote: QuoteOut | None = None


class WebAnfrageOut(BaseModel):
    """Seit 1.10.1 (Stufe W1a): eine Zeile des Eingangs „Anfragen der Webseite“ -- nur die geprüften Auszüge, nie der Umschlag."""
    id: int
    nummer: str
    art: str | None = None
    art_name: str | None = None
    fassung: str
    eingang_am: datetime | None = None
    betreff: str | None = None
    kontakt_name: str | None = None
    objekt_strasse: str | None = None  # seit 1.10.3: Adresse des Objekts aus den strukturierten Angaben
    objekt_plz: str | None = None
    objekt_ort: str | None = None
    spamverdacht: bool
    pruefen_grund: str | None = None
    status: str
    abgeholt_am: datetime
    gemeldet_am: datetime | None = None
    dateien: int
    # seit 1.10.4: Prüfliste, Erledigen, Meldung an den Empfangsdienst
    zustand: str = "neu"
    in_pruefliste: bool = False
    erledigt_am: datetime | None = None
    verworfen_grund: str | None = None
    archiviert_am: datetime | None = None  # seit 1.10.12 (W1c)
    verworfen_grund_text: str | None = None
    gemeldet_als: str | None = None
    melden_soll: str | None = None
    meldung_offen: bool = False
    inquiry_id: int | None = None  # seit 1.10.5
    anfrage_nummer: str | None = None


class WebAnfrageDateiOut(BaseModel):
    id: int
    name: str
    typ: str
    groesse: int


class WebAnfrageDetailOut(WebAnfrageOut):
    """Eine Anfrage mit dem Umschlag, wie ihn der Empfangsdienst geliefert hat (Fremddaten: die Seite setzt jeden Wert über esc())."""
    umschlag: dict | None = None
    dateiliste: list[WebAnfrageDateiOut] = Field(default_factory=list)
    abschnitte: list[str] = Field(default_factory=list)  # seit 1.10.3: Abschnitte der Angaben -- nur die der Art, nur mit Inhalt
    nachricht_wiederholt: bool = False  # seit 1.10.3: die Nachricht wiederholt nur die Angaben (Reparatur, Wartung) -- eingeklappt
    erledigt_von_name: str | None = None  # seit 1.10.4
    geprueft_am: datetime | None = None
    geprueft_von_name: str | None = None
    verwerfen_gruende: dict[str, str] = Field(default_factory=dict)


class CustomerAusWebseiteIn(BaseModel):
    """Seit 1.10.5: ein neuer Kunde beim Übernehmen einer Anfrage der Webseite -- die Seite füllt die Vorschläge aus den strukturierten Angaben, das Büro
    bestätigt; Verbraucher ja/nein ohne Vorgabe (bei Hausverwaltung oder Vermieter laut Mieter wählt das Büro)."""
    salutation: str | None = Field(default=None, max_length=50)
    title: str | None = Field(default=None, max_length=80)
    first_name: str | None = Field(default=None, max_length=120)
    last_name: Pflichttext = Field(min_length=1, max_length=255)
    contact_person: str | None = Field(default=None, max_length=255)
    street: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=80)
    is_consumer: bool


class PropertyAusWebseiteIn(BaseModel):
    """Seit 1.10.5: ein neues Objekt beim Übernehmen einer Anfrage der Webseite."""
    name: Pflichttext = Field(min_length=1, max_length=255)
    street: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    site_contact_name: str | None = Field(default=None, max_length=160)
    site_contact_phone: str | None = Field(default=None, max_length=60)


class WebAnfrageUebernehmenIn(BaseModel):
    """Seit 1.10.5: „als Anfrage übernehmen“ -- Auftraggeber (bestehender Kunde ODER neuer), Objekt (gewählt, neu, Hauptadresse des neuen Kunden oder
    keins), die Anfrage. Nichts davon ist vorgewählt; der Server prüft, dass ein gewähltes Objekt zum Kunden gehört (Regel 25)."""
    kunde_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    kunde_neu: CustomerAusWebseiteIn | None = None
    objekt: Literal["gewaehlt", "neu", "hauptadresse", "keins"]
    objekt_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    objekt_neu: PropertyAusWebseiteIn | None = None
    vor_ort_uebernehmen: bool = False
    titel: Pflichttext = Field(min_length=1, max_length=255)
    beschreibung: str | None = None
    ansprechpartner: str | None = Field(default=None, max_length=255)
    prioritaet: Literal["niedrig", "normal", "hoch", "dringend"] = "normal"


class AdressimportRohdatenArtOut(BaseModel):
    art: str
    name: str
    zahl: int


class AdressimportRohdatenOut(BaseModel):
    """Seit 1.10.21 (Antwort F3): Vorschau „Rohdaten erledigter Zeilen leeren“ (app/address_import.py::rohdaten_vorschau())."""
    zahl: int
    je_art: list[AdressimportRohdatenArtOut] = Field(default_factory=list)
    offen_arbeitsliste: int = 0
    in_vorschau: int = 0
    schon_leer: int = 0
    stand: str


class AdressimportRohdatenLeerenIn(BaseModel):
    stand: Pflichttext = Field(min_length=1, max_length=64)


class AdressimportRohdatenGeleertOut(BaseModel):
    geleert: int


class WebAnfrageVorschlagOut(BaseModel):
    """Seit 1.10.5: was die Seite zum Übernehmen vorschlägt (nur aus den strukturierten Angaben)."""
    rolle: str
    auftraggeber: str
    kunden: list[dict] = Field(default_factory=list)
    kunden_archiv: list[dict] = Field(default_factory=list)  # seit 1.10.17 (Antwort F4): dieselben Gründe, Kunden im Archiv
    kunde_neu: dict = Field(default_factory=dict)
    objekt_neu: dict | None = None
    vor_ort: dict | None = None
    ort_kontakt: str | None = None
    anfrage: dict = Field(default_factory=dict)
    uebernehmen_moeglich: bool = False


class WebAnfrageKundeOut(BaseModel):
    """Seit 1.10.8: ein bestehender Kunde zum Übernehmen -- aus dem Vorschlag (mit Gründen) oder aus der Suche (ohne)."""
    id: int
    name: str
    kundennummer: str | None = None
    adresse: str | None = None
    gruende: list[str] = Field(default_factory=list)
    archiviert_am: datetime | None = None  # seit 1.10.17: nur in der Liste „im Archiv“


class WebAnfrageKundenSucheOut(BaseModel):
    """Seit 1.10.8: „Anderen bestehenden Kunden wählen“ -- die ersten Treffer und die Zahl aller Treffer; seit 1.10.17 ebenso die im Archiv."""
    kunden: list[WebAnfrageKundeOut] = Field(default_factory=list)
    anzahl: int = 0
    archiv: list[WebAnfrageKundeOut] = Field(default_factory=list)
    archiv_anzahl: int = 0


class WebAnfrageObjektOut(BaseModel):
    id: int
    name: str
    adresse: str | None = None
    hauptadresse: bool = False
    adresse_gleich: bool = False
    site_contact_name: str | None = None
    site_contact_phone: str | None = None


class WebAnfrageUebernommenOut(BaseModel):
    inquiry_id: int
    inquiry_number: str
    anfrage: WebAnfrageDetailOut


class KontaktvermerkIn(BaseModel):
    """Seit 1.10.10 (Stufe W1c): Kontakt vermerken -- nur Tag und Weg. Jedes weitere Feld 422 (kein Inhalt, auch nicht versehentlich)."""
    model_config = ConfigDict(extra="forbid")
    kontakt_am: date
    weg: Literal["telefon", "email", "brief", "gespraech", "sonstiges"]

    @field_validator("kontakt_am")
    @classmethod
    def _tag(cls, v: date) -> date:
        from .kontaktvermerke import tag_pruefen
        return tag_pruefen(v)


class KontaktvermerkOut(BaseModel):
    id: int
    kontakt_am: date
    weg: str
    weg_text: str
    created_at: datetime | None = None
    von: str | None = None


class AufbewahrungKontaktOut(BaseModel):
    tag: date
    herkunft: str


class AufbewahrungVorgangOut(BaseModel):
    """Seit 1.10.11 (Stufe W1c): ein Vorgang ohne Auftrag in der Vorschau bzw. im Archiv -- Nummer und Titel, nie Inhalte aus Formular oder Nachricht."""
    art: str
    id: int
    nummer: str
    titel: str
    kunde_id: int | None = None
    letzter_kontakt: AufbewahrungKontaktOut | None = None
    faellig_ab: date | None = None
    faellig: bool = False
    sperren: list[str] = Field(default_factory=list)
    hinweise: list[str] = Field(default_factory=list)
    mit: dict[str, int] = Field(default_factory=dict)
    unbearbeitet: bool = False
    archiviert_am: datetime | None = None


class AufbewahrungKundeOut(BaseModel):
    id: int
    name: str
    kundennummer: str | None = None
    ort: str | None = None
    letzter_kontakt: AufbewahrungKontaktOut | None = None
    faellig_ab: date | None = None
    faellig: bool = False
    gruende: list[str] = Field(default_factory=list)
    archiviert_am: datetime | None = None
    vorgaenge: list[AufbewahrungVorgangOut] = Field(default_factory=list)


class AufbewahrungLoeschenZeileOut(BaseModel):
    """Seit 1.10.13: ein verworfener Eingang, der zum Löschen fällig ist (Spam, Test, Doppelt; 6 Monate nach Eingang)."""
    art: str
    id: int
    nummer: str
    titel: str = ""
    grund: str | None = None
    grund_text: str | None = None
    eingang: date | None = None
    faellig_ab: date | None = None
    dateien: int = 0


class AufbewahrungVorschauOut(BaseModel):
    heute: date
    nach_monaten: int
    eingaenge: list[AufbewahrungVorgangOut]
    kunden: list[AufbewahrungKundeOut]
    zahl: int
    unbearbeitet: int
    seit: date | None = None
    stand: str
    loeschen: list[AufbewahrungLoeschenZeileOut] = Field(default_factory=list)  # seit 1.10.13
    zahl_loeschen: int = 0
    stand_loeschen: str = ""


class AufbewahrungArchivOut(BaseModel):
    vorgaenge: list[AufbewahrungVorgangOut]
    kunden: list[AufbewahrungKundeOut]


class AufbewahrungGesammeltIn(BaseModel):
    """Seit 1.10.11: „alle fälligen archivieren“ -- nur mit der Prüfsumme der Vorschau, die das Büro gesehen hat (keine Kennungen im Körper)."""
    model_config = ConfigDict(extra="forbid")
    stand: Pflichttext = Field(min_length=16, max_length=16, pattern=r"^[0-9a-f]{16}$")


class AufbewahrungEintragOut(BaseModel):
    art: str
    id: int
    nummer: str | None = None
    grund: str | None = None


class AufbewahrungErgebnisOut(BaseModel):
    archiviert: list[AufbewahrungEintragOut]
    uebersprungen: list[AufbewahrungEintragOut]


class AufbewahrungGeloeschtOut(BaseModel):
    geloescht: list[AufbewahrungEintragOut]
    uebersprungen: list[AufbewahrungEintragOut]


class AufbewahrungZurueckOut(BaseModel):
    art: str
    id: int
    kunde_mit: bool = False


class WebAnfrageVerwerfenIn(BaseModel):
    """Seit 1.10.4: Verwerfen nur mit einem festen Grund (app/webanfragen.py::VERWERFEN_GRUENDE) -- nie freier Text."""
    grund: Literal["spam", "doppelt", "test", "sonstiges"]


class WebanfragenNichtAbgeholtOut(BaseModel):
    nummer: str | None = None
    grund: str


class SicherungGrundOut(BaseModel):
    """Seit 1.11.62: ein Grund der Warnung zur NAS-Sicherung -- Art (fester Schlüssel) und fester Text vom Server (app/sicherung.py)."""
    art: str
    text: str


class SicherungOut(BaseModel):
    """Seit 1.11.62: Warnungen der NAS-Sicherung für den Hinweis auf „Start“ (nur Admin) -- ob die Überwachung eingerichtet ist und die Gründe. Seit
    1.11.81 (NAS-7) dazu der Hinweis „Meldungen des NAS ansehen“: die Woche (ihr Montag), solange sie nicht erledigt ist, und der Text -- sonst beides leer."""
    eingerichtet: bool
    gruende: list[SicherungGrundOut]
    nas_woche: date | None
    nas_text: str | None


class ZertifikateOut(BaseModel):
    """Seit 1.11.85: Warnungen zu den Zertifikaten für den Hinweis auf „Start“ (nur Admin) -- ob die Prüfung eingerichtet ist und die Gründe (Art und
    fester Text vom Server, app/zertifikate.py)."""
    eingerichtet: bool
    gruende: list[SicherungGrundOut]


class NasMeldungenErledigtIn(BaseModel):
    """Seit 1.11.81: „Erledigt“ für die Woche, die der Hinweis zeigte (ihr Montag) -- eine andere als die laufende 409."""
    model_config = ConfigDict(extra="forbid")
    woche: date


class PortalPostboteOut(BaseModel):
    """Seit 1.11.7: Stau des Postboten des Kundenportals für den Hinweis auf „Start“ -- „wartet“, „fehler“ oder keiner, mit festem Text (seit 1.11.9 je
    Rolle); bei „fehler“ der Auftrag und, ob das Konto ihn erledigen darf (nur der Admin)."""
    stau: str | None = None
    text: str | None = None
    post_id: int | None = None
    erledigen: bool = False
    pflicht: str | None = None  # seit 1.11.47: Hinweis, wenn Impressum und Datenschutz fehlen (keine gültige Webseite in den Unternehmensdaten)


# --- Kundenportal am Kunden (seit 1.11.10, Stufe P1d) -----------------------------------------------------------------------------------------------

class KundenportalZugangOut(BaseModel):
    email: str
    link_erzeugt_am: datetime | None = None
    gueltig_bis: datetime | None = None
    zuletzt_genutzt_am: datetime | None = None
    angelegt_am: datetime | None = None
    angelegt_von: str | None = None
    gesperrt_am: datetime | None = None
    gesperrt_grund: str | None = None
    gesperrt_von: str | None = None
    hat_link: bool


class KundenportalVersandOut(BaseModel):
    status: str
    am: datetime | None = None
    von: str | None = None
    an: str | None = None


class KundenportalOut(BaseModel):
    """Seit 1.11.10: was die Karte „Kundenportal“ der Kundenakte zeigt (app/kundenportal.py::stand()) -- nie der Link oder sein Prüfwert."""
    aktiv: bool
    zustand: str
    zustand_text: str
    kunde_email: str | None = None
    nur_lesen: bool
    zugang: KundenportalZugangOut | None = None
    versand: KundenportalVersandOut | None = None


class KundenportalSchalterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    an: StrictBool


class KundenportalEmailIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Pflichttext = Field(min_length=1, max_length=255)


class KundenportalLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Pflichttext = Field(min_length=1, max_length=255)
    dispatch_key: Pflichttext = Field(min_length=8, max_length=80)  # Schlüssel des Versandauftrags (Regel 21)


class KundenportalSperrenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grund: Pflichttext = Field(min_length=1, max_length=1000)


class KundenportalProtokollEintragOut(BaseModel):
    zeitpunkt: datetime | None = None
    art: str
    text: str
    von: str


class KundenportalProtokollOut(BaseModel):
    seite: int
    weiter: bool
    eintraege: list[KundenportalProtokollEintragOut]


class PortalPostErledigtIn(BaseModel):
    """Seit 1.11.9: „Erledigt“ an dem gescheiterten Versand, den der Hinweis zeigt."""
    model_config = ConfigDict(extra="forbid")
    post_id: int = Field(ge=INT4_MIN, le=INT4_MAX)


# Seit 1.11.36 (Stufe P2c): Freigaben fürs Kundenportal im ERP (app/portal_freigaben.py) -- Quelle als Tabelle und ID wie in portal_freigaben.
FREIGABE_QUELLE = Literal["sent_documents", "invoices", "reminders", "service_reports", "checklist_versions", "notice_letters", "service_report_photos",
                          "customer_documents", "project_documents", "property_documents", "defect_files", "order_acceptance_files"]


class PortalFreigabeIn(BaseModel):
    """Eine oder mehrere Unterlagen derselben Quelle freigeben (mehrere auf einmal: Nachtrag 6); titel leer = je Unterlage der Vorschlag."""
    model_config = ConfigDict(extra="forbid")
    quelle: FREIGABE_QUELLE
    quelle_ids: list[Annotated[int, Field(ge=1, le=INT4_MAX)]] = Field(min_length=1, max_length=200)
    titel: PflichttextWennDa = Field(default=None, min_length=1, max_length=120)
    # seit 1.11.72 (P2g-14): der Auftrag, unter dem der Kunde eine Projektdatei sieht -- leer = ohne bestimmten Auftrag; nur bei project_documents
    auftrag_id: int | None = Field(default=None, ge=1, le=INT4_MAX)

    @model_validator(mode="after")
    def _auftrag_nur_an_projektdateien(self):
        if self.auftrag_id is not None and self.quelle != "project_documents":
            raise ValueError("Einen Auftrag gibt es nur für Dateien eines Projekts.")
        return self


class PortalFreigabeZuruecknehmenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grund: PflichttextWennDa = Field(default=None, min_length=1, max_length=500)


class PortalFreigabeEintragOut(BaseModel):
    id: int
    art: str
    art_text: str
    quelle: str
    quelle_id: int
    titel: str
    datum: date
    automatisch: bool
    freigegeben_am: datetime
    freigegeben_von: str
    zustand: str
    zustand_text: str
    grund: str | None = None
    zurueckgenommen_am: datetime | None = None
    zurueckgenommen_von: str | None = None
    auftrag: str | None = None
    objekt: str | None = None
    gruppe: str = ""  # seit 1.11.38: wie das Portal gruppiert (P2-10); seit 1.11.43 „Auftrag <Nummer> · <Betreff>“
    gruppe_unter: str = ""  # seit 1.11.43: die Zeile darunter (Adresse bzw. „ohne bestimmten Auftrag“)
    gruppe_hinweis: str = ""  # seit 1.11.99 (Arbeitsliste Nr. 9): „Auftrag storniert am TT.MM.JJJJ“ wie im Portal, sonst leer
    wieder_freigeben: bool = False  # seit 1.11.70 (P2g-13): an einer zurückgenommenen -- „Wieder freigeben“ (app/portal_freigaben.py::wieder_freigeben())
    wieder_grund: str | None = None  # seit 1.11.70: warum nicht (sonst leer)


class PortalFreigabeZahlOut(BaseModel):
    art: str
    anzahl: int
    text: str


class PortalVorschlagOut(BaseModel):
    """Seit 1.11.37: an eine andere Adresse versendete jüngste Fassung (Angebot, Auftragsbestätigung, Vertrag) -- nur von Hand freigeben (P2-4)."""
    quelle: str
    quelle_id: int
    art: str
    art_text: str
    titel: str
    am: date | None = None
    an: str | None = None


class PortalFreigabenOut(BaseModel):
    """Was die Karte „Im Portal“ der Kundenakte zeigt (app/portal_freigaben.py::stand()); nach dem Freigeben dazu die neuen Freigaben."""
    portal_aktiv: bool
    kunde_archiv: bool
    eintraege: list[PortalFreigabeEintragOut]
    vorschlaege: list[PortalVorschlagOut] = []
    zahlen: list[PortalFreigabeZahlOut] = []  # seit 1.11.38: je Art, was der Kunde sieht (sichtbar oder gleich sichtbar)
    zahlen_text: str = ""
    anzahl_sichtbar: int = 0
    neu: list[int] = []
    schon: int = 0


class PortalUnterlageBestehendOut(BaseModel):
    id: int
    customer_id: int
    zustand: str
    zustand_text: str
    grund: str | None = None
    anderer_kunde: bool


class PortalAuftragWahlOut(BaseModel):
    """Seit 1.11.72 (P2g-14): ein Auftrag zur Wahl beim Freigeben einer Projektdatei."""
    id: int
    text: str


class PortalUnterlageOut(BaseModel):
    """Für „Im Portal zeigen“ an einer Datei (app/portal_freigaben.py::unterlagen())."""
    quelle_id: int
    customer_id: int | None = None
    freigebbar: bool
    grund: str | None = None
    art: str | None = None
    titel_vorschlag: str | None = None
    bestehend: PortalUnterlageBestehendOut | None = None
    auftraege: list[PortalAuftragWahlOut] | None = None  # seit 1.11.72: nur bei Projektdateien
    vorbelegt: int | None = None


class WebanfragenStandOut(BaseModel):
    """Stand des Abholens -- ohne Schlüssel und ohne Adresse der Schnittstelle."""
    eingerichtet: bool
    laeuft: bool
    letzter_lauf_am: datetime | None = None
    letzter_erfolg_am: datetime | None = None
    letzter_fehler: str | None = None
    letzte_neu: int
    nicht_abgeholt: list[WebanfragenNichtAbgeholtOut] = Field(default_factory=list)
    neu: int  # seit 1.10.4 im Eingang ohne Prüfliste
    pruefliste: int = 0  # seit 1.10.4
    spamverdacht: int  # seit 1.10.4 in der Prüfliste
    pruefen: int
    meldung_offen: int = 0  # seit 1.10.4


class WebanfragenAbholErgebnisOut(BaseModel):
    neu: int
    gemeldet: int
    pruefen: int
    nicht_abgeholt: list[WebanfragenNichtAbgeholtOut] = Field(default_factory=list)
    fehler: str | None = None
    laeuft_schon: bool
    weitere: bool
    stand: WebanfragenStandOut


class GeneralSettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    company_name: str
    managing_director: str | None
    street: str | None
    postal_code: str | None
    city: str | None
    country: str
    phone: str | None
    email: str | None
    website: str | None
    tax_number: str | None
    vat_id: str | None
    register_court: str | None
    register_number: str | None
    iban: str | None
    bic: str | None
    default_vat_rate: Decimal
    default_quote_intro: str | None
    default_quote_outro: str | None
    logo_filename: str | None
    sidebar_logo_filename: str | None
    sidebar_logo_height_px: int
    public_base_url: str | None


class GeneralSettingsUpdate(PartialUpdate):
    """Teil-Update: "Unternehmensstammdaten speichern" schickt die Logohöhe nicht mit, "Logohöhe
    übernehmen" nur sie (bis 1.8.24 setzte das eine die Höhe zurück, das andere schickte einen beim
    Laden der Seite gemerkten, veralteten Stand der Stammdaten)."""
    NOT_NULL = frozenset({"company_name"})
    company_name: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    managing_director: str | None = Field(default=None, max_length=255)
    street: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    country: str = Field(default="Deutschland", max_length=120)
    phone: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=255)
    website: str | None = Field(default=None, max_length=255)
    tax_number: str | None = Field(default=None, max_length=80)
    vat_id: str | None = Field(default=None, max_length=80)
    register_court: str | None = Field(default=None, max_length=160)
    register_number: str | None = Field(default=None, max_length=80)
    iban: str | None = Field(default=None, max_length=80)
    bic: str | None = Field(default=None, max_length=40)
    default_vat_rate: Decimal = Field(default=Decimal("19.00"), ge=0, le=100)
    default_quote_intro: str | None = None
    default_quote_outro: str | None = None
    sidebar_logo_height_px: int = Field(default=64, ge=24, le=120)
    public_base_url: str | None = Field(default=None, max_length=255)

    @field_validator("public_base_url")
    @classmethod
    def _validate_public_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        return _require_http_url(value)


class AppearanceSettingsOut(BaseModel):
    accent_color: str


class AppearanceSettingsUpdate(BaseModel):
    accent_color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class NumberSequenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    sequence_key: str
    label: str
    format_pattern: str
    start_value: int
    next_value: int
    reset_yearly: bool
    preview: str | None = None


class NumberSequenceUpdate(BaseModel):
    format_pattern: Pflichttext = Field(min_length=1, max_length=120)
    start_value: int = Field(ge=0, le=INT4_MAX)
    next_value: int = Field(ge=0, le=INT4_MAX)
    reset_yearly: bool = False


class NumberPreviewOut(BaseModel):
    sequence_key: str
    preview: str


class EmployeeFunctionCreate(BaseModel):
    name: Pflichttext = Field(min_length=1, max_length=160)
    employee_group: str = Field(default="gewerblich", max_length=30)
    description: str | None = None
    sort_order: int = Field(default=100, ge=0, le=9999)
    active: bool = True

    @model_validator(mode="after")
    def validate_group(self):
        if self.employee_group not in {"gewerblich", "kaufmaennisch"}:
            raise ValueError("Mitarbeitergruppe muss 'gewerblich' oder 'kaufmaennisch' sein.")
        return self


class EmployeeFunctionUpdate(EmployeeFunctionCreate):
    pass


class EmployeeFunctionOut(_felder_ohne_pruefung(EmployeeFunctionCreate, "_EmployeeFunctionFelder")):
    """Seit 1.9.273 (Nachrunde R5b, Punkt 2): nicht mehr von EmployeeFunctionCreate abgeleitet -- bis 1.9.272 prüfte die Antwort wie das Formular
    (validate_group, Grenzen), und eine Funktion mit einer anderen Gruppe brachte die ganze Liste auf 500. Geprüft wird nur beim Speichern."""
    model_config = ConfigDict(from_attributes=True)
    id: int


class EmployeeCreate(BaseModel):
    employee_number: str | None = Field(default=None, max_length=50)
    first_name: Pflichttext = Field(min_length=1, max_length=120)
    last_name: Pflichttext = Field(min_length=1, max_length=120)
    # job_title bleibt für API-Abwärtskompatibilität bestehen; neue UI verwendet function_id.
    job_title: str | None = Field(default=None, max_length=160)
    function_id: int | None = None
    employee_group: str = Field(default="gewerblich", max_length=30)
    compensation_type: str = Field(default="hourly", pattern="^(hourly|fixed_salary)$")
    hourly_wage: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    monthly_salary: Decimal | None = Field(default=None, ge=0)
    weekly_hours: Decimal = Field(default=Decimal("40.00"), gt=0, le=80)
    street: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    country: str = Field(default="Deutschland", max_length=120)
    phone: str | None = Field(default=None, max_length=80)
    mobile: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=255)
    birthday: date | None = None
    important_info: str | None = None
    available_as_caseworker: bool = False
    vorarbeiter: bool | None = None  # seit 1.9.170: None = unverändert (die Seite schickt es mit)
    # seit 1.9.253 das Kennzeichen „Plantafel“ (bis 1.9.252 show_on_planning_board): None = unverändert, beim Anlegen „einplanbar“
    plantafel: Literal["einplanbar", "bauleitung", "nicht_zeigen"] | None = None
    cost_allocation: str | None = Field(default=None, pattern="^(labor_rate|variable_overhead|excluded)$")
    active: bool = True

    @model_validator(mode="after")
    def validate_commercial_wage(self):
        if self.employee_group not in {"gewerblich", "kaufmaennisch"}:
            raise ValueError("Mitarbeitergruppe muss 'gewerblich' oder 'kaufmaennisch' sein.")
        requires_cost = self.employee_group == "gewerblich" or self.cost_allocation in {"labor_rate", "variable_overhead"}
        if requires_cost:
            if self.compensation_type == "hourly" and (self.hourly_wage is None or self.hourly_wage <= 0):
                raise ValueError("Für Mitarbeiter, die in die Kalkulation einfließen, ist bei Stundenlohn ein positiver Stundenlohn erforderlich.")
            if self.compensation_type == "fixed_salary" and (self.monthly_salary is None or self.monthly_salary <= 0):
                raise ValueError("Für Mitarbeiter, die in die Kalkulation einfließen, ist bei Festgehalt ein positives Monatsbruttogehalt erforderlich.")
        return self


class EmployeeUpdate(EmployeeCreate):
    pass


class EmployeeOut(_felder_ohne_pruefung(EmployeeCreate, "_EmployeeFelder")):
    """Seit 1.9.265 (Punkt 0a, Nebenbefund R5a): nicht mehr von EmployeeCreate abgeleitet -- bis 1.9.264 prüfte die Antwort wie das Formular
    (validate_commercial_wage, Grenzen der Felder), und GET /api/employees antwortete Admin und Büro – Finanzen mit 500 für die ganze Liste, sobald ein
    gewerblicher Mitarbeiter keinen Stundenlohn hatte. Die Prüfung gilt nur beim Speichern (EmployeeCreate/EmployeeUpdate)."""
    id: int
    function_name: str | None = None
    effective_hourly_wage: Decimal | None = None
    annual_gross_wage: Decimal | None = None
    austritt_hinweis: str | None = None  # seit 1.9.325: nur in der Antwort auf das Speichern (PUT), wenn die Person ohne Austritt deaktiviert wurde


class EmployeeRosterOut(BaseModel):
    """Rechtekonzept "Vier Rollen" Etappe 2 (seit 1.4.8, siehe CLAUDE.md): feldsicheres
    Gegenstück zu EmployeeOut für buero_auftrag -- der Mitarbeiter-BESTAND ohne Vergütung
    (Name, Funktion, Kontakt, Planung), dieselbe Fehlerklasse wie EmployeeNameOut/
    MaterialSearchOut/PropertyAccessOut. Fehlt bewusst: compensation_type/hourly_wage/
    monthly_salary/effective_hourly_wage/annual_gross_wage -- die Vergütungsfelder bleiben
    buero_finanzen/admin vorbehalten (EmployeeOut). cost_allocation bleibt enthalten -- das ist
    nur eine Kalkulations-KATEGORIE (welcher Kostentopf), kein Betrag."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    employee_number: str | None = None
    first_name: str
    last_name: str
    job_title: str | None = None
    function_id: int | None = None
    function_name: str | None = None
    employee_group: str
    weekly_hours: Decimal
    street: str | None = None
    postal_code: str | None = None
    city: str | None = None
    country: str
    phone: str | None = None
    mobile: str | None = None
    email: str | None = None
    birthday: date | None = None
    important_info: str | None = None
    available_as_caseworker: bool
    vorarbeiter: bool = False  # seit 1.9.170
    plantafel: str  # seit 1.9.253
    cost_allocation: str | None = None
    active: bool


class EmployeeNameOut(BaseModel):
    """Rechtekonzept (seit 1.3.53, siehe CLAUDE.md): feldsicheres Gegenstück zu EmployeeOut für
    GET /api/employees, wenn ein Monteur (`field`) aufruft -- service_reports.html braucht von
    dort ausschließlich id/first_name/last_name/active für das Mitarbeiter-Auswahlfeld der
    kompakten Zeitbuchung (echter, bei der 1.3.52-Sperre übersehener Fund: `_role_dep` blockierte
    diesen Endpunkt für `field` komplett, das Auswahlfeld blieb dadurch stillschweigend leer,
    siehe der Aufruf mit `.catch(()=>[])`). Ohne Lohn-/Gehaltsfelder UND ohne `important_info`
    (freier, büro-interner Vermerk)."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    first_name: str
    last_name: str
    active: bool


class LaborRateSettingsOut(BaseModel):
    employer_cost_pct: Decimal
    productive_time_pct: Decimal
    annual_overhead: Decimal
    fixed_overhead_mode: str = "eur"
    fixed_overhead_value: Decimal = Decimal("0")
    variable_overhead_mode: str = "eur"
    variable_overhead_value: Decimal = Decimal("0")
    target_profit_pct: Decimal
    weeks_per_year: Decimal


class LaborRateSettingsUpdate(BaseModel):
    employer_cost_pct: Decimal = Field(ge=0, le=200)
    productive_time_pct: Decimal = Field(gt=0, le=100)
    # Legacy-Feld bleibt optional für ältere Clients; wird als fixe GK in EUR interpretiert.
    annual_overhead: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    fixed_overhead_mode: str | None = Field(default=None, pattern="^(eur|pct)$")
    fixed_overhead_value: Decimal | None = Field(default=None, ge=0)
    variable_overhead_mode: str | None = Field(default=None, pattern="^(eur|pct)$")
    variable_overhead_value: Decimal | None = Field(default=None, ge=0)
    target_profit_pct: Decimal = Field(ge=0, le=200)
    weeks_per_year: Decimal = Field(default=Decimal("52.00"), gt=0, le=53)


class LaborRateCalculationOut(BaseModel):
    commercial_employee_count: int
    direct_employee_count: int = 0
    variable_overhead_employee_count: int = 0
    weighted_mean_wage: Decimal | None
    annual_paid_hours: Decimal
    annual_productive_hours: Decimal
    annual_gross_wages: Decimal
    annual_employer_costs: Decimal
    direct_labor_annual_cost: Decimal = Decimal("0")
    variable_employee_gross_wages: Decimal = Decimal("0")
    variable_employee_employer_costs: Decimal = Decimal("0")
    variable_employee_costs: Decimal = Decimal("0")
    labor_cost_per_productive_hour: Decimal | None
    fixed_overhead_annual: Decimal = Decimal("0")
    fixed_overhead_per_productive_hour: Decimal | None = None
    manual_variable_overhead_annual: Decimal = Decimal("0")
    variable_overhead_annual: Decimal = Decimal("0")
    variable_overhead_per_productive_hour: Decimal | None = None
    total_overhead_annual: Decimal = Decimal("0")
    overhead_per_productive_hour: Decimal | None
    self_cost_per_hour: Decimal | None
    target_profit_per_hour: Decimal | None
    suggested_labor_rate: Decimal | None
    current_labor_rate: Decimal
    difference_to_current: Decimal | None
    can_calculate: bool
    note: str | None = None


class SettingOptionCreate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=180)
    value: Pflichttext = Field(min_length=1)
    sort_order: int = Field(default=100, ge=0, le=99999)
    active: bool = True
    is_default: bool = False


class SettingOptionUpdate(SettingOptionCreate):
    pass


class SettingOptionOut(_felder_ohne_pruefung(SettingOptionCreate, "_SettingOptionCreateFelder")):
    id: int
    group_key: str


class SettingOptionGroupOut(BaseModel):
    id: int
    group_key: str
    label: str
    description: str | None
    sort_order: int
    options: list[SettingOptionOut] = Field(default_factory=list)


class AppUserCreate(BaseModel):
    username: Pflichttext = Field(min_length=3, max_length=80)
    password: str = Field(min_length=8, max_length=200)
    display_name: Pflichttext = Field(min_length=1, max_length=160)
    employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    # Seit "Rechtekonzept" (siehe CLAUDE.md "Rechtekonzept" -> "Vier Rollen"): vier statt zwei
    # Rollen -- "office" ist in buero_finanzen/buero_auftrag aufgeteilt. Der SCHEMA-Standardwert
    # (greift nur, wenn ein Aufruf "role" ganz weglässt -- users.html schickt immer einen
    # ausdrücklich gewählten Wert, dieser Default betrifft also praktisch nur einen künftigen
    # API-/Skript-Aufrufer ohne eigene Rollenwahl) ist bewusst "buero_auftrag", die restriktivere
    # der beiden Bürorollen -- niemand soll allein durch Weglassen des Feldes Zugriff auf
    # Kalkulationsgrundlagen/Betriebskosten/Vergütung (buero_finanzen) erben. Die Sidebar-
    # Voreinstellung in users.html bleibt davon unabhängig weiterhin "field" (Monteur), die am
    # wenigsten privilegierte Rolle über ALLE vier hinweg -- siehe dort für die Begründung.
    role: str = Field(default="buero_auftrag", pattern="^(admin|buero_finanzen|buero_auftrag|field)$", max_length=30)
    active: bool = True
    # Kalender-Modul, Stufe 2 (Outlook-Sync) -- siehe AppUser.outlook_mailbox, app/models.py.
    outlook_mailbox: str | None = Field(default=None, max_length=255)
    einsaetze_im_kalender: bool = False  # seit 1.11.74 (W2): Einsätze der Plantafel im Kalender dieses Kontos


class AppUserUpdate(BaseModel):
    username: Pflichttext = Field(min_length=3, max_length=80)
    display_name: Pflichttext = Field(min_length=1, max_length=160)
    employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    role: str = Field(default="buero_auftrag", pattern="^(admin|buero_finanzen|buero_auftrag|field)$", max_length=30)
    active: bool = True
    new_password: str | None = Field(default=None, min_length=8, max_length=200)
    outlook_mailbox: str | None = Field(default=None, max_length=255)
    # seit 1.11.74 (W2): weggelassen oder null = unverändert (Regel 22 -- das Schema ist sonst ein volles Update; ein Aufrufer ohne das Feld schaltet
    # nichts ab)
    einsaetze_im_kalender: bool | None = None


class AppUserOut(BaseModel):
    id: int
    username: str
    display_name: str
    employee_id: int | None = None
    role: str
    active: bool
    created_at: datetime
    last_login_at: datetime | None = None
    two_factor_configured: bool = False
    outlook_mailbox: str | None = None
    einsaetze_im_kalender: bool = False  # seit 1.11.74 (W2)
    active_sessions: int = 0  # seit 1.8.103: geltende Sitzungen (Benutzerverwaltung, "Alle Sitzungen beenden")
    trusted_device_count: int = 0  # seit 1.8.106: geltende vertraute Geräte -- "Alle Sitzungen beenden" meldet sie mit ab
    # Seit 1.9.342: wo das Konto steht (app/konto_loeschen.py::verwendungen()); leer = nie verwendet -- nur dann bietet die Seite „Löschen“ an,
    # sonst „Deaktivieren“ (verwendet und aktiv) oder nichts (verwendet und schon inaktiv).
    verwendet_in: list[str] = []


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)


class TwoFactorCodeRequest(BaseModel):
    code: Pflichttext = Field(min_length=1, max_length=64)


class TwoFactorVerifyRequest(TwoFactorCodeRequest):
    """Nur für die ROUTINE-Bestätigung (POST /api/account/2fa/verify) -- das zusätzliche
    trust_device-Feld existiert bewusst NICHT auf TwoFactorCodeRequest selbst, damit die
    Ersteinrichtung (setup/confirm, die weiterhin TwoFactorCodeRequest nutzt) es gar nicht erst
    entgegennehmen kann, siehe CLAUDE.md."""

    trust_device: bool = False


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    occurred_at: datetime
    actor_user_id: int | None = None
    actor_name: str
    action: str
    entity_type: str
    entity_id: str | None = None
    entity_label: str | None = None
    project_id: int | None = None
    field_name: str | None = None
    field_label: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    request_method: str | None = None
    request_path: str | None = None
    details: str | None = None
    entity_type_label: str | None = None  # seit 1.8.138: lesbare Art (app/verlauf_namen.py); entity_type bleibt roh (Filter)
    einheit: str | None = None  # seit 1.9.123: Einheit der Werte („m²“, „€“, „h“ …), angezeigt hinter dem neuen Wert


class OrderCreateFromQuote(BaseModel):
    # Seit 1.8.71 (Befund 4d): ohne Datum in der Anfrage das Berliner Datum, nicht die Uhr des Rechners (Server: UTC).
    order_date: date = Field(default_factory=berlin_today)
    execution_start: date | None = None
    execution_end: date | None = None
    caseworker_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    project_manager_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    payment_terms: str | None = None
    remarks: str | None = None
    # Seit 1.9.124 (Stufe 5, R2, Punkt 1): ein neuer Auftrag beginnt immer mit „läuft“ -- ein mitgeschickter Status (bis 1.9.123 „beauftragt“ oder
    # „arbeitsvorbereitung“ aus dem Dialog des Angebots) wird mit 422 abgelehnt, statt still verworfen.
    status: str | None = Field(default=None, max_length=50)

    @field_validator("status")
    @classmethod
    def _kein_status(cls, value):
        raise ValueError(STATUS_NUR_UEBER_AKTIONEN)


STATUS_NUR_UEBER_AKTIONEN = ("Der Status eines Auftrags ändert sich nur über Pausieren, Fortsetzen, Abschließen und Stornieren "
                             "(POST /api/orders/{id}/status).")


class OrderStatusChangeRequest(BaseModel):
    """Seit 1.9.124 (Stufe 5, R2, Punkt 1): ein Übergang des Auftragsstatus (app/auftragsstatus.py::status_aendern()). Ein Status außerhalb der
    vier Werte und Pausieren oder Stornieren ohne Begründung ergeben 422; was vom Stand abhängt (Ausgangsstatus, Abschließen ohne
    Schlussrechnung), prüft der Server unter der Sperre (409)."""
    status: Literal["laeuft", "pausiert", "abgeschlossen", "storniert"]
    reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _begruendung(self):
        if self.status in ("pausiert", "storniert") and not (self.reason or "").strip():
            raise ValueError("Pausieren und Stornieren brauchen eine Begründung.")
        return self


class OrderStornoZurueckRequest(BaseModel):
    """Seit 1.9.131 (Stufe 5, R2 Nachrunde, Punkt 2): Storno zurücknehmen (app/auftragsstatus.py::storno_zuruecknehmen()) -- die Begründung ist
    Pflicht (leer 422)."""
    reason: str = Field(max_length=2000)

    @model_validator(mode="after")
    def _begruendung(self):
        if not self.reason.strip():
            raise ValueError("Storno zurücknehmen braucht eine Begründung.")
        return self


# Seit 1.9.126 (Stufe 5, R2, Punkt 1): die Zahlen der Akte je Auftrag (app/akte.py::zahlen()).
class AkteLeistungOut(BaseModel):
    auftragssumme: Decimal
    nachtraege: Decimal
    abgerechnet: Decimal
    abgerechnet_prozent: int | None = None
    vollstaendig: bool
    noch_nicht_abgerechnet: Decimal
    unter_auftragssumme: Decimal
    ueber_auftragssumme: Decimal


class AkteZahlungOut(BaseModel):
    rechnungen: int
    in_rechnung: Decimal
    bezahlt: Decimal
    bezahlt_prozent: int | None = None
    erstattet: Decimal
    skonto: Decimal
    unbezahlt: Decimal
    einbehalt: Decimal
    guthaben: Decimal
    ueberfaellig: Decimal
    ueberfaellig_seit: date | None = None


class AkteMitarbeiterStundenOut(BaseModel):
    employee_id: int
    name: str
    tage: int
    fahrzeit: Decimal
    stunden: Decimal


class AkteStundenOut(BaseModel):
    soll: Decimal
    gebucht: Decimal
    fahrzeit: Decimal
    baustelle_werkstatt: Decimal
    ohne_position: Decimal
    abweichung: Decimal
    prozent_vom_soll: int | None = None
    je_zeitart: dict[str, Decimal] = Field(default_factory=dict)
    mitarbeiter: list[AkteMitarbeiterStundenOut]


class AktePositionOut(BaseModel):
    item_id: int
    abgerechnet_menge: Decimal
    abgerechnet_prozent: int | None = None
    stunden_ist: Decimal
    stunden_soll: Decimal | None = None


class AkteStandQuelleOut(BaseModel):
    invoice_id: int
    invoice_number: str | None = None
    invoice_date: date | None = None
    invoice_type: str
    bezeichnung: str | None = None


class AktePositionenOut(BaseModel):
    zeilen: list[AktePositionOut]
    quelle: AkteStandQuelleOut | None = None


class AkteZahlenOut(BaseModel):
    order_id: int
    leistung: AkteLeistungOut
    zahlung: AkteZahlungOut
    stunden: AkteStundenOut
    positionen: AktePositionenOut


class OrderStatusChangeOut(BaseModel):
    id: int
    order_id: int
    old_status: str
    new_status: str
    old_status_label: str
    new_status_label: str
    action: str | None = None
    reason: str | None = None
    without_invoice: bool = False
    changed_at: datetime
    changed_by_name: str


class OrderUpdate(PartialUpdate):
    """Teil-Update seit 1.8.32 (Regel 22): mit dem neuen Feld execution_period hätte jeder Aufrufer,
    der es nicht kennt, den Ausführungszeitraum beim Speichern geleert. Seit 1.9.124 ohne Status: ein mitgeschickter Status ergibt 422
    (Übergänge nur über POST /api/orders/{id}/status)."""
    NOT_NULL = frozenset({"title", "order_date"})
    title: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    status: str | None = Field(default=None, max_length=50)
    order_date: date | None = None
    execution_start: date | None = None
    execution_end: date | None = None
    execution_period: str | None = Field(default=None, max_length=255)  # Freitext aus dem Angebot, seit 1.8.32
    caseworker_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    project_manager_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    payment_terms: str | None = None
    remarks: str | None = None
    intro_text: str | None = None
    outro_text: str | None = None
    outro_text_2: str | None = None
    fuer_unternehmen: bool | None = None  # seit 1.12.0 (E-Rechnung E1): null = wie der Kunde

    @field_validator("status")
    @classmethod
    def _kein_status(cls, value):
        raise ValueError(STATUS_NUR_UEBER_AKTIONEN)


class OrderSectionOut(BaseModel):
    id: int
    parent_id: int | None
    title: str
    description: str | None
    sort_order: int
    section_number: str | None


class OrderItemOut(BaseModel):
    id: int
    section_id: int | None
    source_quote_item_id: int | None
    sort_order: int
    position_number: str
    gaeb_oz: str | None
    position_type: str
    source_external_id: str | None
    short_text: str
    long_text: str
    quantity: Decimal
    unit: str
    unit_price: Decimal
    include_in_total: bool
    line_total: Decimal
    # Seit 1.8.82 (R4a Punkt 2): warum Einheitspreis, Einheit und "in Summe" gesperrt sind (abgerechnet), sonst None.
    price_lock: str | None = None
    # Seit 1.8.83 (R4a Punkt 3): Nachtrag am Auftrag, und warum er nicht (mehr) entfernt werden kann.
    is_addendum: bool = False
    addendum_lock: str | None = None


class OrderAddendumCreate(BaseModel):
    """Nachtrag am Auftrag anlegen (seit 1.8.83, R4a Punkt 3) -- Nummer ("N1" …) und Reihenfolge vergibt der Server."""
    short_text: Pflichttext = Field(min_length=1)
    long_text: str = ""
    quantity: Decimal = Field(ge=0)
    unit: Pflichttext = Field(min_length=1, max_length=50)
    unit_price: Decimal = Field(ge=0)
    include_in_total: bool = True


class OrderItemUpdate(PartialUpdate):
    """Seit 1.8.96 Teil-Update (Regel 22): die Felder der LV-Liste schicken nur Menge, Einheit bzw. Einheitspreis -- vorher ging
    der beim Laden gemerkte Stand aller Felder mit. Die Sperren (app/order_locks.py) prüfen die gesendeten Felder."""
    NOT_NULL = frozenset({"quantity", "unit", "unit_price", "short_text", "long_text", "position_type", "include_in_total"})
    quantity: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    unit: PflichttextWennDa = Field(default=None, min_length=1, max_length=50)
    unit_price: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    short_text: PflichttextWennDa = Field(default=None, min_length=1)
    long_text: str | None = None
    position_type: str | None = Field(default=None, max_length=30)
    gaeb_oz: str | None = Field(default=None, max_length=100)
    include_in_total: bool | None = None


class OrderSectionUpdate(BaseModel):
    title: Pflichttext = Field(min_length=1, max_length=255)
    description: str | None = None


class OrderSyncRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class OrderRevisionCreate(BaseModel):
    reason: Pflichttext = Field(default="Auftragsstand manuell gesichert", min_length=1, max_length=255)


class OrderRevisionOut(BaseModel):
    id: int
    order_id: int
    revision_number: int
    reason: str
    source: str
    created_by_name: str
    created_at: datetime


class ERechnungPflichtOut(BaseModel):
    """Ist eine E-Rechnung Pflicht? (seit 1.12.0, app/e_rechnung.py::pflicht())"""
    wert: str
    text: str
    grund: str | None = None


class OrderOut(BaseModel):
    id: int
    order_number: str
    project_id: int
    project_number: str
    project_name: str
    source_quote_id: int
    quote_number_snapshot: str
    title: str
    status: str
    vat_rate: Decimal
    intro_text: str | None
    outro_text: str | None
    outro_text_2: str | None = None
    tax_key_id: int | None = None
    tax_notice_text: str | None = None
    contract_basis: str = "bgb"
    contract_basis_label: str | None = None
    contract_basis_manual: bool = False
    contract_basis_clause_reviewed: bool | None = None
    customer_id: int | None = None
    fuer_unternehmen: bool | None = None  # seit 1.12.0 (E-Rechnung E1)
    kunde_ust_status: str | None = None
    e_rechnung: ERechnungPflichtOut | None = None
    customer_name: str
    customer_number: str | None
    customer_address: str | None
    property_name: str | None
    property_address: str | None
    order_date: date
    execution_start: date | None
    execution_end: date | None
    execution_period: str | None = None
    payment_terms: str | None
    remarks: str | None
    caseworker_employee_id: int | None
    caseworker_name: str | None
    project_manager_employee_id: int | None
    project_manager_name: str | None
    sections: list[OrderSectionOut] = Field(default_factory=list)
    section_totals: dict[str, Decimal] = Field(default_factory=dict)  # seit 1.9.128: Summe je LV-Titel und der Nachträge (nur Büro)
    items: list[OrderItemOut] = Field(default_factory=list)
    net_total: Decimal
    optional_total: Decimal = Decimal("0")
    vat_total: Decimal
    gross_total: Decimal
    source_quote_in_sync: bool | None = None
    invoiced_net: Decimal | None = None
    invoiced_gross: Decimal | None = None
    open_net: Decimal | None = None
    open_gross: Decimal | None = None
    revision_count: int = 0
    current_revision_number: int = 0
    created_at: datetime
    email_sent_at: datetime | None = None
    email_sent_to: str | None = None
    recipient_email: str | None = None  # aktuell hinterlegte Kunden-E-Mail, für die Versand-Oberfläche
    # Leistungsart und Gewährleistungsdauer (seit 1.8.46, app/warranty.py::order_warranty_info()).
    work_kind: str | None = None
    work_kind_label: str | None = None
    warranty_months: int | None = None
    warranty_days: int | None = None
    warranty_set: bool = False
    warranty_text: str | None = None
    warranty_follows_proposal: bool | None = None
    warranty_proposals: dict[str, dict | None] | None = None
    warranty_lock_text: str | None = None  # seit 1.8.50
    has_active_acceptance: bool | None = None  # seit 1.8.46: sperrt den Abgleich mit dem Angebot
    source_quote_sync_blocked: str | None = None  # seit 1.8.71: Grund, warum der Abgleich gesperrt ist (Status, Positionen)
    # Seit 1.8.72: je Rechnungsart (abschlag_pauschal, abschlag_leistungsstand, schluss) der Grund, warum eine neue gesperrt
    # ist, sonst None (app/invoices.py::create_block_reason()).
    invoice_create_blocks: dict[str, str | None] | None = None
    # Seit 1.8.82 (R4a Punkt 2, app/order_locks.py): nach der Schlussrechnung ist alles gesperrt (order_lock), ab der ersten
    # gültigen Rechnung der Steuersatz (tax_lock) -- je der Grund, sonst None.
    order_lock: str | None = None
    tax_lock: str | None = None
    addendum_create_block: str | None = None  # seit 1.8.83: warum kein Nachtrag mehr angelegt werden kann
    # Seit 1.9.124 (Stufe 5, R2, Punkt 1): lesbarer Status, die möglichen Übergänge mit Pflicht zur Begründung, was „Abschließen“ verlangt, der
    # letzte Wechsel mit Begründung (app/auftragsstatus.py::status_info()).
    status_label: str | None = None
    status_info: dict | None = None
    # Seit 1.9.125 (Stufe 5, R2, Punkt 1): die Phase aus den Daten (app/akte.py::phasen()) mit den fünf Schritten.
    phase: str | None = None
    phase_label: str | None = None
    phasen: dict | None = None


class OrderFieldAccessItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    position_number: str | None = None
    gaeb_oz: str | None = None
    short_text: str
    unit: str | None = None


class OrderFieldAccessOut(BaseModel):
    """Rechtekonzept, Teil B (siehe CLAUDE.md): feldsicheres Gegenstück zu OrderOut für
    GET /api/orders/{order_id}, wenn ein Monteur (`field`) aufruft -- exakt die Felder, die
    service_reports.html (Auftragsnummer/Kundenname in der Kopfzeile, LV-Positionen als Auswahl
    für die Zeitbuchung) und time_tracking.html (ensureOrderItems()) tatsächlich lesen. Bewusst
    OHNE unit_price/line_total/net_total/vat_total/gross_total/invoiced_*/open_* (das LV ist ein
    kaufmännisches Dokument, order_to_dict() liefert es vollständig), ohne Vertragstexte
    (intro/outro/payment_terms/remarks/tax_notice_text), ohne Sachbearbeiter/Projektleiter,
    ohne Kundenadresse/-nummer, ohne Revisions-/Versand-Metadaten -- und ohne customer_id:
    dadurch rendert service_reports.html den Kundennamen für einen Monteur automatisch als
    reinen Text statt als Link auf die (Büro-)Kundenseite, ohne eigene Rollenlogik im Template."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    order_number: str
    customer_name: str
    items: list[OrderFieldAccessItemOut] = Field(default_factory=list)
    # seit 1.9.77 (Stufe 4, R4 Nachtrag 2): ob sie hier einen Bericht anlegen darf -- seit 1.9.79 bei jedem nicht stornierten Auftrag
    # (app/service_reports.py::bericht_zum_auftrag_moeglich(), dieselbe Regel wie POST …/service-reports; 1.9.77–1.9.78 nur in ihrer Liste)
    bericht_anlegen: bool = False
    # seit 1.9.82 (Stufe 4, R4 Nachtrag 3, B): bucht sie hier keine Zeiten (abgeschlossen oder storniert), die Meldung dazu -- die Seite zeigt
    # sie statt „Zeit nachtragen“ (app/time_tracking.py::auftrag_zeiten_gesperrt(), dieselbe Regel wie beim Buchen)
    zeiten_gesperrt: str | None = None


class FieldOrderLineOut(BaseModel):
    """Seit 1.9.79 (Stufe 4, R4 Nachtrag 3): ein Treffer der Auftragssuche der Monteurin (GET /api/field-view/auftraege-suche) -- genau die
    Anzeigefelder ihrer Liste (app/planning.py::auftrag_zeile()), kappt strukturell, falls die Funktion je mehr liefert."""
    id: int
    order_number: str
    title: str | None = None
    property_name: str | None = None
    customer_name: str | None = None
    property_address: str | None = None


class FieldRoofAreaPickOut(BaseModel):
    """Seit 1.9.79: eine Dachfläche zur Auswahl beim Anlegen eines Berichts aus dem Dialog -- nur id und Name."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class FieldReportCreateDataOut(BaseModel):
    """Seit 1.9.79: was der Dialog „Für welchen Auftrag?“ zum Anlegen braucht (GET /api/field-view/auftraege/{id}/bericht-anlegen) --
    der Auftrag als Zeile der Liste und seine Dachflächen (id, Name)."""
    auftrag: FieldOrderLineOut
    dachflaechen: list[FieldRoofAreaPickOut] = Field(default_factory=list)


class OrderContractBasisUpdate(BaseModel):
    """Vertragsgrundlage am Auftrag ändern (seit 1.8.21) -- nur mit Begründung."""
    contract_basis: Pflichttext = Field(min_length=1, max_length=30)
    reason: Pflichttext = Field(min_length=1, max_length=2000)


class OrderWarrantyUpdate(BaseModel):
    """Leistungsart und Gewährleistungsdauer festlegen (seit 1.8.46). Alle Felder Pflicht -- reason darf null sein,
    wenn die Dauer dem Vorschlag entspricht (bewusste Übernahme); weicht sie ab, lehnt app/warranty.py ohne ab."""
    model_config = ConfigDict(extra="forbid")
    work_kind: Pflichttext = Field(min_length=1, max_length=20)
    warranty_months: int = Field(ge=0, le=360)
    warranty_days: int = Field(ge=0, le=366)
    reason: str | None = Field(max_length=2000)


class OrderAcceptanceCreate(BaseModel):
    """Abnahme erfassen (seit 1.8.46) -- als JSON im Formularfeld "data" neben den Belegen. Ohne Vorgaben: Datum,
    Art, Umfang, Ergebnis und die beiden Vorbehalte kommen ausdrücklich; die Regeln je Fall prüft app/acceptances.py."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["foermlich", "ausdruecklich", "schluessig"]
    accepted_on: date
    scope: Literal["gesamt", "teil"]
    scope_description: str | None = None
    roof_area_ids: list[int] = Field(default_factory=list, max_length=100)
    result: Literal["abgenommen", "verweigert"]
    reservation_defects: StrictBool | None = None
    reservation_penalty: StrictBool | None = None
    contractor_objections: str | None = None
    declared_by: Literal["auftraggeber", "beteiligter"]
    participant_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    conduct_reason: str | None = None


class OrderAcceptanceDiscard(BaseModel):
    reason: Pflichttext = Field(min_length=1, max_length=2000)


class DefectCreate(BaseModel):
    """Mangel erfassen (seit 1.8.49) -- als JSON im Formularfeld "data" neben Fotos und Belegen; die Regeln (Beschreibung
    Pflicht, Dachfläche aus dem Objekt der Abnahme, Frist nicht vor der Abnahme) prüft app/defects.py."""
    model_config = ConfigDict(extra="forbid")
    description: str | None = None
    roof_area_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    location: str | None = Field(default=None, max_length=500)
    remedy_due_on: date | None = None


class DefectStance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stance: Literal["anerkannt", "bestritten"]
    reason: str | None = Field(default=None, max_length=2000)


class DefectRelease(BaseModel):
    model_config = ConfigDict(extra="forbid")
    released: StrictBool
    reason: str | None = Field(default=None, max_length=2000)


class DefectStatusChange(BaseModel):
    """Status eines Mangels weiterschreiben (seit 1.8.49) -- als JSON im Formularfeld "data" neben den Belegen. due_on
    (seit 1.8.55): neue Beseitigungsfrist, nur bei "zurück auf offen"."""
    model_config = ConfigDict(extra="forbid")
    status: Literal["offen", "beseitigt", "beseitigung_abgenommen", "erledigt_ohne"]
    event_date: date | None = None
    reason: str | None = None
    declared_by: Literal["auftraggeber", "beteiligter"] | None = None
    participant_id: int | None = None
    due_on: date | None = None


class DefectDiscard(BaseModel):
    reason: Pflichttext = Field(min_length=1, max_length=2000)


class FieldDefectPhotoOut(BaseModel):
    """Foto eines Mangels für den Monteur (seit 1.8.52) -- nur die ID, abrufbar über den Monteur-Weg."""
    id: int


class FieldDefectOut(BaseModel):
    """Mangel zur Beseitigung für den Monteur (seit 1.8.52, /mobil) -- die Positivliste: wo (Auftrag, Objekt), was
    (Beschreibung, Ort, Dachfläche), bis wann (Frist), Fotos. Alles andere (Haltung, Abnahme, Gewährleistung, Verlauf,
    Belege) fehlt im Schema und kommt deshalb nie an, auch wenn die Geschäftslogik mehr liefern sollte."""
    id: int
    order_id: int
    order_number: str | None = None
    property_name: str | None = None
    property_address: str | None = None
    description: str
    location: str | None = None
    roof_area_name: str | None = None
    remedy_due_on: date | None = None
    remedy_overdue: bool
    photos: list[FieldDefectPhotoOut]


class FieldDefectRemedied(BaseModel):
    """Monteur meldet "beseitigt" (seit 1.8.52) -- als JSON im Formularfeld "data" neben den Fotos. client_uuid macht
    die Meldung wiederholbar (Stufe 3). Seit 1.8.54 optional ein kurzer Hinweis (note) -- nur fürs Büro sichtbar, als
    Text des Eintrags; jedes andere Feld bleibt verboten."""
    model_config = ConfigDict(extra="forbid")
    client_uuid: Pflichttext = Field(min_length=1, max_length=36)
    event_date: date
    note: str | None = Field(default=None, max_length=500)


class FieldDefectReportOut(BaseModel):
    defect_id: int
    event_id: int
    event_date: date
    photo_count: int


class OrderContractBasisChangeOut(BaseModel):
    id: int
    order_id: int
    old_basis: str
    old_label: str | None = None
    new_basis: str
    new_label: str | None = None
    reason: str
    changed_by_name: str
    changed_at: datetime


class ContractTemplateSectionIn(BaseModel):
    heading: str | None = Field(default=None, max_length=255)
    body_text: str | None = Field(default=None, max_length=50000)
    consumer_only: bool = False
    with_checkbox: bool = False
    early_start: bool = False  # seit 1.8.34: Ankreuzfeld = Verlangen des vorzeitigen Beginns


class ContractTemplateSectionOut(BaseModel):
    id: int
    sort_order: int
    heading: str | None = None
    body_text: str | None = None
    consumer_only: bool
    with_checkbox: bool
    early_start: bool = False


class ContractTemplateUpdate(BaseModel):
    """Seit 1.8.32: die ganze Vorlage auf einmal (Titel, Abschnitte in Reihenfolge, Prüfangaben) --
    alle Felder Pflicht (ohne Vorgabewert, fehlt eins: 422), damit ein Aufrufer nie still Abschnitte
    oder die Prüfung leert (Regel 22). Abschnitte ohne Überschrift und Text fallen weg."""
    title: str | None = Field(max_length=255)
    sections: list[ContractTemplateSectionIn] = Field(max_length=100)
    reviewed_on: date | None
    reviewed_by: str | None = Field(max_length=160)


class ContractCaseFieldOut(BaseModel):
    field: str
    label: str
    placeholder: str


class ContractTemplateOut(BaseModel):
    basis_key: str
    label: str
    title: str | None = None
    sections: list[ContractTemplateSectionOut]
    reviewed_on: date | None = None
    reviewed_by: str | None = None
    reviewed: bool
    has_content: bool
    unknown_placeholders: list[str]
    unused_case_fields: list[ContractCaseFieldOut]
    updated_at: datetime | None = None
    updated_by_name: str | None = None
    review_reset: bool = False  # nur in der Antwort auf PUT: Inhalt geändert, Prüfangaben gelöscht


class ContractPlaceholderOut(BaseModel):
    placeholder: str
    description: str


class ContractTemplatesOverviewOut(BaseModel):
    placeholders: list[ContractPlaceholderOut]
    templates: list[ContractTemplateOut]


class OrderContractVersionOut(BaseModel):
    """Festgeschriebene Fassung (seit 1.8.33). document: der Ablage-Eintrag des PDFs (Vertrag samt
    Anlage) wie im Versandprotokoll, abrufbar über /api/sent-documents/{id}/file."""
    id: int
    version_no: int
    basis_key: str
    basis_label: str | None = None
    is_consumer: bool
    content_sha256: str
    document: dict
    attachment_kind: str
    attachment_label: str
    case_fields: dict[str, str | None]
    created_at_local: datetime | None = None
    created_by_name: str
    superseded_at_local: datetime | None = None
    current: bool
    too_large: bool
    # seit 1.8.34: die Ankreuzfelder der Fassung (Abschnitte mit with_checkbox aus dem eingefrorenen Inhalt)
    checkboxes: list[dict] = []


class OrderContractSignatureOut(BaseModel):
    """Unterschrift unter dem Vertrag (seit 1.8.34). document: Unterschriftsblatt bzw. Scan in der Ablage;
    checkboxes: Stand der Ankreuzfelder beim Unterschreiben; withdrawal: nur bei einem Verbrauchervertrag."""
    id: int
    method: str
    method_label: str
    version_id: int
    version_no: int
    signed_on: date
    customer_signer_name: str | None = None
    company_signer_name: str | None = None
    checkboxes: list[dict]
    content_sha256: str
    content_intact: bool
    document: dict
    document_check: dict
    recorded_at_local: datetime | None = None
    recorded_by_name: str
    withdrawal: dict | None = None
    # Seit 1.8.35: die unterschriebene Abschrift (Fassung + Unterschriftsblatt bzw. Scan) in der Ablage;
    # None bei einer Unterschrift von vor 1.8.35, bis der erste Versand sie nachholt.
    copy_document: dict | None = None
    copy_check: dict | None = None
    copy_too_large: bool = False


class OrderContractOut(BaseModel):
    id: int
    order_id: int
    status: str  # entwurf | festgeschrieben (seit 1.8.33) | unterschrieben (seit 1.8.34)
    execution_period: str | None = None
    payment_plan: str | None = None
    special_terms: str | None = None
    created_by_name: str
    created_at: datetime
    updated_by_name: str | None = None
    updated_at: datetime | None = None
    # seit 1.8.33: Fassungen (neueste zuerst), Abweichungen der gültigen Fassung vom Auftrag, Empfänger
    versions: list[OrderContractVersionOut] = []
    differences: list[str] = []
    recipient_email: str | None = None
    signature: OrderContractSignatureOut | None = None  # seit 1.8.34


class OrderContractStateOut(BaseModel):
    order_id: int
    basis_key: str
    basis_label: str | None = None
    template_available: bool
    template_reviewed: bool
    unused_case_fields: list[ContractCaseFieldOut]
    is_consumer: bool
    warranty_missing: bool = False  # seit 1.8.50: Vorlage nutzt {gewaehrleistung}, Dauer nicht festgelegt
    contract: OrderContractOut | None = None


class OrderContractUpdate(PartialUpdate):
    """Fallfelder des Vertragsentwurfs (seit 1.8.32) -- Teil-Update, nur gesendete Felder (Regel 22)."""
    execution_period: str | None = Field(default=None, max_length=20000)
    payment_plan: str | None = Field(default=None, max_length=20000)
    special_terms: str | None = Field(default=None, max_length=20000)


class ContractLastSentQuoteOut(BaseModel):
    sent_document_id: int
    filename: str
    sha256: str
    size_bytes: int
    sent_on: date
    how: str
    intact: bool
    problem: str | None = None


class ContractAttachmentOptionsOut(BaseModel):
    """Anlage beim Festschreiben (seit 1.8.33): die zuletzt versendete Fassung des Angebots, ob der
    heutige Stand davon abweicht und ob das Büro wählen muss."""
    quote_number: str | None = None
    quote_available: bool
    last_sent: ContractLastSentQuoteOut | None = None
    matches_current: bool | None = None
    choice_required: bool
    default: str | None = None


class OrderContractFreeze(BaseModel):
    """Festschreiben (seit 1.8.33). Ohne attachment nur, wenn die zuletzt versendete Fassung des
    Angebots seinem heutigen Stand entspricht -- sonst wählt das Büro: "versendet" mit der ID dieser
    Fassung (attachment_document_id) oder "aktuell"."""
    attachment: Literal["versendet", "aktuell"] | None = None
    attachment_document_id: int | None = None


class OrderContractSignOnDevice(BaseModel):
    """Unterschrift auf dem Gerät (seit 1.8.34): gebunden an die Fassung und die PDF-Prüfsumme, die der
    Kunde gesehen hat; checkboxes enthält JEDES Ankreuzfeld der Fassung mit true/false (fehlt eins: 400);
    die Unterschriften als PNG (Base64, auch als data:-URL) wie beim Einsatzbericht."""
    version_id: int
    pdf_sha256: str = Field(max_length=64)
    checkboxes: dict[str, StrictBool]
    customer_name: str = Field(max_length=160)
    customer_signature_png_base64: str = Field(max_length=4_000_000)
    company_name: str = Field(max_length=160)
    company_signature_png_base64: str = Field(max_length=4_000_000)


class ContractBasisOptionOut(BaseModel):
    key: str
    label: str
    clause_reviewed: bool


class ContractBasisClauseOut(BaseModel):
    basis_key: str
    label: str
    clause_text: str | None = None
    reviewed_on: date | None = None
    reviewed_by: str | None = None
    reviewed: bool
    updated_at: datetime | None = None
    updated_by_name: str | None = None
    review_reset: bool = False  # nur in der Antwort auf PUT: Text geändert, Prüfangaben gelöscht


class ContractBasisClauseUpdate(BaseModel):
    clause_text: str | None = Field(default=None, max_length=20000)
    reviewed_on: date | None = None
    reviewed_by: str | None = Field(default=None, max_length=160)


class OrderEmailSend(BaseModel):
    to_email: str | None = None  # None = automatisch aus Kundenstammdaten; mehrere mit Komma
    cc_email: str | None = None  # seit 1.8.17, mehrere mit Komma
    dispatch_key: Pflichttext = Field(min_length=8, max_length=80)  # seit 1.8.17: Schlüssel des Versandauftrags


class TaxKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str
    vat_rate: Decimal
    notice_text: str | None
    is_default: bool
    archived: bool
    ust_kategorie: str | None = None  # seit 1.12.0 (E-Rechnung E1)


class ChangelogEntryOut(BaseModel):
    version: str
    title: str
    html: str


class ReminderLevelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    level: int
    label: str
    days_after_previous_step: int
    fee_amount: Decimal
    text_template: str | None
    email_subject_template: str | None
    email_body_template: str | None
    active: bool


class ReminderLevelUpdate(PartialUpdate):
    """Seit 1.8.80 Teil-Update (Regel 22): bei ausgeschalteten Mahngebühren schickt die Seite keine Gebühr, der Bereich
    "E-Mail-Vorlagen" nur Betreff und Text -- vorher schickte er den beim Laden gemerkten Stand aller Felder mit."""
    NOT_NULL = frozenset({"label", "days_after_previous_step", "fee_amount", "active"})
    label: PflichttextWennDa = Field(default=None, min_length=1, max_length=120)
    days_after_previous_step: int | None = Field(default=None, ge=1, le=365)
    fee_amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2, le=ZAHL_12)
    text_template: str | None = None
    email_subject_template: str | None = Field(default=None, max_length=255)
    email_body_template: str | None = None
    active: bool | None = None


class ReminderCreate(BaseModel):
    # Seit 1.8.79 nur die nächste Stufe: leer = die nächste; angegeben muss sie es sein (sonst 409).
    level: int | None = Field(default=None, ge=1, le=3)


class ReminderBulkCreate(BaseModel):
    """Seit 1.8.79 (Z2a Nr. 1): Entwürfe für mehrere Rechnungen, je die nächste Stufe."""
    invoice_ids: list[int] = Field(min_length=1, max_length=200)


class ReminderUpdate(BaseModel):
    # Seit 1.8.79 alle Felder Pflicht (Regel 22) und die Frist als Länge in Tagen -- sie rechnet ab dem Festschreiben. Seit
    # 1.8.80 ohne Gebühr: die geht über PUT /api/reminders/{id}/charges (nur bei eingeschalteten Mahngebühren).
    text: str | None
    payment_days: int = Field(ge=1, le=365)


class ReminderChargesUpdate(BaseModel):
    """Seit 1.8.80 (Z2b Nr. 5 und 6): Gebühr und Pauschale im Mahnungsentwurf bewusst übernehmen -- alle Felder Pflicht. Seit
    1.8.81 (Punkt 7) dazu die Verzugszinsen."""
    fee_amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2, le=ZAHL_12)
    fee_accepted: bool
    flat_fee_accepted: bool
    interest_accepted: bool


class ReminderPaymentLineOut(BaseModel):
    received_on: date
    amount: Decimal


class ReminderChargeLineOut(BaseModel):
    kind: str
    label: str
    amount: Decimal
    new: bool = False  # im Entwurf übernommen, entsteht beim Festschreiben
    paid: Decimal = Decimal("0")  # seit 1.8.81: darauf gezahlt
    sections: list[dict] = []  # seit 1.8.81: Abschnitte der Zinsen ({"text", …})


class LegalTextOut(BaseModel):
    """Seit 1.8.81: ein gedruckter Rechtstext der Mahnung (Platzhalter eingesetzt)."""
    key: str
    title: str
    text: str


class ReminderDeductedLineOut(BaseModel):
    """Seit 1.8.89 (Format 4): eine abgezogene Rechnung mit offenem Betrag in der Mahnung der Endrechnung."""
    invoice_id: int
    invoice_number: str | None = None
    invoice_type: str
    open: Decimal
    retained: Decimal


class ReminderAmountsOut(BaseModel):
    """Seit 1.8.79 (Z2a Nr. 4): Aufstellung des gemahnten Betrags, eingefroren an der Mahnung; seit 1.8.80 (Format 2) mit den
    Nebenforderungen und dem Gesamtbetrag; seit 1.8.89 (Format 4) mit den abgezogenen Rechnungen und dem angemahnten Betrag."""
    format: int = 1
    gross: Decimal
    payments: list[ReminderPaymentLineOut]
    skonto: Decimal
    retained: Decimal
    dunnable: Decimal
    deducted: list[ReminderDeductedLineOut] = []
    principal: Decimal | None = None
    charges_enabled: bool = False
    charges: list[ReminderChargeLineOut] = []
    charges_paid: Decimal = Decimal("0")  # seit 1.8.81 (Format 3)
    charges_open: Decimal | None = None
    total: Decimal | None = None
    legal_texts: list[LegalTextOut] = []  # seit 1.8.81 (Format 3): beim Festschreiben eingefroren


class ReminderFeeProposalOut(BaseModel):
    amount: Decimal
    level_label: str
    block: str | None = None  # seit 1.8.81: keine Gebühr neben der Pauschale (§ 288 Abs. 5 S. 3 BGB)


class ReminderFlatFeeProposalOut(BaseModel):
    amount: Decimal
    block: str | None = None


class ReminderInterestProposalOut(BaseModel):
    """Seit 1.8.81 (Punkt 7): Verzugszinsen bis zum Mahndatum -- oder block mit dem Grund, warum es keinen Vorschlag gibt."""
    amount: Decimal | None = None
    period_start: date | None = None
    period_end: date | None = None
    surcharge: Decimal | None = None
    sections: list[dict] = []
    block: str | None = None


class ReminderProposalsOut(BaseModel):
    """Seit 1.8.80: was der Entwurf vorschlägt (nur bei eingeschalteten Mahngebühren); seit 1.8.81 mit den Zinsen."""
    fee: ReminderFeeProposalOut
    flat_fee: ReminderFlatFeeProposalOut
    interest: ReminderInterestProposalOut | None = None


class ReplacedChargeOut(BaseModel):
    label: str
    amount: Decimal


class ReminderReplacesOut(BaseModel):
    """Seit 1.8.81: eine Mahnung, die das Festschreiben ersetzt, mit den Nebenforderungen, die dabei gegengebucht werden."""
    id: int
    reminder_number: str | None
    level: int
    charges: list[ReplacedChargeOut] = []


class ReminderPendingOut(BaseModel):
    """Seit 1.8.80: eine festgeschriebene Mahnung, die nie hinausging (nicht ersetzt)."""
    id: int
    reminder_number: str | None
    level: int
    label: str
    reminder_date: date
    dispatch_block: str | None = None
    charges: list[ReplacedChargeOut] = []  # seit 1.8.81: was beim Ersetzen gegengebucht würde
    an_andere_adresse: bool = False  # seit 1.11.55 (N2): per E-Mail nur an eine andere Adresse als die des Kunden


class ZugangsadresseOut(BaseModel):
    """Seit 1.11.56: eine Adresse, die per E-Mail unter An als Zugang zählt, mit Herkunft (Kunde, Empfangsbevollmächtigter) -- für die Rückfrage."""
    adresse: str
    wer: str


class ReminderOut(BaseModel):
    id: int
    reminder_number: str | None
    invoice_id: int
    invoice_number: str | None
    order_id: int
    level: int
    status: str
    reminder_date: date
    new_due_date: date | None
    # Seit 1.8.79: im Entwurf, was das Festschreiben heute setzen würde, und die Frist in Tagen.
    effective_reminder_date: date | None = None
    effective_new_due_date: date | None = None
    payment_days: int | None = None
    outstanding_amount: Decimal
    fee_amount: Decimal
    total_amount: Decimal
    amounts: ReminderAmountsOut | None = None
    text: str | None
    formatted_text: str
    customer_name: str
    email_sent_at: datetime | None = None
    email_sent_to: str | None = None
    recipient_email: str | None = None  # aktuell hinterlegte Kunden-E-Mail, für die Versand-Oberfläche
    zugang_adressen: list[ZugangsadresseOut] = []  # seit 1.11.56: was unter An als Zugang zählt (E-Mail, E-Mail 2, Empfangsbevollmächtigte)
    send_block: str | None = None  # seit 1.8.72: Rechnung storniert oder bezahlt -- kein Versand (app/reminders.py)
    # Seit 1.8.80 (Z2b): hinausgegangen am, ersetzt durch, Gebühr/Pauschale übernommen, Nebenforderungen, Vorschläge.
    reached_on: date | None = None
    an_andere_adresse: bool = False  # seit 1.11.55 (N2): nicht hinausgegangen, aber per E-Mail an eine andere Adresse als die des Kunden
    replaced_by_id: int | None = None
    replaced_by_number: str | None = None
    fee_accepted: bool = False
    flat_fee_accepted: bool = False
    interest_accepted: bool = False  # seit 1.8.81
    charges_enabled: bool | None = None
    charges: list[ReminderChargeLineOut] = []
    charges_paid: Decimal = Decimal("0")  # seit 1.8.81
    charges_open: Decimal | None = None
    proposals: ReminderProposalsOut | None = None
    legal_texts: list[LegalTextOut] = []  # seit 1.8.81: gedruckte Rechtstexte
    legal_text_warnings: list[str] = []  # seit 1.8.81: ungeprüft, nicht gedruckt
    replaces: list[ReminderReplacesOut] = []  # seit 1.8.81: im Entwurf, was das Festschreiben ersetzt


class ReminderBulkRejectedOut(BaseModel):
    invoice_id: int
    invoice_number: str | None
    reason: str


class ReminderBulkOut(BaseModel):
    created: list[ReminderOut]
    rejected: list[ReminderBulkRejectedOut]


class ReminderStatusOut(BaseModel):
    current_level: int
    next_level: int | None
    next_due_on: date | None
    is_due_now: bool
    draft: ReminderOut | None = None
    create_block: str | None = None  # seit 1.8.79: warum jetzt kein Entwurf entsteht
    pending: ReminderPendingOut | None = None  # seit 1.8.80: festgeschrieben, nie hinausgegangen
    dunning: dict | None = None  # seit 1.8.89: app/final_dunning.py::DunningState.as_dict() (Zahlbetrag, abgezogen in …)


class InvoiceNeedingAttentionOut(BaseModel):
    invoice_id: int
    invoice_number: str | None
    order_id: int
    customer_name: str
    due_date: date
    outstanding_amount: Decimal
    caseworker_employee_id: int | None = None
    current_level: int
    next_level: int | None
    next_due_on: date | None
    is_due_now: bool
    draft: ReminderOut | None = None
    create_block: str | None = None  # seit 1.8.79: leer und is_due_now = "zur Mahnung fällig"
    pending: ReminderPendingOut | None = None  # seit 1.8.80: festgeschrieben, nie hinausgegangen
    due_for_reminder: bool = False  # seit 1.8.80: "zur Mahnung fällig" (app/reminders.py::due_for_reminder())
    dunning: dict | None = None  # seit 1.8.89: an der Endrechnung die offenen abgezogenen Rechnungen (Zahlbetrag)


class DunningSettingsOut(BaseModel):
    """Seit 1.8.80 (Z2b Nr. 3): Mahngebühren und Verzugszinsen eingeschaltet?"""
    charges_enabled: bool


class DunningSettingsUpdate(BaseModel):
    charges_enabled: bool


class InvoiceChargeReversalOut(BaseModel):
    reason: str | None
    created_at: datetime
    created_by_name: str


class InvoiceChargeOut(BaseModel):
    """Seit 1.8.80: Nebenforderung einer Rechnung (Mahngebühr, Pauschale) mit Gegenbuchung, falls es eine gibt. Seit 1.8.81 auch
    Verzugszinsen (Zeitraum, Abschnitte, Hinweis bei abweichender Neuberechnung) und die Zahlungen darauf."""
    id: int
    kind: str
    kind_label: str
    label: str
    amount: Decimal
    paid: Decimal = Decimal("0")
    open: Decimal = Decimal("0")
    period_start: date | None = None
    period_end: date | None = None
    sections: list[dict] = []
    recalculated: Decimal | None = None
    reminder_id: int | None
    reminder_number: str | None
    created_at: datetime
    created_by_name: str
    reversed: bool
    reversal: InvoiceChargeReversalOut | None = None


class InvoiceDefaultStartOut(BaseModel):
    id: int
    starts_on: date
    basis: str
    basis_label: str
    source_text: str | None
    proposal_on: date | None
    reason: str | None
    created_at: datetime
    created_by_name: str


class InvoiceDefaultProposalOut(BaseModel):
    starts_on: date | None
    basis: str | None
    source_text: str | None
    reason: str | None


class InvoiceChargesOut(BaseModel):
    """Seit 1.8.80: Karte "Nebenforderungen und Verzug" der Rechnungsseite."""
    enabled: bool
    charges: list[InvoiceChargeOut]
    open_total: Decimal
    paid_total: Decimal = Decimal("0")  # seit 1.8.81: auf Nebenforderungen gezahlt
    default_start: InvoiceDefaultStartOut | None
    default_proposal: InvoiceDefaultProposalOut | None
    today: date


class InvoiceDefaultStartCreate(BaseModel):
    starts_on: date
    reason: str | None = Field(default=None, max_length=2000)


class ReasonIn(BaseModel):
    """Begründung (Pflicht) für Gegenbuchung bzw. Verwerfen."""
    reason: Pflichttext = Field(min_length=1, max_length=2000)


class BaseInterestRateOut(BaseModel):
    """Seit 1.8.81 (Z2b Punkt 7): Basiszinssatz eines Halbjahres."""
    id: int
    half_year_start: date
    half_year_end: date
    rate_percent: Decimal
    reviewed_on: date | None = None
    reviewed_by: str | None = None
    reviewed: bool
    updated_at: datetime | None = None
    updated_by_name: str | None = None
    review_reset: bool = False  # nur in der Antwort auf PUT: Satz geändert, Prüfangaben gelöscht


BASISZINS_JAHRE = (2000, 2100)  # seit 1.8.119, wie das Feld "Jahr" in den Einstellungen


class BaseInterestRateCreate(BaseModel):
    half_year_start: date
    rate_percent: Decimal = Field(max_digits=6, decimal_places=3, ge=-NUMERIC_6_3, le=NUMERIC_6_3)
    reviewed_on: date | None
    reviewed_by: str | None = Field(max_length=160)

    @field_validator("half_year_start")
    @classmethod
    def _jahr(cls, wert: date) -> date:
        """Seit 1.8.119 dasselbe Jahr wie im Browser (2000 bis 2100, tests/test_v424_zahlgrenzen.py) -- bis dahin jedes vierstellige."""
        if not BASISZINS_JAHRE[0] <= wert.year <= BASISZINS_JAHRE[1]:
            raise ValueError(f"Jahr {BASISZINS_JAHRE[0]} bis {BASISZINS_JAHRE[1]}.")
        return wert


class BaseInterestRateUpdate(BaseModel):
    """Alle Felder Pflicht (Regel 22): die Seite schickt Satz und Prüfangaben zusammen."""
    rate_percent: Decimal = Field(max_digits=6, decimal_places=3, ge=-NUMERIC_6_3, le=NUMERIC_6_3)
    reviewed_on: date | None
    reviewed_by: str | None = Field(max_length=160)


class DunningLegalTextOut(BaseModel):
    """Seit 1.8.81 (Z2b Punkt 9): Rechtstext zu Verzug, Zinsen oder Pauschale."""
    text_key: str
    label: str
    body: str | None = None
    reviewed_on: date | None = None
    reviewed_by: str | None = None
    reviewed: bool
    placeholders: list[dict] = []
    unknown_placeholders: list[str] = []
    updated_at: datetime | None = None
    updated_by_name: str | None = None
    review_reset: bool = False


class DunningLegalTextUpdate(BaseModel):
    """Alle Felder Pflicht (Regel 22)."""
    body: str | None = Field(max_length=5000)
    reviewed_on: date | None
    reviewed_by: str | None = Field(max_length=160)


class SmtpSettingsOut(BaseModel):
    configured: bool
    send_method: str  # 'smtp' | 'graph_oauth2'
    host: str | None
    port: int
    username: str | None
    encryption: str
    sender_email: str | None
    sender_name: str | None
    has_password: bool  # niemals das Passwort selbst -- nur ob eines hinterlegt ist
    graph_tenant_id: str | None
    graph_client_id: str | None
    graph_sender_mailbox: str | None
    has_graph_client_secret: bool  # niemals das Secret selbst


class SmtpSettingsUpdate(BaseModel):
    host: Pflichttext = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    username: Pflichttext = Field(min_length=1, max_length=255)
    encryption: str = Field(pattern="^(starttls|ssl|none)$", max_length=20)
    sender_email: Pflichttext = Field(min_length=3, max_length=255)
    sender_name: str | None = Field(default=None, max_length=255)
    password: str | None = None  # None = unverändert lassen


class GraphSettingsUpdate(BaseModel):
    tenant_id: Pflichttext = Field(min_length=1, max_length=255)
    client_id: Pflichttext = Field(min_length=1, max_length=255)
    sender_mailbox: Pflichttext = Field(min_length=3, max_length=255)
    client_secret: str | None = None  # None = unverändert lassen


class SendMethodUpdate(BaseModel):
    send_method: str = Field(pattern="^(smtp|graph_oauth2)$")


class AISettingsOut(BaseModel):
    enabled: bool
    provider: str | None
    api_base_url: str | None
    model: str | None
    has_api_key: bool  # niemals der Schlüssel selbst


class AISettingsUpdate(BaseModel):
    enabled: bool
    provider: str | None = Field(default=None, max_length=30)  # gegen AI_PROVIDERS geprüft in app/ai_settings.py::update_ai_settings()
    api_base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=120)
    api_key: str | None = None  # None = unverändert lassen


class OutlookSyncSettingsOut(BaseModel):
    """Kalender-Modul, Stufe 2 -- reiner Gesamtschalter, siehe OutlookSyncSettings-Klassendocstring
    (app/models.py). Trägt bewusst KEINE Graph-Zugangsdaten -- diese kommen aus SmtpSettings,
    siehe app/routers/email_settings.py."""
    enabled: bool
    graph_configured: bool  # SmtpSettings.graph_* vollständig (siehe is_outlook_sync_available()) -- reine Anzeige


class OutlookSyncSettingsUpdate(BaseModel):
    enabled: bool


class GeraetPostfachUpdate(BaseModel):
    """Seit 1.9.161: das Postfach eines Geräts, leer = keins. Pflichtfeld (Regel 22)."""
    outlook_mailbox: str | None = Field(max_length=255)


class OutlookSyncResultOut(BaseModel):
    """Rückgabe von POST /api/calendar-events/sync-outlook -- reine Zähler, nie Termininhalt
    (siehe app/outlook_calendar_sync.py Punkt 6)."""
    skipped: bool = False
    busy: bool = False  # seit 1.9.159: das Postfach wird gerade von einem anderen Lauf abgeglichen
    error: bool = False
    error_type: str | None = None
    created: int = 0
    updated: int = 0
    deleted: int = 0
    skipped_recurring: int = 0
    skipped_invalid: int = 0
    pushed_created: int = 0
    pushed_updated: int = 0
    series_created: int = 0
    series_updated: int = 0
    series_deleted: int = 0
    series_failed: int = 0
    delta_reset: int = 0  # seit 1.9.158: der Delta-Link war abgelaufen, der Kalender wurde neu eingelesen


class ReminderEmailSend(BaseModel):
    to_email: str | None = None  # None = automatisch aus Kundenstammdaten; mehrere mit Komma
    cc_email: str | None = None  # seit 1.8.17, mehrere mit Komma
    dispatch_key: Pflichttext = Field(min_length=8, max_length=80)  # seit 1.8.17: Schlüssel des Versandauftrags


def _kategorie_passt(model):
    from .e_rechnung import kategorie_grund
    grund = kategorie_grund(model.ust_kategorie, model.vat_rate)
    if grund:
        raise ValueError(grund)
    return model


class TaxKeyCreate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=120)
    vat_rate: Decimal = Field(ge=0, le=100)
    notice_text: str | None = None
    ust_kategorie: UstKategorie = Field(default=None, max_length=2)  # seit 1.12.0 (E-Rechnung E1)

    @model_validator(mode="after")
    def _kategorie_zum_satz(self):
        return _kategorie_passt(self)


class TaxKeyUpdate(BaseModel):
    """Volles Formular (tests/test_v329_update_handler_struktur.py, BEKANNT): seit 1.12.0 mit der Kategorie als Pflichtfeld ohne Vorgabe -- fehlt sie, 422,
    statt sie still zu leeren (Regel 22)."""
    label: Pflichttext = Field(min_length=1, max_length=120)
    vat_rate: Decimal = Field(ge=0, le=100)
    notice_text: str | None = None
    ust_kategorie: UstKategorie = Field(max_length=2)

    @model_validator(mode="after")
    def _kategorie_zum_satz(self):
        return _kategorie_passt(self)


class EinheitCodeIn(BaseModel):
    """Code einer Einheit setzen (seit 1.12.0): leer = Code entfernen."""
    einheit: Pflichttext = Field(min_length=1, max_length=50)
    code: Annotated[str | None, AfterValidator(_einheit_code)] = Field(default=None, max_length=3)  # erst die Länge (test_v750), dann die Prüfung


class EinheitCodeOut(BaseModel):
    einheit: str
    code: str | None
    in_auswahlliste: bool
    benutzt: bool


class KundeUstOut(BaseModel):
    """Ein Kunde mit ungeklärtem Status „umsatzsteuerlich“ und dem Vorschlag (seit 1.12.0)."""
    id: int
    name: str
    listen_name: str
    customer_number: str | None
    kategorie: str
    verbraucher: bool
    vorschlag: str
    vorschlag_text: str


class KundenVorschlagIn(BaseModel):
    customer_ids: list[Annotated[int, Field(ge=1, le=INT4_MAX)]] = Field(min_length=1, max_length=2000)


class KundenVorschlagOut(BaseModel):
    uebernommen: int
    unveraendert: int


class ERechnungStandOut(BaseModel):
    """Stand der E-Rechnung an einer Rechnung (seit 1.12.0): im Entwurf live mit Prüfliste, festgeschrieben eingefroren (wert leer = vor 1.12.0)."""
    festgeschrieben: bool
    wert: str | None
    text: str
    grund: str | None = None
    kunde_ust_id: str | None = None
    kunde_leitweg_id: str | None = None
    pruefliste: list[str] = Field(default_factory=list)


class PaymentTermOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str
    days: int
    skonto_percent: Decimal | None
    skonto_days: int | None
    text_template: str | None
    is_default: bool
    archived: bool


class PaymentTermCreate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=120)
    days: int = Field(ge=0, le=INT4_MAX)
    skonto_percent: Decimal | None = Field(default=None, gt=0, le=100)
    skonto_days: int | None = Field(default=None, ge=0, le=INT4_MAX)
    text_template: str | None = None


class PaymentTermUpdate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=120)
    days: int = Field(ge=0, le=INT4_MAX)
    skonto_percent: Decimal | None = Field(default=None, gt=0, le=100)
    skonto_days: int | None = Field(default=None, ge=0, le=INT4_MAX)
    text_template: str | None = None


class InvoiceItemOut(BaseModel):
    id: int
    source_order_item_id: int | None
    sort_order: int
    position_number: str
    gaeb_oz: str | None
    short_text: str
    long_text: str
    unit: str
    unit_price: Decimal
    soll_quantity: Decimal | None
    ist_quantity: Decimal
    billed_quantity: Decimal
    billed_total: Decimal
    # Seit 1.8.88: im Entwurf der Schlussrechnung {order_quantity, last_billed_quantity, deviations}
    # (app/invoices.py::final_quantity_checks()), sonst None.
    quantity_check: dict | None = None


class PaymentStateOut(BaseModel):
    """Zahlstand einer Rechnung (seit 1.8.78, app/payments.py::PaymentState) -- abgeleitet, nie gespeichert."""
    gross: Decimal
    paid: Decimal
    skonto: Decimal
    retained: Decimal
    open: Decimal
    retained_open: Decimal
    dunnable: Decimal
    state: str  # offen | teilweise_bezahlt | einbehalt_offen | bezahlt
    state_label: str
    paid_on: date | None = None


class PaymentAllocationOut(BaseModel):
    id: int
    payment_id: int
    invoice_id: int
    invoice_number: str | None = None
    order_id: int | None = None
    kind: str  # zahlung | skonto | einbehalt | nebenforderung (seit 1.8.81)
    kind_label: str
    amount: Decimal
    charge_id: int | None = None  # seit 1.8.81: die Nebenforderung einer Zuordnung "nebenforderung"
    received_on: date | None = None
    payment_note: str | None = None
    payment_origin: str | None = None
    created_at: datetime
    created_by_name: str
    reversed: bool
    reversal: dict | None = None  # {id, reason, created_at, created_by_name}


class InvoiceOut(BaseModel):
    id: int
    invoice_number: str | None
    order_id: int
    order_number: str
    project_id: int
    project_number: str
    customer_id: int
    invoice_type: str
    status: str
    invoice_date: date
    due_date: date | None
    storno_of_invoice_id: int | None
    customer_name: str
    customer_number: str | None
    customer_address: str | None
    property_name: str | None
    property_address: str | None
    vat_rate: Decimal
    lump_sum_net: Decimal | None
    progress_description: str | None
    intro_text: str | None
    outro_text: str | None
    outro_text_2: str | None = None
    refund_outro_text: str | None = None  # seit 1.8.92: Schlusstext bei Erstattung (Entwurf einer Schlussrechnung)
    # Seit 1.8.94: Zahlbetrag genau 0 € -- fester Satz statt der Zahlungsbedingungen, kein Schlusstext (im Entwurf: nothing_due_outro).
    nothing_due: bool = False
    nothing_due_outro: bool = False
    payment_terms: str | None
    tax_key_id: int | None = None
    tax_notice_text: str | None = None
    skonto_percent: Decimal | None
    skonto_days: int | None
    payment_terms_sentence: str
    is_editable: bool
    is_overdue: bool
    # Seit 1.8.78: Zahlstand statt Status "bezahlt"; None bei Entwurf, Storno(rechnung) und Rechnung über 0 € oder weniger.
    payment: PaymentStateOut | None = None
    not_payable_reason: str | None = None
    # Seit 1.8.89 (R4c, app/final_dunning.py::DunningState.as_dict()): angemahnter Betrag, an der Endrechnung die offenen
    # abgezogenen Rechnungen, an einer abgezogenen die Endrechnung -- und der Hinweis an der abgezogenen.
    dunning: dict | None = None
    dunning_hint: str | None = None
    # Seit 1.8.91 (Nacharbeit R4c Punkt 1, app/final_dunning.py::overview()): wie die Rechnung in Finanzen, Dashboard und den
    # Rechnungslisten zählt {state, state_label, open, retained, credit, settled_in}.
    overview: dict | None = None
    payment_allocations: list[PaymentAllocationOut] = Field(default_factory=list)
    finalize_block: str | None = None  # seit 1.8.72: warum "Finalisieren" gesperrt ist (app/invoices.py)
    storno_block: str | None = None  # seit 1.8.72: warum "Stornieren" gesperrt ist
    # Seit 1.8.85 (R4b): Abweichung des Entwurfs vom Auftrag (Preise, Einheiten, Positionen, Steuerschlüssel) und die Aufstellung
    # der Endrechnung (Gesamtleistung, Abzüge, Rechnungsbetrag; app/invoices.py::final_breakdown()).
    order_deviation: str | None = None
    final_breakdown: dict | None = None
    # Seit 1.8.86 (R4b Punkte 4 und 6): Zahlungshinweis der Endrechnung; abschließende Rechnung aus Aufwand und warum nicht.
    payment_note: dict | None = None
    closes_order: bool = False
    closing_block: str | None = None
    # Seit 1.8.74: Leistungszeitraum; im Entwurf der Vorschlag {start, end, source} (app/service_period.py::proposal()).
    service_period_start: date | None = None
    service_period_end: date | None = None
    service_period_text: str | None = None
    service_period_proposal: dict | None = None
    # Seit 1.8.75 (app/invoices.py::_date_info()): im Entwurf {invoice_date, due_date, payment_days} -- was das Festschreiben
    # heute setzen würde; danach der Hinweis, wenn der Versand später als das Rechnungsdatum liegt.
    finalize_dates: dict | None = None
    send_hint: str | None = None
    items: list[InvoiceItemOut] = Field(default_factory=list)
    net_total: Decimal
    vat_total: Decimal
    gross_total: Decimal
    email_sent_at: datetime | None = None
    email_sent_to: str | None = None
    recipient_email: str | None = None  # aktuell hinterlegte Kunden-E-Mail, für die Versand-Oberfläche
    # Seit 1.11.57: Zugang beim Kunden (versendet oder zugestellt), per E-Mail nur an eine andere Adresse, was unter An als Zugang zählt.
    reached_on: date | None = None
    an_andere_adresse: bool = False
    zugang_adressen: list[ZugangsadresseOut] = []
    # Seit 1.2.23: nur vom POST .../invoices/aus-zeitbuchungen-Endpunkt gesetzt, wenn Katalog-
    # Materialpositionen ohne konfigurierten Aufschlag (material_markup_pct == 0) entstanden
    # sind -- für jeden anderen Rechnungstyp/-abruf bleibt es None. Kein persistiertes Feld,
    # reines Ergebnis-Feedback dieses einen Rechnungslaufs.
    material_markup_hint: str | None = None


class InvoiceEmailSend(BaseModel):
    to_email: str | None = None  # None = automatisch aus Kundenstammdaten; mehrere mit Komma
    cc_email: str | None = None  # seit 1.8.17, mehrere mit Komma
    dispatch_key: Pflichttext = Field(min_length=8, max_length=80)  # seit 1.8.17: Schlüssel des Versandauftrags


class DocumentEmailTemplateOut(BaseModel):
    document_type: str
    subject_template: str | None
    body_template: str | None


class DocumentEmailTemplateUpdate(BaseModel):
    subject_template: str | None = Field(default=None, max_length=255)
    body_template: str | None = None


class InvoiceListOut(BaseModel):
    id: int
    invoice_number: str | None
    invoice_type: str
    status: str
    invoice_date: date
    due_date: date | None
    is_overdue: bool
    net_total: Decimal
    gross_total: Decimal
    payment: PaymentStateOut | None = None  # seit 1.8.78
    overview: dict | None = None  # seit 1.8.91 (app/final_dunning.py::overview())
    # seit 1.9.128 (D2): dieselben Felder wie die Zeilen der einen Rechnungsliste
    art_text: str | None = None
    order_id: int | None = None
    project_id: int | None = None
    service_period_start: date | None = None
    service_period_end: date | None = None
    dunning: dict | None = None


class InvoiceOverviewOut(BaseModel):
    id: int
    invoice_number: str | None
    invoice_type: str
    status: str
    invoice_date: date
    due_date: date | None
    is_overdue: bool
    customer_name: str
    order_id: int
    order_number: str | None
    project_number: str | None
    gross_total: Decimal
    payment: PaymentStateOut | None = None  # seit 1.8.78
    not_payable_reason: str | None = None
    overview: dict | None = None  # seit 1.8.91 (app/final_dunning.py::overview())
    # seit 1.9.128 (Befund D2): eine Rechnungsliste für Akte und Finanzen
    project_id: int | None = None
    net_total: Decimal | None = None
    art_text: str | None = None
    service_period_start: date | None = None
    service_period_end: date | None = None
    dunning: dict | None = None  # überfällig: der angemahnte Betrag (app/final_dunning.py)


class InvoiceCreateAbschlagPauschal(BaseModel):
    lump_sum_net: Decimal = Field(gt=0, le=ZAHL_12)
    progress_description: str | None = None
    due_date: date | None = None


class InvoiceCreateFromOrder(BaseModel):
    due_date: date | None = None


class InvoiceHeaderUpdate(PartialUpdate):
    """Teil-Update: "Pauschale speichern" schickt nur Bezeichnung und Betrag, "Texte speichern" nur
    die drei Texte (bis 1.8.24 leerte die Pauschale den Schlusstext 2)."""
    NOT_NULL = frozenset({"closes_order", "lump_sum_net"})  # seit 1.8.86: NOT-NULL-Spalte; seit 1.8.119 der Pauschalbetrag (Pflicht im Browser)
    due_date: date | None = None
    progress_description: str | None = None
    lump_sum_net: Decimal | None = Field(default=None, gt=0, le=ZAHL_12)
    intro_text: str | None = None
    outro_text: str | None = None
    outro_text_2: str | None = None
    payment_terms: str | None = None
    service_period_start: date | None = None  # seit 1.8.74: Leistungszeitraum, Ende >= Beginn (app/service_period.py)
    service_period_end: date | None = None
    closes_order: bool | None = None  # seit 1.8.86: Rechnung aus Aufwand schließt einen Auftrag nach Aufwand ab


class InvoiceItemCreate(BaseModel):
    short_text: Pflichttext = Field(min_length=1)
    long_text: str = ""
    unit: Pflichttext = Field(min_length=1, max_length=50)
    unit_price: Decimal = Field(ge=0, le=ZAHL_12)
    ist_quantity: Decimal = Field(ge=0, le=ZAHL_12)
    source_order_item_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    soll_quantity: Decimal | None = Field(default=None, ge=-ZAHL_12, le=ZAHL_12)
    position_number: str | None = Field(default=None, max_length=50)


class InvoiceItemUpdate(BaseModel):
    short_text: str | None = None
    long_text: str | None = None
    unit: str | None = Field(default=None, max_length=50)
    unit_price: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    ist_quantity: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)


_CENT_FIELD = {"max_digits": 16, "decimal_places": 2}


class PaymentChargeLineIn(BaseModel):
    """Seit 1.8.81: was von der Zahlung auf eine Nebenforderung der Rechnung der Zeile geht."""
    charge_id: int
    amount: Decimal = Field(gt=0, **_CENT_FIELD, le=ZAHL_12)


class PaymentLineIn(BaseModel):
    """Eine bestätigte Zeile (seit 1.8.78): was von der Zahlung auf die Rechnung geht und welche Abzüge mit ihr gebucht
    werden -- auf den Cent, nicht negativ. Seit 1.8.81 dazu die Zahlungen auf Nebenforderungen dieser Rechnung."""
    invoice_id: int
    zahlung: Decimal = Field(default=Decimal("0"), ge=0, **_CENT_FIELD)
    skonto: Decimal = Field(default=Decimal("0"), ge=0, **_CENT_FIELD)
    einbehalt: Decimal = Field(default=Decimal("0"), ge=0, **_CENT_FIELD)
    charges: list[PaymentChargeLineIn] = Field(default_factory=list, max_length=50)


class PaymentCreate(BaseModel):
    """Zahlungseingang erfassen (seit 1.8.78); lines leer = alles bleibt Rest am Kunden. "Erfasst von" setzt der Server."""
    customer_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    received_on: date
    amount: Decimal = Field(gt=0, **_CENT_FIELD, le=ZAHL_12)
    note: str | None = Field(default=None, max_length=2000)
    lines: list[PaymentLineIn] = Field(default_factory=list)


class PaymentAllocate(BaseModel):
    lines: list[PaymentLineIn] = Field(min_length=1)


class PaymentReverse(BaseModel):
    reason: Pflichttext = Field(min_length=1, max_length=2000)


class RefundCreate(BaseModel):
    """Seit 1.8.90 (R4c Punkt 6): Erstattung eines Guthabens als Zahlungsausgang an einer Endrechnung mit Überzahlung."""
    paid_on: date
    amount: Decimal = Field(gt=0, **_CENT_FIELD)
    note: str | None = Field(default=None, max_length=2000)


class CustomerRefundLineIn(BaseModel):
    """Seit 1.8.93: ein Teil der Erstattung -- aus dem Guthaben einer Schlussrechnung (invoice_id) oder aus dem Rest einer Zahlung
    (payment_id), genau eins von beiden (geprüft in app/payments.py)."""
    invoice_id: int | None = None
    payment_id: int | None = None
    amount: Decimal = Field(gt=0, **_CENT_FIELD)


class CustomerRefundCreate(BaseModel):
    """Seit 1.8.93 (Nacharbeit R4c Punkt 3): Erstattung des Guthabens des Kunden als ein Zahlungsausgang."""
    paid_on: date
    note: str | None = Field(default=None, max_length=2000)
    lines: list[CustomerRefundLineIn] = Field(min_length=1, max_length=50)


class PaymentOut(BaseModel):
    id: int
    customer_id: int
    received_on: date
    amount: Decimal
    note: str | None = None
    origin: str  # erfasst | uebernommen
    created_at: datetime
    created_by_name: str
    rest: Decimal
    reversed: bool
    reversal: dict | None = None  # {reason, created_at, created_by_name}
    allocations: list[PaymentAllocationOut] = Field(default_factory=list)
    is_refund: bool = False  # seit 1.8.90: Zahlungsausgang (Erstattung)
    # Seit 1.8.93: am Zahlungsausgang die erstatteten Reste {payment_id, amount, received_on}; an einer Zahlung, was aus ihrem Rest
    # erstattet ist {refund_payment_id, amount, paid_on}.
    refund_sources: list[dict] = Field(default_factory=list)
    refunded_from_rest: list[dict] = Field(default_factory=list)
    reverse_block_reason: str | None = None  # seit 1.8.94: warum "Zahlung zurücknehmen" nicht geht (None: es geht)


class CustomerPaymentsOut(BaseModel):
    customer_id: int
    payments: list[PaymentOut]
    rest: Decimal
    # Seit 1.8.90: Guthaben aus Endrechnungen mit Überzahlung {invoice_id, invoice_number, invoice_date, credit}.
    credits: list[dict] = Field(default_factory=list)
    credit_total: Decimal = Decimal("0")
    # Seit 1.8.93: Guthaben des Kunden {rest, credit, total, lines: [{kind rest|guthaben, payment_id, invoice_id, invoice_number,
    # date, amount}]} (app/payments.py::customer_balance()).
    balance: dict | None = None


class OpenInvoiceOut(BaseModel):
    invoice_id: int
    invoice_number: str | None
    invoice_type: str
    invoice_date: date
    order_id: int
    order_number: str | None = None
    payment: PaymentStateOut
    skonto_offer: dict | None = None  # {until, amount}
    charges: list[dict] = []  # seit 1.8.81: offene Nebenforderungen {charge_id, kind, label, open}
    settled_in: dict | None = None  # seit 1.8.94: in dieser gültigen Endrechnung abgezogen {invoice_id, invoice_number}


class PaymentProposalLineOut(BaseModel):
    invoice_id: int
    invoice_number: str | None
    invoice_type: str
    invoice_date: date
    order_id: int
    is_selected: bool
    open: Decimal
    zahlung: Decimal
    skonto: Decimal
    einbehalt: Decimal
    skonto_offer: dict | None = None  # {until, amount, in_period}
    charges: list[dict] = []  # seit 1.8.81, § 367 BGB: {charge_id, kind, label, open, amount}
    settled_in: dict | None = None  # seit 1.8.94: in dieser gültigen Endrechnung abgezogen {invoice_id, invoice_number}


class PaymentProposalOut(BaseModel):
    amount: Decimal
    received_on: date
    lines: list[PaymentProposalLineOut]
    rest: Decimal


class UnallocatedPaymentsOut(BaseModel):
    customer_id: int
    customer_name: str | None = None
    rest: Decimal


class CustomerBalanceOut(BaseModel):
    """Seit 1.8.93: Guthaben eines Kunden in Finanzen und Dashboard (app/payments.py::customer_balances())."""
    customer_id: int
    customer_name: str | None = None
    rest: Decimal
    credit: Decimal
    total: Decimal


class InvoicePaymentTermUpdate(BaseModel):
    payment_term_id: int


class TaxKeySelection(BaseModel):
    tax_key_id: int


class OrderListOut(BaseModel):
    id: int
    order_number: str
    project_id: int
    project_number: str
    project_name: str
    customer_name: str
    title: str
    status: str
    order_date: date
    net_total: Decimal
    gross_total: Decimal
    invoice_count: int = 0
    fully_invoiced: bool = False
    invoiced_net: Decimal = Decimal("0")
    invoiced_gross: Decimal = Decimal("0")
    planned_hours: Decimal = Decimal("0")
    service_report_count: int = 0
    status_label: str | None = None  # seit 1.9.124
    phase: str | None = None  # seit 1.9.125 (app/akte.py)
    phase_label: str | None = None


class WorkPreparationUpdate(PartialUpdate):
    """Seit 1.9.145 Teil-Update (Regel 22): die Seite schickt den Zeitraum nur, solange die Arbeitsvorbereitung keinen Einsatz hat (F12)."""
    NOT_NULL = frozenset({"status"})
    status: str | None = Field(default=None, max_length=50)
    planned_start: date | None = None
    planned_end: date | None = None
    site_notes: str | None = None
    material_notes: str | None = None


class WorkPreparationEmployeeCreate(BaseModel):
    employee_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    role: str | None = Field(default=None, max_length=120)
    planned_hours: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    notes: str | None = None


class WorkPreparationEmployeeUpdate(PartialUpdate):
    """Teil-Update (seit 1.8.29): die Arbeitsvorbereitung bearbeitet nur Rolle und Notiz; bis 1.8.28
    schickte sie immer planned_hours:null mit und leerte damit die Planstunden."""
    role: str | None = Field(default=None, max_length=120)
    planned_hours: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    notes: str | None = None


class WorkPreparationTaskCreate(BaseModel):
    title: Pflichttext = Field(min_length=1, max_length=255)
    status: str = Field(default="offen", max_length=40)
    priority: str = Field(default="normal", max_length=30)
    due_date: date | None = None
    assigned_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = None
    sort_order: int = Field(default=100, ge=INT4_MIN, le=INT4_MAX)


class WorkPreparationTaskUpdate(PartialUpdate):
    """Teil-Update (seit 1.8.29): bis 1.8.28 schickte die Arbeitsvorbereitung immer sort_order:100 mit."""
    NOT_NULL = frozenset({"title", "status", "priority", "sort_order"})
    title: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    status: str | None = Field(default=None, max_length=40)
    priority: str | None = Field(default=None, max_length=30)
    due_date: date | None = None
    assigned_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = None
    sort_order: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


class WorkPreparationMaterialUpdate(BaseModel):
    planned_quantity: Decimal = Field(ge=0, le=ZAHL_12)
    status: str = Field(default="bedarf", max_length=40)
    supplier: str | None = Field(default=None, max_length=255)
    notes: str | None = None


class WorkPreparationEmployeeOut(BaseModel):
    id: int
    employee_id: int
    employee_name: str | None
    role: str | None
    planned_hours: Decimal | None
    notes: str | None


class WorkPreparationTaskOut(BaseModel):
    id: int
    title: str
    status: str
    priority: str
    due_date: date | None
    assigned_employee_id: int | None
    assigned_employee_name: str | None
    notes: str | None
    sort_order: int


class WorkPreparationMaterialOut(BaseModel):
    id: int | None  # seit 1.8.84 leer in der Vorschau (noch keine Arbeitsvorbereitung)
    article_number: str | None
    name: str
    unit: str
    calculated_quantity: Decimal
    planned_quantity: Decimal
    status: str
    supplier_id: int | None = None
    supplier: str | None
    notes: str | None
    source_order_item_id: int | None
    source_position: str | None
    source_short_text: str | None
    delivery_notes: list[dict] = Field(default_factory=list)


class WorkPreparationOut(BaseModel):
    id: int | None  # seit 1.8.84 leer: noch nicht angelegt, Vorschau (app/work_preparation.py::preparation_preview())
    order_id: int
    order_number: str
    project_id: int
    project_number: str
    project_name: str
    status: str
    planned_start: date | None
    planned_end: date | None
    zeitraum_aus_einsaetzen: bool = False  # seit 1.9.145: der Zeitraum ergibt sich aus den Einsätzen (lesend)
    site_notes: str | None
    material_notes: str | None
    planned_total_hours: Decimal
    actual_total_hours: Decimal = Decimal("0")
    actual_travel_hours: Decimal = Decimal("0")
    actual_all_hours: Decimal = Decimal("0")
    hours_variance: Decimal = Decimal("0")
    time_by_type: dict = Field(default_factory=dict)
    order_item_actual_hours: dict[str, Decimal] = Field(default_factory=dict)
    assigned_planned_hours: Decimal
    open_task_count: int
    material_count: int
    employees: list[WorkPreparationEmployeeOut] = Field(default_factory=list)
    teams: list[dict] = Field(default_factory=list)
    tasks: list[WorkPreparationTaskOut] = Field(default_factory=list)
    materials: list[WorkPreparationMaterialOut] = Field(default_factory=list)
    delivery_notes: list[dict] = Field(default_factory=list)

# --- Prototype 0.8.2: Ressourcen-, Team- und Lieferantenstammdaten ---
class SupplierCreate(BaseModel):
    supplier_number: str | None = Field(default=None, max_length=50)
    name: Pflichttext = Field(min_length=1, max_length=255)
    contact_person: str | None = Field(default=None, max_length=255)
    street: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    country: str = Field(default="Deutschland", max_length=120)
    phone: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=255)
    website: str | None = Field(default=None, max_length=255)
    customer_number_at_supplier: str | None = Field(default=None, max_length=100)
    notes: str | None = None
    active: bool = True

class SupplierUpdate(SupplierCreate):
    pass

class SupplierOut(_felder_ohne_pruefung(SupplierCreate, "_SupplierCreateFelder")):
    model_config = ConfigDict(from_attributes=True)
    id: int


class OperationalResourceCreate(BaseModel):
    resource_number: str | None = Field(default=None, max_length=50)
    resource_type: str = Field(default="Maschine", max_length=50)
    name: Pflichttext = Field(min_length=1, max_length=255)
    manufacturer: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=120)
    identifier: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    active: bool = True
    kurzname: str | None = Field(default=None, max_length=30)  # seit 1.9.280: kurzer Name auf der Plantafel, leer = der Name

class OperationalResourceUpdate(PartialUpdate):
    """Seit 1.9.280 (Stufe 6, R5c, Punkt 2) ein Teil-Update (Regel 22): nur die gesendeten Felder -- bis 1.9.279 setzte ein weggelassenes Feld den
    Vorgabewert (ein Altfall in BEKANNT). Dieselben Grenzen wie beim Anlegen."""
    NOT_NULL = frozenset({"resource_type", "name", "active"})
    resource_number: str | None = Field(default=None, max_length=50)
    resource_type: str | None = Field(default=None, max_length=50)
    name: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    manufacturer: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=120)
    identifier: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    active: bool | None = None
    kurzname: str | None = Field(default=None, max_length=30)

class OperationalResourceOut(_felder_ohne_pruefung(OperationalResourceCreate, "_OperationalResourceCreateFelder")):
    model_config = ConfigDict(from_attributes=True)
    id: int
    # seit 1.9.305: nichts hängt am Gerät (kein Betriebsmittel, keine Kolonne, AV, kein Einsatz, Termin, Postfach) -- die Liste bietet dann „Löschen“ an
    loeschbar: bool = False


class TeamEmployeeInput(BaseModel):
    employee_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    role: str | None = Field(default=None, max_length=120)
    # Seit 1.7.12. Achtung: _apply_team_payload() legt alle Mitgliedszeilen bei jedem Speichern
    # neu an -- ein Client, der das Feld nicht mitschickt, setzt es damit auf False zurück.
    is_crew_leader: bool = False

class TeamResourceInput(BaseModel):
    resource_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    role: str | None = Field(default=None, max_length=120)

class TeamCreate(BaseModel):
    team_number: str | None = Field(default=None, max_length=50)
    name: Pflichttext = Field(min_length=1, max_length=160)
    description: str | None = None
    active: bool = True
    employees: list[TeamEmployeeInput] = Field(default_factory=list)
    resources: list[TeamResourceInput] = Field(default_factory=list)

class TeamUpdate(TeamCreate):
    pass

class TeamEmployeeOut(BaseModel):
    employee_id: int
    employee_name: str
    role: str | None = None
    is_crew_leader: bool = False

class TeamResourceOut(BaseModel):
    resource_id: int
    resource_name: str
    resource_type: str
    role: str | None = None

class TeamOut(BaseModel):
    id: int
    team_number: str | None
    name: str
    description: str | None
    active: bool
    employees: list[TeamEmployeeOut] = Field(default_factory=list)
    resources: list[TeamResourceOut] = Field(default_factory=list)


class WorkPreparationTeamAssign(BaseModel):
    team_id: int
    notes: str | None = None

class WorkPreparationMaterialUpdateV082(PartialUpdate):
    """Teil-Update (seit 1.8.29). supplier_id fehlt: der Lieferant bleibt, auch ein eingetippter
    Freitext-Lieferant einer älteren Zeile ohne Lieferanten-Datensatz. supplier_id null: kein
    Lieferant, Verknüpfung und Freitext werden geleert (oder auf supplier gesetzt, falls mitgeschickt).
    Bis 1.8.28 schickte die Arbeitsvorbereitung immer supplier:null mit und leerte so den Freitext."""
    NOT_NULL = frozenset({"planned_quantity", "status"})
    planned_quantity: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    status: str | None = Field(default=None, max_length=40)
    supplier_id: int | None = None
    supplier: str | None = Field(default=None, max_length=255)
    notes: str | None = None


class WorkPreparationMaterialBulkAssign(BaseModel):
    material_ids: list[int] = Field(min_length=1)
    supplier_id: int | None = None
    delivery_note_id: int | None = None


class PlanningSlotGeraet(BaseModel):
    """Seit 1.9.234 (Stufe 6, R3a, Punkt 3): ein Gerät am Einsatz -- tage leer (null) = alle Tage, sonst einzelne Tage innerhalb des Einsatzes."""
    resource_id: int
    tage: list[date] | None = None


class PlanningSlotPerson(BaseModel):
    """Seit 1.9.260 (Stufe 6, R5a, Punkt 1): eine Person am Einsatz -- tage leer (null) = alle Tage, sonst einzelne Tage innerhalb des Einsatzes (wie
    PlanningSlotGeraet)."""
    employee_id: int
    tage: list[date] | None = None


class EinsatzPruefungWeitere(BaseModel):
    """Seit 1.9.248: wofür der Dialog dazu den Zustand braucht (seine Auswahl „+ Person“ / „+ Gerät“, noch nicht im Einsatz)."""
    weitere_personen: list[int] = Field(default_factory=list, max_length=200)
    weitere_geraete: list[int] = Field(default_factory=list, max_length=200)


class PlanningSlotCreate(BaseModel):
    """Seit 1.9.240 (Stufe 6, R3b, Punkt 2): art „kranvermietung“ an einem Auftrag (order_id) oder mit Kunde (customer_id, Objekt wahlweise, ein
    fremdes nur mit Bestätigung; titel wahlweise, sonst „Kranvermietung“) -- ohne Kolonne, mit mindestens einem Gerät, Bediener als employee_ids."""
    order_id: int | None = None
    art: Literal["baustelle", "kranvermietung"] = "baustelle"
    customer_id: int | None = None
    property_id: int | None = None
    confirm_property_customer: bool = False
    titel: str | None = Field(default=None, max_length=255)
    # seit 1.9.233 (Stufe 6, R3a, Punkt 2): ohne team_id „ohne Kolonne“ -- dann employee_ids mit mindestens einer Person; mit team_id und ohne
    # employee_ids schlägt die Kolonne ihre aktiven Mitglieder vor
    team_id: int | None = None
    employee_ids: list[int] | None = None
    besetzung: list[PlanningSlotPerson] | None = None  # seit 1.9.260: die Personen mit ihren Tagen (employee_ids = alle Tage; beides zugleich 422)
    geraete: list[PlanningSlotGeraet] | None = None  # seit 1.9.234: ohne Angabe schlägt die Kolonne ihre Geräte vor
    start_date: date
    end_date: date
    status: Literal["vorlaeufig", "fest"] = "vorlaeufig"  # seit 1.9.235 (bis 1.9.234 freier Text bis 40 Zeichen, Vorgabe „geplant“)
    # seit 1.11.67 (W1 Variante A, K-1): Uhrzeit von–bis, nur an einer Kranvermietung mit genau einem Tag (app/kran_uhrzeit.py); leer = ganztägig
    zeit_von: time | None = None
    zeit_bis: time | None = None
    notes: str | None = None
    planned_hours: Decimal | None = Field(default=None, ge=0)
    travel_hours_per_employee_day: Decimal | None = Field(default=None, ge=0, lt=24)
    trotzdem_planen: bool = False  # seit 1.9.143: Warnungen sind gelesen, der Einsatz wird trotzdem gespeichert

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("Enddatum darf nicht vor dem Startdatum liegen.")
        uhrzeit_pruefen(self.zeit_von, self.zeit_bis, art=self.art, start=self.start_date, ende=self.end_date)  # seit 1.11.67, dieselben Sätze wie der Server
        if self.employee_ids is not None and self.besetzung is not None:  # seit 1.9.260
            raise ValueError("Die Besetzung bitte als employee_ids oder als besetzung schicken, nicht beides.")
        if self.art == "kranvermietung":
            if (self.order_id is None) == (self.customer_id is None):
                raise ValueError("Eine Kranvermietung braucht einen Auftrag oder einen Kunden, nicht beides.")
            if self.team_id is not None:
                raise ValueError("Eine Kranvermietung hat keine Kolonne; Bediener bitte einzeln wählen.")
            if not self.geraete:
                # seit 1.11.65 derselbe Satz wie app/planning.py::KRAN_FEHLT (ob ein Kran dabei ist, prüft dort _kran_dabei())
                raise ValueError("Eine Kranvermietung braucht einen Kran: bitte einen Kran wählen (ein Gerät mit „Kran“ im Gerätetyp).")
            return self
        if self.order_id is None or self.customer_id is not None or self.property_id is not None or self.titel is not None:
            raise ValueError("Ein Einsatz auf der Baustelle braucht einen Auftrag.")
        if self.team_id is None and not self.employee_ids and not self.besetzung and not self.geraete:  # seit 1.9.263 auch nur ein Gerät
            raise ValueError("Ohne Kolonne bitte mindestens eine Person oder ein Gerät wählen.")
        return self


class KranTerminUebernahme(BaseModel):
    """Seit 1.9.241 (Stufe 6, R3b, Punkt 3): einen Termin am Kran als Kranvermietung übernehmen -- an einem Auftrag oder mit Kunde (wie
    PlanningSlotCreate), Bediener wahlweise. Zeitraum und Gerät kommen vom Termin."""
    order_id: int | None = None
    customer_id: int | None = None
    property_id: int | None = None
    confirm_property_customer: bool = False
    titel: str | None = Field(default=None, max_length=255)
    employee_ids: list[int] | None = None
    besetzung: list[PlanningSlotPerson] | None = None  # seit 1.9.260 (der Dialog schickt die Bediener mit ihren Tagen)
    status: Literal["vorlaeufig", "fest"] = "vorlaeufig"
    notes: str | None = None
    planned_hours: Decimal | None = Field(default=None, ge=0)
    travel_hours_per_employee_day: Decimal | None = Field(default=None, ge=0, lt=24)  # seit 1.9.251 (der Dialog zeigt die Anfahrt)
    trotzdem_planen: bool = False

    @model_validator(mode="after")
    def validate_auftrag_oder_kunde(self):
        if (self.order_id is None) == (self.customer_id is None):
            raise ValueError("Eine Kranvermietung braucht einen Auftrag oder einen Kunden, nicht beides.")
        if self.employee_ids is not None and self.besetzung is not None:  # seit 1.9.260
            raise ValueError("Die Besetzung bitte als employee_ids oder als besetzung schicken, nicht beides.")
        return self


class PlanningSlotUpdate(PartialUpdate):
    """Seit 1.8.96 Teil-Update (Regel 22): Verschieben auf der Plantafel schickt nur Team, Beginn und Ende -- vorher gingen
    Status, Notiz, Planstunden und Anfahrt mit dem beim Laden gemerkten Stand mit. Ende vor Beginn prüft app/planning.py::
    update_slot() auf gespeichertem Stand + gesendeten Werten; hier nur, wenn beide gesendet sind. team_id, Planstunden und
    Anfahrt: null hieß bis 1.8.95 "unverändert", seither 422 (weglassen heißt unverändert). Seit 1.9.233: team_id null heißt „ohne Kolonne“ (die
    Personen bleiben), employee_ids setzt die Besetzung (null 422, weglassen = unverändert, eine andere Kolonne schlägt ihre Mitglieder vor)."""
    NOT_NULL = frozenset({"start_date", "end_date", "status", "planned_hours", "travel_hours_per_employee_day", "trotzdem_planen", "employee_ids",
                          "geraete", "besetzung"})
    team_id: int | None = None
    employee_ids: list[int] | None = None
    besetzung: list[PlanningSlotPerson] | None = None  # seit 1.9.260: setzt die Besetzung mit den Tagen je Person (weglassen = unverändert, null 422)
    geraete: list[PlanningSlotGeraet] | None = None  # seit 1.9.234: setzt die Geräte genau so (weglassen = unverändert, null 422)
    start_date: date | None = None
    end_date: date | None = None
    status: Literal["vorlaeufig", "fest"] | None = None  # seit 1.9.235
    # seit 1.11.67: beide zusammen (sonst 422) -- null für beide heißt ganztägig, weglassen unverändert; nur Kranvermietung und ein Tag prüft der Server
    zeit_von: time | None = None
    zeit_bis: time | None = None
    notes: str | None = None
    planned_hours: Decimal | None = Field(default=None, ge=0)
    travel_hours_per_employee_day: Decimal | None = Field(default=None, ge=0, lt=24)
    trotzdem_planen: bool | None = None  # seit 1.9.143, wie PlanningSlotCreate
    # seit 1.9.263 (Stufe 6, R5a, Punkt 4): nähme die Änderung dem Einsatz den letzten Tag mit jemandem -- löschen oder behalten (ohne Angabe 409 mit Rückfrage)
    wenn_leer: Literal["loeschen", "behalten"] | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.start_date is not None and self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("Enddatum darf nicht vor dem Startdatum liegen.")
        if self.employee_ids is not None and self.besetzung is not None:  # seit 1.9.260
            raise ValueError("Die Besetzung bitte als employee_ids oder als besetzung schicken, nicht beides.")
        if {"zeit_von", "zeit_bis"} & self.model_fields_set:  # seit 1.11.67
            if not {"zeit_von", "zeit_bis"} <= self.model_fields_set:
                raise ValueError(UHRZEIT_PAAR)
            paar_pruefen(self.zeit_von, self.zeit_bis)
        return self


class EinsatzPruefungNeu(PlanningSlotCreate, EinsatzPruefungWeitere):
    """Seit 1.9.248 (Stufe 6, R4, Punkt 4): POST /api/planning/slots/pruefen -- dieselben Felder wie das Anlegen, dazu „+ Person“/„+ Gerät“."""


class EinsatzPruefungAenderung(PlanningSlotUpdate, EinsatzPruefungWeitere):
    """Seit 1.9.248: POST /api/planning/slots/{id}/pruefen -- dieselben Felder wie das Ändern (Teil-Update), dazu „+ Person“/„+ Gerät“."""


class KranTerminPruefung(KranTerminUebernahme, EinsatzPruefungWeitere):
    """Seit 1.9.251: POST /api/planning/kran-termine/{id}/pruefen -- dieselben Felder wie die Übernahme, dazu „+ Person“/„+ Gerät“."""


class TagSetzen(BaseModel):
    """Seit 1.9.267 (Stufe 6, R5b, Punkt 1): POST /api/planning/tag-setzen -- genau eine Person, Kolonne oder ein Gerät (app/tag_aktionen.py prüft:
    sonst 422) für diesen Tag an diesen Auftrag; slot_id = die Karte, auf die gezogen wurde (Antwort 6). pruefen: nur prüfen, nichts bleibt."""
    order_id: int
    tag: date
    employee_id: int | None = None
    team_id: int | None = None
    resource_id: int | None = None
    slot_id: int | None = None
    trotzdem_planen: bool = False
    pruefen: bool = False


class TagUmsetzen(BaseModel):
    """Seit 1.9.268 (Stufe 6, R5b, Punkt 2): POST /api/planning/slots/{id}/umsetzen -- eine Person oder ein Gerät (genau eins) für diese Tage auf einen
    anderen Auftrag (ziel_order_id, leer = derselbe) oder Tag (ziel_tag = neuer erster Tag); ziel_slot_id = die Karte am Ziel (Antwort 6)."""
    employee_id: int | None = None
    resource_id: int | None = None
    tage: list[date] = Field(min_length=1)
    ziel_tag: date
    ziel_order_id: int | None = None
    ziel_slot_id: int | None = None
    trotzdem_planen: bool = False
    wenn_leer: Literal["loeschen", "behalten"] | None = None
    pruefen: bool = False
    # seit 1.9.270 (Punkt 4, Antwort 12): genau der Einsatz ziel_slot_id (auch an Tagen außerhalb); eine andere Person bzw. ein anderes Gerät übernimmt die Tage
    genau: bool = False
    auf_employee_id: int | None = None
    auf_resource_id: int | None = None


class TagHerausnehmen(BaseModel):
    """Seit 1.9.268: POST /api/planning/slots/{id}/herausnehmen -- eine Person oder ein Gerät für diese Tage oder alle (genau eins von beiden)."""
    employee_id: int | None = None
    resource_id: int | None = None
    tage: list[date] | None = None
    alle: bool = False
    wenn_leer: Literal["loeschen", "behalten"] | None = None
    pruefen: bool = False


class RueckgaengigSchritt(BaseModel):
    """Seit 1.9.269 (Stufe 6, R5b, Punkt 3): ein Schritt der Umkehrung, wie ihn eine Tag-Aktion in „umkehrung“ zurückgibt -- „weg“ und „dazu“ mit
    einer Person oder einem Gerät und Tagen, „loeschen“ mit dem Stand des eben angelegten Einsatzes."""
    art: Literal["weg", "dazu", "loeschen", "zurueck", "uhrzeit"]  # seit 1.11.67 „uhrzeit“: die Uhrzeit, die die Aktion leerte (K-3), wieder setzen
    slot_id: int
    employee_id: int | None = None
    resource_id: int | None = None
    tage: list[date] | None = None
    stand: str | None = Field(default=None, max_length=64)
    # seit 1.9.277 (Stufe 6, R5c, Punkt 0b): „zurueck“ nach dem Verschieben -- Zeitraum, Kolonne, Personen und Geräte mit ihren Tagen wie vorher
    start_date: date | None = None
    end_date: date | None = None
    team_id: int | None = None
    besetzung: list[PlanningSlotPerson] | None = None
    geraete: list[PlanningSlotGeraet] | None = None
    zeit_von: time | None = None  # seit 1.11.67 („uhrzeit“)
    zeit_bis: time | None = None


class Rueckgaengig(BaseModel):
    """Seit 1.9.269: POST /api/planning/rueckgaengig -- die Schritte in einer Transaktion."""
    schritte: list[RueckgaengigSchritt] = Field(min_length=1)


class EinsatzVerschieben(BaseModel):
    """Seit 1.9.277 (Stufe 6, R5c, Punkt 0b): POST /api/planning/slots/{id}/verschieben -- den ganzen Einsatz ziehen, der erste Tag auf `auf`, alles
    andere in Arbeitstagen (app/tag_aktionen.py::verschieben()). team_id nur, wenn gesendet: eine Kolonne oder null = ohne Kolonne."""
    auf: date
    team_id: int | None = None
    trotzdem_planen: bool = False
    pruefen: bool = False


class TagVerlaengern(BaseModel):
    """Seit 1.9.268: POST /api/planning/slots/{id}/verlaengern -- eine Person oder ein Gerät ab einem ihrer Tage bis zum letzten Tag des Einsatzes
    (seit 1.9.272 nur an Arbeitstagen, app/tag_aktionen.py::verlaengern())."""
    employee_id: int | None = None
    resource_id: int | None = None
    ab_tag: date
    trotzdem_planen: bool = False
    pruefen: bool = False


class PlanningSettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int = 1
    daily_work_hours: Decimal
    default_travel_hours_per_employee_day: Decimal
    monday: bool
    tuesday: bool
    wednesday: bool
    thursday: bool
    friday: bool
    saturday: bool
    sunday: bool
    federal_state_code: str = "NW"
    federal_state_name: str | None = None
    auto_public_holidays: bool = True
    show_school_holidays: bool = True


class PlanningSettingsUpdate(BaseModel):
    daily_work_hours: Decimal = Field(ge=Decimal("0.01"), le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    default_travel_hours_per_employee_day: Decimal = Field(ge=0, le=Decimal("23.75"))  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    monday: bool = True
    tuesday: bool = True
    wednesday: bool = True
    thursday: bool = True
    friday: bool = True
    saturday: bool = False
    sunday: bool = False
    federal_state_code: str = Field(default="NW", pattern="^(BW|BY|BE|BB|HB|HH|HE|MV|NI|NW|RP|SL|SN|ST|SH|TH)$")
    auto_public_holidays: bool = True
    show_school_holidays: bool = True

    @model_validator(mode="after")
    def validate_capacity(self):
        if self.default_travel_hours_per_employee_day >= self.daily_work_hours:
            raise ValueError("Die Standard-Anfahrtszeit muss kleiner als die tägliche Arbeitszeit sein.")
        if not any([self.monday,self.tuesday,self.wednesday,self.thursday,self.friday,self.saturday,self.sunday]):
            raise ValueError("Mindestens ein Arbeitstag pro Woche muss aktiviert sein.")
        return self


class PlanningHolidayCreate(BaseModel):
    holiday_date: date
    name: Pflichttext = Field(min_length=1, max_length=180)
    active: bool = True


class PlanningHolidayOut(_felder_ohne_pruefung(PlanningHolidayCreate, "_PlanningHolidayCreateFelder")):
    model_config = ConfigDict(from_attributes=True)
    id: int


class EmployeeAbsenceCreate(BaseModel):
    employee_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    # Seit 1.9.153 optional: leer = keine genauere Angabe, der Server trägt den Namen der Kategorie ein (bis 1.9.152 Vorgabe „Urlaub“, app/absence_requests.py::_antrag_anlegen())
    absence_type: str | None = Field(default=None, max_length=80)
    # Feste Kategorie (urlaub/krankheit/fortbildung/unbezahlt) -- "unbekannt" ist beim
    # Neuanlegen/Ändern bewusst NICHT erlaubt, siehe app/absence_requests.py::ABSENCE_CATEGORIES.
    absence_category: str = Field(pattern="^(urlaub|sonderurlaub|krankheit|fortbildung|unbezahlt|freizeitausgleich)$", max_length=20)  # seit 1.9.169 Freizeitausgleich
    start_date: date
    end_date: date
    notes: str | None = None
    # seit 1.9.176 (L1a-Nachtrag, Punkt 3): Antwort auf die Rückfrage, wenn Silvester (ein Kalendertag mit Rückfrage) im Urlaub liegt --
    # True ganzer Urlaubstag, False frei; fehlt sie dort, 409 mit rueckfrage
    kalendertag_urlaub: bool | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("Enddatum darf nicht vor dem Startdatum liegen.")
        return self


class EmployeeAbsenceOut(_felder_ohne_pruefung(EmployeeAbsenceCreate, "_EmployeeAbsenceFelder")):
    """Seit 1.9.273 (Nachrunde R5b, Punkt 2): nicht mehr von EmployeeAbsenceCreate abgeleitet -- bis 1.9.272 prüfte die Antwort wie das Formular
    (Kategorie nur urlaub … freizeitausgleich, validate_dates): ein Ausfalltag Schlechtwetter (Kategorie schlechtwetter, seit 1.9.170) oder eine
    übernommene Abwesenheit „unbekannt“ brachte GET /api/planning/absences für Admin und Büro – Finanzen auf 500. Geprüft wird nur beim Speichern."""
    model_config = ConfigDict(from_attributes=True)
    id: int | None  # seit 1.9.146 leer: der Antrag wartet noch auf die Entscheidung, eine Abwesenheit gibt es noch nicht
    employee_name: str | None = None
    antrag_id: int | None = None  # seit 1.9.146: POST /api/planning/absences legt einen Antrag an
    status: str | None = None


class EmployeeAbsencePlanningOut(BaseModel):
    """Feldsicheres Gegenstück zu EmployeeAbsenceOut für buero_auftrag -- dieselbe Fehlerklasse
    wie EmployeeRosterOut/PropertyAccessOut (siehe CLAUDE.md "Rechtekonzept"): für die
    Kapazitätsplanung reicht, DASS jemand abwesend ist, nicht WARUM. Fehlt bewusst:
    absence_type, absence_category, notes -- alle drei bleiben buero_finanzen/admin vorbehalten
    (EmployeeAbsenceOut). Betrifft auch die Antwort auf einen eigenen POST/PUT von buero_auftrag
    selbst -- wer die Art gerade erst eingetragen hat, sieht sie im Ergebnis trotzdem nicht mehr,
    "einmal eintragen, nie wieder lesen"."""
    model_config = ConfigDict(from_attributes=True)
    id: int | None  # seit 1.9.146, wie EmployeeAbsenceOut
    antrag_id: int | None = None
    status: str | None = None
    employee_id: int
    employee_name: str | None = None
    start_date: date
    end_date: date


# --- Version 1.0.2: Abwesenheitsanträge ---
class EmployeeAbsenceRequestCreate(BaseModel):
    employee_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    absence_type: str | None = Field(default=None, max_length=80)  # seit 1.9.153 optional, wie EmployeeAbsenceCreate
    absence_category: str = Field(pattern="^(urlaub|sonderurlaub|krankheit|fortbildung|unbezahlt|freizeitausgleich)$", max_length=20)  # seit 1.9.169 Freizeitausgleich
    start_date: date
    end_date: date
    notes: str | None = None
    halber_tag: bool = False  # seit 1.9.171: nur Urlaub, ein Tag (geprüft in app/absence_requests.py)
    # seit 1.9.176 (L1a-Nachtrag, Punkt 3): Antwort auf die Rückfrage, wenn Silvester (ein Kalendertag mit Rückfrage) im Urlaub liegt --
    # True ganzer Urlaubstag, False frei; fehlt sie dort, 409 mit rueckfrage
    kalendertag_urlaub: bool | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("Enddatum darf nicht vor dem Startdatum liegen.")
        return self


class AbwesenheitSammel(BaseModel):
    """Seit 1.9.171 (Lohn L1a, Punkt 6, E9): dieselbe Abwesenheit für mehrere Personen (alle, eine Kolonne, Auswahl). Schlechtwetter über
    POST /api/schlechtwetter."""
    employee_ids: list[int] = Field(min_length=1, max_length=500)
    absence_type: str | None = Field(default=None, max_length=80)
    absence_category: str = Field(pattern="^(urlaub|sonderurlaub|krankheit|fortbildung|unbezahlt|freizeitausgleich)$")
    start_date: date
    end_date: date
    notes: str | None = Field(default=None, max_length=2000)
    halber_tag: bool = False
    # seit 1.9.176 (L1a-Nachtrag, Punkt 3): Antwort auf die Rückfrage, wenn Silvester (ein Kalendertag mit Rückfrage) im Urlaub liegt --
    # True ganzer Urlaubstag, False frei; fehlt sie dort, 409 mit rueckfrage
    kalendertag_urlaub: bool | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("Enddatum darf nicht vor dem Startdatum liegen.")
        return self


class EmployeeAbsenceRequestReview(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    review_notes: str | None = None


class EmployeeAbsenceRequestOut(BaseModel):
    id: int
    employee_id: int
    employee_name: str | None = None
    absence_type: str
    absence_category: str
    start_date: date
    end_date: date
    halber_tag: bool = False  # seit 1.9.171
    kalendertag_urlaub: bool | None = None  # seit 1.9.176
    notes: str | None = None
    status: str
    requested_by_user_id: int | None = None
    beantragt_von: str | None = None  # seit 1.9.101: wer ihn für die Person gestellt hat (leer: sie selbst)
    reviewed_by_user_id: int | None = None
    reviewed_by_name: str | None = None
    reviewed_at: datetime | None = None
    review_notes: str | None = None
    vermerk: str | None = None  # seit 1.9.165: was das Programm dazu schreibt, review_notes ist nur noch die Notiz des Admins
    aus_migration: bool = False  # seit 1.9.154: nie beantragt, die Abwesenheit stand schon auf der Tafel
    approved_absence_id: int | None = None
    created_at: datetime
    darf_zurueckziehen: bool = False  # seit 1.9.101: offen und von diesem Konto gestellt (app/permissions.py::darf_antrag_zurueckziehen())


class PlanningSuggestionRequest(BaseModel):
    order_id: int
    team_id: int
    start_date: date
    daily_work_hours: Decimal | None = Field(default=None, gt=0, le=24)
    travel_hours_per_employee_day: Decimal | None = Field(default=None, ge=0, lt=24)


class PlanningSlotCapacityUpdate(BaseModel):
    planned_hours: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    travel_hours_per_employee_day: Decimal | None = Field(default=None, ge=0, lt=24)


# --- Version 1.0: Zeiterfassung / mobile Baustellenansicht ---
class TimeEntryManualCreate(BaseModel):
    employee_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    order_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    order_item_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    work_date: date
    entry_type: str = Field(default="site", max_length=40)
    activity: str | None = Field(default=None, max_length=180)
    # seit 1.9.34: entweder die Dauer (gebuchte Arbeitszeit, netto) oder Von und Bis (die Anwesenheit -- der Server zieht die Pause nach
    # der Zeitregel ab, app/time_tracking.py::nachtrag_nach_zeitregel())
    hours: Decimal | None = Field(default=None, ge=Decimal("0.01"), le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    von: time | None = None
    bis: time | None = None
    break_minutes: int = Field(default=0, ge=0, le=720)
    notes: str | None = None

    @model_validator(mode="after")
    def _dauer_oder_von_bis(self):
        if (self.von is None) != (self.bis is None):
            raise ValueError("Bitte Von und Bis angeben.")
        if self.von is None and self.hours is None:
            raise ValueError("Bitte die Dauer oder Von und Bis angeben.")
        return self

class TimeEntryUpdate(PartialUpdate):
    """Teil-Update: die mobile Zeiterfassung bearbeitet weder Pause noch LV-Position (bis 1.8.24
    ersetzte "Ändern" die Pause durch den Standard und leerte die LV-Position). Wechselt der
    Auftrag ohne neue LV-Position, entfällt die alte -- sie gehört zum alten Auftrag."""
    NOT_NULL = frozenset({"employee_id", "order_id", "work_date", "entry_type", "hours", "break_minutes"})
    employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    order_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    order_item_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    work_date: date | None = None
    entry_type: str | None = Field(default=None, max_length=40)
    activity: str | None = Field(default=None, max_length=180)
    hours: Decimal | None = Field(default=None, ge=Decimal("0.01"), le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    break_minutes: int | None = Field(default=None, ge=0, le=720)
    notes: str | None = None
    # Seit 1.9.57 (Stufe 4, R3): Ändern mit Von und Bis -- dieselbe Rechnung wie ein Nachtrag (Pause aus dem Tag ohne die alte Fassung
    # dieser Buchung, Rundung der Zeitregeln); pause_minuten ist dann die Mindestpause („Pause mindestens“). Nicht zusammen mit hours.
    von: time | None = None
    bis: time | None = None
    pause_minuten: int | None = Field(default=None, ge=0, le=720)

    @model_validator(mode="after")
    def _von_bis_zusammen(self):
        if (self.von is None) != (self.bis is None):
            raise ValueError("Bitte Von und Bis angeben.")
        if self.von is not None and self.hours is not None:
            raise ValueError("Bitte entweder die Dauer oder Von und Bis angeben.")
        return self

class TimePausenAenderungOut(BaseModel):
    """Seit 1.9.57: eine Buchung, deren Pause „Pausen neu rechnen“ ändern würde -- alt und neu (Minuten, gebuchte Stunden)."""
    id: int
    pause_alt: int
    pause_neu: int
    gebucht_alt: Decimal
    gebucht_neu: Decimal

class TimePausenVorschauOut(BaseModel):
    """Seit 1.9.57 (Stufe 4, R3, Punkt 5): passt die abgezogene Pause des Tags zur Zeitregel (time_tracking.pausen_vorschau())?"""
    tag: date
    abgezogen: int
    nach_zeitregel: int
    # seit 1.9.107: was neu rechnen nicht abziehen kann (der Tag hat eine Dauer, ihre Pause gibt die Person an) und die Pause, die der Tag
    # nach der Zeitregel braucht (nach_zeitregel + fehlt -- angezeigt als „nach Zeitregel“)
    fehlt: int = 0
    noetig: int
    passt: bool
    buchungen: list[TimePausenAenderungOut]

class TimePausenErwartet(BaseModel):
    id: int
    pause: int = Field(ge=0, le=720)

class TimePausenNeuRechnen(BaseModel):
    """Seit 1.9.57: bucht genau die Vorschau, die die Seite gezeigt hat (je Buchung die neue Pause)."""
    work_date: date
    employee_id: int | None = None
    buchungen: list[TimePausenErwartet] = Field(min_length=1)

class TimeTimerStart(BaseModel):
    employee_id: int
    order_id: int
    order_item_id: int | None = None
    entry_type: str = Field(default="site", max_length=40)
    activity: str | None = Field(default=None, max_length=180)
    notes: str | None = None
    started_at: datetime | None = None

class TimeTimerStop(BaseModel):
    ended_at: datetime | None = None
    break_minutes: int = Field(default=0, ge=0, le=720)

class TimeZeitartWechseln(BaseModel):
    """Seit 1.9.44 (Stufe 4, R2): die neue Zeitart -- die laufende Zeit endet, eine neue beginnt im selben Augenblick."""
    entry_type: Pflichttext = Field(min_length=1, max_length=40)

class TimeEndeVorschauOut(BaseModel):
    """Seit 1.9.44: was „Ende nachtragen“ mit diesem Ende buchen würde (time_tracking.ende_vorschau())."""
    anwesend: Decimal
    pause: int
    gebucht: Decimal
    tag_zusammen: Decimal  # seit 1.9.53: Anwesenheit des Tages samt dieser, vor der Pause (1.9.48–1.9.52: gebuchte Stunden)
    tag_buchungen: int     # seit 1.9.48: Buchungen des Tages samt dieser

class TimeDauerVorschauOut(BaseModel):
    """Seit 1.9.107 (Stufe 4, R5b Nachrunde 2, Punkt 1): was eine Dauer mit der angegebenen Pause am Tag bewirkt
    (time_tracking.dauer_vorschau()) -- anwesend = Stunden + Pause, „Tag zusammen“, ob die Pause des Tags danach passt."""
    anwesend: Decimal
    pause: int
    gebucht: Decimal
    tag_zusammen: Decimal
    tag_buchungen: int
    passt: bool
    abgezogen: int
    noetig: int

class TimeEndeNachtragen(BaseModel):
    """Seit 1.9.35 (Stufe 4, R1): das Ende einer Zeit, die seit einem früheren Tag läuft -- am Starttag, nach dem Start; Pause nach der
    Zeitregel, die eingegebene als Mindestpause."""
    ende: datetime
    pause_minuten: int = Field(default=0, ge=0, le=720)

class TimeGroupManualCreate(BaseModel):
    employee_ids: list[int] = Field(min_length=1)
    team_id: int | None = None
    order_id: int
    order_item_id: int | None = None
    work_date: date
    entry_type: str = Field(default="site", max_length=40)
    activity: str | None = Field(default=None, max_length=180)
    # seit 1.9.63 (Stufe 4, R3 Nachrunde): entweder die Dauer (nur noch das Büro) oder Von und Bis für alle angehakten Mitglieder --
    # Pause je Mitglied nach seinem Tag (app/time_tracking.py::kolonne_rechnen(), seit 1.9.231 ohne Rundung); break_minutes ist dann die Mindestpause
    hours: Decimal | None = Field(default=None, ge=Decimal("0.01"), le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    von: time | None = None
    bis: time | None = None
    break_minutes: int = Field(default=0, ge=0, le=720)
    notes: str | None = None

    @model_validator(mode="after")
    def _dauer_oder_von_bis(self):
        if (self.von is None) != (self.bis is None):
            raise ValueError("Bitte Von und Bis angeben.")
        if self.von is None and self.hours is None:
            raise ValueError("Bitte die Dauer oder Von und Bis angeben.")
        if self.von is not None and self.hours is not None:
            raise ValueError("Bitte entweder die Dauer oder Von und Bis angeben.")
        return self


class TimeKolonneVorschauMitglied(BaseModel):
    """Seit 1.9.63: was ein Kolonnen-Nachtrag mit Von/Bis einem Mitglied buchen würde -- nur Name und Zahlen seines Tages."""
    employee_id: int
    name: str
    anwesend: Decimal
    pause: int
    gebucht: Decimal
    tag_zusammen: Decimal
    tag_buchungen: int


class TimeKolonneDauerMitglied(TimeDauerVorschauOut):
    """Seit 1.9.107: was ein Kolonnen-Nachtrag als Dauer am Tag eines Mitglieds bewirkt -- Name und die Zahlen seines Tages."""
    employee_id: int
    name: str


class TimeKolonneDauerVorschauOut(BaseModel):
    mitglieder: list[TimeKolonneDauerMitglied] = Field(default_factory=list)


class TimeKolonneVorschauOut(BaseModel):
    mitglieder: list[TimeKolonneVorschauMitglied] = Field(default_factory=list)
    # beim Ändern: Mitglieder, deren Buchung nach der Kolonnenbuchung selbst geändert wurde -- sie bleiben, wie sie sind
    uebersprungen: list[str] = Field(default_factory=list)


class TimeGroupTimerStart(BaseModel):
    employee_ids: list[int] = Field(min_length=1)
    team_id: int | None = None
    order_id: int
    order_item_id: int | None = None
    entry_type: str = Field(default="site", max_length=40)
    activity: str | None = Field(default=None, max_length=180)
    notes: str | None = None
    started_at: datetime | None = None


class TimeGroupTimerStop(BaseModel):
    ended_at: datetime | None = None
    break_minutes: int = Field(default=0, ge=0, le=720)


class TimeGroupOut(BaseModel):
    id: int
    initiated_by_employee_id: int | None = None
    team_id: int | None = None
    order_id: int
    project_id: int
    order_item_id: int | None = None
    mode: str
    entry_type: str
    activity: str | None = None
    work_date: date
    started_at: datetime | None = None
    ended_at: datetime | None = None
    break_minutes: int
    hours: Decimal
    notes: str | None = None
    status: str
    member_entries: list[dict] = Field(default_factory=list)
    # Seit 1.7.13, nur in der Antwort auf eine Gruppenkorrektur: Mitglieder, deren einzeln
    # geänderte Buchung unangetastet blieb.
    skipped_members: list[str] = Field(default_factory=list)
    # Seit 1.9.48, nur in der Antwort auf den Gruppen-Stopp: der Tag dessen, der stoppt (wenn er Mitglied ist); seit 1.9.53 Anwesenheit
    tag_zusammen: Decimal | None = None
    tag_buchungen: int | None = None


class TimeEntryOut(BaseModel):
    id: int
    employee_id: int
    employee_name: str | None = None
    project_id: int
    project_number: str | None = None
    project_name: str | None = None
    order_id: int
    order_number: str | None = None
    order_title: str | None = None
    order_item_id: int | None = None
    order_item_oz: str | None = None
    order_item_text: str | None = None
    work_date: date
    entry_type: str
    counts_as_productive: bool
    activity: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    break_minutes: int
    min_break_minutes: int | None = None  # seit 1.9.62: die eingetragene Mindestpause (leer: Buchung von vor 1.9.62)
    hours: Decimal
    notes: str | None = None
    source: str
    status: str
    created_at: datetime
    # Seit 1.9.34 (Stufe 4, R1): anwesend (Stunden vor Abzug der Pause), Pause (Minuten), gebucht (Stunden) -- bei laufender Zeit leer
    anwesend: Decimal | None = None
    pause: int | None = None
    gebucht: Decimal | None = None
    # Seit 1.9.35: läuft seit einem früheren Tag -- dann „Ende nachtragen“ statt „Zeit stoppen“
    laeuft_seit_frueher: bool = False
    # Seit 1.9.90 (Stufe 4, R5a, Punkt 2): "abgeschlossen" oder "storniert", wenn der Auftrag es ist -- das Kennzeichen der Buchung
    auftrag_geschlossen: str | None = None
    # Seit 1.9.48 (Stufe 4, R2 Nachrunde), nur in der Antwort auf eine Buchung: „Tag zusammen“ und die Zahl der Buchungen des Tages --
    # seit 1.9.53 die Anwesenheit des Tages vor der Pause (bis 1.9.52 die gebuchten Stunden)
    tag_zusammen: Decimal | None = None
    tag_buchungen: int | None = None
    # Seit 1.7.12 (Nachvollziehbarkeit Kolonnenführer): wer die Buchung angelegt hat -- bei einer
    # Gruppenbuchung ist das der Kolonnenführer, nicht der Mitarbeiter, dem sie gehört.
    booked_by_name: str | None = None
    booked_by_employee_id: int | None = None


class TimeEntrySummaryOut(BaseModel):
    """Seit 1.8.9: Summen zu GET /api/time-entries -- dieselben Filter und dieselbe Sichtbarkeit
    wie die Liste, aber per SUM in der Datenbank über alle Treffer. entry_count entspricht der
    Kopfzeile X-Total-Count der Liste; die Stunden zählen nur gebuchte Zeiten."""
    entry_count: int
    booked_count: int
    total_hours: Decimal
    productive_hours: Decimal
    travel_hours: Decimal
    employee_count: int


class TimeGroupUpdate(PartialUpdate):
    """Korrektur einer abgeschlossenen Gruppenbuchung (seit 1.7.12) -- gilt für alle noch
    verknüpften Mitgliedsbuchungen gleichermaßen. Die Besetzung selbst ist nicht änderbar
    (dafür löschen und neu buchen). Teil-Update seit 1.8.25, wie TimeEntryUpdate."""
    NOT_NULL = frozenset({"order_id", "work_date", "entry_type", "hours", "break_minutes"})
    order_id: int | None = None
    order_item_id: int | None = None
    work_date: date | None = None
    entry_type: str | None = Field(default=None, max_length=40)
    activity: str | None = Field(default=None, max_length=180)
    hours: Decimal | None = Field(default=None, ge=Decimal("0.01"), le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    break_minutes: int | None = Field(default=None, ge=0, le=720)
    notes: str | None = None
    # Seit 1.9.63 (Stufe 4, R3 Nachrunde): Ändern mit Von und Bis -- je Mitglied wie ein Nachtrag (sein Tag ohne die alte Fassung);
    # pause_minuten ist dann die Mindestpause, ohne Angabe gilt die gemerkte je Mitglied. Nicht zusammen mit hours.
    von: time | None = None
    bis: time | None = None
    pause_minuten: int | None = Field(default=None, ge=0, le=720)

    @model_validator(mode="after")
    def _von_bis_zusammen(self):
        if (self.von is None) != (self.bis is None):
            raise ValueError("Bitte Von und Bis angeben.")
        if self.von is not None and self.hours is not None:
            raise ValueError("Bitte entweder die Dauer oder Von und Bis angeben.")
        return self


class CrewMemberOut(BaseModel):
    employee_id: int
    name: str
    # Seit 1.7.13: nach der Gruppenbuchung einzeln geändert -- eine Gruppenkorrektur lässt ihn aus.
    individually_changed: bool = False


class CrewOut(BaseModel):
    team_id: int
    name: str
    members: list[CrewMemberOut] = Field(default_factory=list)


class CrewGroupSummaryOut(BaseModel):
    """Eigene Gruppenbuchung des Kolonnenführers in der Übersicht -- bewusst nur Namen und
    Stunden je Mitglied, keine vollständigen Buchungen der Kollegen (keine Sicht auf fremde Zeiten)."""
    id: int
    team_id: int | None = None
    team_name: str | None = None
    order_id: int
    order_number: str | None = None
    order_item_id: int | None = None
    mode: str
    entry_type: str
    activity: str | None = None
    work_date: date
    hours: Decimal
    break_minutes: int
    notes: str | None = None
    status: str
    members: list[CrewMemberOut] = Field(default_factory=list)
    # seit 1.9.63: Von und Bis der Kolonnenbuchung (HH:MM, leer bei einer Dauer) und die eingetragene Mindestpause
    von: str | None = None
    bis: str | None = None
    mindestpause: int | None = None


class DatevNummernUpdate(BaseModel):
    """Seit 1.9.92 (Stufe 4, R5a, Punkt 5): Berater- und Mandantennummer für den DATEV-Export, beide Pflicht (Regel 22), leer = nicht
    eingetragen. Format nach DATEV: Beraternummer 4 bis 7 Ziffern, ab 1001; Mandantennummer 1 bis 5 Ziffern, ab 1 -- sonst 422."""
    beraternummer: str | None = Field(max_length=20)
    mandantennummer: str | None = Field(max_length=20)

    @field_validator("beraternummer")
    @classmethod
    def _berater(cls, wert):
        wert = (wert or "").strip() or None
        if wert is not None and not (re.fullmatch(r"\d{4,7}", wert) and int(wert) >= 1001):
            raise ValueError("4 bis 7 Ziffern, ab 1001 (DATEV)")
        return wert

    @field_validator("mandantennummer")
    @classmethod
    def _mandant(cls, wert):
        wert = (wert or "").strip() or None
        if wert is not None and not (re.fullmatch(r"\d{1,5}", wert) and int(wert) >= 1):
            raise ValueError("1 bis 5 Ziffern, ab 1 (DATEV)")
        return wert


class TimeTrackingSettingsOut(BaseModel):
    # seit 1.9.231 ohne rounding_minutes: die Rundung je Buchung ist entfallen (Stufe 6, R3a, Punkt 0b), gerundet wird nur der Tag im Lohn
    # seit 1.9.61 ohne die Standardpause (entfallen; eine mitgeschickte wird nicht übernommen)
    allow_manual_entries: bool = True
    allow_group_bookings: bool = True
    require_order_item: bool = False
    require_activity: bool = False
    # seit 1.9.224 (Lohn L1b, Punkt 1, E8) ohne Zielsystem und die sechs Lohnarten des alten Exports -- die Lohndatei nimmt die Zuordnung
    # seit 1.9.92 nur lesend hier -- gesetzt ausschließlich über PUT /api/time-backoffice/datev-nummern (nur Admin)
    datev_beraternummer: str | None = None
    datev_mandantennummer: str | None = None
    # seit 1.9.230 ohne „DATEV-Nr. = ERP-Nr.“ (entfallen, Stufe 6, R3a, Punkt 0a)
    default_work_time_model_id: int | None = None
    # Seit 1.7.10 nur lesend hier -- gesetzt ausschließlich über PUT /api/time-backoffice/lock;
    # update_time_settings() übernimmt diese drei Felder bewusst nicht.
    locked_until: date | None = None
    locked_at: datetime | None = None
    locked_by_name: str | None = None


class TimeTrackingSettingsUpdate(TimeTrackingSettingsOut):
    # seit 1.9.231 ohne die Prüfung der Rundung (entfallen). Seit 1.9.350 mit den Längen der Spalten (Runde V2a, Punkt 1) -- update_time_settings()
    # übernimmt die beiden Nummern nicht (die setzt nur PUT /api/time-backoffice/datev-nummern, DatevNummernUpdate); hier stehen sie, weil das Schema
    # vom Antwortschema erbt und das Antwortschema nichts prüft (test_v673).
    datev_beraternummer: str | None = Field(default=None, max_length=7)
    datev_mandantennummer: str | None = Field(default=None, max_length=5)


class TimeTrackingLockUpdate(BaseModel):
    locked_until: date | None = None


class EmployeePayrollSettingsUpdate(PartialUpdate):
    """Seit 1.9.167 ein Teil-Update (Regel 22, Lohn L1a, Punkt 2): nur gesendete Felder ändern sich -- bis 1.9.166 übernahm der PUT jedes Feld
    (ein weggelassenes Häkchen hieß „Export an“). Eintritt und Austritt (leer = offen) neu."""
    NOT_NULL: ClassVar[frozenset[str]] = frozenset({"payroll_export_enabled", "export_umfang", "azubi"})
    datev_personnel_number: str | None = Field(default=None, max_length=30)
    payroll_export_enabled: bool | None = None
    export_umfang: Literal["alles", "abwesenheiten", "nichts"] | None = None  # seit 1.9.168 (E3); „Export an/aus“ heißt „alles“/„nichts“
    eintritt: date | None = None
    austritt: date | None = None
    azubi: bool | None = None  # seit 1.9.224 (Lohn L1b, Punkt 1)


class KontenVorgabenUpdate(PartialUpdate):
    """Seit 1.9.310 (Lohn L2a, Punkt 3): Vorgaben des Urlaubskontos, Teil-Update (Regel 22). Geprüft in app/lohnkonten.py (422)."""
    NOT_NULL: ClassVar[frozenset[str]] = frozenset({"urlaub_vorgabe_tage", "urlaub_uebertrag"})
    urlaub_vorgabe_tage: Decimal | None = None
    urlaub_uebertrag: str | None = Field(default=None, max_length=20)
    urlaub_verfall: str | None = Field(default=None, max_length=20)
    konto_hinweis_plus: Decimal | None = None  # seit 1.9.336: leer = kein Hinweis, sonst größer 0 (app/lohnkonten.py::grenze_wert())
    konto_hinweis_minus: Decimal | None = None


class UrlaubsanspruchUpdate(PartialUpdate):
    """Seit 1.9.310: Anspruch einer Person in einem Jahr, Teil-Update; urlaubstage leer = die Vorgabe, uebertrag leer = nicht von Hand."""
    urlaubstage: Decimal | None = Field(default=None, ge=-NUMERIC_4_1, le=NUMERIC_4_1)
    uebertrag: Decimal | None = Field(default=None, ge=-NUMERIC_4_1, le=NUMERIC_4_1)
    verfall_am: date | None = None
    notiz: str | None = Field(default=None, max_length=255)


class UrlaubHinweisGelesenIn(BaseModel):
    """Seit 1.9.367 (Urlaubsrunde, Punkt 3): „Gelesen“ am Hinweis auf den Resturlaub -- das Jahr des Kontos."""
    jahr: int = Field(ge=2027, le=2100)


class VerfallBuchenIn(BaseModel):
    """Seit 1.9.368 (Urlaubsrunde, Punkt 4): „Verfall buchen“ -- die nicht genommenen Tage, die die Seite zeigt; der Server rechnet neu (409 bei Abweichung)."""
    tage: Decimal = Field(ge=0, le=NUMERIC_4_1)


class AnteiligUebernehmenIn(BaseModel):
    """Seit 1.9.365 (Urlaubsrunde, Punkt 1): „Vorschlag übernehmen“ -- der Vorschlag, den die Seite zeigt; der Server rechnet ihn neu und lehnt ab,
    wenn er abweicht (409)."""
    vorschlag: Decimal = Field(ge=0, le=NUMERIC_4_1)


class StartwertUpdate(PartialUpdate):
    """Seit 1.9.310 (Antwort 12): Startwert einer Person, Teil-Update; geprueft True = geprüft heute durch das Konto, False = Prüfung weg."""
    NOT_NULL: ClassVar[frozenset[str]] = frozenset({"stichtag", "herkunft"})
    stichtag: date | None = None
    resturlaub_tage: Decimal | None = None
    saldo_stunden: Decimal | None = None
    herkunft: str | None = Field(default=None, max_length=20)
    herkunft_notiz: str | None = Field(default=None, max_length=255)
    geprueft: bool | None = None


class KontenVorgabenOut(BaseModel):
    urlaub_vorgabe_tage: Decimal
    urlaub_uebertrag: str
    urlaub_verfall: str | None = None
    konto_hinweis_plus: Decimal | None = None  # seit 1.9.336
    konto_hinweis_minus: Decimal | None = None


class UrlaubsanspruchOut(BaseModel):
    jahr: int
    urlaubstage: Decimal | None = None
    urlaubstage_wirksam: Decimal
    vorgabe: bool
    uebertrag: Decimal | None = None
    verfall_am: date | None = None
    notiz: str | None = None
    uebertrag_quelle: str = "von_hand"  # seit 1.9.312: startwert | von_hand | automatisch (app/lohnkonten.py::uebertrag_quelle())
    uebertrag_doppelt: bool = False  # seit 1.9.312: ein Übertrag am Anspruch, wo er nicht gilt -- „Übertrag doppelt – prüfen“


class StartwertOut(BaseModel):
    stichtag: date
    resturlaub_tage: Decimal | None = None
    saldo_stunden: Decimal | None = None
    herkunft: str
    herkunft_text: str
    herkunft_notiz: str | None = None
    geprueft_am: date | None = None
    geprueft_von: str | None = None


class KontoPersonOut(BaseModel):
    employee_id: int
    employee_name: str
    active: bool
    ansprueche: list[UrlaubsanspruchOut]
    startwert: StartwertOut | None = None
    rest_erstes_jahr: Decimal | None = None  # seit 1.9.316: der Rest des Urlaubskontos 2027 (app/urlaubskonto.py)


class KontenOut(BaseModel):
    """Seit 1.9.310: Vorgaben, Stichtag, das erste angezeigte Jahr, ob das Konto ändern darf und ob der Startwert für es gesperrt ist, die Personen
    (Admin und Büro – Finanzen alle, sonst nur die eigene)."""
    vorgaben: KontenVorgabenOut
    stichtag: date
    erstes_jahr: int  # seit 1.9.312: das erste Jahr der Konten (2027) -- sein Übertrag ist der Startwert
    jahr: int
    darf_aendern: bool
    startwert_gesperrt: bool
    personen: list[KontoPersonOut]


class LohndateiIn(BaseModel):
    """Seit 1.9.226 (Lohn L1b, Punkt 3): die Lohndatei eines Monats erzeugen und ablegen."""
    monat: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class AbgleichIn(BaseModel):
    """Seit 1.9.330 (Lohn L2c-2, Punkt 3): „Besprochen“ -- die Rechnung von heute als Abgleich-Zeile ablegen, mit Notiz (Pflicht, prüft der Server)."""
    monat: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    notiz: str = Field(max_length=500)


class PersonalnummerEingelesenOut(BaseModel):
    """Seit 1.9.218 (L1a Stufe 7, Punkt 1): eine gemerkte Nummer ohne Person -- nur für den Admin (app/time_backoffice.py::
    eingelesene_personalnummern())."""
    nummer: str
    eingelesen_am: date | None = None
    traegt: str | None = None  # wer sie heute trägt (an der Sperre vorbei) -- dann kein „freigeben“
    lohndatei: str | None = None  # seit 1.9.226: „MM/JJJJ“ der abgelegten Lohndatei, in der sie steht -- dann kein „freigeben“


class PersonalnummerFreigabeIn(BaseModel):
    """Seit 1.9.181 (L1a-Korrekturen, Punkt 2): eine gemerkte Personalnummer freigeben -- nur der Admin."""
    nummer: Pflichttext = Field(min_length=1, max_length=50)


class SchlechtwetterEintragen(BaseModel):
    """Seit 1.9.170 (Lohn L1a, Punkt 5): ein Ausfalltag Schlechtwetter für eine oder mehrere Personen an einem Tag. trotzdem: auch wenn an
    dem Tag schon Zeit gebucht ist (sonst 409 mit der Liste)."""
    employee_ids: list[int] = Field(min_length=1, max_length=200)
    tag: date
    notes: str | None = Field(default=None, max_length=500)
    trotzdem: bool = False


class SchlechtwetterEntscheidung(BaseModel):
    decision: Literal["approved", "rejected"]
    notes: str | None = Field(default=None, max_length=500)


class LohnartZuordnungUpdate(BaseModel):
    """Seit 1.9.169 (Lohn L1a, Punkt 4): eine Zeile der Zuordnung setzen oder leeren -- alle Felder Pflicht (kein Vorgabewert, Regel 22);
    beides leer = nicht exportiert. Format und Regeln prüft app/lohnarten.py::speichern()."""
    schluessel: str = Field(max_length=120)
    kennzeichen: str | None = Field(max_length=2)
    lohnart: str | None = Field(max_length=4)
    monatszeile: bool


class ArbeitszeitKalendertagIn(BaseModel):
    """Seit 1.9.175 (L1a-Nachtrag, Punkt 2): ein Tag des Arbeitszeitkalenders anlegen oder ändern -- alle Felder Pflicht (kein Vorgabewert,
    Regel 22), sollzeit leer = Modellwert. Datum, „Im Urlaub“ und doppelte Tage prüft app/arbeitszeitkalender.py."""
    name: str = Field(max_length=120)
    monat: int = Field(ge=1, le=12)
    tag: int = Field(ge=1, le=31)
    sollzeit: Decimal | None = Field(ge=0, le=24)
    abwesenheit: str = Field(max_length=120)
    bezahlt: bool
    im_urlaub: str = Field(max_length=20)
    nur_gewerblich: bool
    nur_mo_fr: bool
    aktiv: bool


class EmployeeTargetHoursCreate(BaseModel):
    """Seit 1.9.167 (Lohn L1a, Punkt 2): eigene Sollzeit ab einem Tag -- werte Montag bis Sonntag in Stunden, ohne werte „ab hier wieder
    Tarif“. Grenzen wie im Browser (0 bis 24 h je Tag, tests/test_v424_zahlgrenzen.py)."""
    valid_from: date
    werte: dict[str, Decimal] | None = None

    @field_validator("werte")
    @classmethod
    def _sieben_tage(cls, werte):
        if werte is None:
            return None
        tage = ("montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag")
        fremd = sorted(set(werte) - set(tage))
        if fremd:
            raise ValueError("Unbekannter Wochentag: " + ", ".join(fremd))
        for tag, wert in werte.items():
            if wert is None or wert < 0 or wert > 24:
                raise ValueError(f"{tag}: die Sollzeit eines Tags liegt zwischen 0 und 24 Stunden.")
        return {t: werte.get(t, Decimal("0")) for t in tage}


# --- Version 1.2.14: Dachflächen und Bauteile ---
class RoofAreaOut(BaseModel):
    id: int
    property_id: int
    property_name: str | None = None
    customer_id: int | None = None
    customer_name: str | None = None
    kunde_im_archiv: bool = False  # seit 1.10.24 (F10): nur in GET /api/roof-areas/{id} gesetzt -- Hinweis, die Seite ist nur lesbar
    name: str
    roof_type: str | None = None
    covering: str | None = None
    pitch_degrees: Decimal | None = None
    area_sqm: Decimal | None = None
    build_up: str | None = None
    insulation: str | None = None
    last_renovation: date | None = None
    contractor: str | None = None
    third_party_guarantee_until: date | None = None  # Garantie Dritter (seit 1.8.46, vorher warranty_until)
    has_sketch: bool
    notes: str | None = None
    archived: bool
    component_count: int
    created_at: datetime
    updated_at: datetime


class RoofAreaFieldOut(BaseModel):
    """Dachfläche für den Monteur (seit 1.8.22, GET /api/orders/{order_id}/roof-areas): die
    Berichtsseite braucht id/name für die Flächenauswahl, dazu die technischen Angaben zur Fläche.
    Bewusst OHNE notes (Büro-Freitext), contractor/third_party_guarantee_until/last_renovation (Garantie
    Dritter, bis 1.8.45 warranty_until, und ausführende Fremdfirma), customer_id/customer_name/property_* (Kundenkontext, den der
    Bericht schon über PropertyAccessOut zeigt). Muster OrderFieldAccessOut."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    roof_type: str | None = None
    covering: str | None = None
    pitch_degrees: Decimal | None = None
    area_sqm: Decimal | None = None


class RoofAreaCreate(BaseModel):
    # Seit 1.2.18 OHNE build_up/insulation -- siehe RoofAreaOut/app/models.py::RoofArea für die
    # Begründung (Schichtenliste RoofLayer hat das Freitextfeld abgelöst).
    property_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    name: Pflichttext = Field(min_length=1, max_length=255)
    roof_type: str | None = Field(default=None, max_length=80)
    covering: str | None = Field(default=None, max_length=120)
    pitch_degrees: Decimal | None = Field(default=None, ge=0, le=NUMERIC_5_2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    area_sqm: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    last_renovation: date | None = None
    contractor: str | None = Field(default=None, max_length=255)
    third_party_guarantee_until: date | None = None
    notes: str | None = None


class RoofAreaUpdate(PartialUpdate):
    """Seit 1.8.46 Teil-Update (Regel 22): nur gesendete Felder; ein Aufrufer, der ein Feld nicht kennt, lässt es
    stehen. name darf fehlen, aber nicht leer sein."""
    NOT_NULL = frozenset({"name"})
    name: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    roof_type: str | None = Field(default=None, max_length=80)
    covering: str | None = Field(default=None, max_length=120)
    pitch_degrees: Decimal | None = Field(default=None, ge=0, le=NUMERIC_5_2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    area_sqm: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    last_renovation: date | None = None
    contractor: str | None = Field(default=None, max_length=255)
    third_party_guarantee_until: date | None = None
    notes: str | None = None


class RoofAreaBulkCreate(BaseModel):
    roof_type: str | None = Field(default=None, max_length=80)
    names: list[str] = Field(min_length=1)


class RoofComponentOut(BaseModel):
    id: int
    roof_area_id: int
    component_type: str | None = None
    name: str
    quantity: Decimal | None = None
    unit: str | None = None
    year_built: int | None = None
    sketch_x: Decimal | None = None
    sketch_y: Decimal | None = None
    sort_order: int
    notes: str | None = None
    archived: bool
    finding_count: int = 0
    created_at: datetime
    updated_at: datetime


class RoofComponentCreate(BaseModel):
    component_type: str | None = Field(default=None, max_length=80)
    name: Pflichttext = Field(min_length=1, max_length=255)
    quantity: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    unit: str | None = Field(default=None, max_length=20)
    year_built: int | None = Field(default=None, ge=1000, le=2100)  # seit 1.8.122 ab 1000 (Kirchen, Altbauten), tests/test_v427_baujahr.py
    sort_order: int = Field(default=100, ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = None


class RoofComponentUpdate(BaseModel):
    component_type: str | None = Field(default=None, max_length=80)
    name: Pflichttext = Field(min_length=1, max_length=255)
    quantity: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    unit: str | None = Field(default=None, max_length=20)
    year_built: int | None = Field(default=None, ge=1000, le=2100)  # seit 1.8.122 ab 1000 (Kirchen, Altbauten), tests/test_v427_baujahr.py
    sort_order: int = Field(default=100, ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = None


class RoofComponentPositionUpdate(BaseModel):
    sketch_x: Decimal = Field(ge=0, le=100)
    sketch_y: Decimal = Field(ge=0, le=100)
    sketch_w: Decimal | None = Field(default=None, ge=0, le=100)
    sketch_h: Decimal | None = Field(default=None, ge=0, le=100)


# --- Version 1.2.18: Dachaufbau als Schichtenliste ---
class RoofLayerTypeOut(BaseModel):
    id: int
    key: str
    label: str
    roof_type: str | None = None
    option_group: str | None = None
    has_execution: bool
    has_thickness: bool
    has_notes: bool
    sort_order: int
    active: bool


class RoofLayerTypeCreate(BaseModel):
    key: Pflichttext = Field(min_length=1, max_length=60)
    label: Pflichttext = Field(min_length=1, max_length=120)
    roof_type: str | None = Field(default=None, max_length=80)
    option_group: str | None = Field(default=None, max_length=80)
    has_execution: bool = True
    has_thickness: bool = False
    has_notes: bool = True


class RoofLayerTypeUpdate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=120)
    roof_type: str | None = Field(default=None, max_length=80)
    option_group: str | None = Field(default=None, max_length=80)
    has_execution: bool = True
    has_thickness: bool = False
    has_notes: bool = True


class LayerTypeReorder(BaseModel):
    roof_type: str | None = None
    ordered_ids: list[int]


class RoofLayerOut(BaseModel):
    id: int
    roof_area_id: int
    layer_type_id: int
    layer_type_key: str | None = None
    layer_type_label: str | None = None
    layer_type_roof_type: str | None = None
    layer_type_option_group: str | None = None
    layer_type_has_execution: bool = True
    layer_type_has_thickness: bool = False
    layer_type_has_notes: bool = True
    present: bool
    execution: str | None = None
    thickness_mm: int | None = None
    notes: str | None = None


class RoofLayerUpsert(BaseModel):
    present: bool | None = None
    execution: str | None = Field(default=None, max_length=160)
    thickness_mm: int | None = Field(default=None, ge=0, le=INT4_MAX)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    notes: str | None = Field(default=None, max_length=255)


# --- Version 1.2.19: Bauteilarten als echte Tabelle (vorher SettingOptionGroup) ---
class RoofComponentTypeOut(BaseModel):
    id: int
    key: str
    label: str
    is_area: bool
    sort_order: int
    active: bool


class RoofComponentTypeCreate(BaseModel):
    key: Pflichttext = Field(min_length=1, max_length=80)
    label: Pflichttext = Field(min_length=1, max_length=120)
    is_area: bool = False


class RoofComponentTypeUpdate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=120)
    is_area: bool = False


class ComponentTypeReorder(BaseModel):
    ordered_ids: list[int]


class DocumentCategoryOut(BaseModel):
    id: int
    key: str
    label: str
    is_sensitive: bool
    is_field_visible: bool
    sort_order: int
    active: bool


class DocumentCategoryCreate(BaseModel):
    key: Pflichttext = Field(min_length=1, max_length=80)
    label: Pflichttext = Field(min_length=1, max_length=120)
    is_sensitive: bool = False
    is_field_visible: bool = False


class DocumentCategoryUpdate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=120)
    is_field_visible: bool = False
    is_sensitive: bool | None = None


class EmployeePayrollSettingsOut(BaseModel):
    employee_id: int
    employee_name: str
    active: bool = True  # seit 1.9.312 (L2b, Punkt 0): „Inaktive ausblenden“ über den Lohnstammdaten
    employee_number: str | None = None
    datev_personnel_number: str | None = None
    payroll_export_enabled: bool = True
    export_umfang: str = "alles"  # seit 1.9.168
    eintritt: date | None = None  # seit 1.9.167
    austritt: date | None = None
    azubi: bool = False  # seit 1.9.224 (Lohn L1b, Punkt 1): Mehrarbeit in der Lohndatei
    sollzeiten: list[dict] = Field(default_factory=list)  # seit 1.9.167: eigene Sollzeiten (app/sollzeit.py::zeile_dict()), leer = Tarif
    fruehere_personalnummern: list[str] = Field(default_factory=list)  # seit 1.9.177: frühere Nummern der Person, dauerhaft gesperrt
    fruehere_traeger: dict[str, str] = Field(default_factory=dict)  # seit 1.9.191: wer eine frühere Nummer heute trägt -- dort kein „freigeben“
    fruehere_in_lohndatei: dict[str, str] = Field(default_factory=dict)  # seit 1.9.226: abgelegte Lohndatei je früherer Nummer -- dort kein „freigeben“
    nummernkreis: str | None = None  # seit 1.9.212: nur in der Antwort aufs Speichern -- der Kreis der Nummer als Hinweis (keine Sperre)




class WorkTimeBreakRuleInput(BaseModel):
    id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    threshold_hours: Decimal = Field(ge=Decimal("0.01"), le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    break_minutes: int = Field(ge=0, le=720)
    sort_order: int = Field(default=100, ge=INT4_MIN, le=INT4_MAX)


class WorkTimeModelUpsert(BaseModel):
    name: Pflichttext = Field(min_length=1, max_length=120)
    code: str | None = Field(default=None, max_length=50)
    daily_target_hours: Decimal = Field(default=Decimal("8.00"), ge=Decimal("0.01"), le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    valid_from_week: int = Field(default=1, ge=1, le=53)
    valid_to_week: int = Field(default=53, ge=1, le=53)
    description: str | None = None
    active: bool = True
    sort_order: int = Field(default=100, ge=INT4_MIN, le=INT4_MAX)
    break_rules: list[WorkTimeBreakRuleInput] = Field(default_factory=list)


class EmployeeWorkTimeModelUpdate(BaseModel):
    model_id: int = Field(ge=INT4_MIN, le=INT4_MAX)


class EmployeeWorkTimeModelBulkUpdate(BaseModel):
    employee_ids: list[int] = Field(min_length=1)
    model_id: int = Field(ge=INT4_MIN, le=INT4_MAX)


class TimeBackofficeBulkAction(BaseModel):
    entry_ids: list[int] = Field(default_factory=list)
    action: str = Field(pattern="^(delete)$")


class ServiceMaterialAdd(BaseModel):
    material_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    quantity: Decimal = Field(gt=0, le=ZAHL_12)
    waste_pct: Decimal = Field(default=Decimal("0"), ge=-100)


class ServiceCreate(BaseModel):
    catalog_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    service_type: str | None = Field(default=None, max_length=20)
    short_text: Pflichttext = Field(min_length=1)
    long_text: str | None = None
    quantity: Decimal = Field(gt=0, le=ZAHL_12)
    unit: Pflichttext = Field(min_length=1, max_length=50)
    sale_price: Decimal | None = Field(default=None, ge=0, le=ZAHL_12)
    site_time_raw: Decimal = Field(default=Decimal("0"), ge=0, le=ZAHL_12)
    workshop_time_raw: Decimal = Field(default=Decimal("0"), ge=0, le=ZAHL_12)
    labor_rate_override: Decimal | None = Field(default=None, ge=0)
    material_markup_pct_override: Decimal | None = Field(default=None, ge=-100)
    equipment_cost: Decimal = Field(default=Decimal("0"), ge=0)
    subcontractor_cost: Decimal = Field(default=Decimal("0"), ge=0)
    other_cost: Decimal = Field(default=Decimal("0"), ge=0)
    overhead_pct_override: Decimal | None = Field(default=None, ge=-100)
    risk_profit_pct_override: Decimal | None = Field(default=None, ge=-100)
    materials: list[ServiceMaterialAdd] = Field(default_factory=list)


class ServiceBaseUpdate(BaseModel):
    service_type: str | None = Field(default=None, max_length=20)
    short_text: Pflichttext = Field(min_length=1)
    long_text: str | None = None
    quantity: Decimal = Field(gt=0, le=ZAHL_12)
    unit: Pflichttext = Field(min_length=1, max_length=50)


class ServiceMoveOrCopy(BaseModel):
    catalog_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


class MaterialCatalogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    article_number: str | None
    name: str
    unit: str
    purchase_price: Decimal
    price_basis: Decimal
    source: str
    catalog_id: int | None
    created_at: datetime


class MaterialSearchOut(BaseModel):
    """Rechtekonzept (seit 1.3.53, siehe CLAUDE.md): feldsicheres Gegenstück zu
    MaterialCatalogOut für GET /api/materials, wenn ein Monteur (`field`) aufruft --
    exakt die Felder, die service_reports.html's Materialsuche tatsächlich liest
    (id/name/article_number für die Trefferliste, unit für die Übernahme ins
    Erfassungsformular), ohne purchase_price/price_basis (Einkaufspreise) oder
    catalog_id/source/created_at (für die Suche ohne Bedeutung)."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    article_number: str | None
    name: str
    unit: str


class MaterialCatalogCreate(BaseModel):
    article_number: str | None = Field(default=None, max_length=100)
    name: Pflichttext = Field(min_length=1)
    unit: Pflichttext = Field(min_length=1, max_length=50)
    purchase_price: Decimal = Field(ge=0, le=ZAHL_12)
    price_basis: Decimal = Field(default=Decimal("1"), gt=0, le=ZAHL_12)
    catalog_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


class MaterialCatalogUpdate(BaseModel):
    article_number: str | None = Field(default=None, max_length=100)
    name: Pflichttext = Field(min_length=1)
    unit: Pflichttext = Field(min_length=1, max_length=50)
    purchase_price: Decimal = Field(ge=0, le=ZAHL_12)
    price_basis: Decimal = Field(default=Decimal("1"), gt=0, le=ZAHL_12)


class MaterialGroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str | None
    is_import_catalog: bool
    archived: bool
    created_at: datetime


class MaterialGroupCreate(BaseModel):
    name: Pflichttext = Field(min_length=1, max_length=255)
    description: str | None = None


class MaterialMoveOrCopy(BaseModel):
    catalog_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


class CatalogCreate(BaseModel):
    name: Pflichttext = Field(min_length=1, max_length=255)
    description: str | None = None


class CatalogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str | None
    is_import_catalog: bool
    archived: bool
    created_at: datetime


class DocumentLayoutBlockOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    document_type: str
    block_type: str
    label: str
    x_mm: Decimal
    y_mm: Decimal
    width_mm: Decimal
    height_mm: Decimal
    content: str | None
    font_size: Decimal
    font_weight: str
    text_align: str
    visible: bool
    sort_order: int


class DocumentLayoutBlockUpdate(PartialUpdate):
    """Seit 1.8.96 Teil-Update (Regel 22): "anzeigen" schickt nur visible, die Position des Folgeseiten-Kopfs nur y_mm -- vorher
    gingen alle Felder des Bausteins mit dem beim Laden gemerkten Stand mit. content wird seit 1.8.99 gespeichert (bis 1.8.98 still
    verworfen, app/document_layout.py::update_layout_block())."""
    NOT_NULL = frozenset({"x_mm", "y_mm", "width_mm", "height_mm", "font_size", "font_weight", "text_align", "visible"})
    x_mm: Decimal | None = Field(default=None, ge=0, le=210)
    y_mm: Decimal | None = Field(default=None, ge=0, le=297)
    width_mm: Decimal | None = Field(default=None, gt=0, le=210)
    height_mm: Decimal | None = Field(default=None, gt=0, le=297)
    content: str | None = None
    font_size: Decimal | None = Field(default=None, ge=5, le=36)
    font_weight: str | None = Field(default=None, pattern="^(normal|bold)$", max_length=10)
    text_align: str | None = Field(default=None, pattern="^(left|center|right)$", max_length=10)
    visible: bool | None = None


class DocumentPageMarginsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    document_type: str
    page_type: str
    top_mm: Decimal
    bottom_mm: Decimal
    left_mm: Decimal
    right_mm: Decimal


class DocumentPageMarginsUpdate(BaseModel):
    top_mm: Decimal = Field(ge=0, le=100)
    bottom_mm: Decimal = Field(ge=0, le=100)
    left_mm: Decimal = Field(ge=0, le=100)
    right_mm: Decimal = Field(ge=0, le=100)


class DocumentLayoutBackgroundOut(BaseModel):
    document_type: str
    has_background: bool
    repeat_on_every_page: bool = True


# --- Version 1.0.102: Dashboard-Widgets ---
class DashboardWidgetOut(BaseModel):
    widget_key: str
    sort_order: int
    visible: bool


class DashboardWidgetItem(BaseModel):
    widget_key: Pflichttext = Field(min_length=1, max_length=60)
    sort_order: int = 100
    visible: bool = True


class DashboardWidgetLayoutUpdate(BaseModel):
    widgets: list[DashboardWidgetItem] = Field(default_factory=list)


# --- Version 1.0.103: Modul-Umschalter ---
class ModuleStateOut(BaseModel):
    module_key: str
    label: str
    enabled: bool


class ModuleStateUpdate(BaseModel):
    enabled: bool


# --- Version 1.1.0: Aufgabenmanagement ---
class TaskChecklistItemOut(BaseModel):
    id: int
    title: str
    done: bool


class TaskOut(BaseModel):
    id: int
    title: str
    description: str | None = None
    status: str
    status_label: str
    status_is_done: bool
    priority: str
    due_date: date | None = None
    assigned_employee_id: int | None = None
    assigned_employee_name: str | None = None
    project_id: int | None = None
    project_number: str | None = None
    project_name: str | None = None
    created_by_user_id: int | None = None
    source_module: str | None = None
    source_label: str | None = None
    source_url: str | None = None
    # Rollen-Zielgruppe für empfängerlose Aufgaben (seit 1.5.0) -- siehe app/models.py::Task
    # und app/tasks.py::list_tasks_for_user()/claim_task().
    min_visible_role: str | None = None
    archived: bool
    checklist_items: list[TaskChecklistItemOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class TaskZustaendigeOut(BaseModel):
    """Seit 1.9.373: wer eine Aufgabe mit dieser Mindestrolle sähe (app/tasks.py::zustaendige()), für die Liste „Zuständig“ im Editor."""
    min_visible_role: str | None = None
    employee_ids: list[int]


class TaskCreate(BaseModel):
    title: Pflichttext = Field(min_length=1, max_length=255)
    description: str | None = None
    status: str | None = Field(default=None, max_length=30)
    priority: str = Field(default="normal", max_length=30)
    due_date: date | None = None
    assigned_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    project_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    min_visible_role: str | None = Field(default=None, pattern="^(admin|buero_finanzen|buero_auftrag|field)$", max_length=30)


class TaskUpdate(PartialUpdate):
    """Teil-Update: der Editor auf /tasks schickt min_visible_role nicht mit (bis 1.8.24 dadurch
    auf None zurückgesetzt -- eine Finanz-Aufgabe wurde für jedes Büro-Konto sichtbar). Seit 1.8.26
    lässt sich die Sichtbarkeitsgrenze über Bearbeiten gar nicht ändern: wer sie mitschickt, bekommt
    422, auch als Admin -- sonst könnte jedes Büro-Konto eine sichtbare Aufgabe für sich unsichtbar
    oder eine Finanz-Aufgabe allgemein sichtbar machen."""
    NOT_NULL = frozenset({"title", "status", "priority"})

    @model_validator(mode="before")
    @classmethod
    def _sichtbarkeitsgrenze_nicht_aenderbar(cls, data):
        if isinstance(data, dict) and "min_visible_role" in data:
            raise ValueError("Die Sichtbarkeitsgrenze einer Aufgabe lässt sich über Bearbeiten nicht ändern.")
        return data

    title: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    status: str | None = Field(default=None, max_length=30)
    priority: str | None = Field(default=None, max_length=30)
    due_date: date | None = None
    assigned_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    project_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


# --- Version 1.1.1: Konfigurierbare Aufgaben-Spalten ---
class ProjectPipelineColumnOut(BaseModel):
    id: int
    key: str
    label: str
    sort_order: int


class ProjectPipelineColumnCreate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=80)


class ProjectPipelineColumnUpdate(BaseModel):
    label: PflichttextWennDa = Field(default=None, min_length=1, max_length=80)


class ProjectPipelineColumnReorder(BaseModel):
    ordered_ids: list[int]


class TaskColumnOut(BaseModel):
    id: int
    key: str
    label: str
    sort_order: int
    is_done: bool


class TaskColumnCreate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=80)
    is_done: bool = False


class TaskColumnUpdate(BaseModel):
    label: PflichttextWennDa = Field(default=None, min_length=1, max_length=80)
    is_done: bool | None = None


class TaskColumnReorder(BaseModel):
    ordered_ids: list[int]


# --- Version 1.1.2: Checklisten in Aufgaben ---
class TaskChecklistItemCreate(BaseModel):
    title: Pflichttext = Field(min_length=1, max_length=255)


class TaskChecklistItemUpdate(BaseModel):
    title: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    done: bool | None = None


# --- Version 1.1.3: E-Mail-Benachrichtigung bei Aufgaben-Zuweisung ---
class TaskSettingsOut(BaseModel):
    notify_on_assignment: bool


class TaskSettingsUpdate(BaseModel):
    notify_on_assignment: bool


# --- Version 1.2.15: Positionen je Dachfläche und saisonale Wartungsfenster ---
class MaintenanceContractItemOut(BaseModel):
    id: int
    contract_id: int
    roof_area_id: int
    roof_area_name: str | None = None
    maintenance_window_id: int
    maintenance_window_label: str | None = None
    template_project_id: int | None = None
    template_project_number: str | None = None
    inspection_template_id: int | None = None
    inspection_template_label: str | None = None
    description: str | None = None
    duration_minutes: int | None = None
    next_due_date: date
    archived: bool
    is_due: bool
    is_overdue: bool


class MaintenanceContractItemCreate(BaseModel):
    roof_area_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    maintenance_window_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    description: str | None = Field(default=None, max_length=255)
    template_project_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    inspection_template_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    duration_minutes: int | None = Field(default=None, ge=0, le=INT4_MAX)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)


class MaintenanceContractItemUpdate(BaseModel):
    roof_area_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    maintenance_window_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    description: str | None = Field(default=None, max_length=255)
    template_project_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    inspection_template_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    duration_minutes: int | None = Field(default=None, ge=0, le=INT4_MAX)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)


class MaintenanceContractCreateProjectRequest(BaseModel):
    item_id: int | None = None


class MaintenanceWindowOut(BaseModel):
    id: int
    label: str
    month_from: int
    month_to: int
    sort_order: int


class MaintenanceWindowCreate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=80)
    month_from: int = Field(ge=INT4_MIN, le=INT4_MAX)
    month_to: int = Field(ge=INT4_MIN, le=INT4_MAX)


class MaintenanceWindowUpdate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=80)
    month_from: int = Field(ge=INT4_MIN, le=INT4_MAX)
    month_to: int = Field(ge=INT4_MIN, le=INT4_MAX)


class MaintenanceWindowReorder(BaseModel):
    ordered_ids: list[int]


# --- Version 1.2.0: Wartungsverträge ---
class MaintenanceContractOut(BaseModel):
    id: int
    customer_id: int
    customer_name: str | None = None
    property_id: int | None = None
    property_name: str | None = None
    property_address: str | None = None
    property_postal_code: str | None = None
    property_city: str | None = None
    title: str
    interval_months: int
    next_due_date: date
    template_project_id: int | None = None
    template_project_number: str | None = None
    responsible_employee_id: int | None = None
    responsible_employee_name: str | None = None
    status: str
    archived: bool
    notes: str | None = None
    is_due: bool
    items: list[MaintenanceContractItemOut] = []
    created_at: datetime
    updated_at: datetime


class FieldMaintenanceContractOut(BaseModel):
    """Rechtekonzept (siehe CLAUDE.md, /mobil-Vertragsfinder -- bis 1.3.60 /vor-ort): reduziertes Gegenstück zu
    MaintenanceContractOut innerhalb einer FieldMaintenancePropertyGroupOut -- nur, was ein
    Monteur braucht, um "Wartung durchführen" gezielt für den richtigen Vertrag anzustoßen."""
    id: int
    title: str
    next_due_date: date
    is_due: bool


class FieldMaintenancePropertyGroupOut(BaseModel):
    """Ein Objekt, an dem ein Monteur aktuell oder in Kürze zu tun hat, mit allen seinen
    Wartungsverträgen (list_relevant_contracts_for_employee() in app/maintenance_contracts.py).
    property_name/customer_name bewusst nur so weit, wie das Objekt erkennbar wird -- keine
    Kundennummer, keine Straße/PLZ, nur der Ort."""
    property_name: str
    city: str | None = None
    customer_name: str | None = None
    contracts: list[FieldMaintenanceContractOut] = []


class MaintenanceContractCreate(BaseModel):
    """confirm_property_customer (seit 1.8.70): Objekt eines anderen Kunden bewusst bestätigt, sonst 409."""
    customer_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    property_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    title: Pflichttext = Field(min_length=1, max_length=255)
    interval_months: int = Field(default=12, ge=1, le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    next_due_date: date
    template_project_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    responsible_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = None
    confirm_property_customer: bool = False


class MaintenanceContractUpdate(BaseModel):
    """confirm_property_customer (seit 1.8.70): nur nötig, wenn ein neu gewähltes Objekt einem anderen Kunden gehört."""
    property_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    title: Pflichttext = Field(min_length=1, max_length=255)
    interval_months: int = Field(ge=1, le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    next_due_date: date
    template_project_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    responsible_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = None
    confirm_property_customer: bool = False


class MaintenanceContractStatusUpdate(BaseModel):
    status: str = Field(max_length=30)


# --- Version 1.2.12: Wartungsvertrag aus einem bestehenden Projekt erzeugen ---
class MaintenanceContractFromProjectCreate(BaseModel):
    interval_months: int = Field(default=12, ge=1, le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    next_due_date: date
    responsible_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


# --- Version 1.2.6: Einstellungen für Wartungen & Reparaturen ---
class MaintenanceSettingsOut(BaseModel):
    reminder_lead_days: int
    use_roof_area_items: bool
    default_responsible_employee_id: int | None = None
    default_responsible_employee_name: str | None = None


class MaintenanceSettingsUpdate(BaseModel):
    reminder_lead_days: int = Field(ge=INT4_MIN, le=INT4_MAX)
    use_roof_area_items: bool = False
    default_responsible_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


# --- Version 1.3.0: Monteursansicht (/mobil, bis 1.3.60 /vor-ort) ---
class MobileSettingsOut(BaseModel):
    shift_end_time: str  # "HH:MM", siehe mobile_settings_to_dict() in app/mobile_settings.py


class MobileSettingsUpdate(BaseModel):
    shift_end_time: str = Field(pattern=r"^\d{2}:\d{2}$")


# --- Version 1.2.12: Schnellauftrag für Reparatur/Wartung ---
class QuickServiceOrderCreate(BaseModel):
    """confirm_property_customer (seit 1.8.70): das Objekt gehört einem anderen Kunden (Generalunternehmer, Hausverwaltung),
    das Büro hat es bewusst bestätigt -- ohne die Bestätigung 409 mit Hinweistext (app/zugehoerigkeit.py)."""
    customer_id: int
    property_id: int | None = None
    order_type: str
    title: Pflichttext = Field(min_length=1, max_length=255)
    description: str | None = None
    caseworker_employee_id: int | None = None
    execution_start: date | None = None
    confirm_property_customer: bool = False


class QuickServiceOrderOut(BaseModel):
    project_id: int
    order_id: int
    order_number: str


# --- Version 1.2.16: Strukturierte Prüfpunkte für Einsatzberichte ---
class InspectionTemplateItemOut(BaseModel):
    id: int
    template_id: int
    sort_order: int
    group_name: str | None = None
    component_type: str | None = None
    text: str
    item_type: str
    required: bool
    target_min: Decimal | None = None
    target_max: Decimal | None = None
    unit: str | None = None
    photo_required: bool
    photo_before_after: bool


class InspectionTemplateItemCreate(BaseModel):
    text: Pflichttext = Field(min_length=1, max_length=500)
    item_type: str = Field(max_length=30)
    group_name: str | None = Field(default=None, max_length=120)
    component_type: str | None = Field(default=None, max_length=80)
    required: bool = False
    target_min: Decimal | None = Field(default=None, ge=-ZAHL_12, le=ZAHL_12)
    target_max: Decimal | None = Field(default=None, ge=-ZAHL_12, le=ZAHL_12)
    unit: str | None = Field(default=None, max_length=20)
    photo_required: bool = False
    photo_before_after: bool = False
    sort_order: int = Field(default=100, ge=INT4_MIN, le=INT4_MAX)


class InspectionTemplateItemUpdate(InspectionTemplateItemCreate):
    pass


class InspectionTemplateOut(BaseModel):
    id: int
    label: str
    roof_type: str | None = None
    version: int
    description: str | None = None
    sort_order: int
    archived: bool
    item_count: int
    items: list[InspectionTemplateItemOut] = []
    created_at: datetime
    updated_at: datetime


class InspectionTemplateCreate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=160)
    roof_type: str | None = Field(default=None, max_length=80)
    description: str | None = None


class InspectionTemplateUpdate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=160)
    roof_type: str | None = Field(default=None, max_length=80)
    description: str | None = None


class RoofTypeTemplateDefaultOut(BaseModel):
    """Zeile der expliziten Dachtyp -> Standardvorlage-Zuordnung (seit 1.2.22)."""
    roof_type: str
    roof_type_label: str
    inspection_template_id: int | None = None
    inspection_template_label: str | None = None


class RoofTypeTemplateDefaultUpdate(BaseModel):
    inspection_template_id: int | None = None


class InspectionTemplateCopy(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=160)


class InspectionItemOut(BaseModel):
    id: int
    service_report_id: int
    template_item_id: int | None = None
    roof_component_id: int | None = None
    roof_area_id: int | None = None
    sort_order: int
    group_name: str | None = None
    text: str
    item_type: str
    required: bool
    target_min: Decimal | None = None
    target_max: Decimal | None = None
    unit: str | None = None
    photo_required: bool
    photo_before_after: bool
    result: str | None = None
    condition_grade: int | None = None
    measured_value: Decimal | None = None
    quantity: Decimal | None = None
    duration_minutes: int | None = None
    notes: str | None = None
    recorded_at: datetime | None = None
    recorded_by_employee_id: int | None = None
    client_uuid: str | None = None


class InspectionItemCreate(BaseModel):
    text: Pflichttext = Field(min_length=1, max_length=500)
    item_type: str = Field(max_length=30)
    group_name: str | None = Field(default=None, max_length=120)
    required: bool = False
    target_min: Decimal | None = Field(default=None, ge=-ZAHL_12, le=ZAHL_12)
    target_max: Decimal | None = Field(default=None, ge=-ZAHL_12, le=ZAHL_12)
    unit: str | None = Field(default=None, max_length=20)
    roof_component_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    roof_area_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


class InspectionItemResultUpdate(BaseModel):
    """Seit 1.8.70 ohne recorded_by_employee_id: "erfasst von" setzt der Server aus der Anmeldung -- wer es mitschickt,
    bekommt 422, auch als Admin (vorher konnte ein Monteur einen anderen eintragen)."""

    @model_validator(mode="before")
    @classmethod
    def _erfasst_von_setzt_der_server(cls, data):
        if isinstance(data, dict) and "recorded_by_employee_id" in data:
            raise ValueError("„Erfasst von“ setzt der Server aus der Anmeldung.")
        return data

    result: str | None = Field(default=None, max_length=20)
    condition_grade: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    measured_value: Decimal | None = Field(default=None, ge=-ZAHL_12, le=ZAHL_12)
    quantity: Decimal | None = Field(default=None, ge=-ZAHL_12, le=ZAHL_12)
    duration_minutes: int | None = Field(default=None, ge=0, le=INT4_MAX)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    notes: str | None = None
    client_uuid: str | None = Field(default=None, max_length=36)


class InspectionItemsSyncResult(BaseModel):
    added: int
    items: list[InspectionItemOut]


# --- Version 1.2.1: Digitale Einsatzberichte ---
class ServiceReportRoofAreaOut(BaseModel):
    """Eine an einem ServiceReport beteiligte Dachfläche (seit 1.2.22) -- einheitliche
    Ausgabe für neue Mehrflächen-Berichte UND (aus den Legacy-Spalten synthetisiert) für
    Altbestand-Berichte vor 1.2.22, siehe report_to_dict()."""
    roof_area_id: int
    roof_area_name: str | None = None
    inspection_template_id: int | None = None
    inspection_template_label: str | None = None
    inspection_template_version: int | None = None


class ServiceReportOut(BaseModel):
    id: int
    order_id: int
    order_number: str | None = None
    order_title: str | None = None
    report_type: str
    report_type_label: str
    description: str | None = None
    created_by_employee_id: int | None = None
    created_by_employee_name: str | None = None
    performed_at: date
    signature_name: str | None = None
    signed_at: datetime | None = None
    installer_signature_name: str | None = None
    installer_signed_at: datetime | None = None
    # seit 1.9.66 (Stufe 4, R4): für die Berichtsseite -- Noch offen je Schritt, Prüfpunkte ja/nein, Art noch änderbar
    noch_offen_je_schritt: list[dict] = Field(default_factory=list)
    hat_pruefpunkte: bool = False
    art_aenderbar: bool = False
    status: str
    maintenance_contract_id: int | None = None
    maintenance_contract_item_id: int | None = None
    advance_due_date_on_sign: bool = False
    # Legacy (vor 1.2.22, ein Bericht = eine Fläche) -- roof_areas ist der einheitliche Lesepfad.
    roof_area_id: int | None = None
    roof_area_name: str | None = None
    inspection_template_id: int | None = None
    inspection_template_label: str | None = None
    inspection_template_version: int | None = None
    roof_areas: list[ServiceReportRoofAreaOut] = []
    # Seit 1.9.36: was vor der Unterschrift noch offen ist (nur im Entwurf)
    noch_offen: list[str] = []
    created_at: datetime
    updated_at: datetime


class ServiceReportHistoryItemOut(BaseModel):
    id: int
    roof_area_id: int | None = None
    roof_area_name: str | None = None
    group_name: str | None = None
    text: str
    item_type: str
    result: str | None = None
    condition_grade: int | None = None
    measured_value: Decimal | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    notes: str | None = None


class ServiceReportHistoryFindingOut(BaseModel):
    id: int
    description: str
    severity: str
    severity_label: str
    action: str
    action_label: str
    status: str
    status_label: str
    roof_component_name: str | None = None
    resubmission_date: date | None = None
    photo_count: int


class ServiceReportHistoryOut(BaseModel):
    """Rechtekonzept Teil B, Nachtrag 1.3.56: reduziertes Gegenstück zu ServiceReportOut für
    GET /api/orders/{order_id}/property-service-reports, wenn ein Monteur (`field`) aufruft --
    die Wartungshistorie desselben Objekts zeigt ihm gewollt fremde Berichte, aber nur Datum,
    Berichtstyp, Monteur, Prüfergebnisse und Mängel mit Status (Betreibervorgabe, siehe
    list_property_history_for_field()). Trägt bewusst kein `description`, kein Material, keine
    Unterschrifts-/Vertrags-/Kundenfelder; die Anwesenheit von `inspection_items` ist für
    service_reports.html zugleich das Signal, den PDF-Link nicht zu rendern."""
    id: int
    order_number: str | None = None
    order_title: str | None = None
    report_type: str
    report_type_label: str
    performed_at: date
    created_by_employee_name: str | None = None
    roof_areas: list[ServiceReportRoofAreaOut] = []
    inspection_items: list[ServiceReportHistoryItemOut] = []
    findings: list[ServiceReportHistoryFindingOut] = []


class ServiceReportCreate(BaseModel):
    report_type: str = Field(max_length=30)
    description: str | None = None
    created_by_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    performed_at: date | None = None
    roof_area_ids: list[int] | None = None
    inspection_template_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


class ServiceReportUpdate(PartialUpdate):
    """Seit 1.9.66 (Stufe 4, R4) ein Teil-Update: die Berichtsseite speichert die Beschreibung allein (wie eine Bemerkung) und das
    Datum allein; die Art nur, solange der Bericht leer ist (app/service_reports.py::update_report())."""
    NOT_NULL = frozenset({"report_type", "performed_at"})
    report_type: str | None = Field(default=None, max_length=30)
    description: str | None = None
    performed_at: date | None = None


class ServiceReportSign(BaseModel):
    """Seit 1.3.0: zwei Unterschriften in einem Aufruf (Monteur zuerst, dann Kunde -- Reihenfolge
    auf dem Gerät, Tablet wird nach der Monteursunterschrift weitergereicht). customer_* sind die
    API-seitig umbenannten, aber unverändert auf ServiceReport.signature_path/-name gemappten
    Felder des Kunden -- siehe sign_report()."""
    installer_signature_png_base64: Pflichttext = Field(min_length=1)
    installer_signature_name: Pflichttext = Field(min_length=1, max_length=160)
    customer_signature_png_base64: Pflichttext = Field(min_length=1)
    customer_signature_name: Pflichttext = Field(min_length=1, max_length=160)


# --- Version 1.2.17: Mängel und Fotos am Einsatzbericht ---
class FindingOut(BaseModel):
    id: int
    service_report_id: int
    order_id: int | None = None
    order_number: str | None = None
    property_id: int | None = None
    property_name: str | None = None
    customer_name: str | None = None
    inspection_item_id: int | None = None
    roof_component_id: int | None = None
    roof_component_name: str | None = None
    description: str
    severity: str
    severity_label: str
    action: str
    action_label: str
    follow_up_order_id: int | None = None
    follow_up_project_id: int | None = None
    follow_up_task_id: int | None = None
    resubmission_date: date | None = None
    status: str
    status_label: str
    closed_at: datetime | None = None
    closed_by_employee_id: int | None = None
    closed_by_employee_name: str | None = None
    created_at: datetime
    updated_at: datetime
    created_by_employee_id: int | None = None
    created_by_name: str | None = None  # seit 1.9.112: „erfasst von“ (Konto), vor 1.9.112 der Name des Mitarbeiters
    client_uuid: str | None = None
    photo_count: int


class FindingCreate(BaseModel):
    """Seit 1.9.112 ohne created_by_employee_id: „erfasst von“ setzt der Server aus der Anmeldung (Konto und dessen Mitarbeiter) -- wer es
    mitschickt, bekommt 422, auch als Admin. Bis 1.9.111 schickte die Berichtsseite den Ersteller des Berichts mit (Büro: 403, Admin: der Befund
    stand still unter der Monteurin)."""

    @model_validator(mode="before")
    @classmethod
    def _erfasst_von_setzt_der_server(cls, data):
        if isinstance(data, dict) and "created_by_employee_id" in data:
            raise ValueError("„Erfasst von“ setzt der Server aus der Anmeldung.")
        return data

    description: Pflichttext = Field(min_length=1)
    severity: str = Field(max_length=30)
    action: str = Field(max_length=40)
    inspection_item_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    roof_component_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    resubmission_date: date | None = None


class FindingFollowupUpdate(BaseModel):
    """Seit 1.8.70 ohne closed_by_employee_id: "geschlossen von" setzt der Server aus der Anmeldung -- wer es mitschickt,
    bekommt 422, auch als Admin."""

    @model_validator(mode="before")
    @classmethod
    def _geschlossen_von_setzt_der_server(cls, data):
        if isinstance(data, dict) and "closed_by_employee_id" in data:
            raise ValueError("„Geschlossen von“ setzt der Server aus der Anmeldung.")
        return data

    status: str | None = Field(default=None, max_length=30)
    action: str | None = Field(default=None, max_length=40)
    resubmission_date: date | None = None


class ServiceReportPhotoOut(BaseModel):
    id: int
    service_report_id: int
    inspection_item_id: int | None = None
    finding_id: int | None = None
    kind: str
    original_filename: str | None = None
    caption: str | None = None
    sort_order: int
    created_at: datetime
    created_by_employee_id: int | None = None
    client_uuid: str | None = None


# --- Version 1.2.23: Materialerfassung am Einsatzbericht ---
class ServiceReportMaterialOut(BaseModel):
    id: int
    service_report_id: int
    material_id: int | None = None
    description: str
    quantity: Decimal
    unit: str | None = None
    roof_area_id: int | None = None
    inspection_item_id: int | None = None
    finding_id: int | None = None
    notes: str | None = None
    sort_order: int
    created_at: datetime
    updated_at: datetime
    created_by_employee_id: int | None = None
    client_uuid: str | None = None


class ServiceReportMaterialCreate(BaseModel):
    material_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    description: str | None = Field(default=None, max_length=255)
    quantity: Decimal = Field(ge=Decimal("0.001"), le=ZAHL_12)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    unit: str | None = Field(default=None, max_length=20)
    roof_area_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    inspection_item_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    finding_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = Field(default=None, max_length=255)
    created_by_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    client_uuid: str | None = Field(default=None, max_length=36)


class ServiceReportMaterialUpdate(BaseModel):
    material_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    description: str | None = Field(default=None, max_length=255)
    quantity: Decimal | None = Field(default=None, ge=Decimal("0.001"), le=ZAHL_12)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    unit: str | None = Field(default=None, max_length=20)
    roof_area_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    inspection_item_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    finding_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = Field(default=None, max_length=255)


# --- Version 1.4.5: Eingesetzte Betriebsmittel am Einsatzbericht (Betriebsmittelverwaltung Stufe 3) ---
class ServiceReportAssetOut(BaseModel):
    id: int
    service_report_id: int
    asset_id: int
    asset_name_snapshot: str
    notes: str | None = None
    sort_order: int
    created_at: datetime
    updated_at: datetime
    created_by_employee_id: int | None = None
    client_uuid: str | None = None


class ServiceReportAssetCreate(BaseModel):
    asset_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = None
    created_by_employee_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    client_uuid: str | None = Field(default=None, max_length=36)


class ServiceReportAssetUpdate(BaseModel):
    notes: str | None = None


# --- Version 1.4.0: Betriebsmittelverwaltung (Modul "betriebsmittel") ---

class OperationalAssetInspectionOut(BaseModel):
    id: int
    asset_id: int
    inspection_type: str
    interval_months: int | None = None
    last_inspection_date: date | None = None
    next_due_date: date | None = None
    inspector: str | None = None
    document_filename: str | None = None
    document_original_name: str | None = None
    notes: str | None = None
    is_due: bool
    is_overdue: bool


class OperationalAssetInspectionCreate(BaseModel):
    inspection_type: Pflichttext = Field(min_length=1, max_length=80)
    interval_months: int | None = Field(default=None, ge=1, le=INT4_MAX)
    last_inspection_date: date | None = None
    # Wird seit 1.4.2 ignoriert, sobald interval_months gesetzt ist -- der Server berechnet
    # next_due_date dann automatisch (siehe app/operational_assets.py::_compute_next_due_date()).
    # Bleibt im Schema, weil eine Prüffrist OHNE Intervall (einmalige Prüfung) weiterhin manuell
    # bleibt und dieses Feld dafür braucht.
    next_due_date: date | None = None
    inspector: str | None = Field(default=None, max_length=160)
    notes: str | None = None


class OperationalAssetInspectionUpdate(OperationalAssetInspectionCreate):
    pass


class OperationalAssetDocumentOut(BaseModel):
    """Dokumentenablage je Betriebsmittel (seit 1.4.2, Punkt 4) -- ausschließlich Teil von
    OperationalAssetOut, NIE von OperationalAssetFieldOut (siehe dort)."""
    id: int
    asset_id: int
    document_type: str
    original_filename: str
    notes: str | None = None
    uploaded_at: datetime


class OperationalAssetOut(BaseModel):
    id: int
    resource_id: int | None = None
    asset_number: str | None = None
    name: str
    asset_type: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    identifier: str | None = None
    resource_number: str | None = None
    notes: str | None = None
    article_number: str | None = None
    product_url: str | None = None
    usage_notes: str | None = None
    acquisition_date: date | None = None
    acquisition_cost: Decimal | None = None
    # Seit "Betriebsmittel-Kosten fest als Kostenposten" keine eigene Spalte mehr -- LIVE aus
    # dem verknüpften quick-entry-RecurringCost gelesen (app/operational_assets.py::
    # asset_to_dict()). recurring_cost_id verweist auf diesen Posten (nur wenn vorhanden),
    # damit Finanzen/Admin direkt in die Betriebskosten-Übersicht springen können.
    recurring_cost_per_month: Decimal | None = None
    recurring_cost_id: int | None = None
    cost_notes: str | None = None
    active: bool
    selectable_in_reports: bool
    # seit 1.9.296: auf der Plantafel einplanbar (mit Plantafel-Gerät), dessen Kurzname und Postfach (nur lesen)
    einplanbar: bool = False
    kurzname: str | None = None
    outlook_mailbox: str | None = None
    is_due: bool
    is_overdue: bool
    next_due_date: date | None = None
    inspections: list[OperationalAssetInspectionOut] = Field(default_factory=list)
    documents: list[OperationalAssetDocumentOut] = Field(default_factory=list)


class OperationalAssetFieldOut(BaseModel):
    """Rechtekonzept, Betriebsmittelverwaltung Stufe 2 (siehe CLAUDE.md): feldsicheres
    Gegenstück zu OperationalAssetOut für GET /api/operational-assets/{asset_id}, wenn ein
    Monteur (`field`) aufruft -- ausschließlich Bezeichnung/Art/Hersteller/Modell/
    Bedienungshinweise. Bewusst OHNE resource_id/asset_number/identifier/resource_number
    (Inventardaten), notes/cost_notes/acquisition_*/recurring_cost_per_month (Beschaffung/
    Kosten), article_number/product_url (Beschaffung), inspections (Prüffristen, Büro-Vorgang)
    UND documents (seit 1.4.2, Punkt 4 -- Anschaffungsrechnung/Leasingvertrag sind ausnahmslos
    Büro/Admin-only, auch über den QR-Code nie sichtbar) -- ein Monteur, der eine
    Betriebsmittelseite über den QR-Code oder direkt über die volle Büro-URL öffnet, bekommt
    serverseitig nie mehr als diese fünf Felder, unabhängig vom Weg dorthin (siehe
    get_operational_asset())."""
    id: int
    name: str
    asset_type: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    usage_notes: str | None = None


class OperationalAssetListOut(BaseModel):
    id: int
    resource_id: int | None = None
    asset_number: str | None = None
    name: str
    asset_type: str | None = None
    active: bool
    selectable_in_reports: bool
    is_due: bool
    is_overdue: bool
    next_due_date: date | None = None


class GeraetRessourceTeil(PartialUpdate):
    """Seit 1.9.296 (Geräte-Runde, Punkt 1): die Felder nur des Plantafel-Geräts (der Ressource) im Speicherweg des Betriebsmittels -- der Kurzname
    (leer = die Bezeichnung). Das Postfach pflegt weiter nur der Admin in den Einstellungen."""
    kurzname: str | None = Field(default=None, max_length=30)


class OperationalAssetCreate(BaseModel):
    resource_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    # seit 1.9.296: einplanbar=True legt (ohne resource_id) zum Gerät das Plantafel-Gerät an -- eine Transaktion (app/operational_assets.py::geraet_speichern())
    einplanbar: bool | None = None
    ressource: GeraetRessourceTeil | None = None
    asset_number: str | None = Field(default=None, max_length=50)
    name: str | None = Field(default=None, max_length=255)
    asset_type: str | None = Field(default=None, max_length=50)
    manufacturer: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=120)
    identifier: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    article_number: str | None = Field(default=None, max_length=100)
    product_url: str | None = Field(default=None, max_length=500)
    usage_notes: str | None = None
    acquisition_date: date | None = None
    acquisition_cost: Decimal | None = Field(default=None, ge=0, decimal_places=2, le=NUMERIC_12_2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    cost_notes: str | None = None
    active: bool = True
    selectable_in_reports: bool = False

    @field_validator("product_url")
    @classmethod
    def _validate_product_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        return _require_http_url(value)

    @model_validator(mode="after")
    def _name_required_when_unlinked(self):
        if self.resource_id is None and not (self.name and self.name.strip()):
            raise ValueError("Bezeichnung ist erforderlich, wenn kein vorhandenes Plantafel-Gerät verknüpft wird.")
        return self


class OperationalAssetUpdate(PartialUpdate):
    """Seit 1.9.296 (Geräte-Runde, Punkt 1) ein Teil-Update (Regel 22): nur die gesendeten Felder -- bis 1.9.295 das volle Formular (ein Altfall in
    BEKANNT). einplanbar setzt oder entfernt den Haken „Auf der Plantafel einplanbar“ (die Identität wandert mit), resource_id verknüpft ein freies
    vorhandenes Plantafel-Gerät, ressource ändert dessen Felder (Kurzname), trotzdem_entfernen bestätigt das Entfernen trotz künftiger Einsätze."""
    NOT_NULL = frozenset({"active", "selectable_in_reports", "einplanbar", "trotzdem_entfernen"})
    resource_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    einplanbar: bool | None = None
    ressource: GeraetRessourceTeil | None = None
    trotzdem_entfernen: bool | None = None
    asset_number: str | None = Field(default=None, max_length=50)
    name: str | None = Field(default=None, max_length=255)
    asset_type: str | None = Field(default=None, max_length=50)
    manufacturer: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=120)
    identifier: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    article_number: str | None = Field(default=None, max_length=100)
    product_url: str | None = Field(default=None, max_length=500)
    usage_notes: str | None = None
    acquisition_date: date | None = None
    acquisition_cost: Decimal | None = Field(default=None, ge=0, decimal_places=2, le=NUMERIC_12_2)  # wie im Browser (tests/test_v424_zahlgrenzen.py)
    cost_notes: str | None = None
    active: bool | None = None
    selectable_in_reports: bool | None = None

    @field_validator("product_url")
    @classmethod
    def _validate_product_url(cls, value: str | None) -> str | None:
        return OperationalAssetCreate._validate_product_url(value)


class OperationalAssetRecurringCostUpdate(BaseModel):
    """Payload für PUT /api/operational-assets/{asset_id}/recurring-cost (seit "Betriebsmittel-
    Kosten fest als Kostenposten") -- ein eigener, require_min_role(ROLE_OFFICE_FINANZEN)-gateter
    Endpunkt, GETRENNT vom allgemeinen OperationalAssetUpdate: ein Betriebsmittel bleibt für
    buero_auftrag editierbar, die laufende Rate erzeugt aber einen echten RecurringCost, und
    Betriebskosten sind seit Etappe 2 des Rechtekonzepts ausschließlich Finanzen/Admin
    vorbehalten. net_amount None oder 0 entfernt den verknüpften Posten (siehe
    app/operational_assets.py::sync_asset_recurring_cost()); force_remove bestätigt das
    Entfernen ausdrücklich, wenn der Posten bereits Dokumente/einen Vertragspartner trägt (409
    ohne diese Bestätigung)."""
    net_amount: Decimal | None = Field(default=None, ge=0, decimal_places=2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    force_remove: bool = False


class OperationalAssetSettingsOut(BaseModel):
    reminder_lead_days: int


class OperationalAssetSettingsUpdate(BaseModel):
    reminder_lead_days: int = Field(ge=0, le=INT4_MAX)


# --- Version 1.5.0: Betriebskosten-Übersicht, Schicht 1 ---
class RecurringCostDocumentOut(BaseModel):
    id: int
    recurring_cost_id: int
    document_type: str
    original_filename: str
    notes: str | None = None
    uploaded_at: datetime


class RecurringCostOut(BaseModel):
    id: int
    label: str
    category: str | None = None
    # Kalkulatorische Einordnung für den Verrechnungssatz-Kreislauf (Schicht 3, seit 1.5.1) --
    # siehe app/recurring_costs.py::OVERHEAD_CLASSIFICATIONS.
    overhead_classification: str = "keine"
    net_amount: Decimal
    tax_rate_pct: Decimal = Decimal("19.00")
    # Reine Anzeige-Ableitung (siehe app/recurring_costs.py::gross_amount()) -- nie gespeichert,
    # nie Rechenbasis für annual_amount.
    gross_amount: Decimal = Decimal("0")
    billing_interval: str
    annual_amount: Decimal
    vendor: str | None = None
    contract_end_date: date | None = None
    notice_period_months: int | None = None
    cancellation_deadline: date | None = None
    is_cancellation_due: bool
    is_cancellation_overdue: bool
    asset_id: int | None = None
    asset_name: str | None = None  # seit 1.9.16: Name des Betriebsmittels für die Auswahl, auch bei abgeschaltetem Modul
    # Seit "Betriebsmittel-Kosten fest als Kostenposten": true, wenn dieser Posten vom
    # "Laufende Kosten je Monat"-Feld des Betriebsmittel-Formulars selbst verwaltet wird (siehe
    # app/operational_assets.py::sync_asset_recurring_cost()) -- löst asset_quick_cost_hint ab.
    is_asset_quick_entry: bool = False
    active: bool
    notes: str | None = None
    documents: list[RecurringCostDocumentOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class RecurringCostCreate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=255)
    category: str | None = Field(default=None, max_length=80)
    overhead_classification: str = Field(default="keine", pattern="^(keine|fix|auslastungsabhaengig)$", max_length=20)
    net_amount: Decimal = Field(ge=0, decimal_places=2, le=NUMERIC_12_2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    tax_rate_pct: Decimal = Field(default=Decimal("19.00"), ge=-NUMERIC_5_2, le=NUMERIC_5_2)
    billing_interval: str = Field(pattern="^(monatlich|vierteljaehrlich|halbjaehrlich|jaehrlich|einmalig)$", max_length=20)

    @field_validator("tax_rate_pct")
    @classmethod
    def validate_tax_rate(cls, v):
        # Feste Werte statt Pattern (Decimal, kein String) -- siehe
        # app/recurring_costs.py::TAX_RATES für die Begründung (nur diese drei Sätze real
        # relevant für diese Art Kosten).
        if v not in (Decimal("19.00"), Decimal("7.00"), Decimal("0.00")):
            raise ValueError("Steuersatz muss 19, 7 oder 0 Prozent sein.")
        return v
    vendor: str | None = Field(default=None, max_length=255)
    contract_end_date: date | None = None
    notice_period_months: int | None = Field(default=None, ge=1, le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    asset_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    active: bool = True
    notes: str | None = None


class RecurringCostUpdate(PartialUpdate):
    """Seit 1.8.96 Teil-Update (Regel 22): "aktivieren/deaktivieren" in der Liste schickt nur active -- vorher ging der ganze
    Kostenposten mit dem beim Laden gemerkten Stand mit. Jahresbetrag aus gespeichertem Stand + gesendeten Werten
    (app/recurring_costs.py::update_cost(), unter der Sperre der Zeile)."""
    NOT_NULL = frozenset({"label", "overhead_classification", "net_amount", "tax_rate_pct", "billing_interval", "active"})
    label: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, max_length=80)
    overhead_classification: str | None = Field(default=None, pattern="^(keine|fix|auslastungsabhaengig)$", max_length=20)
    net_amount: Decimal | None = Field(default=None, ge=0, decimal_places=2, le=NUMERIC_12_2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    tax_rate_pct: Decimal | None = Field(default=None, ge=-NUMERIC_5_2, le=NUMERIC_5_2)
    billing_interval: str | None = Field(default=None, pattern="^(monatlich|vierteljaehrlich|halbjaehrlich|jaehrlich|einmalig)$", max_length=20)
    vendor: str | None = Field(default=None, max_length=255)
    contract_end_date: date | None = None
    notice_period_months: int | None = Field(default=None, ge=1, le=24)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    asset_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    active: bool | None = None
    notes: str | None = None

    @field_validator("tax_rate_pct")
    @classmethod
    def validate_tax_rate(cls, v):
        if v is not None and v not in (Decimal("19.00"), Decimal("7.00"), Decimal("0.00")):
            raise ValueError("Steuersatz muss 19, 7 oder 0 Prozent sein.")
        return v


class RecurringCostSettingsOut(BaseModel):
    reminder_lead_days: int


class RecurringCostSettingsUpdate(BaseModel):
    reminder_lead_days: int = Field(ge=0, le=INT4_MAX)


class RecurringCostOverviewOut(BaseModel):
    monthly_total: Decimal
    annual_total: Decimal
    # Drei getrennte Summen nach kalkulatorischer Einordnung (Schicht 3, seit 1.5.1) --
    # annual_total bleibt die unveränderte Summe ALLER Posten, siehe
    # app/recurring_costs.py::overview_summary().
    annual_fixed_from_costs: Decimal = Decimal("0")
    annual_usage_dependent_from_costs: Decimal = Decimal("0")
    annual_none_from_costs: Decimal = Decimal("0")
    cost_count: int
    cancellations_due: list[RecurringCostOut] = Field(default_factory=list)
    cancellations_overdue: list[RecurringCostOut] = Field(default_factory=list)


class AccountCreate(BaseModel):
    account_number: Pflichttext = Field(min_length=1, max_length=20)
    label: Pflichttext = Field(min_length=1, max_length=255)
    # Nur ein Vorschlag beim Wählen (siehe Account-Klassendocstring, app/models.py) -- nie
    # serverseitig auf tax_rate_pct einer Rechnung/Position übertragen.
    default_tax_rate_pct: Decimal | None = Field(default=None, ge=-NUMERIC_5_2, le=NUMERIC_5_2)
    active: bool = True

    @field_validator("default_tax_rate_pct")
    @classmethod
    def validate_default_tax_rate(cls, v):
        if v is not None and v not in (Decimal("19.00"), Decimal("7.00"), Decimal("0.00")):
            raise ValueError("Steuersatz muss 19, 7 oder 0 Prozent sein.")
        return v


class AccountUpdate(AccountCreate):
    pass


class AccountOut(_felder_ohne_pruefung(AccountCreate, "_AccountFelder")):
    """Seit 1.9.273 (Nachrunde R5b, Punkt 2): nicht mehr von AccountCreate abgeleitet -- bis 1.9.272 prüfte die Antwort den Steuersatz wie das Formular
    (validate_default_tax_rate: 19, 7 oder 0); ein anderer gespeicherter Satz brachte den Kontenstamm auf 500. Geprüft wird nur beim Speichern."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    updated_at: datetime


class IncomingInvoiceItemIn(BaseModel):
    description: Pflichttext = Field(min_length=1, max_length=255)
    net_amount: Decimal = Field(ge=0, decimal_places=2, le=NUMERIC_12_2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    tax_rate_pct: Decimal = Field(default=Decimal("19.00"), ge=-NUMERIC_5_2, le=NUMERIC_5_2)
    # Vorkontierung (Buchhaltung Stufe 2) -- Verweis auf den Kontenstamm, siehe
    # IncomingInvoice.account_id-Dokumentation (app/models.py).
    account_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)

    @field_validator("tax_rate_pct")
    @classmethod
    def validate_tax_rate(cls, v):
        # Feste Werte statt Pattern (Decimal, kein String) -- siehe
        # app/incoming_invoices.py::TAX_RATES.
        if v not in (Decimal("19.00"), Decimal("7.00"), Decimal("0.00")):
            raise ValueError("Steuersatz muss 19, 7 oder 0 Prozent sein.")
        return v


class IncomingInvoiceItemOut(_felder_ohne_pruefung(IncomingInvoiceItemIn, "_IncomingInvoiceItemFelder")):
    """Seit 1.9.273 (Nachrunde R5b, Punkt 2): nicht mehr von IncomingInvoiceItemIn abgeleitet -- bis 1.9.272 prüfte die Antwort den Steuersatz wie das
    Formular (validate_tax_rate: 19, 7 oder 0); eine Position mit einem anderen Satz (etwa 16 % aus dem zweiten Halbjahr 2020) brachte Liste und Rechnung auf
    500. Geprüft wird nur beim Speichern."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    account_number: str | None = None
    account_label: str | None = None
    # Reine Anzeige-Ableitung (siehe app/incoming_invoices.py::gross_amount()) -- nie
    # gespeichert.
    gross_amount: Decimal = Decimal("0")


class IncomingInvoiceCreate(BaseModel):
    supplier_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    supplier_invoice_number: str | None = Field(default=None, max_length=80)
    invoice_date: date
    net_amount: Decimal = Field(ge=0, decimal_places=2, le=NUMERIC_12_2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    tax_rate_pct: Decimal = Field(default=Decimal("19.00"), ge=-NUMERIC_5_2, le=NUMERIC_5_2)
    due_date: date | None = None
    skonto_percent: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    skonto_deadline: date | None = None
    payment_status: str = Field(default="offen", pattern="^(offen|bezahlt)$", max_length=20)
    payment_date: date | None = None
    # Zuordnung: höchstens EINE der drei darf gesetzt sein -- geprüft in
    # app/incoming_invoices.py::_validate_single_assignment(), bewusst kein CheckConstraint
    # (Muster ServiceReportPhoto).
    project_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    asset_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    recurring_cost_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    # Vorkontierung (Buchhaltung Stufe 2) -- nur relevant, wenn KEINE Positionen existieren.
    account_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = None
    # Positionen sind eine OPTIONALE Aufschlüsselung des Gesamtbetrags -- siehe
    # IncomingInvoice-Klassendocstring (app/models.py).
    items: list[IncomingInvoiceItemIn] = Field(default_factory=list)

    @field_validator("tax_rate_pct")
    @classmethod
    def validate_tax_rate(cls, v):
        if v not in (Decimal("19.00"), Decimal("7.00"), Decimal("0.00")):
            raise ValueError("Steuersatz muss 19, 7 oder 0 Prozent sein.")
        return v


class IncomingInvoiceUpdate(PartialUpdate):
    """Seit 1.8.96 Teil-Update (Regel 22): "als bezahlt markieren" schickt nur Status und Zahlungsdatum -- vorher ging die ganze
    Eingangsrechnung samt Positionen mit dem beim Laden gemerkten Stand mit. Fehlt items, bleiben die Positionen. Die Prüfungen
    (eine Zuordnung, Summe der Positionen, …) laufen auf gespeichertem Stand + gesendeten Werten
    (app/incoming_invoices.py::update_invoice(), unter der Sperre der Zeile)."""
    NOT_NULL = frozenset({"supplier_id", "invoice_date", "net_amount", "tax_rate_pct", "payment_status", "items"})
    supplier_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    supplier_invoice_number: str | None = Field(default=None, max_length=80)
    invoice_date: date | None = None
    net_amount: Decimal | None = Field(default=None, ge=0, decimal_places=2, le=NUMERIC_12_2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    tax_rate_pct: Decimal | None = Field(default=None, ge=-NUMERIC_5_2, le=NUMERIC_5_2)
    due_date: date | None = None
    skonto_percent: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)  # seit 1.8.119 wie im Browser (tests/test_v424_zahlgrenzen.py)
    skonto_deadline: date | None = None
    payment_status: str | None = Field(default=None, pattern="^(offen|bezahlt)$", max_length=20)
    payment_date: date | None = None
    project_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    asset_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    recurring_cost_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    account_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    notes: str | None = None
    items: list[IncomingInvoiceItemIn] | None = None

    @field_validator("tax_rate_pct")
    @classmethod
    def validate_tax_rate(cls, v):
        if v is not None and v not in (Decimal("19.00"), Decimal("7.00"), Decimal("0.00")):
            raise ValueError("Steuersatz muss 19, 7 oder 0 Prozent sein.")
        return v


class IncomingInvoiceOut(BaseModel):
    id: int
    supplier_id: int
    supplier_name: str | None = None
    supplier_invoice_number: str | None = None
    invoice_date: date
    net_amount: Decimal
    tax_rate_pct: Decimal
    gross_amount: Decimal = Decimal("0")
    due_date: date | None = None
    skonto_percent: Decimal | None = None
    skonto_deadline: date | None = None
    is_skonto_due: bool = False
    is_skonto_overdue: bool = False
    payment_status: str
    is_overdue: bool = False
    # "ueberfaellig" existiert ausschließlich hier -- payment_status selbst trägt nie diesen
    # Wert, siehe app/incoming_invoices.py::is_overdue().
    display_status: str
    payment_date: date | None = None
    has_document: bool = False
    document_original_name: str | None = None
    project_id: int | None = None
    project_name: str | None = None
    asset_id: int | None = None
    asset_name: str | None = None
    recurring_cost_id: int | None = None
    recurring_cost_label: str | None = None
    account_id: int | None = None
    account_number: str | None = None
    account_label: str | None = None
    # Sichtbar in der Liste, ob die Rechnung bereits vollständig kontiert ist -- siehe
    # app/incoming_invoices.py::is_invoice_accounted().
    is_accounted: bool = False
    notes: str | None = None
    items: list[IncomingInvoiceItemOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class IncomingInvoiceSettingsOut(BaseModel):
    skonto_reminder_lead_days: int


class IncomingInvoiceSettingsUpdate(BaseModel):
    skonto_reminder_lead_days: int = Field(ge=0, le=INT4_MAX)


class IncomingInvoiceOpenLiabilitiesOut(BaseModel):
    open_gross_total: Decimal
    open_count: int
    overdue_count: int
    skonto_due: list[IncomingInvoiceOut] = Field(default_factory=list)


class ProductiveHoursSettingsUpdate(BaseModel):
    weekly_hours: Decimal = Field(gt=0, le=80)
    daily_hours: Decimal = Field(gt=0, le=24)
    vacation_days: Decimal = Field(ge=0, le=366)
    public_holidays: Decimal = Field(ge=0, le=366)
    average_sick_days: Decimal = Field(ge=0, le=366)
    weather_loss_days: Decimal = Field(ge=0, le=366)
    unproductive_time_pct: Decimal = Field(ge=0, le=100)


class WeatherDaysActualOut(BaseModel):
    """Ist-Wert Schlechtwetter (siehe app/productive_hours.py::weather_days_actual()) -- reine
    Orientierung neben weather_loss_days, nie automatisch übernommen. Keine Anonymitäts-
    Untergrenze (anders als SickDaysActualOut unten): Schlechtwetter ist keine Personalinformation."""
    employee_count: int
    window_months: int = 12
    data_basis_months: int
    total_hours: Decimal | None = None
    daily_hours_used: Decimal
    average_days: Decimal | None = None


class SickDaysActualOut(BaseModel):
    """Ist-Wert Krankheit (siehe app/productive_hours.py::sick_days_actual()) -- reine
    Orientierung neben average_sick_days, nie automatisch übernommen. suppressed=true unter
    MIN_EMPLOYEES_FOR_SICK_DAYS_AVERAGE (5): weder average_days noch total_days werden dann
    ausgeliefert (total_days allein ließe den Durchschnitt trivial zurückrechnen) -- nur
    employee_count (Organisationsgröße, keine Gesundheitsinformation) bleibt sichtbar."""
    employee_count: int
    window_months: int = 12
    data_basis_months: int
    total_days: int | None = None
    average_days: Decimal | None = None
    suppressed: bool = False


class ProductiveHoursCalculationOut(BaseModel):
    weekly_hours: Decimal
    daily_hours: Decimal
    vacation_days: Decimal
    public_holidays: Decimal
    average_sick_days: Decimal
    weather_loss_days: Decimal
    unproductive_time_pct: Decimal
    weeks_per_year: Decimal
    annual_gross_hours: Decimal
    vacation_hours: Decimal
    holiday_hours: Decimal
    sick_hours: Decimal
    weather_hours: Decimal
    hours_after_absences: Decimal
    unproductive_hours: Decimal
    productive_hours: Decimal
    productive_time_pct_result: Decimal
    current_productive_time_pct: Decimal
    # Ist-Werte als Orientierung (siehe app/productive_hours.py-Moduldocstring) -- errechnet,
    # aber übersteuerbar (Feiertage) bzw. reine Vergleichswerte, die nie in die Rechnung
    # einfließen (Schlechtwetter/Krankheit).
    public_holidays_suggested: Decimal
    weather_days_actual: WeatherDaysActualOut
    sick_days_actual: SickDaysActualOut


# Einspeisung des Betriebskosten-Vorschlags in die Gemeinkosten-Felder (Schicht 3, Fortsetzung,
# seit 1.5.2) -- siehe app/labor_rate.py::recurring_cost_overhead_proposal().
class OverheadProposalStateOut(BaseModel):
    fixed_mode: str
    fixed_value: Decimal
    fixed_overhead_annual: Decimal
    variable_mode: str
    variable_value: Decimal
    manual_variable_overhead_annual: Decimal
    variable_employee_costs: Decimal
    variable_overhead_annual: Decimal
    suggested_labor_rate: Decimal | None = None
    can_calculate: bool = True


class RecurringCostOverheadProposalItemOut(BaseModel):
    id: int
    label: str
    annual_amount: Decimal


class RecurringCostOverheadProposalOut(BaseModel):
    current: OverheadProposalStateOut
    proposed: OverheadProposalStateOut
    annual_fixed_from_costs: Decimal
    annual_usage_dependent_from_costs: Decimal
    fixed_costs: list[RecurringCostOverheadProposalItemOut] = Field(default_factory=list)
    usage_dependent_costs: list[RecurringCostOverheadProposalItemOut] = Field(default_factory=list)


# Kalender-Modul (Modul "kalender", seit 1.7.0) -- siehe app/calendar_events.py und CLAUDE.md
# "Kalender" für die vollständige Herleitung (bewusst getrennt von der Plantafel).


class CalendarEventCreate(BaseModel):
    title: Pflichttext = Field(min_length=1, max_length=255)
    start_at: datetime
    end_at: datetime
    all_day: bool = False
    location: str | None = Field(default=None, max_length=255)
    notes: str | None = None
    # None beim Anlegen bedeutet "der eigene Account" -- der Router füllt das über den
    # angemeldeten Benutzer, siehe app/routers/calendar_events.py::post_calendar_event().
    owner_user_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    resource_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)  # seit 1.9.161: der Termin gehört einem Gerät (Kran-Kalender) statt einem Konto
    # app/calendar_events.py::_validate_single_assignment() -- höchstens eines der beiden.
    project_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    quote_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    is_private: bool = False


class CalendarEventUpdate(BaseModel):
    """Alle Felder optional -- echtes Teil-Update (exclude_unset auf Router-Seite), ein nicht mitgeschicktes Feld bleibt unverändert."""
    title: PflichttextWennDa = Field(default=None, min_length=1, max_length=255)
    start_at: datetime | None = None
    end_at: datetime | None = None
    all_day: bool | None = None
    location: str | None = Field(default=None, max_length=255)
    notes: str | None = None
    owner_user_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    resource_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    project_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    quote_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    is_private: bool | None = None


class CalendarEventOut(BaseModel):
    """Volles Schema -- eigener Termin, oder ein fremder, nicht als privat gekennzeichneter
    Termin. Siehe CalendarEventBusyOut für die serverseitig reduzierte Gegenvariante."""
    id: int
    title: str
    start_at: datetime
    end_at: datetime
    all_day: bool
    location: str | None = None
    notes: str | None = None
    owner_user_id: int | None = None
    owner_name: str | None = None
    resource_id: int | None = None
    resource_name: str | None = None
    project_id: int | None = None
    project_name: str | None = None
    quote_id: int | None = None
    quote_number: str | None = None
    is_private: bool
    outlook_event_id: str | None = None
    external_source: str
    created_at: datetime
    updated_at: datetime


class CalendarEventBusyOut(BaseModel):
    """Reduziertes Schema für einen fremden, als privat gekennzeichneten Termin -- title ist
    immer der feste Platzhalter "Belegt" (app/calendar_events.py::BUSY_PLACEHOLDER_TITLE), kein
    location/notes/project_id/quote_id in der Antwort (strukturell fehlend, nicht nur leer)."""
    id: int
    start_at: datetime
    end_at: datetime
    all_day: bool
    owner_user_id: int | None = None
    owner_name: str | None = None
    resource_id: int | None = None
    resource_name: str | None = None
    is_private: bool = True
    title: str = "Belegt"


class CalendarOwnerOut(BaseModel):
    id: int
    display_name: str


# --- Checklisten-Baukasten (seit 1.8.0, siehe docs/archiv/modul-checklisten.md) --------------

class ChecklistTemplateCreate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=160)
    description: str | None = None
    contexts: list[str] = []
    field_readable: bool = False
    purpose: str | None = Field(default=None, max_length=40)  # seit 1.8.16; None = "allgemein" bzw. unverändert


class ChecklistTemplateUpdate(ChecklistTemplateCreate):
    pass


class ChecklistTemplateCopy(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=160)


class ChecklistTemplateFieldWrite(BaseModel):
    """Anlegen UND Ändern eines Felds -- alles optional, der Router reicht nur die tatsächlich
    gesendeten Schlüssel weiter (exclude_unset-Muster, siehe update_inspection_item())."""
    field_key: str | None = Field(default=None, max_length=80)
    sort_order: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    group_name: str | None = Field(default=None, max_length=120)
    field_type: str | None = Field(default=None, max_length=30)
    label: str | None = Field(default=None, max_length=500)
    help_text: str | None = None
    required: bool | None = None
    allow_na: bool | None = None
    multiline: bool | None = None
    multiple: bool | None = None
    unit: str | None = Field(default=None, max_length=20)
    min_value: Decimal | None = Field(default=None, ge=-ZAHL_12, le=ZAHL_12)
    max_value: Decimal | None = Field(default=None, ge=-ZAHL_12, le=ZAHL_12)
    decimals: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    min_count: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    max_count: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    prefill_now: bool | None = None
    signer_label: str | None = Field(default=None, max_length=80)
    signer_mode: str | None = Field(default=None, max_length=20)  # seit 1.8.57: frei|konto|auftraggeber|beteiligter


class ChecklistTemplateFieldReorder(BaseModel):
    field_ids: list[int]


class ChecklistTemplateOptionCreate(BaseModel):
    label: Pflichttext = Field(min_length=1, max_length=160)
    option_key: str | None = Field(default=None, max_length=80)


class ChecklistTemplateOptionUpdate(BaseModel):
    label: str | None = Field(default=None, max_length=160)
    sort_order: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)


class ChecklistTemplateRuleWrite(BaseModel):
    field_key: str | None = Field(default=None, max_length=80)
    operator: str | None = Field(default=None, max_length=20)
    operand: str | None = Field(default=None, max_length=160)
    task_title: str | None = Field(default=None, max_length=255)
    task_description: str | None = None
    task_priority: str | None = Field(default=None, max_length=30)
    due_in_days: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    assignee_mode: str | None = Field(default=None, max_length=30)
    min_visible_role: str | None = Field(default=None, max_length=30)
    sort_order: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    link_purpose: str | None = Field(default=None, max_length=40)  # seit 1.8.38


class ChecklistTemplateFieldOptionOut(BaseModel):
    id: int
    field_id: int
    option_key: str
    label: str
    sort_order: int


class ChecklistTemplateFieldOut(BaseModel):
    id: int
    version_id: int
    field_key: str
    sort_order: int
    group_name: str | None = None
    field_type: str
    label: str
    help_text: str | None = None
    required: bool
    allow_na: bool
    multiline: bool
    multiple: bool
    unit: str | None = None
    min_value: Decimal | None = None
    max_value: Decimal | None = None
    decimals: int | None = None
    min_count: int | None = None
    max_count: int | None = None
    prefill_now: bool
    signer_label: str | None = None
    signer_mode: str = "frei"  # seit 1.8.57
    signer_mode_label: str | None = None
    is_system: bool
    options: list[ChecklistTemplateFieldOptionOut] = []
    # Seit 1.8.38, aus der Vorgabe des Systemfelds (app/checklist_purposes.py): nur das Büro füllt
    # aus bzw. unterschreibt; Hinweis je option_key, der beim Wählen erscheint.
    office_only: bool = False
    option_hints: dict[str, str] = {}
    signer_mode_locked: bool = False  # seit 1.8.61: der Zweck gibt den Unterzeichner vor


class ChecklistTemplateRuleOut(BaseModel):
    id: int
    version_id: int
    field_key: str | None = None
    operator: str
    operand: str | None = None
    task_title: str
    task_description: str | None = None
    task_priority: str
    due_in_days: int | None = None
    assignee_mode: str
    min_visible_role: str
    sort_order: int
    link_purpose: str | None = None  # seit 1.8.38: Aufgabe verlinkt aufs Anlegen einer Checkliste dieses Zwecks


class ChecklistTemplateVersionOut(BaseModel):
    id: int
    template_id: int
    version_no: int
    status: str
    purpose: str = "allgemein"  # seit 1.8.16, beim Veröffentlichen eingefroren
    published_at: datetime | None = None
    created_at: datetime
    fields: list[ChecklistTemplateFieldOut] = []
    rules: list[ChecklistTemplateRuleOut] = []


class ChecklistTemplateVersionSummaryOut(BaseModel):
    id: int
    version_no: int
    status: str
    published_at: datetime | None = None
    field_count: int


class ChecklistTemplateOut(BaseModel):
    id: int
    label: str
    description: str | None = None
    purpose: str
    purpose_label: str = ""
    purpose_locked: bool = False  # seit der ersten Veröffentlichung festgelegt (1.8.16)
    system_field_problems: list[str] = []  # Entwurf gegen die Systemfelder des Zwecks (1.8.16)
    published_system_field_problems: list[str] = []  # ohne Entwurf: gültige Fassung gegen den Zweck (1.8.45)
    signer_fill_findings: list[dict] = []  # seit 1.8.59: Unterschrift des Monteurs unter Pflichtfeldern nur fürs Büro
    contexts: list[str]
    field_readable: bool
    sort_order: int
    archived: bool
    created_at: datetime
    updated_at: datetime
    published_version_no: int | None = None
    published_version_id: int | None = None
    draft_version_no: int | None = None
    draft_version_id: int | None = None
    versions: list[ChecklistTemplateVersionSummaryOut] = []
    editable_version: ChecklistTemplateVersionOut | None = None


class ChecklistPurposeSystemFieldOut(BaseModel):
    key: str
    field_type: str
    label: str
    section: str | None = None  # seit 1.8.38
    office_only: bool = False
    signer_mode: str | None = None  # seit 1.8.61: vom Zweck vorgegebener Unterzeichner


class ChecklistPurposeOut(BaseModel):
    """Zweck aus der Registry (app/checklist_purposes.py, seit 1.8.16) -- ohne Folgen. office_only seit 1.8.61."""
    key: str
    label: str
    contexts: list[str]
    office_only: bool = False
    system_fields: list[ChecklistPurposeSystemFieldOut] = []


class ChecklistCreate(BaseModel):
    template_id: int = Field(ge=INT4_MIN, le=INT4_MAX)
    context_type: str = Field(pattern="^(auftrag|objekt|betriebsmittel|betrieb)$", max_length=20)
    order_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    property_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    operational_asset_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    client_uuid: str | None = Field(default=None, max_length=36)


class ChecklistAnswerWrite(BaseModel):
    """value je Feldtyp: "ja"/"nein"/"entfaellt", Text, Zahl, option_key bzw. Liste von
    option_keys, "JJJJ-MM-TT", "HH:MM", "JJJJ-MM-TTTHH:MM", seit 1.8.61 bei "dachflaechen" eine Liste von
    Dachflächen-Kennungen; null/""/[] leert die Antwort."""
    value: str | int | float | list[str] | list[int] | None = None
    client_uuid: str | None = Field(default=None, max_length=36)
    client_recorded_at: datetime | None = None


class ChecklistStartableTemplateOut(BaseModel):
    id: int
    label: str
    description: str | None = None
    version_no: int
    purpose: str = "allgemein"
    purpose_label: str = ""


class ChecklistSummaryOut(BaseModel):
    """Für JEDE Rolle dasselbe Schema (Liste) -- enthält nie Antworten. Ein Monteur sieht fremde
    Checklisten nur so (Betreiberentscheidung B), die Antworten nur über den Einzelabruf und nur
    bei field_readable."""
    id: int
    template_id: int
    template_label: str
    context_type: str
    order_id: int | None = None
    property_id: int | None = None
    operational_asset_id: int | None = None
    context_label: str | None = None
    context_detail: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    created_by_employee_id: int | None = None
    created_by_name: str | None = None
    field_readable: bool
    purpose: str = "allgemein"  # Zweck der Fassung (seit 1.8.16)
    purpose_label: str = ""
    is_own: bool = False
    can_open: bool = True


class ChecklistRoofAreaValueOut(BaseModel):
    """Eine gewählte Dachfläche im Feld "dachflaechen" (seit 1.8.61): Kennung und Name beim Speichern."""
    id: int
    name: str


class ChecklistAnswerOut(BaseModel):
    value: str | Decimal | list[str] | list[ChecklistRoofAreaValueOut] | None = None
    recorded_at: datetime | None = None
    client_recorded_at: datetime | None = None


class ChecklistSealCheckOut(BaseModel):
    """Prüfung einer Unterschrift gegen den aktuellen Inhalt (seit 1.8.14, app/checklists.py::
    check_signature()): status unveraendert|abweichend|kopie_veraendert|ohne_pruefsumme."""
    status: str
    changed_fields: list[str] = []
    text: str


class ChecklistAttachmentOut(BaseModel):
    id: int
    field_id: int
    kind: str
    signer_name: str | None = None
    created_at: datetime
    created_at_local: str | None = None  # Europe/Berlin, "TT.MM.JJJJ HH:MM" (seit 1.8.13)
    content_sha256: str | None = None    # nur Unterschriften ab 1.8.13
    seal: ChecklistSealCheckOut | None = None  # nur gültige Unterschriften (seit 1.8.14)
    discards_with: list[int] = []  # Unterschriften, die beim Verwerfen dieser mitfallen (seit 1.8.15)
    bound_by_signature: bool = False  # Foto/Beleg gehört zu einer (auch verworfenen) Unterschrift, nie löschbar (seit 1.8.14)
    # Unterzeichner (seit 1.8.57): Art, Rolle eines Beteiligten, ob eine Vollmacht zur Abnahme eingefroren ist, Siegelformat
    signer_kind: str | None = None
    signer_kind_label: str | None = None
    signer_role: str | None = None
    signer_poa: bool = False
    signer_without_poa: bool = False
    seal_format: int | None = None
    signer_person: str | None = None  # seit 1.8.59: wer für den Auftraggeber laut Auftrag unterschreibt
    signer_function: str | None = None
    signer_poa_warning: bool = False  # ohne Vollmacht zur Abnahme -- als Warnung nur beim Zweck "abnahme"
    url: str
    content_type: str = "image/jpeg"  # seit 1.8.45: ein Beleg ist application/pdf oder ein Bild


class ChecklistDiscardedSignatureOut(ChecklistAttachmentOut):
    discarded_at: datetime
    discarded_at_local: str | None = None
    discarded_by_name: str | None = None
    discard_reason: str | None = None


class ChecklistOut(ChecklistSummaryOut):
    """can_sign: Unterschreiben und Abschließen (Entwurf, eigene bzw. Büro) -- auch nach der
    ersten Unterschrift. can_edit: dazu mindestens ein Feld noch offen; gesperrt sind genau die
    Felder in sealed_field_ids (seit 1.8.14 abschnittsweise: alles oberhalb der untersten gültigen
    Unterschrift). can_delete: Entwurf ohne jede, auch verworfene, Unterschrift (seit 1.8.14).
    can_discard_signatures: nur Büro, nur unterschriebener Entwurf (seit 1.8.13). completion_seal:
    Prüfung der Abschluss-Kopie, nur bei abgeschlossenen Checklisten (seit 1.8.15)."""
    template_version_id: int
    version_no: int
    fields: list[ChecklistTemplateFieldOut] = []
    answers: dict[str, ChecklistAnswerOut] = {}
    attachments: list[ChecklistAttachmentOut] = []
    discarded_signatures: list[ChecklistDiscardedSignatureOut] = []
    signed: bool = False
    sealed_field_ids: list[int] = []
    has_signatures: bool = False
    missing_before_signature: dict[str, list[str]] = {}  # seit 1.8.56: je Unterschriftsfeld (ID) die fehlenden Pflichtangaben oberhalb
    # seit 1.8.57: je Unterschriftsfeld mit Auftraggeber oder Beteiligtem, wer unterschreiben kann (Name, Rolle, Vollmacht ja/nein)
    signer_choices: dict[str, dict] = {}
    missing_required: list[str] = []
    completion_sha256: str | None = None
    completion_seal: ChecklistSealCheckOut | None = None
    can_edit: bool = False
    can_sign: bool = False
    can_delete: bool = False
    can_discard_signatures: bool = False
    can_fill_office_fields: bool = False  # seit 1.8.38: Felder mit office_only (nur Büro)
    # seit 1.8.41: als gegenstandslos abgeschlossen (Behinderungs-, Bedenkenanzeige; can_void nur Büro im Entwurf)
    voidable: bool = False
    can_void: bool = False
    voided_at: datetime | None = None
    voided_at_local: str | None = None
    voided_by_name: str | None = None
    void_reason: str | None = None


class ChecklistAssetReadinessOut(BaseModel):
    asset_id: int
    ready: bool | None = None
    checklist_id: int | None = None
    template_label: str | None = None
    completed_at: datetime | None = None
    created_by_name: str | None = None
    reported_ready: bool | None = None  # was die Checkliste selbst ergab (ready kann per "repariert" abweichen)
    released_at: datetime | None = None
    released_by_name: str | None = None
    release_note: str | None = None


class ChecklistAssetReleaseWrite(BaseModel):
    note: str | None = None  # Pflicht seit 1.8.13 -- geprüft in der Geschäftslogik (400 mit Text statt 422)


class ChecklistDiscardSignaturesWrite(BaseModel):
    reason: str | None = None  # Pflicht -- geprüft in der Geschäftslogik (400 mit Text statt 422)
    signature_id: int | None = None  # Pflicht seit 1.8.15: ab welcher Unterschrift verworfen wird (ebenso 400)


class ChecklistVoidWrite(BaseModel):
    """"Als gegenstandslos abschließen" (seit 1.8.41)."""
    reason: str | None = None  # Pflicht -- geprüft in der Geschäftslogik (400 mit Text statt 422)


class ChecklistRuleExecutionOut(BaseModel):
    id: int
    rule_id: int
    status: str
    status_label: str
    executed_at: datetime
    task_id: int | None = None
    task_title: str | None = None
    task_status: str | None = None
    rule_title: str
    priority: str


class ChecklistRulesRunOut(BaseModel):
    created: int = 0
    module_off: int = 0


class ChecklistFollowUpOut(BaseModel):
    """Folge des Abschlusses bzw. seit 1.8.38 einer Unterschrift (app/checklist_follow_ups.py) --
    nur fürs Büro. trigger_label: wann sie läuft; target_title: Titel der angelegten Aufgabe."""
    id: int
    follow_up_key: str
    label: str
    trigger_label: str = ""
    status: str
    status_label: str
    target_type: str | None = None
    target_id: int | None = None
    target_title: str | None = None
    target_url: str | None = None  # seit 1.8.63: Aufgabe oder Abnahme am Auftrag
    executed_at: datetime


class ChecklistFollowUpsRunOut(BaseModel):
    done: int = 0
    module_off: int = 0
    failed: int = 0



class EmailDispatchResolve(BaseModel):
    """Klärung eines hängengebliebenen Versands durch das Büro (seit 1.8.19,
    app/email_dispatch.py::resolve_stuck_dispatch()). Die Notiz ist Pflicht."""
    outcome: str = Field(pattern="^(gesendet|fehlgeschlagen)$")
    note: Pflichttext = Field(min_length=1, max_length=1000)


class NoticeLetterSend(BaseModel):
    """Brief an den Auftraggeber per E-Mail (seit 1.8.40, app/notice_letters.py): An ist immer der Auftraggeber
    und deshalb kein Feld -- eine mitgeschickte An-Adresse wird nicht beachtet. CC bis 1.8.68 frei, seit 1.8.69 genau die
    Personen unter "Kopie an:" im Brief -- ebenfalls kein Feld mehr, eine mitgeschickte CC-Adresse wird nicht beachtet.
    confirm_customer (seit 1.8.44): Kunde des Projekts und Kunde laut Auftrag fallen auseinander, das Büro hat es
    geprüft -- ohne diese Bestätigung 409."""
    dispatch_key: Pflichttext = Field(min_length=8, max_length=80)
    confirm_customer: bool = False


class ProtocolSend(BaseModel):
    """Abnahmeprotokoll an den Auftraggeber per E-Mail (seit 1.8.67, app/protocol_dispatch.py): An ist immer der Auftraggeber,
    CC seit 1.8.68 genau die in der Fassung eingefrorenen Empfänger -- beides kein Feld (eine mitgeschickte Adresse wird nicht
    beachtet); confirm_customer bei abweichendem Kunden."""
    dispatch_key: Pflichttext = Field(min_length=8, max_length=80)
    confirm_customer: bool = False


class NoticeLetterFreeze(BaseModel):
    """"Brief erstellen" (seit 1.8.44 mit Körper): confirm_customer wie beim Versand."""
    confirm_customer: bool = False


class NoticeReservationOut(BaseModel):
    letter_kind: str
    letter_label: str
    basis_group: str
    basis_label: str
    reservation_text: str | None = None
    reviewed_on: date | None = None
    reviewed_by: str | None = None
    reviewed: bool
    has_text: bool
    updated_at: datetime | None = None
    updated_by_name: str | None = None
    review_reset: bool = False  # nur in der Antwort auf PUT: Text geändert, Prüfangaben gelöscht


class NoticeReservationUpdate(BaseModel):
    """Alle drei Felder Pflicht (Regel 22: kein Vorgabewert, der einen gespeicherten Wert still ersetzt);
    null leert."""
    reservation_text: str | None = Field(max_length=20000)
    reviewed_on: date | None
    reviewed_by: str | None = Field(max_length=160)


class ChecklistEmailSend(BaseModel):
    """Checkliste per E-Mail (seit 1.8.20, app/checklist_email.py) -- wie die übrigen *EmailSend."""
    to_email: str | None = None  # None = aus dem Kunden des Auftrags/Objekts; mehrere mit Komma/Semikolon
    cc_email: str | None = None
    dispatch_key: Pflichttext = Field(min_length=8, max_length=80)


# --- Adressbuch und Beteiligte am Projekt (seit 1.8.37, Stufe 2b, Runde 2b-2) ---

class ContactCreate(BaseModel):
    """Person (Nachname Pflicht) oder Firma (Firmenname Pflicht) -- geprüft in app/contacts.py."""
    kind: Literal["person", "firma"] = "person"
    company_name: str | None = Field(default=None, max_length=255)
    first_name: str | None = Field(default=None, max_length=120)
    last_name: str | None = Field(default=None, max_length=255)
    function: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=80)
    mobile: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=255)
    street: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)


class ContactUpdate(PartialUpdate):
    NOT_NULL = frozenset({"kind"})
    kind: Literal["person", "firma"] | None = None
    company_name: str | None = Field(default=None, max_length=255)
    first_name: str | None = Field(default=None, max_length=120)
    last_name: str | None = Field(default=None, max_length=255)
    function: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=80)
    mobile: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=255)
    street: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)


class ContactOut(BaseModel):
    id: int
    kind: str
    kind_label: str
    display_name: str
    company_name: str | None
    first_name: str | None
    last_name: str | None
    function: str | None
    phone: str | None
    mobile: str | None
    email: str | None
    street: str | None
    postal_code: str | None
    city: str | None
    archived: bool
    archived_at: datetime | None
    project_count: int
    # Seit 1.8.39: Eintrag mit Verweis auf einen Kunden ("customer") oder Lieferanten ("supplier") -- Name,
    # Kontaktwege und Adresse oben kommen dann aus dem Stammsatz; source_archived: Lieferant inaktiv.
    source: str | None = None
    source_label: str | None = None
    source_id: int | None = None
    source_url: str | None = None
    source_archived: bool = False


class ContactProjectOut(BaseModel):
    participant_id: int
    project_id: int
    project_number: str
    project_name: str
    project_archived: bool
    role: str
    role_label: str


class ContactDetailOut(ContactOut):
    projects: list[ContactProjectOut]


class ParticipantRoleOut(BaseModel):
    key: str
    label: str


class PowerOfAttorneyOut(BaseModel):
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_at: datetime
    uploaded_by_name: str | None


class ProjectParticipantCreate(BaseModel):
    """Genau eine Herkunft: ein Kontakt des Adressbuchs oder (seit 1.8.39) ein Kunde bzw. Lieferant -- für
    diesen wird der Adressbuch-Eintrag mit Verweis angelegt oder der vorhandene wiederverwendet."""
    contact_id: int | None = Field(default=None, ge=INT4_MIN, le=INT4_MAX)
    customer_id: int | None = None
    supplier_id: int | None = None
    role: Pflichttext = Field(min_length=1, max_length=40)
    copy_on_notices: bool = False
    authorized_recipient: bool = False
    acceptance_authorized: bool = False  # seit 1.8.47: Vollmacht zur Abnahme

    @model_validator(mode="after")
    def _genau_eine_herkunft(self):
        if sum(x is not None for x in (self.contact_id, self.customer_id, self.supplier_id)) != 1:
            raise ValueError("Bitte genau einen Kontakt, Kunden oder Lieferanten wählen.")
        return self


class ProjectParticipantUpdate(PartialUpdate):
    """Teil-Update (Regel 22): die Projektmappe ändert Rolle und Häkchen einzeln."""
    NOT_NULL = frozenset({"role", "copy_on_notices", "authorized_recipient", "acceptance_authorized"})
    role: PflichttextWennDa = Field(default=None, min_length=1, max_length=40)
    copy_on_notices: bool | None = None
    authorized_recipient: bool | None = None
    acceptance_authorized: bool | None = None  # seit 1.8.47


class ParticipantCandidateOut(BaseModel):
    """Ein Treffer im Dialog "Beteiligten hinzufügen" (seit 1.8.39): contact_id, wenn es den Eintrag im
    Adressbuch schon gibt, sonst customer_id bzw. supplier_id. blocked: Grund, warum nicht wählbar."""
    contact_id: int | None
    customer_id: int | None
    supplier_id: int | None
    title: str
    subtitle: str | None
    source_archived: bool
    contact_archived: bool
    blocked: str | None


class ParticipantCandidateGroupOut(BaseModel):
    key: str
    label: str
    total: int
    hits: list[ParticipantCandidateOut]


class ParticipantCandidateSourceOut(BaseModel):
    key: str
    label: str


class ParticipantCandidatesOut(BaseModel):
    sources: list[ParticipantCandidateSourceOut]  # die durchsuchten Quellen -- je nach Rolle
    groups: list[ParticipantCandidateGroupOut]


class ProjectParticipantOut(BaseModel):
    id: int
    project_id: int
    contact_id: int
    role: str
    role_label: str
    copy_on_notices: bool
    authorized_recipient: bool
    acceptance_authorized: bool = False
    contact: ContactOut
    power_of_attorney: PowerOfAttorneyOut | None
    acceptance_power_of_attorney: PowerOfAttorneyOut | None = None  # seit 1.8.47
    created_at: datetime
