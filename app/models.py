from datetime import date, datetime, time as dt_time
from decimal import Decimal
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, LargeBinary, Numeric, String, Text, Time, UniqueConstraint, event, inspect, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .berlin_time import berlin_today
from .database import Base
from .portal import werte as portal_werte
from .telefonbuch import nach_namen


class Catalog(Base):
    """Leistungskatalog (seit 1.0.14). Genau ein Katalog trägt is_import_catalog=True
    ('Fertigkatalog') -- Importe landen dort standardmäßig, sind aber beim
    Import auf einen anderen Katalog umstellbar. Weitere Kataloge können
    manuell angelegt werden. Kein echtes Löschen vorgesehen -- nur Archivieren
    (archived=True), damit bereits in Angeboten verwendete Leistungen nicht
    verwaist."""

    __tablename__ = "catalogs"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_import_catalog: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    services: Mapped[list["Service"]] = relationship(back_populates="catalog", order_by="Service.id")
    calculation_settings: Mapped["CalculationSettings | None"] = relationship(back_populates="catalog")


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_type: Mapped[str] = mapped_column(String(50), index=True)
    source_name: Mapped[str] = mapped_column(String(255))
    source_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    filename: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    services: Mapped[list["Service"]] = relationship(back_populates="import_batch", order_by="Service.id")


class Service(Base):
    __tablename__ = "services"
    __table_args__ = (
        UniqueConstraint("source_type", "external_id", name="uq_service_source_external_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    import_batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id"))
    catalog_id: Mapped[int | None] = mapped_column(ForeignKey("catalogs.id"), nullable=True, index=True)
    service_type: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)  # 'lohnarbeit' | 'fremdleistung' | 'material' -- für Auswertungen, seit 1.0.25

    source_type: Mapped[str] = mapped_column(String(50), index=True)
    external_id: Mapped[str] = mapped_column(String(100), index=True)
    title_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    short_text: Mapped[str] = mapped_column(Text)
    long_text: Mapped[str] = mapped_column(Text, default="")
    rtf_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_reference: Mapped[str | None] = mapped_column(Text, nullable=True)

    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    unit: Mapped[str] = mapped_column(String(50))
    site_time_raw: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    workshop_time_raw: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    time_unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    sale_price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    activity_code: Mapped[str | None] = mapped_column(String(50), nullable=True)

    import_batch: Mapped[ImportBatch] = relationship(back_populates="services")
    catalog: Mapped["Catalog | None"] = relationship(back_populates="services")
    materials: Mapped[list["ServiceMaterial"]] = relationship(
        back_populates="service", cascade="all, delete-orphan", order_by="ServiceMaterial.id"
    )
    calculation: Mapped["ServiceCalculation | None"] = relationship(
        back_populates="service", cascade="all, delete-orphan", uselist=False
    )
    material_overrides: Mapped[list["MaterialCalculationOverride"]] = relationship(
        back_populates="service", cascade="all, delete-orphan", order_by="MaterialCalculationOverride.id"
    )


class MaterialGroup(Base):
    """Materialkatalog (seit 1.0.30) -- eigenständiges Container-Konzept,
    genau nach dem Vorbild von Catalog für Leistungen. Bewusst NICHT
    "MaterialCatalog" genannt (auch wenn die Oberfläche das Wort
    "Materialkataloge" verwendet): der Name wäre mit dem bereits bestehenden
    Schema MaterialCatalogOut kollidiert, das ein einzelnes Material im
    (bisher katalogfreien) Materialkatalog von 1.0.25 darstellt.

    Genau eine Gruppe trägt is_import_catalog=True ('Fertigkatalog') --
    importierte und neu erzeugte Materialien landen dort standardmäßig.
    Kein echtes Löschen -- nur Archivieren."""

    __tablename__ = "material_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_import_catalog: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    materials: Mapped[list["Material"]] = relationship(back_populates="catalog", order_by="Material.id")


class Material(Base):
    """Materialkatalog (seit 1.0.25): ein Material, viele Leistungen können
    darauf verweisen -- vorher hatte jede Leistung ihre eigene, unabhängige
    Materialzeile, auch wenn es fachlich dasselbe Material war.

    Absichtlich als eigenständige, nicht an Service gebundene Stammdaten-
    Tabelle angelegt (nicht z.B. in service.py) -- soll sich künftig auch mit
    Zeiterfassung/Reparatur-&Wartungsmodul verknüpfen lassen, nicht nur mit
    Leistungen."""

    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(primary_key=True)
    article_number: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    name: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(50))
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    price_basis: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("1"))
    source: Mapped[str] = mapped_column(String(20), default="imported", index=True)  # 'imported' | 'manual'
    catalog_id: Mapped[int | None] = mapped_column(ForeignKey("material_groups.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    service_materials: Mapped[list["ServiceMaterial"]] = relationship(back_populates="material", order_by="ServiceMaterial.id")
    catalog: Mapped["MaterialGroup | None"] = relationship(back_populates="materials")


class ServiceMaterial(Base):
    __tablename__ = "service_materials"

    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), index=True)
    material_id: Mapped[int | None] = mapped_column(ForeignKey("materials.id"), nullable=True, index=True)

    name: Mapped[str] = mapped_column(Text)
    article_number: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    unit: Mapped[str] = mapped_column(String(50))
    waste_raw: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    price_basis: Mapped[Decimal] = mapped_column(Numeric(18, 6))

    material: Mapped["Material | None"] = relationship(back_populates="service_materials")
    service: Mapped[Service] = relationship(back_populates="materials")


class CalculationSettings(Base):
    """Kalkulationsvorgaben. id=1 ist der globale Fallback ohne Katalogbezug
    (seit Prototype 0.2). Seit 1.0.14 kann zusätzlich je Katalog ein eigener
    Datensatz existieren (catalog_id gesetzt) -- fehlt er, gilt weiterhin der
    globale Datensatz. Siehe get_settings_for_catalog() in calculation.py.

    Bewusst OHNE id-Default (anders als die übrigen Singleton-Einstellungen
    in diesem Modul, z. B. GeneralSettings): jeder neue, katalogeigene
    Datensatz muss eine echte, automatisch vergebene ID bekommen -- mit einem
    Default von 1 würden mehrere neu angelegte Datensätze sonst um dieselbe ID
    konkurrieren. Den globalen Datensatz kennzeichnet catalog_id IS NULL, nicht
    die ID; app.grunddaten.anlegen() legt ihn beim Start an (seit 1.8.42)."""

    __tablename__ = "calculation_settings"
    __table_args__ = (UniqueConstraint("catalog_id", name="uq_calculation_settings_catalog"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog_id: Mapped[int | None] = mapped_column(ForeignKey("catalogs.id"), nullable=True)
    labor_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("82.00"))
    material_markup_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    overhead_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    risk_profit_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    use_source_time_as_minutes: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    catalog: Mapped["Catalog | None"] = relationship(back_populates="calculation_settings")


class ServiceCalculation(Base):
    """DACHKONZEPTE-eigene Kalkulation; getrennt von den importierten Originaldaten."""

    __tablename__ = "service_calculations"
    __table_args__ = (UniqueConstraint("service_id", name="uq_service_calculation_service"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), index=True)

    site_time_minutes: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    workshop_time_minutes: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    labor_rate_override: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    material_markup_pct_override: Mapped[Decimal | None] = mapped_column(Numeric(9, 4), nullable=True)
    equipment_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    subcontractor_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    other_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    overhead_pct_override: Mapped[Decimal | None] = mapped_column(Numeric(9, 4), nullable=True)
    risk_profit_pct_override: Mapped[Decimal | None] = mapped_column(Numeric(9, 4), nullable=True)
    manual_sale_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    service: Mapped[Service] = relationship(back_populates="calculation")


class MaterialCalculationOverride(Base):
    """Eigene Materialwerte; logischer Schlüssel bleibt auch bei erneutem XML-Import stabil."""

    __tablename__ = "material_calculation_overrides"
    __table_args__ = (
        UniqueConstraint(
            "service_id", "article_number_key", "material_name_key",
            name="uq_material_override_logical_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), index=True)
    article_number_key: Mapped[str] = mapped_column(String(100), default="")
    material_name_key: Mapped[str] = mapped_column(Text)

    quantity_override: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    waste_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    purchase_price_override: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    price_basis_override: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    service: Mapped[Service] = relationship(back_populates="material_overrides")


class Customer(Base):
    """`name` ist seit dem Adressimport aus dem Altsystem (siehe CLAUDE.md) ein rein
    serverseitig abgeleitetes Feld -- zusammengesetzt aus salutation/title/first_name/
    last_name (siehe `app.crm.compose_customer_name()`), nicht mehr direkt beschreibbar.
    last_name ist das eigentliche Pflichtfeld (auch für Firmenkunden: dort trägt es den
    Firmennamen, salutation/title/first_name bleiben leer)."""

    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("legacy_address_number", name="uq_customer_legacy_address_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    salutation: Mapped[str | None] = mapped_column(String(50), nullable=True)
    title: Mapped[str | None] = mapped_column(String(80), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    last_name: Mapped[str] = mapped_column(String(255))
    contact_person: Mapped[str | None] = mapped_column(String(255), nullable=True)
    street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    country: Mapped[str] = mapped_column(String(120), default="Deutschland", server_default="Deutschland")
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Zweite E-Mail-Adresse (Adressimport, seit CLAUDE.md "Adressimport aus dem
    # Altsystem") -- bewusst rein informativ, fließt NICHT in get_*_recipient_email()
    # (app/projects.py, orders.py, invoices.py, reminders.py) ein: die dortigen
    # Versandfunktionen kennen strukturell nur einen einzigen Empfänger (to_email: str,
    # ein SMTP-/Graph-Empfänger je Sendevorgang) -- echte Mehrfachversand-Unterstützung
    # wäre ein eigener, größerer Umbau, kein Nebeneffekt des Adressimports. Seit 1.11.56 zählt es beim Zugang einer Mahnung per E-Mail wie „E-Mail“
    # (app/email_dispatch.py::zugang_der_rechnung(), Entscheidung 30.11.2026) -- vorgeschlagen wird es weiter nirgends.
    email_2: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    mobile: Mapped[str | None] = mapped_column(String(80), nullable=True)
    fax: Mapped[str | None] = mapped_column(String(80), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Verbraucher im Sinne von § 13 BGB (seit 1.8.21) -- steuert die Vorgabe der
    # Vertragsgrundlage neuer Angebote (app/contract_basis.py). Vorgabe ja; die Migration hat
    # Bestandskunden der Kategorien Gewerbekunde, Öffentlicher Auftraggeber, Architekt/Planer
    # und Versicherung auf nein gesetzt. Bewusst ein festes Feld und nicht aus der Kategorie
    # abgeleitet: die Kategorie ist eine frei umbenennbare Auswahlliste.
    is_consumer: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # Adressnummer aus dem Altsystem (Spalte "Adresse" im Quellexport) -- dient beim
    # erneuten Import derselben Datei der Wiedererkennung bereits übernommener Zeilen.
    # Bewusst direkt auf Customer/Supplier statt über CustomerProfile geführt: Supplier
    # hat kein Profil-Äquivalent, für dasselbe Konzept sollen beide denselben Ort nutzen.
    legacy_address_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    import_run_id: Mapped[int | None] = mapped_column(ForeignKey("import_runs.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Archiv (seit 1.10.11, Stufe W1c; app/aufbewahrung.py): leer = nicht im Archiv; zurueckgeholt_am -- ab da zählen die 6 Monate neu
    archiviert_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    archiviert_von_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    zurueckgeholt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Kundenportal (seit 1.11.0, Stufe P1): je Kunde einschalten, ab Werk aus. Aus heißt: kein Zugang wirkt (die Funktionen der Datenbank prüfen es).
    # Nur server_default, keine Vorgabe in Python: ein Core-Insert alter Migrationsproben (tests/test_v380) schriebe die Spalte sonst mit.
    portal_aktiv: Mapped[bool] = mapped_column(Boolean, server_default="0")
    # Seit 1.11.51 (W1c Stufe 2, S2-0 c; Antwort W2-3 vom 28.11.2026): wann das Portal am Kunden ausgeschaltet wurde (naiv UTC) -- 6 Monate danach geht
    # der Zugang (nach Vorschau und Bestätigung, Stufe 2). Gesetzt nur beim Wechsel von an auf aus (app/kundenportal.py::schalten()), leer, solange
    # das Portal an ist oder nie an war; der Bestand aus der Änderungshistorie (Migration f6b1d8e3a925).
    portal_aus_seit: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # E-Rechnung (seit 1.12.0, Stufe E1, app/e_rechnung.py): umsatzsteuerlich Unternehmer | kein Unternehmer | ungeklärt -- nicht dasselbe wie
    # is_consumer (BGB): ein privater Vermieter ist Unternehmer. Der Bestand ist ungeklärt, den Vorschlag (vorschlag()) übernimmt das Büro per Klick.
    # Nur server_default (wie portal_aktiv): Core-Inserts älterer Stände schrieben eine Python-Vorgabe mit.
    ust_status: Mapped[str] = mapped_column(String(20), server_default="ungeklaert")
    ust_id: Mapped[str | None] = mapped_column(String(20), nullable=True)        # USt-IdNr (BT-48), normalisiert (app/e_rechnung.py::ust_id_normal())
    leitweg_id: Mapped[str | None] = mapped_column(String(50), nullable=True)    # Leitweg-ID (BT-10) öffentlicher Auftraggeber, mit Prüfziffer

    profile: Mapped["CustomerProfile | None"] = relationship(
        back_populates="customer", cascade="all, delete-orphan", uselist=False
    )
    properties: Mapped[list["Property"]] = relationship(back_populates="customer", cascade="all, delete-orphan", order_by="Property.id")
    projects: Mapped[list["Project"]] = relationship(back_populates="customer", order_by="Project.id")
    inquiries: Mapped[list["Inquiry"]] = relationship(back_populates="customer", order_by="Inquiry.id")
    extra_infos: Mapped[list["CustomerExtraInfo"]] = relationship(
        back_populates="customer", cascade="all, delete-orphan", order_by="CustomerExtraInfo.id"
    )
    documents: Mapped[list["CustomerDocument"]] = relationship(
        back_populates="customer", cascade="all, delete-orphan", order_by="CustomerDocument.uploaded_at.desc(), CustomerDocument.id.desc()"
    )


    @property
    def customer_number(self) -> str | None:
        return self.profile.customer_number if self.profile else None

    @property
    def category(self) -> str:
        return self.profile.category if self.profile else "Privatkunde"

    @property
    def default_payment_term_id(self) -> int | None:
        return self.profile.default_payment_term_id if self.profile else None


class CustomerProfile(Base):
    """Erweiterbare CRM-Stammdaten ohne invasive Änderungen an bestehenden Kundentabellen."""

    __tablename__ = "customer_profiles"
    __table_args__ = (
        UniqueConstraint("customer_id", name="uq_customer_profile_customer"),
        UniqueConstraint("customer_number", name="uq_customer_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    customer_number: Mapped[str] = mapped_column(String(50), index=True)
    category: Mapped[str] = mapped_column(String(80), default="Privatkunde", index=True)
    default_payment_term_id: Mapped[int | None] = mapped_column(ForeignKey("payment_terms.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer: Mapped[Customer] = relationship(back_populates="profile")
    default_payment_term: Mapped["PaymentTerm | None"] = relationship()


class TaxKey(Base):
    """Steuerschlüssel (seit 1.0.44) -- steuert sowohl den auf Angebot/
    Auftrag/Rechnung angezeigten Hinweistext als auch den tatsächlich
    verwendeten vat_rate. Bewusst als eigenständige Auswahl UND nicht als
    Ersatz für das vat_rate-Feld selbst: vat_rate bleibt das Feld, das die
    komplette bestehende Berechnungslogik (Angebot/Auftrag/Rechnung) nutzt --
    ein Steuerschlüssel setzt vat_rate beim Auswählen neu, die eigentliche
    Berechnung merkt vom Steuerschlüssel selbst nichts. Damit ändert sich an
    der bereits umfassend getesteten Kernberechnung nichts, nur eine neue,
    vorgelagerte Auswahl kommt hinzu.

    'Privat'/'Gewerbe' haben in der Praxis denselben Satz wie der
    Normalfall (kein steuerlicher Sondertatbestand), §13b (Bauleistungen,
    Steuerschuldnerschaft des Leistungsempfängers) und Solar (§12 Abs. 3
    UStG, Nullsteuersatz) senken vat_rate auf 0."""

    __tablename__ = "tax_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(120))
    vat_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("19.00"))
    notice_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Seit 1.12.0 (E-Rechnung E1): Kategorie der Umsatzsteuer nach UNTDID 5305 (S, Z, E, AE, K, G, O; app/e_rechnung.py::UST_KATEGORIEN) --
    # S nur mit einem Satz über 0 %, jede andere nur mit 0 %. Leer = noch nicht festgelegt (die Prüfliste der Rechnung nennt es).
    ust_kategorie: Mapped[str | None] = mapped_column(String(2), nullable=True)


class EinheitCode(Base):
    """Code einer Einheit für die E-Rechnung (seit 1.12.0, Stufe E1): UN/ECE Rec 20 bzw. Rec 21 mit „X“ davor (BT-130). Die Einheit ist der Text,
    wie er in den Positionen steht (Auswahlliste „Mengeneinheiten“, GAEB, ältere Eingaben) -- eine Zeile je Text. Ohne Zeile hat die Einheit keinen
    Code, die Prüfliste der Rechnung nennt sie. Gepflegt in den Einstellungen → E-Rechnung."""

    __tablename__ = "einheit_codes"
    __table_args__ = (UniqueConstraint("einheit", name="uq_einheit_codes_einheit"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    einheit: Mapped[str] = mapped_column(String(50))
    code: Mapped[str] = mapped_column(String(3))


class PaymentTerm(Base):
    """Zahlungsbedingung (seit 1.0.37) -- eigenständiges, kleines Verwaltungs-
    Objekt statt Teil der generischen Auswahllisten (SettingOption), da eine
    Zahlungsbedingung zusätzlich zu Name/Sortierung eine strukturierte
    Fälligkeitsfrist in Tagen braucht, die alle anderen Auswahllisten nicht
    haben -- die generische Tabelle würde damit für alle anderen Gruppen ein
    ungenutztes Feld mitschleppen.

    Genau eine Bedingung trägt is_default=True und wird als Vorbelegung
    verwendet, wenn ein Kunde keine eigene hinterlegt hat. days ist die
    Grundlage für die automatische Fälligkeitsberechnung von Rechnungen
    (invoice_date + days = due_date) und später für das Mahnwesen.

    skonto_percent/skonto_days (seit 1.0.41) bilden echtes Skonto ab: bei
    Zahlung innerhalb von skonto_days Tagen wird skonto_percent % Abzug
    gewährt. Beide zusammen optional -- None/None heißt "kein Skonto".

    text_template (seit 1.0.42) überschreibt den automatisch erzeugten
    Fälligkeits-/Skontosatz mit einem frei formulierten Text. Platzhalter
    {faelligkeitsdatum}/{skontodatum}/{skontoprozent}/{skontobetrag} werden
    beim Erzeugen der Rechnung durch die tatsächlichen Werte ersetzt. Leer =
    weiterhin der Standardsatz aus format_payment_terms_sentence()."""

    __tablename__ = "payment_terms"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(120))
    days: Mapped[int] = mapped_column(default=14)
    skonto_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    skonto_days: Mapped[int | None] = mapped_column(nullable=True)
    text_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CustomerExtraInfo(Base):
    """Flexible zusätzliche Kontaktdaten und CRM-Informationen zum Kunden."""

    __tablename__ = "customer_extra_infos"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    info_type: Mapped[str] = mapped_column(String(30), index=True)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    value: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    customer: Mapped[Customer] = relationship(back_populates="extra_infos")


class Property(Base):
    __tablename__ = "properties"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Seit dem Adressimport aus dem Altsystem (siehe CLAUDE.md) -- nullable ohne
    # Default, da die weit überwiegende Zahl bestehender Objekte davon unberührt bleibt.
    country: Mapped[str | None] = mapped_column(String(120), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Seit "Rechtekonzept" (siehe CLAUDE.md): ein Monteur soll den Zugang zu einem Objekt und
    # den Ansprechpartner vor Ort ausschließlich über den Einsatzbericht erfahren, nicht über
    # die Kundenakte -- bisher stand dafür nichts Strukturiertes zur Verfügung, nur das oben
    # bereits bestehende, unspezifische notes-Feld. access_notes ist bewusst ein eigenes Feld
    # (nicht notes selbst umgewidmet, um bestehende, dort bereits erfasste Freitexte nicht
    # umzudeuten). site_contact_* ist bewusst NICHT Customer.contact_person -- der
    # Hauptansprechpartner des Kunden ist häufig nicht dieselbe Person, die am konkreten Objekt
    # vor Ort ist (z. B. Hausverwaltung vs. Mieter/Hausmeister).
    access_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    site_contact_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    site_contact_phone: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Seit 1.11.50 (W1c Stufe 2, S2-0 b; Bauplan B6, Antwort F5 vom 21.11.2026): hat das Übernehmen eines Eingangs der Webseite Ansprechpartner vor Ort
    # und Telefon gesetzt, steht hier der Eingang und ein Prüfwert der gesetzten Werte (app/webanfrage_uebernahme.py::vor_ort_merken()). Stufe 2 leert beim
    # Löschen der Anfrage beide nur, wenn sie aus ihr stammen und seither unverändert sind (vor_ort_unveraendert()). Kein Inhalt, nur der Prüfwert;
    # leer = von Hand gesetzt oder vor 1.11.50 übernommen. Der Fremdschlüssel schließt einen Ring (properties -> webanfragen -> inquiries -> properties):
    # deshalb use_alter mit Namen -- create_all legt ihn unter PostgreSQL nach den Tabellen an, sorted_tables lässt ihn beim Sortieren weg (ohne ihn
    # warnte SQLAlchemy, die Tabellen ließen sich nicht sortieren). Derselbe Name wie in der Migration d4a8c2f61b07.
    vor_ort_aus_webanfrage_id: Mapped[int | None] = mapped_column(
        ForeignKey("webanfragen.id", use_alter=True, name="fk_properties_vor_ort_aus_webanfrage_id"), nullable=True, index=True)
    vor_ort_pruefwert: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Seit "Objekte: Hauptadressen kennzeichnen und ausblenden" (siehe CLAUDE.md) -- wird
    # ausschließlich dort gesetzt, wo die Hauptadresse automatisch entsteht
    # (routers/customers.py::create_customer()/update_customer(),
    # address_import.py::_create_customer_from_row()), nie über das normale Objektformular.
    is_primary_address: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    customer: Mapped[Customer] = relationship(back_populates="properties")
    projects: Mapped[list["Project"]] = relationship(back_populates="property", order_by="Project.id")
    inquiries: Mapped[list["Inquiry"]] = relationship(back_populates="property", order_by="Inquiry.id")
    # Dachflächen (seit 1.2.14) -- anders als projects/inquiries bewusst MIT cascade: Property
    # wird zwar aktuell nirgends im Code gelöscht, aber ein before_delete-Event auf RoofArea
    # (registriert in app/roof_areas.py) räumt beim Löschen -- auch kaskadiert über dieses
    # cascade="all, delete-orphan" -- automatisch die zugehörige Skizzendatei von der Festplatte
    # mit auf. Ein Bulk-DELETE ohne ORM-Instanzen würde dieses Event umgehen (kommt aktuell
    # nirgends vor).
    roof_areas: Mapped[list["RoofArea"]] = relationship(
        back_populates="property", cascade="all, delete-orphan",
        order_by=lambda: (*nach_namen(RoofArea.name), RoofArea.id),  # seit 1.9.353 wie im Telefonbuch
    )
    # Objektgebundene Dateien (seit "Dateiablage je Objekt", siehe CLAUDE.md) -- eigene Ablage
    # NEBEN den bereits bestehenden ProjectDocument/CustomerDocument, siehe PropertyDocument
    # unten für die Begründung, warum es keine dritte, polymorphe Tabelle gibt.
    documents: Mapped[list["PropertyDocument"]] = relationship(
        back_populates="property", cascade="all, delete-orphan", order_by="PropertyDocument.uploaded_at.desc(), PropertyDocument.id.desc()"
    )


class Inquiry(Base):
    """Vertriebsanfrage vor der eigentlichen Projektanlage."""

    __tablename__ = "inquiries"
    __table_args__ = (UniqueConstraint("inquiry_number", name="uq_inquiry_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    inquiry_number: Mapped[str] = mapped_column(String(50), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id"), nullable=True, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True, unique=True)

    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="neu", index=True)
    priority: Mapped[str] = mapped_column(String(30), default="normal", index=True)
    source: Mapped[str] = mapped_column(String(80), default="sonstiges", index=True)
    contact_person: Mapped[str | None] = mapped_column(String(255), nullable=True)
    assigned_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    visit_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    lost_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Nummer der Webseite (seit 1.10.5, Stufe W1b): gesetzt nur beim Übernehmen einer Anfrage der Webseite (app/webanfrage_uebernahme.py)
    webseite_nummer: Mapped[str | None] = mapped_column(String(40), nullable=True, unique=True)
    # Archiv (seit 1.10.11, Stufe W1c; app/aufbewahrung.py): leer = nicht im Archiv; zurueckgeholt_am -- ab da zählen die 6 Monate neu
    archiviert_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    archiviert_von_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    zurueckgeholt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer: Mapped[Customer] = relationship(back_populates="inquiries")
    property: Mapped[Property | None] = relationship(back_populates="inquiries")
    project: Mapped["Project | None"] = relationship(back_populates="source_inquiry", foreign_keys=[project_id])
    webanfrage: Mapped["WebAnfrage | None"] = relationship(back_populates="inquiry", uselist=False)  # seit 1.10.5: PDF und Fotos am Eingang


class WebAnfrage(Base):
    """Eingang „Anfragen der Webseite“ (seit 1.10.0, Stufe W1a; docs/archiv/webseite-und-kundenportal.md): eine Anfrage, die das ERP über die
    Schnittstelle des Empfangsdienstes abgeholt hat -- noch keine Anfrage (Inquiry), die braucht einen Kunden. Der Umschlag (dk-anfrage/1) bleibt
    unverändert als JSON mit Prüfsumme; die Spalten daneben sind nur geprüfte Auszüge für Listen (Fremddaten: nie als Code, SQL oder HTML). Angelegt
    und gelesen nur über app/webanfragen.py; eine Zeile entsteht erst, wenn alle Dateien vollständig und mit passender Prüfsumme abgelegt sind."""

    __tablename__ = "webanfragen"
    __table_args__ = (UniqueConstraint("nummer", name="uq_webanfragen_nummer"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    nummer: Mapped[str] = mapped_column(String(40))  # Nummer der Webseite, z. B. R-20261110-0913-EFE7
    art: Mapped[str | None] = mapped_column(String(20), nullable=True)  # kantservice | dach | pv | reparatur | wartung, sonst leer und zu prüfen
    art_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    fassung: Mapped[str] = mapped_column(String(40))  # Fassung des Umschlags, heute dk-anfrage/1
    eingang_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)  # naives UTC
    betreff: Mapped[str | None] = mapped_column(String(255), nullable=True)
    kontakt_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Adresse des Objekts (seit 1.10.3): nur aus den strukturierten Angaben (app/webanfrage_angaben.py::objekt_adresse()), nie aus Betreff oder Nachricht
    objekt_strasse: Mapped[str | None] = mapped_column(String(100), nullable=True)
    objekt_plz: Mapped[str | None] = mapped_column(String(10), nullable=True)
    objekt_ort: Mapped[str | None] = mapped_column(String(60), nullable=True)
    spamverdacht: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    pruefen_grund: Mapped[str | None] = mapped_column(String(300), nullable=True)  # feste Texte, nie Inhalte
    umschlag: Mapped[str] = mapped_column(Text)
    umschlag_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="neu", server_default="neu", index=True)
    abgeholt_am: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    gemeldet_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # zuletzt „übernommen“ beim Empfangsdienst bestätigt
    # Prüfliste und Erledigen (seit 1.10.4, Stufe W1b): geprueft = aus der Prüfliste in den Eingang gegeben; erledigt = verworfen (1.10.5: übernommen)
    geprueft_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    geprueft_von_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    erledigt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    erledigt_von_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    verworfen_grund: Mapped[str | None] = mapped_column(String(20), nullable=True)  # Schlüssel aus app/webanfragen.py::VERWERFEN_GRUENDE
    # Meldung an den Empfangsdienst (F2): melden_soll = erp_id, die er bekommen soll (leer = eingang-<id>); gemeldet_als = zuletzt bestätigt
    melden_soll: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gemeldet_als: Mapped[str | None] = mapped_column(String(64), nullable=True)
    inquiry_id: Mapped[int | None] = mapped_column(ForeignKey("inquiries.id"), nullable=True, unique=True)  # seit 1.10.5: übernommen als
    # Archiv (seit 1.10.11, Stufe W1c; app/aufbewahrung.py): leer = nicht im Archiv; zurueckgeholt_am -- ab da zählen die 6 Monate neu
    archiviert_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    archiviert_von_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    zurueckgeholt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    dateien: Mapped[list["WebAnfrageDatei"]] = relationship(back_populates="webanfrage", cascade="all, delete-orphan",
                                                             order_by="WebAnfrageDatei.id")
    inquiry: Mapped[Inquiry | None] = relationship(back_populates="webanfrage")


class WebAnfrageDatei(Base):
    """Datei einer Anfrage der Webseite (seit 1.10.0): anfrage.pdf oder foto-N.jpg, Typ am Inhalt bestimmt, Prüfsumme gegen die Angabe des Umschlags
    geprüft. Abgelegt unter einem eigenen, zufälligen Namen (gespeichert_als) -- der Name aus dem Umschlag ist nie ein Pfad."""

    __tablename__ = "webanfrage_dateien"
    __table_args__ = (UniqueConstraint("webanfrage_id", "name", name="uq_webanfrage_datei_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    webanfrage_id: Mapped[int] = mapped_column(ForeignKey("webanfragen.id"), index=True)
    name: Mapped[str] = mapped_column(String(40))
    typ: Mapped[str] = mapped_column(String(40))
    groesse: Mapped[int] = mapped_column()
    sha256: Mapped[str] = mapped_column(String(64))
    gespeichert_als: Mapped[str] = mapped_column(String(80), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    webanfrage: Mapped[WebAnfrage] = relationship(back_populates="dateien")


class Kontaktvermerk(Base):
    """„Kontakt vermerken“ (seit 1.10.10, Stufe W1c; docs/archiv/webseite-und-kundenportal.md): ein Kontakt mit dem Kunden an genau einer Anfrage,
    einem Projekt oder einem Kunden -- nur der Tag und der Weg (app/kontaktvermerke.py::WEGE), nie ein Inhalt: es gibt keine Spalte dafür. Zählt für die
    Aufbewahrung wie ein sicherer Kontakt. Unveränderlich, kein Löschen; geht nur mit seinem Projekt (app/projects.py::delete_project())."""

    __tablename__ = "kontaktvermerke"
    __table_args__ = (
        CheckConstraint("(CASE WHEN inquiry_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN project_id IS NULL THEN 0 ELSE 1 END)"
                        " + (CASE WHEN customer_id IS NULL THEN 0 ELSE 1 END) = 1", name="ck_kontaktvermerk_ein_bezug"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    inquiry_id: Mapped[int | None] = mapped_column(ForeignKey("inquiries.id"), nullable=True, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), nullable=True, index=True)
    kontakt_am: Mapped[date] = mapped_column(Date)
    weg: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)


class WebanfragenAbholung(Base):
    """Stand des Abholens (seit 1.10.0), eine Zeile (id=1, legt app/grunddaten.py beim Start an): die Belegung eines Laufs (lauf_kennung, lauf_seit --
    bedingtes UPDATE wie beim Outlook-Abgleich, zwei Läufe nie zugleich), der letzte Lauf und sein Ergebnis. Fehler nur als fester Text, nie mit
    Inhalten oder dem Schlüssel; nicht_abgeholt: JSON [{nummer, grund}] des letzten Laufs."""

    __tablename__ = "webanfragen_abholung"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    lauf_kennung: Mapped[str | None] = mapped_column(String(32), nullable=True)
    lauf_seit: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    letzter_lauf_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    letzter_erfolg_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    letzter_fehler: Mapped[str | None] = mapped_column(String(200), nullable=True)
    letzte_neu: Mapped[int] = mapped_column(default=0, server_default="0")
    nicht_abgeholt: Mapped[str | None] = mapped_column(Text, nullable=True)


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("project_number", name="uq_project_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_number: Mapped[str] = mapped_column(String(50), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(50), default="anfrage", index=True)
    # Kanban-Spalte der Projektliste (seit 1.3.70) -- eine von `status` oben VOLLSTÄNDIG
    # unabhängige zweite Achse, siehe ProjectPipelineColumn-Klassendocstring für die volle
    # Begründung. `status` bleibt die einzige Quelle für Automatik/Kennzahlen (Beauftragung,
    # Duplizieren, Dashboard-Filter usw.) -- keine Funktion dieses Projekts darf
    # `pipeline_column_id` lesen, um daraus `status` abzuleiten, oder umgekehrt. Jede der vier
    # Project(...)-Konstruktionsstellen (app/projects.py::duplicate_project(),
    # app/quick_service_orders.py, app/routers/inquiries.py::convert_inquiry(),
    # app/routers/projects.py::create_project()) setzt sie explizit auf
    # project_pipeline_columns.default_pipeline_column_id(db) -- ein Projekt ohne Spalte würde
    # im künftigen Kanban unsichtbar bleiben, deshalb NOT NULL statt eines optionalen Felds.
    pipeline_column_id: Mapped[int] = mapped_column(ForeignKey("project_pipeline_columns.id"), index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Mustervorgang (seit 1.0.92) -- ein als Vorlage markiertes Projekt bleibt
    # technisch ein normales Projekt (gleiche Tabelle, gleiche Beziehungen),
    # taucht aber nicht in der normalen Projektliste auf, sondern in einer
    # eigenen Vorlagen-Übersicht. Siehe duplicate_project() in projects.py.
    is_template: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    # Archivieren (seit 1.0.94) -- rein informatives Ausblenden aus der
    # Standardansicht, jederzeit umkehrbar, betrifft weder Daten noch
    # Beziehungen. Gilt für Mustervorgänge wie für normale Projekte
    # gleichermaßen. Echtes Löschen ist zusätzlich möglich, aber nur wenn
    # noch kein Auftrag aus dem Projekt entstanden ist -- siehe
    # delete_project() in projects.py für die Begründung.
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    # Seit 1.10.11 (Stufe W1c): wann und von wem archiviert (archived bleibt das Kennzeichen -- nicht gedoppelt), zurückgeholt wann
    archiviert_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    archiviert_von_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    zurueckgeholt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    customer: Mapped[Customer] = relationship(back_populates="projects")
    property: Mapped[Property | None] = relationship(back_populates="projects")
    quotes: Mapped[list["Quote"]] = relationship(back_populates="project", cascade="all, delete-orphan", order_by="Quote.id")
    orders: Mapped[list["Order"]] = relationship(back_populates="project", cascade="all, delete-orphan", order_by="Order.id")
    source_inquiry: Mapped["Inquiry | None"] = relationship(back_populates="project", foreign_keys="Inquiry.project_id", uselist=False)
    documents: Mapped[list["ProjectDocument"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="ProjectDocument.uploaded_at.desc(), ProjectDocument.id.desc()"
    )
    profile: Mapped["ProjectProfile | None"] = relationship(back_populates="project", uselist=False, cascade="all, delete-orphan")
    pipeline_column: Mapped["ProjectPipelineColumn"] = relationship()


class ProjectPipelineColumn(Base):
    """Konfigurierbare Kanban-Spalte der Projektliste (seit 1.3.70) -- bewusst ein ZWEITES,
    von Project.status vollständig unabhängiges Feld, kein Ersatz dafür.

    Project.status ist heute nicht durchgängig eine freie Anwenderentscheidung: er wird an
    mehreren Stellen automatisch überschrieben (Beauftragung -> "beauftragt", Duplizieren/
    Mustervorgang -> "anfrage", Anfrage-Umwandlung -> "angebot") UND von Kennzahlen gelesen
    (Dashboard-KPI "Aktive Projekte", Widget "Laufende Projekte" -- beide werten feste
    status-Wortlaute aus). Eine frei per Ziehen sortierbare Kanban-Spalte hätte, wäre sie
    dasselbe Feld wie bei TaskColumn/Task.status (siehe dort -- dort IST die Spalte der
    Status, kein separates Feld), zwei echte Risiken, die es bei Aufgaben nie gab: (1) ein
    Admin könnte eine Spalte umbenennen/löschen, deren Wortlaut in den KPI-Auswertungen fest
    verdrahtet ist, wodurch eine Kennzahl lautlos falsch würde, nicht nur die Kanban-Anzeige;
    (2) ein von Hand verschobenes Projekt würde beim nächsten automatischen Schreibvorgang
    (Beauftragung, Resync) unbemerkt wieder zurückspringen. `pipeline_column_id` ist deshalb
    eine rein freie, vom Nutzer per Ziehen gesetzte Arbeitsansicht ohne jede fachliche
    Bedeutung -- KEINE Funktion dieses Projekts leitet `status` aus ihr ab oder überschreibt
    sie automatisch. Wer diese beiden Felder später zusammenlegen will, bricht damit die
    bestehende Statusautomatik/Kennzahlenauswertung -- siehe CLAUDE.md "Projekt-Pipeline"
    für die vollständige Herleitung dieser Entscheidung.

    Bewusst nach demselben Muster wie TaskColumn aufgebaut (key/label/sort_order, siehe dort),
    aber OHNE is_done -- die Pipeline-Spalte trägt keine Automatik (anders als
    TaskColumn.is_done -> Task.completed_at), ein "erledigt"-Flag ohne Wirkung wäre nur
    irreführend. Eine gemeinsame, generische Abstraktion für nur diese zwei Nutzer (Task
    verweist über den String-Schlüssel Task.status == TaskColumn.key, Project dagegen über die
    numerische ID Project.pipeline_column_id == ProjectPipelineColumn.id -- zwei
    unterschiedliche Referenzformen) wurde bewusst nicht gebaut, siehe
    app/project_pipeline_columns.py."""

    __tablename__ = "project_pipeline_columns"
    __table_args__ = (UniqueConstraint("key", name="uq_project_pipeline_column_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(80))
    sort_order: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProjectProfile(Base):
    """Erweiterbare Projektstammdaten ohne ALTER TABLE an bestehenden Installationen.

    source_maintenance_contract_id/source_maintenance_contract_item_id (seit 1.2.15) markieren,
    dass dieses Projekt über create_project_from_contract() aus einem Wartungsvertrag (bzw.
    einer seiner Positionen) entstanden ist -- der Weg, wie der Vertragsbezug bis zum
    ServiceReport durchgereicht wird, ohne Order anzufassen (siehe create_report() in
    app/service_reports.py). duplicate_project() kopiert diese beiden Felder bewusst NICHT auf
    ein Duplikat (siehe dort)."""

    __tablename__ = "project_profiles"
    __table_args__ = (UniqueConstraint("project_id", name="uq_project_profile_project"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    source_maintenance_contract_id: Mapped[int | None] = mapped_column(
        ForeignKey("maintenance_contracts.id"), nullable=True, index=True
    )
    source_maintenance_contract_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("maintenance_contract_items.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    project: Mapped[Project] = relationship(back_populates="profile")


class DocumentCategory(Base):
    """Echte Stammdatentabelle für Dokumentkategorien (seit 1.3.62, Fundament für die
    Dateiablage je Objekt, siehe CLAUDE.md "Dateiablage je Objekt") -- löst die bisherige freie
    Optionsgruppe project_document_categories ab (galt für Kunden- UND Projektmappe). Dieselbe
    Hochstufung SettingOptionGroup -> echte Tabelle wie bei RoofComponentType/RoofLayerType
    (1.2.19/1.2.18): eine reine Options-Auswahlliste konnte is_sensitive/is_field_visible nicht
    tragen. key bleibt bewusst textidentisch zu den bisherigen Options-Werten ("Pläne",
    "Rechnungen / Belege", ...), damit CustomerDocument.category/ProjectDocument.category (beide
    weiterhin einfache Strings, siehe dort) unverändert weiter funktionieren -- category_id ist
    ein zusätzliches, aus dem String aufgelöstes Feld, kein Ersatz dafür.

    is_sensitive ist EINMAL auf True gesetzt UNVERÄNDERLICH -- kann über update_category()
    (app/document_categories.py) nie wieder auf False zurückgesetzt werden. is_field_visible
    kann bei is_sensitive=True gar nicht erst True werden -- diese Kombination wird sowohl in
    create_category() als auch in update_category() abgelehnt, nicht nur in der Oberfläche.
    Zusätzlich gibt es eine zweite, unabhängige Sperre: HARD_LOCKED_CATEGORY_KEYS
    (app/document_categories.py) -- "Rechnungen / Belege" und "Verträge / Freigaben" sind dort
    fest im Code eingetragen und bleiben für Monteure gesperrt, selbst wenn jemand is_sensitive/
    is_field_visible direkt in der Datenbank manipuliert (field_may_see_category() prüft beide
    Sperren unabhängig voneinander -- zwei Schlösser, kein gemeinsamer Schlüssel)."""

    __tablename__ = "document_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True)
    label: Mapped[str] = mapped_column(String(120))
    is_sensitive: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    is_field_visible: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ProjectDocument(Base):
    """Datei in einer Projektmappe. Die Datei selbst liegt im lokalen Projektspeicher.

    subfolder (seit 1.0.54, Dokumentenmanagement): frei eingebbarer, optionaler
    Unterordner-Name innerhalb der festen category -- rein organisatorisch in
    der Datenbank, es gibt keinen tatsächlichen Unterordner auf der Festplatte
    (Dateien liegen ohnehin flach unter einer zufälligen UUID je Projekt,
    siehe stored_filename/document_path()). Bewusst kein eigenes Modell/keine
    eigene Verwaltungstabelle für Unterordner: sie entstehen einfach dadurch,
    dass jemand beim Hochladen einen Namen einträgt, und verschwinden wieder,
    sobald keine Datei mehr darauf verweist -- genau wie ein Dateisystem-Ordner
    ohne Inhalt.

    category_id (seit 1.3.62, siehe CLAUDE.md "Dateiablage je Objekt"): aus category
    aufgelöste Fremdschlüsselbeziehung auf die neue Stammdatentabelle DocumentCategory --
    category selbst bleibt der freie String und alleinige Quelle beim Hochladen/Ändern,
    category_id wird von den Endpunkten in app/routers/projects.py/project_documents.py
    zusätzlich MITGESETZT (nie umgekehrt), damit is_sensitive/is_field_visible je Datei
    nachschlagbar sind, ohne category als Text zu duplizieren oder zu ersetzen."""

    __tablename__ = "project_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    category: Mapped[str] = mapped_column(String(100), default="Sonstiges", index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("document_categories.id"), index=True)
    subfolder: Mapped[str | None] = mapped_column(String(150), nullable=True, index=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    stored_filename: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str | None] = mapped_column(String(150), nullable=True)
    file_size: Mapped[int] = mapped_column(default=0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    document_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    project: Mapped[Project] = relationship(back_populates="documents")
    document_category: Mapped["DocumentCategory"] = relationship()


class Contact(Base):
    """Adressbuch (seit 1.8.37, Stufe 2b, Runde 2b-2): Person oder Firma, die an Projekten beteiligt
    ist, ohne Kunde zu sein -- Architekt, Bauleitung des Auftraggebers, Hausverwaltung,
    Sachverständiger, Versicherung, andere Gewerke. Die Rolle steht nicht hier, sondern an der
    Zuordnung zum Projekt (ProjectParticipant): dieselbe Hausverwaltung betreut viele Objekte.

    kind "person" (last_name Pflicht, company_name optional die Firma der Person) oder "firma"
    (company_name Pflicht, Namen leer) -- geprüft in app/contacts.py. Archivieren statt Löschen,
    sobald der Kontakt in einem Projekt eingetragen ist (app/contacts.py::delete_contact()).

    Seit 1.8.39 auch ein Verweis auf einen Kunden (customer_id) oder Lieferanten (supplier_id), höchstens
    einer je Stammsatz: Name, E-Mail, Telefon und Adresse kommen dann bei jedem Lesen aus dem Stammsatz
    (app/contacts.py::contact_values()), die eigenen Spalten dafür bleiben leer -- keine Kopie."""

    __tablename__ = "contacts"
    __table_args__ = (
        UniqueConstraint("customer_id", name="uq_contact_customer"),
        UniqueConstraint("supplier_id", name="uq_contact_supplier"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(10), default="person", server_default="person")
    company_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    first_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    function: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    mobile: Mapped[str | None] = mapped_column(String(80), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer: Mapped["Customer | None"] = relationship()
    supplier: Mapped["Supplier | None"] = relationship()


class ProjectParticipant(Base):
    """Beteiligter am Projekt (seit 1.8.37, Stufe 2b, Runde 2b-2): Projekt -- Kontakt -- Rolle.

    role ist ein fester Schlüssel aus app/project_participants.py::ROLES (keine Auswahlliste), eindeutig
    je Projekt, Kontakt und Rolle. Der Kunde ist Auftraggeber und wird nicht zusätzlich geführt.
    copy_on_notices ("Kopie bei Anzeigen") und authorized_recipient ("empfangsbevollmächtigt für den
    Auftraggeber") sind zwei unabhängige Häkchen; poa_* ist die Vollmacht als Beleg (Datei unter
    DACHKONZEPTE_PARTICIPANT_FILE_ROOT, Prüfsumme SHA-256).

    Bewusst ohne Relationship an Project (Muster Zusatztabelle, Regel 6): delete_project() löscht die
    Zeilen ausdrücklich und entfernt die Belege nach dem Commit."""

    __tablename__ = "project_participants"
    __table_args__ = (UniqueConstraint("project_id", "contact_id", "role", name="uq_project_participant"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"), index=True)
    role: Mapped[str] = mapped_column(String(40))
    copy_on_notices: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    authorized_recipient: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    poa_stored_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    poa_original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    poa_content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    poa_size_bytes: Mapped[int | None] = mapped_column(nullable=True)
    poa_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    poa_uploaded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    poa_uploaded_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Vollmacht zur Abnahme (seit 1.8.47): eigenes Häkchen und eigener Beleg, unabhängig von der Empfangsvollmacht
    # oben -- nur danach richtet sich die Warnung beim Erfassen einer Abnahme (app/acceptances.py). Beleg im selben
    # Ordner wie die Empfangsvollmacht.
    acceptance_authorized: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    acceptance_poa_stored_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    acceptance_poa_original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    acceptance_poa_content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    acceptance_poa_size_bytes: Mapped[int | None] = mapped_column(nullable=True)
    acceptance_poa_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    acceptance_poa_uploaded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    acceptance_poa_uploaded_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    contact: Mapped[Contact] = relationship()


class CustomerDocument(Base):
    """Datei in der Kundenmappe (seit 1.0.54, Dokumentenmanagement) --
    strukturell bewusst identisch zu ProjectDocument (category + subfolder,
    dieselbe zufällige stored_filename-Ablage, dieselbe Kategorie-Auswahlliste
    project_document_categories), nur mit customer_id statt project_id.

    Bewusst ein eigenes Modell statt eine polymorphe owner_type/owner_id-Spalte
    auf einer gemeinsamen Tabelle: eine echte Fremdschlüsselbeziehung zu genau
    einer Tabelle ist einfacher zu warten und in SQLite besser indexierbar als
    ein manuell gepflegter, nicht durch die Datenbank erzwungener Bezug. Die
    bestehende ProjectDocument-Tabelle bleibt dabei unangetastet -- keine
    riskante Umbenennung/Migration einer Tabelle, die bereits echte Dateien auf
    der Festplatte referenziert.

    category_id (seit 1.3.62): dieselbe Ergänzung wie bei ProjectDocument.category_id, siehe
    dort für die volle Begründung."""

    __tablename__ = "customer_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    category: Mapped[str] = mapped_column(String(100), default="Sonstiges", index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("document_categories.id"), index=True)
    subfolder: Mapped[str | None] = mapped_column(String(150), nullable=True, index=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    stored_filename: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str | None] = mapped_column(String(150), nullable=True)
    file_size: Mapped[int] = mapped_column(default=0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    document_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    customer: Mapped["Customer"] = relationship(back_populates="documents")
    document_category: Mapped["DocumentCategory"] = relationship()


class PropertyDocument(Base):
    """Datei, die direkt an einem Objekt (Property) hängt -- seit "Dateiablage je Objekt"
    (siehe CLAUDE.md), Runde 2 der Monteurs-Erweiterung. Trägt vor allem die eigenen Uploads
    eines Monteurs vor Ort: ein spontaner Einsatz hat oft gar kein Projekt, ProjectDocument kann
    solche Uploads deshalb nicht aufnehmen -- die Entscheidung war explizit objektbezogene
    Ablage statt eines Sammelprojekts je Objekt (siehe CLAUDE.md "Dateiablage je Objekt" für die
    volle Begründung, u. a. dass ein Sammelprojekt in jeder projektbezogenen Auswertung
    fälschlich als echter Auftrag/Angebot mitgezählt worden wäre). Das Büro sieht/verwaltet
    dieselbe Tabelle zusätzlich über eine eigene Objektseiten-Sektion -- diese Datei ist NICHT
    monteur-exklusiv, nur monteur-tauglich.

    Anders als ProjectDocument/CustomerDocument trägt diese neue Tabelle bewusst NUR category_id,
    keinen zusätzlichen freien category-String: dort existiert category als Freitext nur, weil
    beim Hochstufen zu DocumentCategory (1.3.62) bereits bestehende Freitext-Werte weiter matchen
    mussten -- für eine brandneue Tabelle ohne Altbestand gibt es diesen Zwang nicht, ein
    zusätzliches Freitextfeld wäre hier nur eine potenzielle zweite Quelle der Wahrheit.

    uploaded_by_employee_id ist von Anfang an gehärtet vorgesehen (Muster
    _employee_for_request()/app/routers/service_reports.py) -- ein Monteur darf beim Hochladen
    nur die eigene employee_id angeben, nie eine fremde; Büro-Uploads bleiben NULL oder tragen
    die eigene, freiwillig gesetzte Mitarbeiter-ID."""

    __tablename__ = "property_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id"), index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("document_categories.id"), index=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    stored_filename: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str | None] = mapped_column(String(150), nullable=True)
    file_size: Mapped[int] = mapped_column(default=0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    uploaded_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    # Seit 1.10.9 (Stufe W1c): eine Kopie der Fotos einer Anfrage der Webseite, die das Übernehmen ans Objekt legt (app/webanfrage_uebernahme.py),
    # zeigt auf ihren Eingang -- bis 1.10.8 nur am Text erkennbar (Beschreibung „Foto der Anfrage der Webseite <Nummer>“). Von Hand hochgeladen nie.
    webanfrage_id: Mapped[int | None] = mapped_column(ForeignKey("webanfragen.id"), nullable=True, index=True)

    property: Mapped["Property"] = relationship(back_populates="documents")
    document_category: Mapped["DocumentCategory"] = relationship()
    uploaded_by_employee: Mapped["Employee | None"] = relationship()


class Quote(Base):
    __tablename__ = "quotes"
    __table_args__ = (UniqueConstraint("quote_number", name="uq_quote_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_number: Mapped[str] = mapped_column(String(50), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(50), default="entwurf", index=True)
    vat_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("19.00"))
    tax_key_id: Mapped[int | None] = mapped_column(
        ForeignKey("tax_keys.id", name="fk_quotes_tax_key_id"), nullable=True, index=True
    )
    intro_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    outro_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    outro_text_2: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_format: Mapped[str] = mapped_column(String(50), default="manual")
    gaeb_exchange_phase: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Versand-Nachweis (seit 1.0.87) -- analog zu Invoice/Reminder, auch wenn
    # Angebote (anders als Rechnung/Mahnung) keinen GoBD-artigen
    # Unveränderlichkeits-Mechanismus haben. quote_number existiert bereits
    # ab Anlage, nicht erst ab einer Finalisierung -- email_sent_at/
    # email_sent_to bleiben trotzdem sinnvoll, um nachzuhalten, ob und an
    # wen ein Angebot tatsächlich verschickt wurde.
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_sent_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    project: Mapped[Project] = relationship(back_populates="quotes")
    items: Mapped[list["QuoteItem"]] = relationship(
        back_populates="quote", cascade="all, delete-orphan", order_by="QuoteItem.sort_order, QuoteItem.id"
    )


class QuoteItem(Base):
    __tablename__ = "quote_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), index=True)
    source_service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id"), nullable=True, index=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    position_number: Mapped[str] = mapped_column(String(50))
    gaeb_oz: Mapped[str | None] = mapped_column(String(100), nullable=True)
    position_type: Mapped[str] = mapped_column(String(30), default="normal")

    source_external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    short_text: Mapped[str] = mapped_column(Text)
    long_text: Mapped[str] = mapped_column(Text, default="")
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("1"))
    unit: Mapped[str] = mapped_column(String(50))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    source_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    quote: Mapped[Quote] = relationship(back_populates="items")
    source_service: Mapped[Service | None] = relationship()
    project_calculation: Mapped["QuoteItemCalculation | None"] = relationship(
        back_populates="quote_item", cascade="all, delete-orphan", uselist=False
    )


class QuoteItemCalculation(Base):
    """Projektbezogene Kalkulationskopie einer Angebotsposition.

    Änderungen hier betreffen ausschließlich das konkrete Angebot und niemals
    die Katalogleistung.
    """

    __tablename__ = "quote_item_calculations"
    __table_args__ = (UniqueConstraint("quote_item_id", name="uq_quote_item_calculation_item"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_item_id: Mapped[int] = mapped_column(ForeignKey("quote_items.id"), index=True)
    site_time_minutes: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    workshop_time_minutes: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    labor_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    material_markup_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    equipment_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    subcontractor_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    other_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    overhead_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    risk_profit_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    manual_sale_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    quote_item: Mapped[QuoteItem] = relationship(back_populates="project_calculation")
    materials: Mapped[list["QuoteItemMaterialCalculation"]] = relationship(
        back_populates="calculation", cascade="all, delete-orphan", order_by="QuoteItemMaterialCalculation.id"
    )


class QuoteItemMaterialCalculation(Base):
    __tablename__ = "quote_item_material_calculations"

    id: Mapped[int] = mapped_column(primary_key=True)
    calculation_id: Mapped[int] = mapped_column(ForeignKey("quote_item_calculations.id"), index=True)
    source_material_id: Mapped[int | None] = mapped_column(ForeignKey("service_materials.id"), nullable=True)
    name: Mapped[str] = mapped_column(Text)
    article_number: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    unit: Mapped[str] = mapped_column(String(50))
    source_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    waste_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    source_purchase_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    price_basis: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("1"))

    calculation: Mapped[QuoteItemCalculation] = relationship(back_populates="materials")


class QuoteDocumentMeta(Base):
    """Erweiterter Angebotskopf ohne ALTER TABLE auf bestehenden Installationen."""

    __tablename__ = "quote_document_meta"
    __table_args__ = (UniqueConstraint("quote_id", name="uq_quote_document_meta_quote"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), index=True)
    quote_date: Mapped[date] = mapped_column(Date, default=berlin_today)  # seit 1.8.75 Berlin (Regel 20)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    contact_person: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    execution_period: Mapped[str | None] = mapped_column(String(255), nullable=True)
    internal_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Vertragsgrundlage (seit 1.8.21): fester Schlüssel aus app/contract_basis.py
    # (vob_b / bgb_vob_c_4_5 / bgb). Neue Angebote bekommen die Vorgabe aus dem Kunden
    # (ensure_quote_structure()), Bestand und server_default: bgb.
    contract_basis: Mapped[str] = mapped_column(String(30), default="bgb", server_default="bgb")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class QuoteSection(Base):
    """Titel/Untertitel eines Leistungsverzeichnisses. Maximal zwei Ebenen in 0.6."""

    __tablename__ = "quote_sections"

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("quote_sections.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    section_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class QuoteItemLayout(Base):
    """LV-Platzierung einer Angebotsposition, getrennt von der Kalkulationsposition."""

    __tablename__ = "quote_item_layouts"
    __table_args__ = (UniqueConstraint("quote_item_id", name="uq_quote_item_layout_item"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_item_id: Mapped[int] = mapped_column(ForeignKey("quote_items.id"), index=True)
    section_id: Mapped[int | None] = mapped_column(ForeignKey("quote_sections.id"), nullable=True, index=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    include_in_total: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Order(Base):
    """Auftrag / Auftragsbestätigung als unveränderlicher LV-Snapshot eines Angebots."""

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("order_number", name="uq_order_number"),
        UniqueConstraint("source_quote_id", name="uq_order_source_quote"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_number: Mapped[str] = mapped_column(String(50), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    source_quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), index=True)
    quote_number_snapshot: Mapped[str] = mapped_column(String(50))
    title: Mapped[str] = mapped_column(String(255))
    # Seit 1.9.124 (Stufe 5, R2, Punkt 1): nur noch laeuft, pausiert, abgeschlossen, storniert (app/auftragsstatus.py::STATUS), gesetzt nur über
    # die Übergänge in app/auftragsstatus.py::status_aendern() (mit Begründung, Historie in OrderStatusChange). Bis 1.9.123 freier Text mit sechs
    # Werten der Oberfläche (beauftragt, arbeitsvorbereitung, in_ausfuehrung gingen in „läuft“ auf -- Migration 8d3f6a2c91e7).
    status: Mapped[str] = mapped_column(String(50), default="laeuft", index=True)
    vat_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("19.00"))
    tax_key_id: Mapped[int | None] = mapped_column(
        ForeignKey("tax_keys.id", name="fk_orders_tax_key_id"), nullable=True, index=True
    )
    intro_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    outro_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    outro_text_2: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Snapshot der Adress-/Kundendaten zum Zeitpunkt der Beauftragung.
    customer_name: Mapped[str] = mapped_column(String(255))
    customer_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    customer_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    property_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    property_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Seit 1.12.0 (E-Rechnung E1): dieselbe Anschrift einzeln (BG-8 der E-Rechnung), gesetzt mit customer_address (app/orders.py::customer_snapshot(),
    # _copy_quote_scope_to_order()). Bestand aus dem Kunden nur, wo der Text genau passte (Migration 0e20e19f780d), sonst leer.
    customer_street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    customer_city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    customer_country: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Seit 1.12.0 (E-Rechnung E1): „Leistung für das Unternehmen des Kunden?“ -- leer = wie der Kunde (Customer.ust_status), ja/nein entscheidet für
    # diesen Auftrag (app/e_rechnung.py::pflicht()).
    fuer_unternehmen: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Seit 1.8.80 (Vorgabe Z2b "Vorweg" 1): der Vertragspartner -- beim Beauftragen festgehalten (der Kunde des Projekts in
    # diesem Moment, siehe _order_holds_customer() unten), danach nur zusammen mit dem Kunden des Projekts und mit Begründung
    # geändert (app/orders.py::change_order_customer(), Historie in OrderCustomerChange). Rechnungen übernehmen Kunde, Name und
    # Anschrift von hier. Migration: der Kunde des Projekts am Tag der Migration.
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)

    order_date: Mapped[date] = mapped_column(Date, default=berlin_today)  # seit 1.8.75 Berlin (Regel 20)
    execution_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    execution_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Freitext-Ausführungszeitraum (seit 1.8.32): beim Beauftragen aus dem Angebot übernommen
    # (QuoteDocumentMeta.execution_period), danach am Auftrag änderbar; der Abgleich lässt ihn stehen.
    # Vorher ging er beim Beauftragen verloren (Nebenbefund 1.8.21).
    execution_period: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    caseworker_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    project_manager_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    # Versand-Nachweis (seit 1.0.90) -- analog zu Invoice/Quote/Reminder.
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_sent_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Vertragsgrundlage (seit 1.8.21): beim Beauftragen aus dem Angebot übernommen, beim Abgleich
    # nachgezogen -- außer sie wurde am Auftrag mit Begründung geändert (contract_basis_manual,
    # Historie in OrderContractBasisChange). Bestand: bgb.
    contract_basis: Mapped[str] = mapped_column(String(30), default="bgb", server_default="bgb")
    contract_basis_manual: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Leistungsart und Gewährleistungsdauer (seit 1.8.46, Stufe 2c-1, app/warranty.py): leer = "nicht festgelegt".
    # Gesetzt nur über set_order_warranty() -- den Vorschlag bewusst übernehmen oder abweichend mit Begründung,
    # Historie in OrderWarrantyChange. Das Gewährleistungsende wird nie gespeichert, sondern aus dem Datum einer
    # Abnahme abgeleitet (warranty_end()).
    work_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    warranty_months: Mapped[int | None] = mapped_column(nullable=True)
    warranty_days: Mapped[int | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    project: Mapped[Project] = relationship(back_populates="orders")
    customer: Mapped["Customer"] = relationship()  # seit 1.8.80, siehe customer_id
    source_quote: Mapped[Quote] = relationship()
    sections: Mapped[list["OrderSection"]] = relationship(back_populates="order", cascade="all, delete-orphan", order_by="OrderSection.sort_order, OrderSection.id")
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan", order_by="OrderItem.sort_order, OrderItem.id")
    revisions: Mapped[list["OrderRevision"]] = relationship(back_populates="order", cascade="all, delete-orphan", order_by="OrderRevision.revision_number, OrderRevision.id")
    invoices: Mapped[list["Invoice"]] = relationship(back_populates="order", cascade="all, delete-orphan", order_by="Invoice.id")
    caseworker: Mapped["Employee | None"] = relationship(foreign_keys=[caseworker_employee_id])
    project_manager: Mapped["Employee | None"] = relationship(foreign_keys=[project_manager_employee_id])
    contract_basis_changes: Mapped[list["OrderContractBasisChange"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderContractBasisChange.id"
    )
    # Vertrag zum Auftrag (seit 1.8.32): höchstens einer, entsteht beim Beauftragen, wenn es für die
    # Vertragsgrundlage eine Vorlage gibt (app/contract_templates.py).
    contract: Mapped["OrderContract | None"] = relationship(
        back_populates="order", cascade="all, delete-orphan", uselist=False
    )
    warranty_changes: Mapped[list["OrderWarrantyChange"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderWarrantyChange.id"
    )


class OrderWarrantyChange(Base):
    """Historie von Leistungsart und Gewährleistungsdauer am Auftrag (seit 1.8.46, Stufe 2c-1). Jede Festlegung
    eine Zeile mit dem Vorschlag dieses Zeitpunkts (Vertragsgrundlage + Leistungsart); weicht die Dauer davon ab,
    ist die Begründung Pflicht. Wird nie geändert oder gelöscht (außer mit dem Auftrag selbst)."""

    __tablename__ = "order_warranty_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    work_kind: Mapped[str] = mapped_column(String(20))
    warranty_months: Mapped[int] = mapped_column()
    warranty_days: Mapped[int] = mapped_column()
    contract_basis: Mapped[str] = mapped_column(String(30))
    proposal_months: Mapped[int] = mapped_column()
    proposal_days: Mapped[int] = mapped_column()
    follows_proposal: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Seit 1.8.47: bei einer Änderung nach der ersten nicht verworfenen Abnahme die verschobenen Gewährleistungsenden
    # als JSON-Liste [{acceptance_id, accepted_on, old_end, new_end}] -- so, wie die Seite sie vor dem Speichern zeigte.
    acceptance_shifts: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_by_name: Mapped[str] = mapped_column(String(160), default="System")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    order: Mapped[Order] = relationship(back_populates="warranty_changes")


class OrderAcceptance(Base):
    """Abnahme zum Auftrag (seit 1.8.46, Stufe 2c-1, app/acceptances.py) -- mehrere je Auftrag (Teilabnahmen,
    Verweigerung, Korrektur). Nach dem Speichern unveränderlich (ORM-Sperre unten): Korrektur nur durch
    Verwerfen mit Begründung (bedingtes UPDATE, nicht über das ORM) und einen neuen Eintrag.

    property_id ist das Objekt des Projekts beim Erfassen; die Dachflächen (OrderAcceptanceRoofArea) stammen nur
    daraus. Erklärt durch den Auftraggeber (declared_by_name = Kunde laut Auftrag) oder einen Beteiligten des
    Projekts (participant_id, Name und Rolle als Schnappschuss; poa_on_record: Vollmacht mit Beleg beim Erfassen, der
    Beleg selbst als Kopie in OrderAcceptanceFile). Seit 1.8.47 zählt nur die Vollmacht zur Abnahme (Datei-Art
    "abnahmevollmacht"); Einträge aus 1.8.46 hielten die Empfangsvollmacht fest (Art "vollmacht") -- sie gelten
    als "ohne Vollmacht zur Abnahme", ihr gebundener Inhalt bleibt unverändert. content_sha256 bindet den
    Inhalt samt Prüfsummen der Belege (app/acceptances.py::acceptance_content()); jeder Abruf rechnet nach.

    created_by_user_id/discarded_by_user_id bewusst ohne Fremdschlüssel: Benutzer löschen scheitert unter
    PostgreSQL schon heute an 15 Fremdschlüsseln (CLAUDE.md, bekannte offene Punkte) -- kein sechzehnter.

    Seit 1.8.48: checksum_format ist die Fassung des Prüfsummenformats (1 = Erfassung bis 1.8.47, 2 = ab 1.8.48:
    die Fassung selbst steht im gebundenen Inhalt, ein verworfener Eintrag braucht discard_sha256). discard_sha256
    versiegelt das Verwerfen (Zeitpunkt, Name als Kopie, Begründung, Prüfsumme des Inhalts) -- auch bei Einträgen der
    Fassung 1, die nach 1.8.48 verworfen werden; vorher Verworfene bleiben ohne.

    Seit 1.8.67 (checksum_format 4) zusätzlich protocol_version_id/protocol_pdf_sha256: die feste Fassung (PDF in der Ablage)
    der Unterschrift des Auftraggebers, im gebundenen Inhalt.

    Seit 1.8.63 (checksum_format 3) auch aus einem Abnahmeprotokoll (app/acceptance_protocol.py): checklist_id,
    checklist_attachment_id (die Unterschrift des Auftraggebers -- UNIQUE, höchstens eine Abnahme je Unterschrift) und
    protocol_seal_sha256 (Prüfsumme ihrer Kopie) sind der Nachweis statt eines Belegs; declared_by_person/-function die Person,
    die für den Auftraggeber laut Auftrag unterschrieben hat. Alles im gebundenen Inhalt."""

    __tablename__ = "order_acceptances"
    __table_args__ = (UniqueConstraint("checklist_attachment_id", name="uq_order_acceptance_checklist_attachment"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20))
    accepted_on: Mapped[date] = mapped_column(Date)
    scope: Mapped[str] = mapped_column(String(10))
    scope_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[str] = mapped_column(String(20))
    reservation_defects: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    reservation_penalty: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    contractor_objections: Mapped[str | None] = mapped_column(Text, nullable=True)
    declared_by: Mapped[str] = mapped_column(String(20))
    participant_id: Mapped[int | None] = mapped_column(ForeignKey("project_participants.id"), nullable=True, index=True)
    declared_by_name: Mapped[str] = mapped_column(String(255))
    declared_by_role: Mapped[str | None] = mapped_column(String(120), nullable=True)
    poa_on_record: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    conduct_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_sha256: Mapped[str] = mapped_column(String(64))
    checksum_format: Mapped[int] = mapped_column(server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System")
    discarded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    discarded_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    discarded_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    discard_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    discard_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # seit 1.8.63: aus einem Abnahmeprotokoll (siehe Docstring) -- Fremdschlüssel benannt wie in der Migration
    checklist_id: Mapped[int | None] = mapped_column(
        ForeignKey("checklists.id", name="fk_order_acceptances_checklist_id"), nullable=True, index=True)
    checklist_attachment_id: Mapped[int | None] = mapped_column(
        ForeignKey("checklist_attachments.id", name="fk_order_acceptances_checklist_attachment_id"), nullable=True)
    protocol_seal_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    declared_by_person: Mapped[str | None] = mapped_column(String(160), nullable=True)
    declared_by_function: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # seit 1.8.67 (checksum_format 4): die feste Fassung der Unterschrift des Auftraggebers und die Prüfsumme ihres PDFs
    protocol_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("checklist_versions.id", name="fk_order_acceptances_protocol_version_id"), nullable=True)
    protocol_pdf_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)

    roof_areas: Mapped[list["OrderAcceptanceRoofArea"]] = relationship(
        back_populates="acceptance", order_by="OrderAcceptanceRoofArea.id"
    )
    files: Mapped[list["OrderAcceptanceFile"]] = relationship(
        back_populates="acceptance", order_by="OrderAcceptanceFile.id"
    )


class OrderAcceptanceRoofArea(Base):
    """Dachfläche einer Abnahme (seit 1.8.46), Name als Schnappschuss. Unveränderlich wie die Abnahme; eine so
    genannte Dachfläche lässt sich nicht mehr löschen (nur archivieren)."""

    __tablename__ = "order_acceptance_roof_areas"
    __table_args__ = (UniqueConstraint("acceptance_id", "roof_area_id", name="uq_order_acceptance_roof_area"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    acceptance_id: Mapped[int] = mapped_column(ForeignKey("order_acceptances.id"), index=True)
    roof_area_id: Mapped[int] = mapped_column(ForeignKey("roof_areas.id"), index=True)
    roof_area_name: Mapped[str] = mapped_column(String(255))

    acceptance: Mapped[OrderAcceptance] = relationship(back_populates="roof_areas")


class OrderAcceptanceFile(Base):
    """Beleg einer Abnahme (seit 1.8.46): kind "nachweis" (PDF oder Foto, am Inhalt erkannt) oder "vollmacht"
    (Kopie der beim Erfassen hinterlegten Vollmacht des erklärenden Beteiligten). Datei exklusiv angelegt und
    schreibgeschützt unter DACHKONZEPTE_ACCEPTANCE_FILE_ROOT, unverändert mit SHA-256; jeder Abruf rechnet nach."""

    __tablename__ = "order_acceptance_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    acceptance_id: Mapped[int] = mapped_column(ForeignKey("order_acceptances.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    stored_filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(50))
    size_bytes: Mapped[int] = mapped_column()
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    acceptance: Mapped[OrderAcceptance] = relationship(back_populates="files")


class Defect(Base):
    """Mangel (seit 1.8.49, Stufe 2c-2a, app/defects.py) -- bewusst nicht der Befund am Einsatzbericht (Finding).
    Quelle vorerst nur "abnahme" (acceptance_id, nur an einer nicht verworfenen Abnahme mit Vorbehalt Mängel oder
    Verweigerung); später kommt die Rüge dazu (acceptance_id dann leer). property_id ist das Objekt der Abnahme, die
    Dachfläche stammt nur daraus (Name als Schnappschuss).

    Nach dem Speichern unveränderlich (ORM-Sperre unten) samt Dateien und Ereignissen: Haltung, Status, Freigabe und
    nachgereichte Fotos und Belege sind DefectEvent-Zeilen, der Stand ergibt sich aus ihnen. Verworfen wird mit einem bedingten
    UPDATE samt Siegel (discard_sha256) in app/defects.py::discard_defect(). content_sha256 bindet den Inhalt samt
    Prüfsummen der Dateien beim Erfassen und die Fassung des Prüfsummenformats (checksum_format).

    task_id: die beim Erfassen angelegte Aufgabe -- ohne Fremdschlüssel (eine Aufgabe lässt sich löschen, der Mangel
    bleibt) und nicht im gebundenen Inhalt. created_by_user_id/discarded_by_user_id ohne Fremdschlüssel wie bei der
    Abnahme.

    Seit 1.8.60 Quelle "protokoll": aus dem Feld "Mängel" eines Abnahmeprotokolls (checklist_id, im gebundenen Inhalt);
    acceptance_id leer, bis die Abnahme aus dem Protokoll entsteht -- dann gesetzt, wie task_id nicht im gebundenen Inhalt.
    Bis dahin keine Aufgabe, keine Haltung, Freigabe oder Status. Seit 1.8.63 setzt beides app/acceptance_protocol.py mit einem
    bedingten UPDATE: nur von leer oder von einer verworfenen Abnahme aus (neue Unterschrift nach verworfener Abnahme)."""

    __tablename__ = "defects"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id"), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(20))
    acceptance_id: Mapped[int | None] = mapped_column(ForeignKey("order_acceptances.id"), nullable=True, index=True)
    # seit 1.8.60: Mangel aus einem Abnahmeprotokoll (source "protokoll") -- entsteht im Entwurf der Checkliste, die Abnahme
    # kommt erst mit der Unterschrift des Auftraggebers dazu (acceptance_id dann gesetzt, nicht im gebundenen Inhalt)
    checklist_id: Mapped[int | None] = mapped_column(ForeignKey("checklists.id", name="fk_defects_checklist_id"),
                                                     nullable=True, index=True)
    description: Mapped[str] = mapped_column(Text)
    roof_area_id: Mapped[int | None] = mapped_column(ForeignKey("roof_areas.id"), nullable=True, index=True)
    roof_area_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    location: Mapped[str | None] = mapped_column(String(500), nullable=True)
    remedy_due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    task_id: Mapped[int | None] = mapped_column(nullable=True)
    content_sha256: Mapped[str] = mapped_column(String(64))
    checksum_format: Mapped[int] = mapped_column(server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System")
    discarded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    discarded_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    discarded_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    discard_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    discard_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)

    files: Mapped[list["DefectFile"]] = relationship(
        back_populates="defect", order_by="DefectFile.id", foreign_keys="DefectFile.defect_id"
    )
    events: Mapped[list["DefectEvent"]] = relationship(back_populates="defect", order_by="DefectEvent.id")


class DefectEvent(Base):
    """Ein Eintrag im Verlauf eines Mangels (seit 1.8.49): kind "haltung" (value anerkannt/bestritten), "status"
    (beseitigt, beseitigung_abgenommen, erledigt_ohne, offen), "freigabe" (freigegeben/zurueckgenommen), "fotos" oder
    seit 1.8.51 "belege" (nur Dateien). previous_value: der Stand davor. Bei "Beseitigung abgenommen" Datum, Erklärender (wie bei der
    Abnahme, Vollmacht zur Abnahme als Kopie) und Beleg oder Begründung. Unveränderlich; content_sha256 bindet den
    Eintrag an den Inhalt des Mangels und an das vorige Ereignis (previous_event_sha256, Kette).

    client_uuid (seit 1.8.52): Kennung der Meldung "beseitigt" aus der Monteursansicht, global eindeutig -- dieselbe
    Kennung noch einmal liefert die gespeicherte Meldung (Stufe 3, offline). Technischer Schlüssel, nicht im gebundenen
    Inhalt; leer bei allen Einträgen aus dem Büro.

    task_id (seit 1.8.54): die Aufgabe, die dieser Eintrag angelegt hat -- "Beseitigung abnehmen lassen" bei "beseitigt",
    "Mangel beseitigen" bei "zurück auf offen" (app/defects.py::current_task()). Wie Defect.task_id ohne Fremdschlüssel und
    nicht im gebundenen Inhalt; beim Einfügen gesetzt, danach unveränderlich wie der ganze Eintrag.

    due_on (seit 1.8.55): neue Beseitigungsfrist, nur bei "zurück auf offen" und optional. Die aktuelle Frist ist die des
    letzten Eintrags mit einer, sonst Defect.remedy_due_on (app/defects.py::current_due()). Im gebundenen Inhalt ab
    checksum_format 2 -- Einträge mit Fassung 1 behalten ihre Prüfsumme."""

    __tablename__ = "defect_events"
    __table_args__ = (UniqueConstraint("client_uuid", name="uq_defect_event_client_uuid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    value: Mapped[str | None] = mapped_column(String(30), nullable=True)
    previous_value: Mapped[str | None] = mapped_column(String(30), nullable=True)
    event_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    declared_by: Mapped[str | None] = mapped_column(String(20), nullable=True)
    participant_id: Mapped[int | None] = mapped_column(ForeignKey("project_participants.id"), nullable=True, index=True)
    declared_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    declared_by_role: Mapped[str | None] = mapped_column(String(120), nullable=True)
    poa_on_record: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    previous_event_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_sha256: Mapped[str] = mapped_column(String(64))
    checksum_format: Mapped[int] = mapped_column(server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System")
    client_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    task_id: Mapped[int | None] = mapped_column(nullable=True)
    due_on: Mapped[date | None] = mapped_column(Date, nullable=True)

    defect: Mapped[Defect] = relationship(back_populates="events")
    files: Mapped[list["DefectFile"]] = relationship(back_populates="event", order_by="DefectFile.id")


class DefectFile(Base):
    """Datei eines Mangels (seit 1.8.49): "foto", "beleg" oder "abnahmevollmacht" (Kopie beim Abnehmen der
    Beseitigung). event_id leer = beim Erfassen (im Inhalt des Mangels gebunden), sonst im Inhalt des Ereignisses.
    Ablage der Abnahme (Ordner "maengel"), exklusiv angelegt und schreibgeschützt, unverändert mit SHA-256."""

    __tablename__ = "defect_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"), index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("defect_events.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20))
    stored_filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(50))
    size_bytes: Mapped[int] = mapped_column()
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    defect: Mapped[Defect] = relationship(back_populates="files", foreign_keys=[defect_id])
    event: Mapped[DefectEvent | None] = relationship(back_populates="files")


class OrderContractBasisChange(Base):
    """Historie der am Auftrag geänderten Vertragsgrundlage (seit 1.8.21). Jede Änderung mit
    Pflicht-Begründung, wird nie geändert oder gelöscht (außer mit dem Auftrag selbst)."""

    __tablename__ = "order_contract_basis_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    old_basis: Mapped[str] = mapped_column(String(30))
    new_basis: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str] = mapped_column(Text)
    changed_by_name: Mapped[str] = mapped_column(String(160), default="System")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    order: Mapped[Order] = relationship(back_populates="contract_basis_changes")


class OrderCustomerChange(Base):
    """Kundenwechsel am Auftrag (seit 1.8.80, Vorgabe Z2b "Vorweg" 1): der Kunde des Projekts wechselt bei einem Auftrag nur
    zusammen mit dem Vertragspartner des Auftrags, mit Pflicht-Begründung, und nur solange am Projekt weder eine Rechnung noch
    ein Vertrag festgeschrieben ist (app/orders.py::change_order_customer()). Je Auftrag eine Zeile mit altem und neuem Kunden
    (Name als Schnappschuss). Unveränderlich und nie gelöscht (ORM-Sperre am Ende der Datei), außer mit dem Auftrag selbst."""

    __tablename__ = "order_customer_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    old_customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    new_customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    old_customer_name: Mapped[str] = mapped_column(String(255))
    new_customer_name: Mapped[str] = mapped_column(String(255))
    reason: Mapped[str] = mapped_column(Text)
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    changed_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    changed_by_name: Mapped[str] = mapped_column(String(160), default="System")


class OrderStatusChange(Base):
    """Statuswechsel am Auftrag (seit 1.9.124, Stufe 5, R2, Punkt 1): je Übergang (pausieren, fortsetzen, abschließen, stornieren) eine Zeile mit
    altem und neuem Status, der Begründung (Pflicht beim Pausieren und Stornieren, beim Abschließen ohne Schlussrechnung, beim Fortsetzen eines
    abgeschlossenen Auftrags, seit 1.9.131 beim Zurücknehmen eines Stornos) und ob ohne Rechnung abgeschlossen wurde. Geschrieben nur von
    app/auftragsstatus.py::status_aendern() und storno_zuruecknehmen(), unter der
    Sperre der Auftragszeile, im selben Commit wie der Status. Unveränderlich und nie gelöscht (ORM-Sperre am Ende der Datei)."""

    __tablename__ = "order_status_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    old_status: Mapped[str] = mapped_column(String(50))
    new_status: Mapped[str] = mapped_column(String(50))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    without_invoice: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    changed_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    changed_by_name: Mapped[str] = mapped_column(String(160), default="System")


class ContractBasisClause(Base):
    """Klauseltext je Vertragsgrundlage (seit 1.8.21, Einstellungen -> Vertragsgrundlagen).
    Angebots- und Auftrags-PDF drucken ihn nur, wenn Text, "rechtlich geprüft am" und "durch"
    gesetzt sind (app/contract_basis.py::printable_clause_text()). Ändert sich der Text ohne neue
    Prüfangaben, fällt die Prüfung weg. Zeilen entstehen beim ersten Speichern, kein Seeding."""

    __tablename__ = "contract_basis_clauses"
    __table_args__ = (UniqueConstraint("basis_key", name="uq_contract_basis_clause_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    basis_key: Mapped[str] = mapped_column(String(30))
    clause_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ContractTemplate(Base):
    """Vertragsvorlage je Vertragsgrundlage (seit 1.8.32, Einstellungen -> Vertragsvorlagen): Titel und
    Abschnitte mit Text und Platzhaltern. Wie bei der Klausel keine vorgegebenen Texte und eine
    rechtliche Prüfung (Datum und Name); ohne sie trägt jede Seite des Vertrags-PDFs das Wasserzeichen
    "Entwurf – Vertragstext nicht geprüft". Ändert sich der Text ohne neue Prüfangaben, fällt die
    Prüfung weg (app/contract_templates.py::save_template()). Zeilen entstehen beim ersten Speichern."""

    __tablename__ = "contract_templates"
    __table_args__ = (UniqueConstraint("basis_key", name="uq_contract_template_basis_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    basis_key: Mapped[str] = mapped_column(String(30))
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reviewed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    sections: Mapped[list["ContractTemplateSection"]] = relationship(
        back_populates="template", cascade="all, delete-orphan",
        order_by="ContractTemplateSection.sort_order, ContractTemplateSection.id",
    )


class ContractTemplateSection(Base):
    """Abschnitt einer Vertragsvorlage (seit 1.8.32). consumer_only: nur im Vertrag, wenn der Kunde
    Verbraucher ist (Widerrufsbelehrung, Muster-Widerrufsformular, Verlangen des vorzeitigen Beginns).
    with_checkbox: vor dem Text steht ein leeres Ankreuzfeld (die Standardschrift des PDFs kennt kein
    Kästchen-Zeichen, deshalb gezeichnet)."""

    __tablename__ = "contract_template_sections"

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("contract_templates.id"), index=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    heading: Mapped[str | None] = mapped_column(String(255), nullable=True)
    body_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    consumer_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    with_checkbox: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Seit 1.8.34: dieses Ankreuzfeld ist das Verlangen des vorzeitigen Beginns (nur mit Ankreuzfeld und
    # "nur bei Verbrauchern", höchstens eins je Vorlage) -- daraus der Vermerk bei der Widerrufsfrist.
    early_start: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    template: Mapped[ContractTemplate] = relationship(back_populates="sections")


class OrderContract(Base):
    """Vertrag zum Auftrag (seit 1.8.32, Stufe 2b, Runde 2b-1b Teil 1: der Entwurf). Entsteht beim
    Beauftragen, wenn es für die Vertragsgrundlage des Auftrags eine Vorlage gibt. Trägt nur die
    Fallfelder; Vorlagentext, Kunde, Summen und die Vertragsgrundlage werden beim Erzeugen des
    Entwurfs-PDFs live gelesen. Seit 1.8.33 status "entwurf" | "festgeschrieben": Festschreiben legt
    eine Fassung (OrderContractVersion) mit eingefrorenem Inhalt und PDF in der Ablage an und sperrt
    die Fallfelder; "neue Fassung" macht wieder einen Entwurf daraus, die alten Fassungen bleiben.
    Seit 1.8.34 zusätzlich "unterschrieben" (OrderContractSignature): danach keine neue Fassung mehr,
    Vertragsgrundlage und Abgleich mit dem Angebot am Auftrag gesperrt."""

    __tablename__ = "order_contracts"
    __table_args__ = (UniqueConstraint("order_id", name="uq_order_contract_order"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="entwurf", server_default="entwurf")
    execution_period: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_plan: Mapped[str | None] = mapped_column(Text, nullable=True)
    special_terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    order: Mapped[Order] = relationship(back_populates="contract")
    # Seit 1.8.33: festgeschriebene Fassungen, nie geändert oder gelöscht (ORM-Sperre am Ende der
    # Datei) -- ein Auftrag mit festgeschriebenem Vertrag lässt sich deshalb nicht mehr löschen.
    versions: Mapped[list["OrderContractVersion"]] = relationship(
        back_populates="contract", cascade="all, delete-orphan", order_by="OrderContractVersion.version_no, OrderContractVersion.id"
    )
    # Seit 1.8.34: höchstens eine Unterschrift je Vertrag, unveränderlich (ORM-Sperre am Ende der Datei).
    signature: Mapped["OrderContractSignature | None"] = relationship(back_populates="contract", uselist=False)


class OrderContractVersion(Base):
    """Festgeschriebene Fassung eines Vertrags (seit 1.8.33, Stufe 2b, Runde 2b-1b Teil 2,
    app/contract_versions.py). frozen_content ist der eingefrorene Inhalt als kanonisches JSON
    (Vorlagentext mit eingesetzten Platzhaltern, Verbraucher-Merkmal, Fallfelder, Werte aller
    Platzhalter, Anlage), content_sha256 seine Prüfsumme; das PDF (Vertrag samt Anlage) liegt
    unveränderlich in der Ablage (sent_document_id, SentDocument mit eigener SHA-256). Bewusst eine
    Zeichenkette statt Zeilen, wie die feste Kopie einer Checklisten-Unterschrift (1.8.14): die
    Prüfsumme geht über genau die abgelegten Bytes. Unveränderlich bis auf superseded_at (einmal, wenn
    eine neuere Fassung festgeschrieben wird); nie gelöscht. Ohne Fremdschlüssel auf den Benutzer
    (Muster SentDocument)."""

    __tablename__ = "order_contract_versions"
    __table_args__ = (UniqueConstraint("contract_id", "version_no", name="uq_order_contract_version_no"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_id: Mapped[int] = mapped_column(ForeignKey("order_contracts.id"), index=True)
    version_no: Mapped[int] = mapped_column()
    basis_key: Mapped[str] = mapped_column(String(30))
    is_consumer: Mapped[bool] = mapped_column(Boolean)
    frozen_content: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    sent_document_id: Mapped[int] = mapped_column(ForeignKey("sent_documents.id"))
    # Anlage: "versendet" = die zuletzt versendete Fassung des Angebots aus der Ablage
    # (attachment_document_id), "aktuell" = beim Festschreiben neu erzeugt (bewusst gewählt).
    attachment_kind: Mapped[str] = mapped_column(String(20))
    attachment_document_id: Mapped[int | None] = mapped_column(ForeignKey("sent_documents.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), server_default="System")
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    contract: Mapped[OrderContract] = relationship(back_populates="versions")
    sent_document: Mapped["SentDocument"] = relationship(foreign_keys=[sent_document_id])
    attachment_document: Mapped["SentDocument | None"] = relationship(foreign_keys=[attachment_document_id])


class OrderContractSignature(Base):
    """Unterschrift unter dem Vertrag (seit 1.8.34, Stufe 2b, Runde 2b-1b Teil 2b,
    app/contract_signatures.py): auf dem Gerät (Kunde und Betrieb, method "geraet") oder als Scan des
    unterschriebenen Papiers (method "papier"). Gebunden an genau eine festgeschriebene Fassung
    (version_id) und deren PDF-Prüfsumme; signed_content ist der unterschriebene Inhalt als kanonisches
    JSON (Fassung, PDF-Prüfsumme, Ankreuzfelder mit ihrem Stand, Namen, Prüfsummen der Unterschriftsbilder
    bzw. des Scans, Datum), content_sha256 seine Prüfsumme -- wie die Fassung bewusst eine Zeichenkette.
    document_id: das Unterschriftsblatt (PDF) bzw. der Scan in der Ablage; die beiden Unterschriftsbilder
    liegen ebenfalls dort. Höchstens eine je Vertrag (unique), nie geändert oder gelöscht. Ohne
    Fremdschlüssel auf den Benutzer (Muster SentDocument).

    Seit 1.8.35 copy_document_id: die unterschriebene Abschrift (ein PDF aus Fassung und
    Unterschriftsblatt bzw. Scan, eigene Prüfsumme in der Ablage), die Versand und Zustellung nach der
    Unterschrift verwenden. Entsteht mit der Unterschrift; leer nur bei Unterschriften von vor 1.8.35, bis
    sie beim ersten Versand nachgeholt wird -- einmal, über ein bedingtes UPDATE von leer
    (app/contract_signatures.py::ensure_signed_copy()), die einzige Änderung an einer Unterschrift."""

    __tablename__ = "order_contract_signatures"
    __table_args__ = (UniqueConstraint("contract_id", name="uq_order_contract_signature_contract"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_id: Mapped[int] = mapped_column(ForeignKey("order_contracts.id"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("order_contract_versions.id"))
    method: Mapped[str] = mapped_column(String(20))  # geraet | papier
    signed_on: Mapped[date] = mapped_column(Date)  # Tag der Unterschrift (Europe/Berlin)
    customer_signer_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    company_signer_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    signed_content: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    document_id: Mapped[int] = mapped_column(ForeignKey("sent_documents.id"))
    customer_image_document_id: Mapped[int | None] = mapped_column(ForeignKey("sent_documents.id"), nullable=True)
    company_image_document_id: Mapped[int | None] = mapped_column(ForeignKey("sent_documents.id"), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    recorded_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    recorded_by_name: Mapped[str] = mapped_column(String(160), server_default="System")
    copy_document_id: Mapped[int | None] = mapped_column(ForeignKey("sent_documents.id"), nullable=True)

    contract: Mapped[OrderContract] = relationship(back_populates="signature")
    version: Mapped[OrderContractVersion] = relationship()
    document: Mapped["SentDocument"] = relationship(foreign_keys=[document_id])
    customer_image_document: Mapped["SentDocument | None"] = relationship(foreign_keys=[customer_image_document_id])
    company_image_document: Mapped["SentDocument | None"] = relationship(foreign_keys=[company_image_document_id])
    copy_document: Mapped["SentDocument | None"] = relationship(foreign_keys=[copy_document_id])


class OrderRevision(Base):
    """Versionierter Auftragsstand. Der aktuelle Auftrag bleibt bearbeitbar;
    Revisionen sichern freigegebene bzw. synchronisierte Zwischenstände.
    """

    __tablename__ = "order_revisions"
    __table_args__ = (UniqueConstraint("order_id", "revision_number", name="uq_order_revision_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    revision_number: Mapped[int] = mapped_column(default=1)
    reason: Mapped[str] = mapped_column(String(255), default="Auftragsstand gesichert")
    source: Mapped[str] = mapped_column(String(50), default="manual")
    snapshot_json: Mapped[str] = mapped_column(Text)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    order: Mapped[Order] = relationship(back_populates="revisions")


class OrderSection(Base):
    __tablename__ = "order_sections"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("order_sections.id"), nullable=True, index=True)
    source_quote_section_id: Mapped[int | None] = mapped_column(nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    section_number: Mapped[str | None] = mapped_column(String(50), nullable=True)

    order: Mapped[Order] = relationship(back_populates="sections")


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    section_id: Mapped[int | None] = mapped_column(ForeignKey("order_sections.id"), nullable=True, index=True)
    source_quote_item_id: Mapped[int | None] = mapped_column(nullable=True, index=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    position_number: Mapped[str] = mapped_column(String(50))
    gaeb_oz: Mapped[str | None] = mapped_column(String(100), nullable=True)
    position_type: Mapped[str] = mapped_column(String(30), default="normal")
    source_external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    short_text: Mapped[str] = mapped_column(Text)
    long_text: Mapped[str] = mapped_column(Text, default="")
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("1"))
    unit: Mapped[str] = mapped_column(String(50))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    include_in_total: Mapped[bool] = mapped_column(Boolean, default=True)
    # Nachtrag (seit 1.8.83, R4a Punkt 3): am Auftrag angelegt, nicht aus dem Angebot (app/orders.py::add_order_addendum()),
    # Positionsnummer "N1", "N2" … -- steht in jeder folgenden Rechnung und in der Schlussrechnung wie jede andere Position.
    # Freie Positionen ohne Auftragsbezug gibt es seither nur in Rechnungen aus Aufwand. Migration 3b8f1d6c9e24.
    is_addendum: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    order: Mapped[Order] = relationship(back_populates="items")
    calculation_snapshot: Mapped["OrderItemCalculationSnapshot | None"] = relationship(back_populates="order_item", cascade="all, delete-orphan", uselist=False)


class OrderItemCalculationSnapshot(Base):
    """Unveränderliche Kalkulationsbasis der beauftragten Position für AV/Nachkalkulation."""
    __tablename__ = "order_item_calculation_snapshots"
    __table_args__ = (UniqueConstraint("order_item_id", name="uq_order_item_calc_snapshot"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_item_id: Mapped[int] = mapped_column(ForeignKey("order_items.id"), index=True)
    site_time_minutes: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    workshop_time_minutes: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    labor_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    material_markup_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    equipment_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    subcontractor_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    other_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    overhead_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    risk_profit_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    effective_sale_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))

    order_item: Mapped[OrderItem] = relationship(back_populates="calculation_snapshot")
    materials: Mapped[list["OrderItemMaterialSnapshot"]] = relationship(back_populates="calculation", cascade="all, delete-orphan", order_by="OrderItemMaterialSnapshot.id")


class OrderItemMaterialSnapshot(Base):
    __tablename__ = "order_item_material_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    calculation_id: Mapped[int] = mapped_column(ForeignKey("order_item_calculation_snapshots.id"), index=True)
    article_number: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    name: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(50))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    waste_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    price_basis: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("1"))

    calculation: Mapped[OrderItemCalculationSnapshot] = relationship(back_populates="materials")


class Invoice(Base):
    """Rechnung zu einem Auftrag (seit 1.0.33). Ein Auftrag kann mehrere
    Rechnungen haben: Abschlagsrechnungen (pauschal oder nach Leistungsstand),
    eine Schlussrechnung, und ggf. Stornorechnungen zu bereits versendeten
    Rechnungen.

    invoice_number bleibt NULL, solange status='entwurf' -- die Nummer aus
    dem Nummernkreis wird erst beim Festschreiben vergeben (siehe
    finalize_and_send_invoice() in app/invoices.py und issue_number() in
    app/settings.py), damit verworfene Entwürfe keine Lücken in der
    Nummernfolge hinterlassen (GoBD-Anforderung an lückenlose Rechnungsnummern).
    Ab 'versendet' gilt die Rechnung als unveränderlich, genau wie ein Auftrag
    nach Beauftragung."""

    __tablename__ = "invoices"
    # Seit 1.8.77 eindeutig in der Datenbank wie die übrigen fünf Nummernkreise (Migration f3a8c2d6b190); Entwürfe ohne
    # Nummer (NULL) bleiben beliebig viele erlaubt. Stornorechnungen ziehen aus demselben Nummernkreis.
    __table_args__ = (UniqueConstraint("invoice_number", name="uq_invoice_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    invoice_type: Mapped[str] = mapped_column(String(30), index=True)  # 'abschlag_pauschal' | 'abschlag_leistungsstand' | 'schluss' | 'aufwand' | 'storno'
    # 'entwurf' | 'versendet' (festgeschrieben) | 'storniert'. Bis 1.8.77 auch 'bezahlt' -- seit 1.8.78 ist der Zahlstand
    # abgeleitet (offen, teilweise bezahlt, Einbehalt offen, bezahlt; app/payments.py), die Migration c7d41e9a2b63 setzte
    # jede bezahlte Rechnung auf 'versendet' mit einer übernommenen Zahlung.
    status: Mapped[str] = mapped_column(String(20), default="entwurf", index=True)
    # Rechnungsdatum (seit 1.8.75): im Entwurf der Tag des Anlegens, beim Festschreiben der Tag des Festschreibens in
    # Berliner Zeit (app/invoices.py::finalize_dates(), Befund 4a-4c); vorher blieb es der Tag des Entwurfs aus der Uhr
    # des Rechners (Server: UTC).
    invoice_date: Mapped[date] = mapped_column(Date, default=berlin_today)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Bis 1.8.77 der Tag von "bezahlt"; seit 1.8.78 nicht mehr geschrieben -- Nachweis der übernommenen Zahlung
    # (Payment.origin "uebernommen") und Rückweg der Migration c7d41e9a2b63.
    paid_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Leistungszeitraum (seit 1.8.74, Regel: jede Rechnung hat einen): Pflicht beim Festschreiben, Ende >= Beginn
    # (app/invoices.py::finalize_block_reason()); der Vorschlag (app/service_period.py) wird nie still eingetragen. Ein
    # Storno übernimmt den Zeitraum der stornierten Rechnung. Leer = vor 1.8.74 festgeschrieben (bleibt so). Migration
    # 9b4e2c7a1d58.
    service_period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    service_period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Nur Rechnung aus Aufwand: erster und letzter Arbeitstag der übernommenen Zeitbuchungen, beim Anlegen festgehalten --
    # Quelle des Vorschlags, denn welche Buchungen abgerechnet wurden, steht sonst nirgends (seit 1.8.74).
    billed_work_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    billed_work_to: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Bei invoice_type='storno': welche Rechnung wird hiermit storniert. Bewusst
    # nur als FK-Spalte, ohne eigene ORM-Relationship -- vermeidet Komplexität
    # durch die Selbstreferenz, wird bei Bedarf direkt abgefragt.
    storno_of_invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"), nullable=True, index=True)

    # Schnappschuss der Kunden-/Objektdaten zum Zeitpunkt des Versendens, wie beim Auftrag.
    customer_name: Mapped[str] = mapped_column(String(255))
    customer_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    customer_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    property_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    property_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Seit 1.12.0 (E-Rechnung E1): die Anschrift einzeln wie am Auftrag -- im Entwurf aus dem Auftrag, beim Festschreiben noch einmal von dort, beim Storno
    # von der stornierten Rechnung. Festgeschriebene Rechnungen von vor 1.12.0 leer.
    customer_street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    customer_city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    customer_country: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Seit 1.12.0: beim Festschreiben eingefroren -- ob die E-Rechnung Pflicht ist (app/e_rechnung.py::pflicht(): pflicht | keine_pflicht | ungeklaert),
    # mit Grund, USt-IdNr und Leitweg-ID des Kunden. Leer = vor 1.12.0 festgeschrieben bzw. Entwurf.
    e_rechnung: Mapped[str | None] = mapped_column(String(20), nullable=True)
    e_rechnung_grund: Mapped[str | None] = mapped_column(String(255), nullable=True)
    kunde_ust_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    kunde_leitweg_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Seit 1.8.79: der Kunde, zu dem die Rechnung gehört -- gesetzt beim Festschreiben (Kunde des Projekts, beim Storno der
    # Kunde der stornierten Rechnung), danach fest; im Entwurf leer (dann gilt der Kunde des Projekts,
    # app/payments.py::invoice_customer_id()). Zahlungen buchen nur auf Rechnungen dieses Kunden.
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), nullable=True, index=True)

    vat_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("19.00"))
    # Schnappschuss des gewählten Steuerschlüssels zum Erstellzeitpunkt (seit
    # 1.0.44) -- wie bei Skonto bewusst eingefroren statt live von TaxKey
    # nachgeladen: derselbe Grund, eine spätere Änderung des Hinweistexts
    # darf eine bereits versendete Rechnung nicht rückwirkend verändern.
    tax_key_id: Mapped[int | None] = mapped_column(
        ForeignKey("tax_keys.id", name="fk_invoices_tax_key_id"), nullable=True, index=True
    )
    tax_notice_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Nur bei invoice_type='abschlag_pauschal' genutzt -- direkt eingetragener Betrag, alleinige
    # Quelle der Wahrheit fuer den Rechnungsbetrag (compute_invoice_totals()). Seit 1.3.24 zusaetzlich
    # in EINER InvoiceItem-Zeile gespiegelt, damit PDF/Anzeige eine Position mit Beschreibung
    # zeigen koennen -- siehe InvoiceItem-Docstring, diese Zeile bleibt die massgebliche Zahl.
    lump_sum_net: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    progress_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Seit 1.8.11: "half_up" = Positionsbeträge, USt und Skonto werden kaufmännisch auf den Cent
    # gerundet (app/invoices.py::compute_invoice_totals()). Leer = vor 1.8.11 versendet: rechnet
    # unverändert wie damals, damit der Nachdruck dasselbe Dokument ergibt (Regel 5). Eine
    # Stornorechnung übernimmt die Regel des Originals. Migration 7e3c1b9a5d24.
    rounding_rule: Mapped[str | None] = mapped_column(String(20), nullable=True, default="half_up")

    intro_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    outro_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    outro_text_2: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Schnappschuss der Skonto-Regelung zum Erstellzeitpunkt (seit 1.0.41) --
    # bewusst auf der Rechnung eingefroren, nicht live von PaymentTerm
    # nachgeladen: eine spätere Änderung/Archivierung der Zahlungsbedingung
    # darf eine bereits versendete Rechnung nicht rückwirkend verändern.
    skonto_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    skonto_days: Mapped[int | None] = mapped_column(nullable=True)
    payment_terms_text_template: Mapped[str | None] = mapped_column(Text, nullable=True)

    caseworker_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    # Versand-Nachweis (seit 1.0.82) -- analog zu Reminder.email_sent_at/
    # email_sent_to: getrennt vom Rechnungsstatus selbst, eine Rechnung kann
    # finalisiert, aber noch nie oder mehrfach per E-Mail verschickt worden
    # sein (erneuter Versand z.B. falls der Kunde sie nicht erhalten hat).
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_sent_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Feste Fassung (seit 1.8.82, R4a Punkt 1): das PDF, beim Festschreiben im selben Commit erzeugt und in der Ablage abgelegt
    # (SentDocument mit SHA-256) -- danach nie neu erzeugt, Versand und Download nur von dort (app/invoices.py::
    # finalize_and_send_invoice(), app/sent_documents.py::frozen_version()). Einmal gesetzt, steht es fest (ORM-Sperre unten).
    # Leer: Entwurf, oder vor 1.8.82 festgeschrieben (dann wie bisher ab dem ersten Versand aus der Ablage). Migration
    # 6d1e8b3f2a47.
    pdf_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("sent_documents.id", name="fk_invoices_pdf_document_id"), nullable=True)
    # Zeitpunkt des Festschreibens (seit 1.8.83, R4a Punkt 5; naive UTC): der "letzte Stand" einer Position ist der der zuletzt
    # festgeschriebenen Rechnung (app/invoices.py::get_previous_cumulative_ist()), je Auftrag streng steigend (Festschreiben
    # unter der Sperre der Auftragszeile). Leer: Entwurf, oder vor 1.8.83 festgeschrieben -- dann zählen Rechnungsdatum und ID
    # wie bisher, hinter jeder späteren. Migration 3b8f1d6c9e24.
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Seit 1.8.86 (R4b Punkt 6): eine Rechnung aus Aufwand schließt einen Auftrag nach Aufwand (Schnellauftrag, Auftragssumme 0 €)
    # ab -- er zählt dann als vollständig abgerechnet wie nach einer Schlussrechnung (app/invoices.py::closing_invoices()).
    # Nur die Vorgabe der Datenbank, keine in Python: Migrationsproben älterer Stände schreiben Bestand per Core-Insert mit dieser
    # Tabelle -- eine Python-Vorgabe stünde dort in Tabellen ohne die Spalte. Vor dem ersten Flush ist der Wert leer (= nein).
    closes_order: Mapped[bool] = mapped_column(Boolean, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    order: Mapped["Order"] = relationship(back_populates="invoices")
    customer: Mapped["Customer | None"] = relationship()  # seit 1.8.79, siehe customer_id
    pdf_document: Mapped["SentDocument | None"] = relationship(foreign_keys=[pdf_document_id])  # seit 1.8.82
    items: Mapped[list["InvoiceItem"]] = relationship(back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceItem.sort_order, InvoiceItem.id")
    # Seit 1.8.85 (R4b): die Abzüge einer Schlussrechnung (Endrechnung), beim Festschreiben eingefroren -- siehe InvoiceDeduction.
    deductions: Mapped[list["InvoiceDeduction"]] = relationship(
        foreign_keys="InvoiceDeduction.invoice_id", cascade="all, delete-orphan", order_by="InvoiceDeduction.sort_order, InvoiceDeduction.id")
    reminders: Mapped[list["Reminder"]] = relationship(back_populates="invoice", cascade="all, delete-orphan", order_by="Reminder.level, Reminder.id")


class InvoiceItem(Base):
    """Rechnungsposition.

    invoice_type='abschlag_pauschal' (seit 1.3.24, vorher gar keine Position -- siehe CLAUDE.md
    "Pauschale Abschlagsrechnung ohne Positionstabelle") trägt GENAU EINE Zeile, die eine REINE
    PROJEKTION von Invoice.lump_sum_net/progress_description ist -- niemals eine eigenständige,
    unabhängig editierbare Position. _sync_lump_sum_pauschal_item() in app/invoices.py hält sie
    synchron; add_invoice_item()/update_invoice_item()/remove_invoice_item() lehnen jede Änderung
    an dieser Zeile über den allgemeinen Positionsweg ab. compute_invoice_totals() liest für
    diesen Typ weiterhin ausschließlich lump_sum_net, nie eine Positionssumme -- die Zeile dient
    ausschließlich der Anzeige (PDF/API), niemals der Betragsberechnung. Bei
    'abschlag_leistungsstand'/'schluss'/'storno' dagegen die normale, mehrzeilige Positionsliste.

    Soll/Ist-Mechanik: soll_quantity kommt informativ aus der Auftragsposition
    (source_order_item_id) und ändert sich nicht. ist_quantity ist der
    KUMULIERTE Stand zum Zeitpunkt DIESER Rechnung (z.B. "80 von 100 m²
    insgesamt fertig"), nicht nur der Anteil dieser Rechnung. billed_quantity/
    billed_total sind die Differenz zum kumulierten Stand der letzten
    vorherigen, bereits versendeten Rechnung für dieselbe Auftragsposition --
    das, was auf DIESER Rechnung tatsächlich in Rechnung gestellt wird (siehe
    berechne_abgerechnete_menge() in app/invoices.py). Bei neuen Positionen
    ohne Auftragsbezug (Nachträge) ist source_order_item_id NULL und die
    komplette ist_quantity wird abgerechnet, da es keinen vorherigen Stand
    gibt.

    Positionen mit ist_quantity=0 werden auf der Rechnung selbst nicht
    angezeigt (siehe PDF-/Anzeigelogik), bleiben aber für die Soll/Ist-Historie
    in der Datenbank bestehen."""

    __tablename__ = "invoice_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    source_order_item_id: Mapped[int | None] = mapped_column(ForeignKey("order_items.id"), nullable=True, index=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    position_number: Mapped[str] = mapped_column(String(50))
    gaeb_oz: Mapped[str | None] = mapped_column(String(100), nullable=True)
    short_text: Mapped[str] = mapped_column(Text)
    long_text: Mapped[str] = mapped_column(Text, default="")
    unit: Mapped[str] = mapped_column(String(50))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    soll_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    ist_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    billed_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    billed_total: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))

    invoice: Mapped[Invoice] = relationship(back_populates="items")


class InvoiceDeduction(Base):
    """Abzug einer Schlussrechnung (Endrechnung, seit 1.8.85, R4b Punkt 2, docs/archiv/befund-vor-echtbetrieb.md "Umsetzung
    R4b"): eine festgeschriebene, nicht stornierte Abschlagsrechnung (pauschal oder nach Leistungsstand) oder Rechnung aus Aufwand
    desselben Auftrags, die die Schlussrechnung mit Netto, USt und Brutto abzieht. Die Zeilen entstehen beim Festschreiben der
    Schlussrechnung unter der Sperre der Auftragszeile (im Entwurf rechnet der Abzug mit den gerade gültigen Rechnungen) und sind
    danach unveränderlich (ORM-Sperre unten) -- so bleibt der Betrag einer festgeschriebenen Schlussrechnung derselbe, auch wenn
    nach ihrem Storno ein Abschlag storniert wird. Beträge stehen nicht hier: sie ergeben sich aus der abgezogenen Rechnung, die
    selbst unveränderlich ist (Regel 19). Rechnungsbetrag = Gesamtleistung − Abzüge (app/invoices.py::final_breakdown())."""

    __tablename__ = "invoice_deductions"
    __table_args__ = (UniqueConstraint("invoice_id", "deducted_invoice_id", name="uq_invoice_deduction"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    deducted_invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    # Seit 1.8.86 (R4b Punkt 4): Zahlungshinweis "Stand <Tag des Festschreibens>" -- was an der abgezogenen Rechnung beim
    # Festschreiben noch offen war (einschließlich Einbehalt) und wie viel davon Einbehalt. Eingefroren wie die Zeile selbst;
    # leer bei Zeilen von 1.8.85 (dann ohne Zahlungshinweis).
    open_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    retained_open: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    deducted_invoice: Mapped[Invoice] = relationship(foreign_keys=[deducted_invoice_id])


class ReminderLevel(Base):
    """Mahnstufen-Einstellung (seit 1.0.53) -- bis zu drei konfigurierbare
    Stufen (1./2./3. Mahnung), jede einzeln über `active` aktivierbar,
    damit frei wählbar bleibt, wie viele Stufen tatsächlich genutzt werden
    (Klärung dazu: "bis 3 Stufen, aber auswählbar wie viele man
    tatsächlich nutzt").

    days_after_previous_step ist seit 1.8.79 (Z2a, "je Stufe eine Zahl") die
    Zahlungsfrist dieser Stufe in Tagen ab dem Mahndatum (Tag des
    Festschreibens): die Frist der Mahnung endet Mahndatum + Tage. Die erste
    Stufe ist ab dem Tag nach der Fälligkeit der Rechnung möglich, jede weitere
    ab dem Tag nach dem Ende der Frist der vorigen (app/reminders.py::
    compute_reminder_status()). Bis 1.8.78 hieß die Zahl "Tage, ab denen diese
    Stufe fällig wird" (ab Fälligkeit bzw. ab der vorigen Mahnung) und war
    zugleich die Frist -- der Spaltenname stammt von dort.

    fee_amount ist die Mahngebühr dieser Stufe in Euro. Bewusst ohne
    eigenen Steuersatz: Mahngebühren gelten umsatzsteuerlich in der Regel
    als Schadensersatz, nicht als Leistung, und werden daher hier als
    eigene, umsatzsteuerfreie Position geführt -- das ist eine bewusste
    fachliche Voreinstellung, keine verbindliche Steuerauskunft; bitte im
    Zweifel mit eurem Steuerberater abstimmen."""

    __tablename__ = "reminder_levels"

    id: Mapped[int] = mapped_column(primary_key=True)
    level: Mapped[int] = mapped_column(index=True)  # 1, 2 oder 3
    label: Mapped[str] = mapped_column(String(120))
    days_after_previous_step: Mapped[int] = mapped_column(default=7)
    fee_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    text_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    # E-Mail-Textbausteine (seit 1.0.74) -- bewusst getrennt von
    # text_template (das für den PDF-Inhalt gilt): die E-Mail selbst soll
    # eine kurze, eigenständige Nachricht sein, die Details stehen im
    # PDF-Anhang. NULL bedeutet "noch nicht angepasst", die
    # Versandfunktion nutzt dann einen eingebauten Standardtext -- so
    # bleibt die Spalte nullable (kein server_default nötig) und trotzdem
    # funktioniert der Versand auch ohne manuelle Anpassung sofort.
    email_subject_template: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_body_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Reminder(Base):
    """Mahnung zu einer überfälligen Rechnung (seit 1.0.53). Analog zu
    Invoice: reminder_number bleibt NULL, solange status='entwurf', wird
    erst beim Finalisieren aus dem Nummernkreis vergeben (siehe
    finalize_reminder() in app/reminders.py) -- aus demselben GoBD-Grund
    wie bei Rechnungen (lückenlose Nummernfolge, kein verworfener Entwurf
    hinterlässt eine Lücke).

    Bewusst keine eigene Positionsliste und keine eigenen
    Kunden-/Objektadress-Schnappschüsse: eine Mahnung bezieht sich auf
    genau eine bereits versendete (und damit unveränderliche) Rechnung --
    Kunden-/Objektdaten werden direkt über invoice bezogen. outstanding_amount
    und fee_amount sind trotzdem als Schnappschuss auf der Mahnung selbst
    festgehalten (nicht live aus ReminderLevel/Invoice berechnet) -- eine
    spätere Änderung der Mahngebühr in den Einstellungen darf eine bereits
    versendete Mahnung nicht rückwirkend verändern."""

    __tablename__ = "reminders"
    # Seit 1.8.77 eindeutig in der Datenbank (Migration f3a8c2d6b190); Entwürfe ohne Nummer (NULL) bleiben erlaubt.
    __table_args__ = (UniqueConstraint("reminder_number", name="uq_reminder_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    reminder_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    level: Mapped[int] = mapped_column(index=True)  # 1, 2 oder 3
    status: Mapped[str] = mapped_column(String(20), default="entwurf", index=True)  # 'entwurf' | 'versendet'
    # Seit 1.8.79 (Z2a): im Entwurf der Tag des Anlegens, beim Festschreiben der Tag des Festschreibens (Berlin); die Frist
    # (new_due_date) rückt mit -- im Entwurf trägt der Abstand beider die Zahlungsfrist in Tagen.
    reminder_date: Mapped[date] = mapped_column(Date, default=berlin_today)  # seit 1.8.75 Berlin (Regel 20)
    new_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    outstanding_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))  # seit 1.8.78 der mahnfähige
    fee_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Seit 1.8.79 (Z2a Nr. 4): Aufstellung des gemahnten Betrags als kanonisches JSON -- Brutto, je Zahlung Eingangsdatum und
    # Betrag, Skonto, Einbehalt (der abgezogene Teil), mahnfähig (= outstanding_amount). Beim Anlegen und beim Festschreiben
    # unter der Sperre aus dem Zahlstand geschrieben (app/reminders.py::amounts_snapshot()), danach fest wie der Betrag. Leer
    # bei Mahnungen von vor 1.8.79: die zeigen nur den offenen Betrag.
    amounts_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Seit 1.8.80 (Vorgabe Z2b "Vorweg" 2): eine festgeschriebene Mahnung, die nie hinausging (weder versendet noch zugestellt),
    # wird durch eine neue derselben Stufe ersetzt -- beim Festschreiben der neuen bekommt sie deren ID hier
    # (app/reminders.py::finalize_and_send_reminder()). Danach geht sie nicht mehr hinaus.
    replaced_by_id: Mapped[int | None] = mapped_column(ForeignKey("reminders.id"), nullable=True, index=True)
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Seit 1.8.80 (Z2b Nr. 5 und 6): im Entwurf bewusst übernommen -- die Gebühr (fee_amount, vorgeschlagen aus der Stufe) und die
    # Pauschale nach § 288 Abs. 5 BGB. Erst beim Festschreiben entsteht daraus eine Nebenforderung (InvoiceCharge); nicht
    # übernommen heißt keine. Nur bei eingeschalteten Mahngebühren (GeneralSettings.dunning_charges_enabled). Nur server_default:
    # ein Insert ohne die Spalten (Bestand, Migrationsproben älterer Stände) bleibt gültig.
    fee_accepted: Mapped[bool] = mapped_column(Boolean, server_default="0")
    flat_fee_accepted: Mapped[bool] = mapped_column(Boolean, server_default="0")
    # Seit 1.8.81 (Z2b Punkt 7): Verzugszinsen im Entwurf bewusst übernommen -- berechnet bis zum Mahndatum, beim Festschreiben
    # frisch unter der Sperre (app/default_interest.py::interest_proposal()) und dann eine Nebenforderung.
    interest_accepted: Mapped[bool] = mapped_column(Boolean, server_default="0")
    # Versand-Nachweis (seit 1.0.74) -- getrennt von status='versendet'
    # (das die fachliche Finalisierung/Nummernvergabe meint, siehe oben):
    # eine Mahnung kann finalisiert, aber noch nie oder mehrfach per E-Mail
    # verschickt worden sein (z.B. erneuter Versand, falls der Kunde sie
    # nicht erhalten hat). email_sent_to hält bewusst die tatsächlich
    # genutzte Adresse fest (kann vor dem Versand manuell korrigiert
    # worden sein), nicht nur einen Verweis auf die Kundenstammdaten.
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_sent_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    invoice: Mapped[Invoice] = relationship(back_populates="reminders")


class Payment(Base):
    """Zahlungseingang eines Kunden (seit 1.8.78, Zahlungsstufe Z1, docs/archiv/zahlungen.md): Eingangsdatum, Betrag, Notiz.
    Zugeordnet wird er in PaymentAllocation auf eine oder mehrere festgeschriebene Rechnungen desselben Kunden; was nicht
    zugeordnet ist, bleibt als Rest am Kunden (app/payments.py::customer_payments()) und lässt sich später zuordnen.

    Unveränderlich und nie gelöscht (ORM-Sperre am Ende der Datei). Korrektur nur als Gegenbuchung: eine zweite Zeile mit
    reverses_payment_id auf diese, dem Betrag mit umgekehrtem Vorzeichen und einer Begründung (reason) -- höchstens eine je
    Zahlung (UNIQUE). origin "uebernommen": aus dem Status "bezahlt" bis 1.8.77 übernommen (Migration c7d41e9a2b63), Betrag =
    Brutto, Eingangsdatum = das damalige bezahlt-Datum. created_by_user_id ohne Fremdschlüssel wie bei der Abnahme (Benutzer
    löschen, Befund 1.8.13); "erfasst von" setzt der Server aus der Anmeldung."""

    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("reverses_payment_id", name="uq_payment_reverses"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    received_on: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin: Mapped[str] = mapped_column(String(20), default="erfasst")  # 'erfasst' | 'uebernommen'
    reverses_payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"), nullable=True, index=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System")


class PaymentAllocation(Base):
    """Zuordnung einer Zahlung auf eine Rechnung bzw. ein Abzug an ihr (seit 1.8.78): kind "zahlung" (Teil des Betrags der
    Zahlung), "skonto" oder "einbehalt" (Abzüge -- kein Geld aus der Zahlung, mit ihr gebucht und mit ihr zurückgenommen).
    Je Rechnung, nie gespeichert: offen = Brutto − Zahlungen − Skonto, mahnfähig = offen − Einbehalt
    (app/payments.py::invoice_payment_state()).

    Unveränderlich und nie gelöscht; Korrektur nur als Gegenbuchung (reverses_allocation_id, Betrag negativ, Begründung),
    höchstens eine je Eintrag (UNIQUE).

    Seit 1.8.81 (Z2b Punkt 8) kind "nebenforderung": Teil der Zahlung auf eine Nebenforderung der Rechnung (charge_id, eine
    InvoiceCharge derselben Rechnung) -- nach § 367 BGB vorgeschlagen (erst Kosten, dann Zinsen, dann die Rechnung). Sie mindert
    die Nebenforderung, nicht den Zahlstand der Rechnung; ihre Gegenbuchung trägt dieselbe charge_id."""

    __tablename__ = "payment_allocations"
    __table_args__ = (UniqueConstraint("reverses_allocation_id", name="uq_payment_allocation_reverses"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # 'zahlung' | 'skonto' | 'einbehalt' | 'nebenforderung' (seit 1.8.81)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    charge_id: Mapped[int | None] = mapped_column(ForeignKey("invoice_charges.id"), nullable=True, index=True)
    reverses_allocation_id: Mapped[int | None] = mapped_column(
        ForeignKey("payment_allocations.id"), nullable=True, index=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System")


class PaymentRefundSource(Base):
    """Teil eines Zahlungsausgangs (Erstattung), der den nicht zugeordneten Rest einer Zahlung desselben Kunden erstattet (seit
    1.8.93, Nacharbeit R4c Punkt 3, app/payments.py::book_customer_refund()): der Rest der Zahlung (source_payment_id) sinkt um
    amount, und der Zahlungsausgang (refund_payment_id, negativer Betrag) ist damit zugeordnet. Gilt, solange der Zahlungsausgang
    nicht zurückgenommen ist -- zurückgenommen wird er nur als Ganzes (reverse_payment()), danach ist der Rest wieder offen. Die
    Zahlung selbst lässt sich nicht zurücknehmen, solange ein geltender Zahlungsausgang aus ihrem Rest erstattet.

    Unveränderlich und nie gelöscht (ORM-Sperre am Ende der Datei); höchstens eine Zeile je Zahlungsausgang und Zahlung (UNIQUE).
    created_by_user_id ohne Fremdschlüssel wie bei der Zahlung."""

    __tablename__ = "payment_refund_sources"
    __table_args__ = (UniqueConstraint("refund_payment_id", "source_payment_id", name="uq_payment_refund_source"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    refund_payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"), index=True)
    source_payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System")


class InvoiceCharge(Base):
    """Nebenforderung zu einer Rechnung (seit 1.8.80, Zahlungsstufe Z2b Nr. 4, app/dunning_charges.py): Mahngebühr, Pauschale
    nach § 288 Abs. 5 BGB (und ab Punkt 7 Verzugszinsen). Nie Teil des Rechnungsbetrags und ohne Umsatzsteuer -- die Rechnung,
    ihr Zahlstand (app/payments.py) und ihr PDF bleiben unverändert; jede Mahnung zeigt die Nebenforderungen aufsummiert.
    reminder_id: die Mahnung, mit deren Festschreiben sie entstand.

    Unveränderlich und nie gelöscht (ORM-Sperre am Ende der Datei). Korrektur oder Erlass nur als Gegenbuchung: eine zweite
    Zeile mit reverses_charge_id auf diese, umgekehrtem Vorzeichen und Begründung -- höchstens eine je Nebenforderung (UNIQUE).
    created_by_user_id ohne Fremdschlüssel wie bei der Zahlung.

    Seit 1.8.81 (Z2b Punkt 7) kind "zinsen": Verzugszinsen für period_start bis period_end (beide eingeschlossen), die Berechnung
    eingefroren in calculation_json (je Abschnitt von, bis, Hauptbetrag, Basiszinssatz, Zuschlag, Tage, Zinsen exakt;
    app/default_interest.py). Zahlungen darauf: PaymentAllocation kind "nebenforderung"."""

    __tablename__ = "invoice_charges"
    __table_args__ = (UniqueConstraint("reverses_charge_id", name="uq_invoice_charge_reverses"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # 'gebuehr' | 'pauschale' | 'zinsen' (seit 1.8.81)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    reminder_id: Mapped[int | None] = mapped_column(ForeignKey("reminders.id"), nullable=True, index=True)
    reverses_charge_id: Mapped[int | None] = mapped_column(ForeignKey("invoice_charges.id"), nullable=True, index=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    calculation_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System")


class InvoiceDefaultStart(Base):
    """Verzugsbeginn einer Rechnung (seit 1.8.80, Zahlungsstufe Z2b Nr. 6/7, app/dunning_charges.py): vom Büro bestätigt -- der
    Vorschlag (Zugang der ersten Mahnung; bei Kunden, die keine Verbraucher sind, spätestens 30 Tage nach Fälligkeit und Zugang
    der Rechnung) oder abweichend mit Begründung. starts_on ist der erste Tag im Verzug; basis sagt, woraus er folgt ("mahnung",
    "dreissig_tage", "von_hand"), source_text beschreibt den Vorschlag so, wie das Büro ihn sah (proposal_on sein Datum).

    Höchstens einer je Rechnung gilt (geprüft unter der Sperre der Auftragszeile). Nach dem Speichern unveränderlich, nie
    gelöscht (ORM-Sperre am Ende der Datei); Korrektur nur durch Verwerfen mit Begründung -- solange keine Pauschale an der
    Rechnung gilt -- und einen neuen Eintrag."""

    __tablename__ = "invoice_default_starts"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    starts_on: Mapped[date] = mapped_column(Date)
    basis: Mapped[str] = mapped_column(String(20))  # 'mahnung' | 'dreissig_tage' | 'von_hand'
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposal_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System")
    discarded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    discarded_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    discarded_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    discard_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class BaseInterestRate(Base):
    """Basiszinssatz nach § 247 BGB je Halbjahr (seit 1.8.81, Zahlungsstufe Z2b Punkt 7, app/default_interest.py). Eine Zeile gilt
    vom half_year_start (1. Januar oder 1. Juli -- zu diesen Tagen verändert sich der Satz, § 247 Abs. 1 S. 2 BGB) bis zum Ende
    dieses Halbjahres; fehlt ein Halbjahr oder ist sein Satz nicht geprüft, gibt es für Zinszeiträume darin keinen Vorschlag.
    rate_percent in Prozent, auch negativ. Pflege nur Admin, mit "geprüft am/durch" wie die Klauseln der Vertragsgrundlagen:
    ändert sich der Satz ohne neue Prüfangabe, fällt die Prüfung weg. Gebuchte Zinsen behalten den Satz ihrer Berechnung
    (InvoiceCharge.calculation_json). Keine vorgegebenen Werte -- Zeilen entstehen beim Speichern."""

    __tablename__ = "base_interest_rates"
    __table_args__ = (UniqueConstraint("half_year_start", name="uq_base_interest_rate_half_year"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    half_year_start: Mapped[date] = mapped_column(Date)
    rate_percent: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    reviewed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DunningLegalText(Base):
    """Rechtstext zu Verzug, Verzugszinsen und Pauschale (seit 1.8.81, Zahlungsstufe Z2b Punkt 9, app/dunning_texts.py): je
    text_key ein Text, gepflegt nur vom Admin, mit "geprüft am/durch" wie die Klauseln. Die Mahnung druckt ihn nur geprüft und nur,
    wenn sie das Thema nennt (Verzug bestätigt, Zinsen, Pauschale) -- ungeprüft nicht, der Entwurf warnt. Beim Festschreiben
    eingefroren in der Aufstellung der Mahnung (Reminder.amounts_json). Zeilen entstehen beim ersten Speichern, kein Seeding."""

    __tablename__ = "dunning_legal_texts"
    __table_args__ = (UniqueConstraint("text_key", name="uq_dunning_legal_text_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    text_key: Mapped[str] = mapped_column(String(20))  # 'verzug' | 'zinsen' | 'pauschale'
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class WorkPreparation(Base):
    """Arbeitsvorbereitung eines beauftragten Auftrags."""
    __tablename__ = "work_preparations"
    __table_args__ = (UniqueConstraint("order_id", name="uq_work_preparation_order"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    status: Mapped[str] = mapped_column(String(50), default="offen", index=True)
    planned_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    planned_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    site_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    material_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    order: Mapped[Order] = relationship()
    employees: Mapped[list["WorkPreparationEmployee"]] = relationship(back_populates="preparation", cascade="all, delete-orphan", order_by="WorkPreparationEmployee.id")
    tasks: Mapped[list["WorkPreparationTask"]] = relationship(back_populates="preparation", cascade="all, delete-orphan", order_by="WorkPreparationTask.sort_order, WorkPreparationTask.id")
    materials: Mapped[list["WorkPreparationMaterial"]] = relationship(back_populates="preparation", cascade="all, delete-orphan", order_by="WorkPreparationMaterial.id")


class WorkPreparationEmployee(Base):
    __tablename__ = "work_preparation_employees"
    __table_args__ = (UniqueConstraint("preparation_id", "employee_id", name="uq_work_prep_employee"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    preparation_id: Mapped[int] = mapped_column(ForeignKey("work_preparations.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    role: Mapped[str | None] = mapped_column(String(120), nullable=True)
    planned_hours: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    preparation: Mapped[WorkPreparation] = relationship(back_populates="employees")
    employee: Mapped["Employee"] = relationship()


class WorkPreparationTask(Base):
    __tablename__ = "work_preparation_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    preparation_id: Mapped[int] = mapped_column(ForeignKey("work_preparations.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(40), default="offen", index=True)
    priority: Mapped[str] = mapped_column(String(30), default="normal")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    assigned_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    preparation: Mapped[WorkPreparation] = relationship(back_populates="tasks")
    assigned_employee: Mapped["Employee | None"] = relationship()


class WorkPreparationMaterial(Base):
    __tablename__ = "work_preparation_materials"

    id: Mapped[int] = mapped_column(primary_key=True)
    preparation_id: Mapped[int] = mapped_column(ForeignKey("work_preparations.id"), index=True)
    source_material_snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("order_item_material_snapshots.id"), nullable=True, index=True)
    source_order_item_id: Mapped[int | None] = mapped_column(ForeignKey("order_items.id"), nullable=True, index=True)
    article_number: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    name: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(50))
    calculated_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    planned_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(40), default="bedarf", index=True)
    supplier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    preparation: Mapped[WorkPreparation] = relationship(back_populates="materials")


class Supplier(Base):
    """Lieferanten-Stammdaten für Einkauf, Arbeitsvorbereitung und spätere Belegverarbeitung."""
    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("supplier_number", name="uq_supplier_number"),
        UniqueConstraint("legacy_address_number", name="uq_supplier_legacy_address_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    contact_person: Mapped[str | None] = mapped_column(String(255), nullable=True)
    street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    country: Mapped[str] = mapped_column(String(120), default="Deutschland")
    phone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_number_at_supplier: Mapped[str | None] = mapped_column(String(100), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    # Seit dem Adressimport aus dem Altsystem (siehe CLAUDE.md) -- dieselbe Bedeutung wie
    # Customer.legacy_address_number/import_run_id.
    legacy_address_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    import_run_id: Mapped[int | None] = mapped_column(ForeignKey("import_runs.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ImportRun(Base):
    """Ein Lauf des Adressimports aus dem Altsystem (siehe CLAUDE.md "Adressimport aus dem
    Altsystem"). Jeder dabei erzeugte Customer/Supplier sowie jede ImportedAddress-Zeile
    trägt diese id -- damit lässt sich ein Lauf sowohl nachvollziehen als auch (solange an
    den erzeugten Kunden/Lieferanten noch nichts hängt) vollständig rückgängig machen."""

    __tablename__ = "import_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_filename: Mapped[str] = mapped_column(String(255))
    created_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    row_count_total: Mapped[int] = mapped_column(default=0)
    row_count_customers: Mapped[int] = mapped_column(default=0)
    row_count_suppliers: Mapped[int] = mapped_column(default=0)
    row_count_unassigned: Mapped[int] = mapped_column(default=0)
    row_count_skipped_duplicates: Mapped[int] = mapped_column(default=0)
    # "completed" | "reverted" -- ein Lauf im Vorschau-Zustand (noch nicht bestätigt)
    # existiert nur als ImportedAddress-Zeilen mit status="previewing", siehe dort;
    # eine ImportRun-Zeile entsteht erst mit der Bestätigung.
    status: Mapped[str] = mapped_column(String(20), default="completed")
    reverted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    rows: Mapped[list["ImportedAddress"]] = relationship(back_populates="import_run", order_by="ImportedAddress.id")


class ImportedAddress(Base):
    """Eine Zeile aus einer importierten Altsystem-Adressdatei -- sowohl während der
    Vorschau (status="previewing", vor Bestätigung, noch ohne ImportRun) als auch danach
    dauerhaft als Ablage: für Kunden/Lieferanten-Zeilen als Herkunftsnachweis, für nicht
    zuordenbare Zeilen (classification="unassigned") als die in CLAUDE.md beschriebene
    Arbeitsliste, bis sie manuell aufgelöst werden. Bleibt auch nach dem Auflösen/Verwerfen
    bestehen (nie gelöscht außer beim Rückgängigmachen des ganzen Laufs) -- sonst würde ein
    erneuter Import derselben Datei dieselbe Adressnummer fälschlich als neu erkennen."""

    __tablename__ = "imported_addresses"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_run_id: Mapped[int | None] = mapped_column(ForeignKey("import_runs.id"), nullable=True, index=True)
    row_number: Mapped[int] = mapped_column()
    legacy_address_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    customer_number_raw: Mapped[str | None] = mapped_column(String(50), nullable=True)
    supplier_number_raw: Mapped[str | None] = mapped_column(String(50), nullable=True)
    salutation: Mapped[str | None] = mapped_column(String(50), nullable=True)
    title: Mapped[str | None] = mapped_column(String(80), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    country: Mapped[str | None] = mapped_column(String(120), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    fax: Mapped[str | None] = mapped_column(String(80), nullable=True)
    mobile: Mapped[str | None] = mapped_column(String(80), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_2: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # "customer" | "supplier" | "unassigned" | "duplicate" | "invalid"
    classification: Mapped[str] = mapped_column(String(20))
    # "previewing" | "confirmed" -- previewing-Zeilen ohne Bestätigung werden vor dem
    # Erzeugen einer neuen Vorschau verworfen (siehe app/address_import.py), zählen daher
    # nie für die Wiedererkennung bereits importierter Adressnummern.
    status: Mapped[str] = mapped_column(String(20), default="previewing")
    validation_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Nur für classification="unassigned": Ergebnis der manuellen Bearbeitung der
    # Arbeitsliste. None = noch offen (erscheint in der Arbeitsliste).
    resolution: Mapped[str | None] = mapped_column(String(30), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), nullable=True)
    created_supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True)
    created_property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    import_run: Mapped["ImportRun | None"] = relationship(back_populates="rows")


class OperationalResource(Base):
    """Planbare Ressource wie Fahrzeug, Maschine, Anhänger oder Gerät."""
    __tablename__ = "operational_resources"
    __table_args__ = (UniqueConstraint("resource_number", name="uq_operational_resource_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    resource_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    resource_type: Mapped[str] = mapped_column(String(50), default="Maschine", index=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    manufacturer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    identifier: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    # seit 1.9.280 (Stufe 6, R5c, Punkt 2): kurzer Name auf der Plantafel (Chip in „Aufträge“), leer = der Name
    kurzname: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Seit 1.9.161: das Postfach dieses Geräts (Kran-Kalender), Pflege nur Admin (Einstellungen -> Outlook-Kalender). Einträge dort hängen am Gerät und belegen es. Eindeutig und klein geschrieben;
    # dass keine Adresse zugleich an einem Konto steht, prüft app/outlook_calendar_sync.py::postfach_pruefen().
    outlook_mailbox: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Team(Base):
    """Stamm-Kolonne/Team für spätere Planungstafel und Arbeitsvorbereitung."""
    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("team_number", name="uq_team_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    team_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(160), index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    employees: Mapped[list["TeamEmployee"]] = relationship(back_populates="team", cascade="all, delete-orphan", order_by="TeamEmployee.id")
    resources: Mapped[list["TeamResource"]] = relationship(back_populates="team", cascade="all, delete-orphan", order_by="TeamResource.id")


class TeamEmployee(Base):
    __tablename__ = "team_employees"
    __table_args__ = (UniqueConstraint("team_id", "employee_id", name="uq_team_employee"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    # role ist reiner Anzeigetext ("Rolle im Team, z. B. Vorarbeiter") und wird als Schnappschuss
    # in die Arbeitsvorbereitung kopiert -- bewusst KEINE Rechtegrundlage. Dafür seit 1.7.12
    # is_crew_leader: ein Monteur mit diesem Kennzeichen darf für die Kolonne gruppenbuchen
    # (app/routers/time_tracking.py::_require_crew_leader()). Mehrere je Team erlaubt (Vertretung).
    role: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_crew_leader: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    team: Mapped[Team] = relationship(back_populates="employees")
    employee: Mapped["Employee"] = relationship()


class TeamResource(Base):
    __tablename__ = "team_resources"
    __table_args__ = (UniqueConstraint("team_id", "resource_id", name="uq_team_resource"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("operational_resources.id"), index=True)
    role: Mapped[str | None] = mapped_column(String(120), nullable=True)

    team: Mapped[Team] = relationship(back_populates="resources")
    resource: Mapped[OperationalResource] = relationship()


class WorkPreparationTeamAssignment(Base):
    """Einer AV zugewiesenes Team. Besetzung wird beim Zuweisen in Snapshot-Tabellen festgehalten."""
    __tablename__ = "work_preparation_team_assignments"
    __table_args__ = (UniqueConstraint("preparation_id", "team_id", name="uq_work_prep_team"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    preparation_id: Mapped[int] = mapped_column(ForeignKey("work_preparations.id"), index=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    team_name_snapshot: Mapped[str] = mapped_column(String(160))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    team: Mapped[Team] = relationship()
    employees: Mapped[list["WorkPreparationTeamEmployee"]] = relationship(cascade="all, delete-orphan", order_by="WorkPreparationTeamEmployee.id")
    resources: Mapped[list["WorkPreparationTeamResource"]] = relationship(cascade="all, delete-orphan", order_by="WorkPreparationTeamResource.id")


class WorkPreparationTeamEmployee(Base):
    __tablename__ = "work_preparation_team_employees"
    __table_args__ = (UniqueConstraint("assignment_id", "employee_id", name="uq_work_prep_team_employee"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("work_preparation_team_assignments.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    employee_name_snapshot: Mapped[str] = mapped_column(String(255))
    role_snapshot: Mapped[str | None] = mapped_column(String(120), nullable=True)
    employee: Mapped["Employee"] = relationship()


class WorkPreparationTeamResource(Base):
    __tablename__ = "work_preparation_team_resources"
    __table_args__ = (UniqueConstraint("assignment_id", "resource_id", name="uq_work_prep_team_resource"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("work_preparation_team_assignments.id"), index=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("operational_resources.id"), index=True)
    resource_name_snapshot: Mapped[str] = mapped_column(String(255))
    resource_type_snapshot: Mapped[str] = mapped_column(String(50))
    role_snapshot: Mapped[str | None] = mapped_column(String(120), nullable=True)
    resource: Mapped[OperationalResource] = relationship()


class PlanningSlot(Base):
    """Zeitlicher Einsatz in der zentralen Planungstafel. Ein Auftrag kann mehrere Einsätze haben, auch mehrere getrennte Zeitblöcke
    derselben Kolonne.

    Seit 1.9.233 (Stufe 6, R3a, Punkt 2): die Personen stehen am Einsatz selbst (besetzung, PlanningSlotEmployee) -- bis 1.9.232 kamen sie
    aus dem Schnappschuss der Kolonnen-Zuweisung an der Arbeitsvorbereitung (für alle Einsätze dieser Kolonne derselbe). team_assignment_id
    nennt die Kolonne des Einsatzes; leer = „ohne Kolonne“ (Personen einzeln gewählt).
    """
    __tablename__ = "planning_slots"

    id: Mapped[int] = mapped_column(primary_key=True)
    preparation_id: Mapped[int] = mapped_column(ForeignKey("work_preparations.id"), index=True)
    team_assignment_id: Mapped[int | None] = mapped_column(ForeignKey("work_preparation_team_assignments.id"), index=True, nullable=True)
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(40), default="vorlaeufig", index=True)  # seit 1.9.235 vorlaeufig | fest (app/planning.py::EINSATZ_STATUS)
    # seit 1.9.240 (Stufe 6, R3b, Punkt 2): baustelle | kranvermietung (app/planning.py::EINSATZ_ARTEN); fest ab dem Anlegen
    art: Mapped[str] = mapped_column(String(20), default="baustelle", server_default="baustelle")
    # seit 1.11.67 (W1 Variante A, K-1): Uhrzeit von–bis -- nur an einer Kranvermietung mit genau einem Tag, beide oder keine; leer = ganztägig
    # (app/kran_uhrzeit.py)
    zeit_von: Mapped[dt_time | None] = mapped_column(Time, nullable=True)
    zeit_bis: Mapped[dt_time | None] = mapped_column(Time, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    preparation: Mapped[WorkPreparation] = relationship()
    team_assignment: Mapped[WorkPreparationTeamAssignment | None] = relationship()
    capacity: Mapped["PlanningSlotCapacity | None"] = relationship(back_populates="slot", cascade="all, delete-orphan", uselist=False)
    besetzung: Mapped[list["PlanningSlotEmployee"]] = relationship(cascade="all, delete-orphan", order_by="PlanningSlotEmployee.id")
    geraete: Mapped[list["PlanningSlotResource"]] = relationship(cascade="all, delete-orphan", order_by="PlanningSlotResource.id")  # seit 1.9.234


class PlanningSlotEmployee(Base):
    """Seit 1.9.233 (Stufe 6, R3a, Punkt 2): eine Person der Besetzung eines Einsatzes. Die Kolonne schlägt ihre aktiven Mitglieder vor (beim
    Anlegen und beim Wechsel der Kolonne), „ohne Kolonne“ wählt Personen einzeln; eine spätere Änderung der Kolonne ändert keinen bestehenden
    Einsatz. Der Name kommt live aus dem Mitarbeiter (kein Schnappschuss). Seit 1.9.260 (Stufe 6, R5a, Punkt 1) mit ihren Tagen wie ein Gerät
    (PlanningSlotResource.tage): JSON-Liste von Tagen innerhalb des Einsatzes, leer (NULL) = alle Tage -- der Bestand steht an allen Tagen."""
    __tablename__ = "planning_slot_employees"
    __table_args__ = (UniqueConstraint("slot_id", "employee_id", name="uq_planning_slot_employee"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("planning_slots.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    tage: Mapped[str | None] = mapped_column(Text, nullable=True)  # seit 1.9.260
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    employee: Mapped["Employee"] = relationship()


class PlanningSlotResource(Base):
    """Seit 1.9.234 (Stufe 6, R3a, Punkt 3): ein Gerät eines Einsatzes (Fahrzeug, Kran, Maschine = OperationalResource), für alle Tage des
    Einsatzes oder einzelne. tage: JSON-Liste von Tagen (ISO, sortiert) innerhalb des Einsatzes, leer (NULL) = alle Tage. Die Kolonne schlägt ihre
    Geräte vor (beim Anlegen und beim Wechsel der Kolonne); bis 1.9.233 hingen Geräte nur an der Kolonnen-Zuweisung der AV. Name live aus dem Gerät."""
    __tablename__ = "planning_slot_resources"
    __table_args__ = (UniqueConstraint("slot_id", "resource_id", name="uq_planning_slot_resource"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("planning_slots.id", ondelete="CASCADE"), index=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("operational_resources.id"), index=True)
    tage: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    resource: Mapped["OperationalResource"] = relationship()


class PlanningSettings(Base):
    """Zentrale Planungs- und Kapazitätsparameter der Plantafel."""
    __tablename__ = "planning_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    daily_work_hours: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("8.00"))
    default_travel_hours_per_employee_day: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0.00"))
    monday: Mapped[bool] = mapped_column(Boolean, default=True)
    tuesday: Mapped[bool] = mapped_column(Boolean, default=True)
    wednesday: Mapped[bool] = mapped_column(Boolean, default=True)
    thursday: Mapped[bool] = mapped_column(Boolean, default=True)
    friday: Mapped[bool] = mapped_column(Boolean, default=True)
    saturday: Mapped[bool] = mapped_column(Boolean, default=False)
    sunday: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)




class PlanningRegionSettings(Base):
    """Bundesland und automatische Kalenderdaten für die Plantafel."""
    __tablename__ = "planning_region_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    federal_state_code: Mapped[str] = mapped_column(String(2), default="NW")
    auto_public_holidays: Mapped[bool] = mapped_column(Boolean, default=True)
    show_school_holidays: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PlanningSchoolHoliday(Base):
    """Zwischengespeicherte Schulferien für die rein visuelle Darstellung in der Plantafel."""
    __tablename__ = "planning_school_holidays"
    __table_args__ = (
        UniqueConstraint("state_code", "calendar_year", "name", "start_date", "end_date", name="uq_planning_school_holiday"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    state_code: Mapped[str] = mapped_column(String(2), index=True)
    calendar_year: Mapped[int] = mapped_column(index=True)
    name: Mapped[str] = mapped_column(String(120))
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date, index=True)
    source: Mapped[str] = mapped_column(String(80), default="ferien-api.de")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PlanningSchoolHolidaySync(Base):
    """Merkt, ob ein Kalenderjahr für ein Bundesland bereits automatisch synchronisiert wurde."""
    __tablename__ = "planning_school_holiday_sync"
    __table_args__ = (UniqueConstraint("state_code", "calendar_year", name="uq_planning_school_holiday_sync"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    state_code: Mapped[str] = mapped_column(String(2), index=True)
    calendar_year: Mapped[int] = mapped_column(index=True)
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PlanningHoliday(Base):
    """Feiertage und betriebsfreie Tage, die keine Planungskapazität bereitstellen."""
    __tablename__ = "planning_holidays"
    __table_args__ = (UniqueConstraint("holiday_date", name="uq_planning_holiday_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    holiday_date: Mapped[date] = mapped_column(Date, index=True)
    name: Mapped[str] = mapped_column(String(180))
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EmployeeAbsence(Base):
    """Ganztägige Abwesenheit eines Mitarbeiters für Urlaub, Krankheit usw.

    absence_category (seit "Schlechtwetter/Krankheit-Trennung") ist die feste, vier Werte
    umfassende Klassifikation (urlaub/krankheit/fortbildung/unbezahlt, siehe
    app/absence_requests.py::ABSENCE_CATEGORIES) -- ein fester Code-Wert wie
    RecurringCost.overhead_classification, KEINE Optionsgruppe, da eine spätere Ist-Wert-
    Auswertung wissen muss, welche Werte existieren. absence_type bleibt UNVERÄNDERT das
    freie, über die Optionsgruppe absence_types gepflegte Ergänzungsfeld daneben (z. B.
    "Berufsschule" als Unterfall von "fortbildung") -- keine Ablösung. "unbekannt" ist der
    Migrations-Rückfallwert für Altbestand ohne Kategorie und beim Neuanlegen NICHT wählbar
    (Schema-Pattern lässt nur die vier echten Werte zu) -- eine spätere Ist-Wert-Auswertung
    zählt "unbekannt" bewusst nicht mit.
    """
    __tablename__ = "employee_absences"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    absence_type: Mapped[str] = mapped_column(String(80), default="Urlaub", index=True)
    absence_category: Mapped[str] = mapped_column(String(20), default="unbekannt", server_default="unbekannt", index=True)
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date, index=True)
    # Seit 1.9.171 (Lohn L1a, Punkt 6): ein halber Urlaubstag (ein Tag, Kategorie Urlaub) -- halbe Sollzeit, zählt 0,5 Tag (app/sollzeit.py)
    halber_tag: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Seit 1.9.176 (L1a-Nachtrag, Punkt 3): liegt ein Tag des Arbeitszeitkalenders mit Rückfrage (Silvester) im Urlaub -- True ganzer Urlaubstag
    # (ersetzt die Freistellung), False frei (kein Urlaubstag), leer: kein solcher Tag oder vor 1.9.176 (gilt wie der Vorschlag Urlaubstag)
    kalendertag_urlaub: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    employee: Mapped["Employee"] = relationship()


class EmployeeAbsenceRequest(Base):
    """Abwesenheitsantrag eines Mitarbeiters mit Freigabeprozess.

    Erst bei Freigabe wird eine EmployeeAbsence erzeugt, damit Plantafel und
    Kapazitaetsplanung nur genehmigte Abwesenheiten berücksichtigen.
    """
    __tablename__ = "employee_absence_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    absence_type: Mapped[str] = mapped_column(String(80), default="Urlaub", index=True)
    absence_category: Mapped[str] = mapped_column(String(20), default="unbekannt", server_default="unbekannt", index=True)
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date, index=True)
    halber_tag: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # seit 1.9.171, wie EmployeeAbsence.halber_tag
    kalendertag_urlaub: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # seit 1.9.176, wie EmployeeAbsence.kalendertag_urlaub
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    requested_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True, index=True)
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True, index=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)  # die Notiz des Admins zu seiner Entscheidung
    vermerk: Mapped[str | None] = mapped_column(Text, nullable=True)  # seit 1.9.165: was das Programm dazu schreibt (app/absence_requests.py); bis dahin stand es in review_notes und überschrieb die Notiz
    approved_absence_id: Mapped[int | None] = mapped_column(ForeignKey("employee_absences.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    employee: Mapped["Employee"] = relationship(foreign_keys=[employee_id])
    approved_absence: Mapped["EmployeeAbsence | None"] = relationship(foreign_keys=[approved_absence_id])


class PlanningSlotCapacity(Base):
    """Additive Kapazitätswerte eines Planeinsatzes ohne ALTER TABLE auf Bestandsdatenbanken."""
    __tablename__ = "planning_slot_capacity"
    __table_args__ = (UniqueConstraint("slot_id", name="uq_planning_slot_capacity_slot"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("planning_slots.id"), index=True)
    planned_hours: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0.00"))
    travel_hours_per_employee_day: Mapped[Decimal | None] = mapped_column(Numeric(9, 4), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    slot: Mapped[PlanningSlot] = relationship(back_populates="capacity")


class WorkPreparationMaterialSupplier(Base):
    """Strukturierte Lieferantenzuordnung zu einer AV-Materialposition; Freitext bleibt kompatibel."""
    __tablename__ = "work_preparation_material_suppliers"
    __table_args__ = (UniqueConstraint("material_id", name="uq_work_prep_material_supplier"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("work_preparation_materials.id"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    supplier: Mapped[Supplier] = relationship()


class WorkPreparationDeliveryNote(Base):
    """Verknüpft einen eingescannten/hochgeladenen Lieferschein mit Projekt, AV und Lieferant."""
    __tablename__ = "work_preparation_delivery_notes"
    __table_args__ = (UniqueConstraint("project_document_id", name="uq_work_prep_delivery_document"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    preparation_id: Mapped[int] = mapped_column(ForeignKey("work_preparations.id"), index=True)
    project_document_id: Mapped[int] = mapped_column(ForeignKey("project_documents.id"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True, index=True)
    delivery_note_number: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    document_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    document: Mapped[ProjectDocument] = relationship()
    supplier: Mapped[Supplier | None] = relationship()


class WorkPreparationMaterialDeliveryNote(Base):
    """Many-to-many link: Materialpositionen können mehreren Lieferscheinen zugeordnet sein."""
    __tablename__ = "work_preparation_material_delivery_notes"
    __table_args__ = (UniqueConstraint("material_id", "delivery_note_id", name="uq_work_prep_material_delivery_note"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("work_preparation_materials.id"), index=True)
    delivery_note_id: Mapped[int] = mapped_column(ForeignKey("work_preparation_delivery_notes.id"), index=True)
    delivery_note: Mapped[WorkPreparationDeliveryNote] = relationship()




class TimeTrackingSettings(Base):
    """Zentrale Einstellungen des Zeiterfassungs-Backoffice."""
    __tablename__ = "time_tracking_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    rounding_minutes: Mapped[int] = mapped_column(default=0)  # seit 1.9.231 ungenutzt: die Rundung je Buchung ist entfallen (Stufe 6, R3a, 0b)
    # Seit 1.9.61 (Stufe 4, R3 Nachrunde) nirgends mehr gelesen: die Standardpause entfiel -- es gilt nur die Pause nach Zeitregel je Tag
    # und die selbst eingetragene Mindestpause. Die Spalte bleibt (Wächter tests/test_v486_keine_standardpause.py).
    default_break_minutes: Mapped[int] = mapped_column(default=0)
    allow_manual_entries: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_group_bookings: Mapped[bool] = mapped_column(Boolean, default=True)
    require_order_item: Mapped[bool] = mapped_column(Boolean, default=False)
    require_activity: Mapped[bool] = mapped_column(Boolean, default=False)
    # Seit 1.9.224 (Lohn L1b, Punkt 1, E8) nirgends mehr gelesen oder geschrieben: Zielsystem und die sechs Lohnarten je Zeitart gehörten zu den
    # alten Formaten (Lohn und Gehalt als CSV, LODAS); die Lohndatei (app/lohndatei.py) nimmt die Zuordnung (app/lohnarten.py). Die Spalten
    # bleiben mit ihrem letzten Wert (keine Migration).
    datev_target: Mapped[str] = mapped_column(String(30), default="lohn_gehalt")
    datev_wage_type_site: Mapped[str | None] = mapped_column(String(30), nullable=True)
    datev_wage_type_travel: Mapped[str | None] = mapped_column(String(30), nullable=True)
    datev_wage_type_workshop: Mapped[str | None] = mapped_column(String(30), nullable=True)
    datev_wage_type_other: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Schlechtwetter Winter/Sommer sind tariflich unterschiedliche Lohnarten (Saison-
    # Kurzarbeitergeld gegen Ausfallgeld) -- fallen ohne eigene Spalte auf datev_wage_type_other
    # zurueck (siehe app/time_backoffice.py::_wage_type()), was fachlich falsch waere.
    datev_wage_type_weather_winter: Mapped[str | None] = mapped_column(String(30), nullable=True)
    datev_wage_type_weather_summer: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Seit 1.9.92 (Stufe 4, R5a, Punkt 5): DATEV-Beraternummer (4–7 Ziffern, ab 1001) und Mandantennummer (1–5 Ziffern, ab 1) für den Kopf
    # der Lohndatei (seit 1.9.224 „Berater;Mandant;MM/JJJJ“, bis dahin [Allgemein] BeraterNr/MandantenNr des LODAS-Exports); leer = nicht eingetragen,
    # dann lehnt der Export ab. Nur der Admin trägt sie ein
    # (PUT /api/time-backoffice/datev-nummern), nie über das allgemeine Formular der Zeitregeln.
    datev_beraternummer: Mapped[str | None] = mapped_column(String(7), nullable=True)
    datev_mandantennummer: Mapped[str | None] = mapped_column(String(5), nullable=True)
    # Seit 1.7.10: Abschluss der Zeiterfassung (z. B. nach der Lohnabrechnung). Buchungen mit
    # work_date <= locked_until darf nur noch ein Admin anlegen/ändern/löschen/stoppen, siehe
    # app/routers/time_tracking.py::_require_open_period(). Bewusst NICHT Teil des allgemeinen
    # Einstellungsformulars (dessen PUT überschreibt alle Felder), sondern ein eigener
    # Abschluss-Endpunkt mit Wer/Wann.
    locked_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    locked_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    # Seit 1.9.310 (Lohn L2a, Punkt 3): Vorgaben des Urlaubskontos (app/lohnkonten.py) -- Anspruch je Jahr in Tagen (halbe erlaubt; gilt für jede Person
    # ohne eigenen Wert im Jahr), Übertrag ins Folgejahr („von_hand“ | „automatisch“) und sein Verfall („TT.MM.“ im Folgejahr, leer = kein Verfall).
    # Übertrag und Verfall wirken erst mit dem Urlaubskonto (L2b). Gesetzt nur über PUT /api/time-backoffice/konten/vorgaben, nie über das
    # allgemeine Formular der Zeitregeln.
    urlaub_vorgabe_tage: Mapped[Decimal] = mapped_column(Numeric(4, 1), default=Decimal("30"), server_default="30")
    urlaub_uebertrag: Mapped[str] = mapped_column(String(20), default="von_hand", server_default="von_hand")
    # seit 1.9.366 (Urlaubsrunde, Punkt 2): ausgeliefert „31.03.“ -- die Migration c5e2f8a1d047 setzt ihn im Bestand, wo er leer war
    urlaub_verfall: Mapped[str | None] = mapped_column(String(6), nullable=True, default="31.03.")
    # Seit 1.9.336 (Lohn L2c-3, Punkt 3; Antwort B9): Grenzen des Arbeitszeitkontos -- „Hinweis ab Plus … h“ und „Hinweis ab Minus … h“ (beide als Betrag größer 0,
    # leer = kein Hinweis); nur Hinweise in „Prüfen“ und an der Person (app/arbeitszeitkonto.py::grenze_text()), nie eine Sperre. Gesetzt nur über
    # PUT /api/time-backoffice/konten/vorgaben (darf_lohnregeln()).
    konto_hinweis_plus: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    konto_hinweis_minus: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EmployeePayrollSettings(Base):
    """Lohn-/DATEV-Zuordnung eines Mitarbeiters ohne Änderung der Bestands-Mitarbeitertabelle."""
    __tablename__ = "employee_payroll_settings"
    # seit 1.9.168 (Lohn L1a, Punkt 3): die DATEV-Personalnummer ist in der Datenbank eindeutig (leer beliebig oft)
    __table_args__ = (UniqueConstraint("employee_id", name="uq_employee_payroll_employee"),
                      UniqueConstraint("datev_personnel_number", name="uq_employee_payroll_datev_number"))

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    datev_personnel_number: Mapped[str | None] = mapped_column(String(30), nullable=True, index=True)
    # Seit 1.9.168 nur noch geschrieben (= export_umfang ungleich „nichts“), gelesen wird export_umfang
    payroll_export_enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    # Seit 1.9.168 (Lohn L1a, Punkt 3, Entscheidung Tobias E3): was von der Person in die Lohndatei geht -- „alles“ (Arbeit, Abwesenheiten,
    # Feiertage), „abwesenheiten“ (nur Urlaub, Krankheit und andere Abwesenheiten) oder „nichts“ (app/time_backoffice.py::EXPORT_UMFAENGE)
    export_umfang: Mapped[str] = mapped_column(String(20), default="alles", server_default="alles")
    # Seit 1.9.167 (Lohn L1a, Punkt 2, Entscheidung Tobias E3): Eintritt und Austritt, beide Tage eingeschlossen -- davor und danach ist die
    # Sollzeit 0 (app/sollzeit.py), es gibt keine Zeile im Export. Leer = offen.
    eintritt: Mapped[date | None] = mapped_column(Date, nullable=True)
    austritt: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Seit 1.9.224 (Lohn L1b, Punkt 1): Azubi -- die Arbeit über der Sollzeit des Tags steht in der Lohndatei als Mehrarbeit (AA / 1900,
    # app/lohndatei.py); bis dahin kannte das ERP Azubis nur als Kreis der Personalnummer (ein Hinweis, kein Merkmal)
    azubi: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PersonalnummerVergabe(Base):
    """Seit 1.9.177 (L1a-Nachtrag, Punkt 4, Vorgabe Tobias): jede DATEV-Personalnummer, die einer Person einmal gehört hat -- sie bleibt dauerhaft
    gesperrt, auch nach Austritt und nach einem Nummernwechsel; nur dieselbe Person bekommt sie wieder. Eingetragen beim Speichern der
    Lohnstammdaten und (bei „DATEV-Nr. = ERP-Nr.“) der Mitarbeiternummer, nie gelöscht (app/time_backoffice.py::personalnummer_merken()).
    Seit 1.9.213 (L1a Stufe 6, Punkt 2) auch eingelesen aus einer Liste vergebener Nummern (scripts/personalnummern_einlesen.py) -- trägt die
    Nummer niemand im ERP, ohne Person (employee_id leer): dann bekommt sie keine Person."""
    __tablename__ = "personalnummern_vergeben"
    __table_args__ = (UniqueConstraint("nummer", name="uq_personalnummer_vergeben_nummer"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    nummer: Mapped[str] = mapped_column(String(50))
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    vergeben_am: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Lohndatei(Base):
    """Seit 1.9.226 (Lohn L1b, Punkt 3): jede erzeugte Lohndatei für DATEV Lohn und Gehalt bleibt auf dem Server -- genau die Bytes, die an den
    Browser gingen, mit SHA-256, Monat, Zeitpunkt (naives UTC) und Konto (app/lohndatei.py::ablegen()). Unveränderlich: kein Ändern, kein
    Löschen (ORM-Sperre unten, ArchiveImmutableError). Ohne Fremdschlüssel auf das Konto (wie SentDocument), der Name als Schnappschuss. Die Bytes
    stehen in der Datenbank (wenige KB je Datei) und werden mit ihr gesichert.

    Seit 1.9.327 (Lohn L2c-2, Punkt 0; Entscheidung 12.11.2026): art „datei“ (erzeugt zum Versand oder Nachsehen) oder „abgleich“ (die Rechnung von heute,
    abgelegt mit „Besprochen“ nach dem Telefonat, mit Notiz); „versendet am / von“ (Klick „An das Steuerbüro gesendet“) -- als einzige Felder änderbar
    (setzen, zurücknehmen), alles andere bleibt fest. Je Monat höchstens eine versendete Datei, auch in der Datenbank (uq_lohndatei_versendet_je_monat)."""
    __tablename__ = "lohndateien"
    __table_args__ = (Index("uq_lohndatei_versendet_je_monat", "monat", unique=True, postgresql_where=text("versendet_am IS NOT NULL"),
                            sqlite_where=text("versendet_am IS NOT NULL")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    monat: Mapped[date] = mapped_column(Date, index=True)  # der Erste des Monats
    dateiname: Mapped[str] = mapped_column(String(80))
    inhalt: Mapped[bytes] = mapped_column(LargeBinary)
    sha256: Mapped[str] = mapped_column(String(64))
    groesse: Mapped[int] = mapped_column()
    erzeugt_am: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    erzeugt_von_user_id: Mapped[int | None] = mapped_column(nullable=True)
    erzeugt_von_name: Mapped[str] = mapped_column(String(160), server_default="System")
    art: Mapped[str] = mapped_column(String(10), default="datei", server_default="datei")  # seit 1.9.327: datei | abgleich (app/lohndatei.py::ARTEN)
    versendet_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # naives UTC
    versendet_von_user_id: Mapped[int | None] = mapped_column(nullable=True)
    versendet_von_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    notiz: Mapped[str | None] = mapped_column(String(500), nullable=True)  # Pflicht bei „abgleich“ („Telefonat 05.02.“)


class LohnartZuordnung(Base):
    """Zuordnung für den DATEV-Export (seit 1.9.169, Lohn L1a, Punkt 4, Entscheidung Tobias E7): je Schlüssel -- „arbeit“, „feiertag“,
    „kategorie:<Kategorie>“, „schlechtwetter:winter|sommer“, „art:<Art>“ -- Kennzeichen (1, U, K, F …) und Lohnart (1000, 8000 …); „monatszeile“
    = eine Zeile je Person und Monat ohne Tag und Kennzeichen (Saison-Kurzarbeitergeld 8110; seit 1.9.214 nutzt sie keine Zeile). Seit 1.9.215:
    ohne Kennzeichen nicht exportiert, mit Kennzeichen ohne Lohnart exportiert ohne Lohnart, mit beidem mit Lohnart. Eine Art mit eigener
    Zuordnung geht ihrer Kategorie vor. Gerechnet nur in app/lohnarten.py; die festen Schlüssel legt app.grunddaten.anlegen() an."""
    __tablename__ = "lohnart_zuordnungen"
    __table_args__ = (UniqueConstraint("schluessel", name="uq_lohnart_zuordnung_schluessel"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    schluessel: Mapped[str] = mapped_column(String(120))
    kennzeichen: Mapped[str | None] = mapped_column(String(2), nullable=True)
    lohnart: Mapped[str | None] = mapped_column(String(4), nullable=True)
    monatszeile: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Urlaubsanspruch(Base):
    """Seit 1.9.310 (Lohn L2a, Punkt 3): der Urlaubsanspruch einer Person in einem Jahr -- Urlaubstage (halbe erlaubt; leer = die Vorgabe der Zeitregeln),
    Übertrag aus dem Vorjahr (leer = nicht von Hand), Verfallsdatum des Übertrags (leer = die Vorgabe), Notiz. Ohne Zeile gilt die Vorgabe; eine
    Zeile entsteht erst beim Speichern. Gepflegt und gelesen nur über app/lohnkonten.py; gerechnet wird das Urlaubskonto mit L2b."""
    __tablename__ = "urlaubsansprueche"
    __table_args__ = (UniqueConstraint("employee_id", "jahr", name="uq_urlaubsanspruch_person_jahr"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    jahr: Mapped[int] = mapped_column()
    urlaubstage: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    # seit 1.9.365 (Urlaubsrunde, Punkt 1): der Jahresanspruch, aus dem „Vorschlag übernehmen“ die Urlaubstage anteilig gerechnet hat (leer = nicht
    # übernommen); eine Änderung der Urlaubstage von Hand leert ihn (app/lohnkonten.py)
    anteilig_aus: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    uebertrag: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    verfall_am: Mapped[date | None] = mapped_column(Date, nullable=True)
    notiz: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # seit 1.9.367 (Urlaubsrunde, Punkt 3): wann die Person den Hinweis auf ihren Resturlaub aus dem Vorjahr in „Meine Zeiten“ gelesen hat (naives UTC)
    hinweis_gelesen_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # seit 1.9.368 (Urlaubsrunde, Punkt 4): der gebuchte Verfall des Übertrags -- nur per Klick („Verfall buchen“), nie von selbst; leer = nichts gebucht
    verfall_tage: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    verfall_gebucht_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verfall_gebucht_von: Mapped[str | None] = mapped_column(String(120), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class LohnStartwert(Base):
    """Seit 1.9.310 (Lohn L2a, Punkt 3, Antwort 12 des Befunds L2): der Startwert der Konten einer Person -- Stichtag (31.12.2026, Stand nach dem Tag),
    Resturlaub in Tagen (halbe erlaubt, auch negativ), Saldo des Arbeitszeitkontos in Stunden (zwei Stellen, auch negativ), Herkunft (steuerbuero |
    time4 | sonstiges) mit Bemerkung, geprüft am / durch (fällt weg, wenn sich ein Wert ohne neue Prüfung ändert). Von Hand im Formular; nach dem
    Abschluss des Monats nach dem Stichtag ändert ihn nur der Admin (app/lohnkonten.py)."""
    __tablename__ = "lohn_startwerte"
    __table_args__ = (UniqueConstraint("employee_id", name="uq_lohn_startwert_person"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    stichtag: Mapped[date] = mapped_column(Date)
    resturlaub_tage: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    saldo_stunden: Mapped[Decimal | None] = mapped_column(Numeric(7, 2), nullable=True)
    herkunft: Mapped[str] = mapped_column(String(20), default="steuerbuero", server_default="steuerbuero")
    herkunft_notiz: Mapped[str | None] = mapped_column(String(255), nullable=True)
    geprueft_am: Mapped[date | None] = mapped_column(Date, nullable=True)
    geprueft_von: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EmployeeTargetHours(Base):
    """Eigene Sollzeit einer Person ab einem Tag (seit 1.9.167, Lohn L1a, Punkt 2, Entscheidung Tobias E4) -- sieben Werte Montag bis
    Sonntag in Stunden, z. B. Teilzeit an Di, Mi und Do. Es gilt die jüngste Zeile, deren Tag schon begonnen hat; eine Zeile ohne Werte
    heißt „ab hier wieder Tarif“. Ohne Zeile gilt der Tarif (Arbeitszeitmodell). Gerechnet nur in app/sollzeit.py."""
    __tablename__ = "employee_target_hours"
    __table_args__ = (UniqueConstraint("employee_id", "valid_from", name="uq_employee_target_hours_tag"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    valid_from: Mapped[date] = mapped_column(Date, index=True)
    montag: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    dienstag: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    mittwoch: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    donnerstag: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    freitag: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    samstag: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    sonntag: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ArbeitszeitKalendertag(Base):
    """Arbeitszeitkalender (seit 1.9.175, L1a-Nachtrag, Punkt 2, Vorgabe Tobias): ein Tag, der jedes Jahr am selben Datum anders läuft -- z. B.
    Heiligabend: Sollzeit 7,00 h statt Modellwert (leer = Modellwert) und für jede betroffene Person von selbst die Abwesenheit „Heiligabend –
    bezahlte Freistellung“. im_urlaub: was ein Urlaub über den Tag zählt (app/arbeitszeitkalender.py::IM_URLAUB). Nur gewerbliche, nur Montag bis
    Freitag, je nach Häkchen. Die Abwesenheit wird nicht gespeichert, sondern je Tag abgeleitet (app/arbeitszeitkalender.py); die Zuordnung für den
    Export steht unter „kalender:<schluessel>“ (app/lohnarten.py). Abschalten statt löschen (aktiv)."""
    __tablename__ = "arbeitszeit_kalendertage"
    __table_args__ = (UniqueConstraint("schluessel", name="uq_arbeitszeit_kalendertag_schluessel"),
                      UniqueConstraint("monat", "tag", name="uq_arbeitszeit_kalendertag_datum"))

    id: Mapped[int] = mapped_column(primary_key=True)
    schluessel: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    monat: Mapped[int] = mapped_column()
    tag: Mapped[int] = mapped_column()
    sollzeit: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    abwesenheit: Mapped[str] = mapped_column(String(120))
    bezahlt: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    im_urlaub: Mapped[str] = mapped_column(String(20), default="kein_urlaubstag", server_default="kein_urlaubstag")
    nur_gewerblich: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    nur_mo_fr: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class TimeBackofficeAdvancedSettings(Base):
    """Erweiterte Backoffice-Einstellungen ohne ALTER TABLE auf Bestandsinstallationen."""
    __tablename__ = "time_backoffice_advanced_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    # Seit 1.9.230 ungenutzt (Stufe 6, R3a, Punkt 0a): „DATEV-Nr. = ERP-Nr.“ ist entfallen; die Migration b6d14e8a2f73 hat bei eingeschaltetem
    # Schalter die Mitarbeiternummern übernommen. Die Spalte bleibt (wie Zielsystem und Lohnarten seit 1.9.224), nichts liest sie.
    datev_personnel_equals_erp_number: Mapped[bool] = mapped_column(Boolean, default=False)
    default_work_time_model_id: Mapped[int | None] = mapped_column(ForeignKey("work_time_models.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class WorkTimeModel(Base):
    """Konfigurierbares Arbeitszeitmodell, z. B. Sommer- oder Wintermodell."""
    __tablename__ = "work_time_models"
    __table_args__ = (UniqueConstraint("name", name="uq_work_time_model_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    code: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    daily_target_hours: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("8.00"))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    sort_order: Mapped[int] = mapped_column(default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    break_rules: Mapped[list["WorkTimeBreakRule"]] = relationship(
        back_populates="model", cascade="all, delete-orphan", order_by="WorkTimeBreakRule.threshold_hours, WorkTimeBreakRule.id"
    )


class WorkTimeModelValidity(Base):
    """Kalenderwochen-Gültigkeit eines Arbeitszeitmodells ohne ALTER TABLE auf Bestandsinstallationen.

    Bereiche über den Jahreswechsel werden unterstützt, z. B. KW 44 bis KW 12.
    """
    __tablename__ = "work_time_model_validities"
    __table_args__ = (UniqueConstraint("model_id", name="uq_work_time_model_validity_model"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("work_time_models.id"), index=True)
    valid_from_week: Mapped[int] = mapped_column(default=1)
    valid_to_week: Mapped[int] = mapped_column(default=53)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class WorkTimeBreakRule(Base):
    """Automatischer Pausenabzug ab einer Brutto-Arbeitsdauer."""
    __tablename__ = "work_time_break_rules"
    __table_args__ = (UniqueConstraint("model_id", "threshold_hours", name="uq_work_time_break_rule_threshold"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("work_time_models.id"), index=True)
    threshold_hours: Mapped[Decimal] = mapped_column(Numeric(9, 4))
    break_minutes: Mapped[int] = mapped_column(default=0)
    sort_order: Mapped[int] = mapped_column(default=100)
    model: Mapped[WorkTimeModel] = relationship(back_populates="break_rules")


class EmployeeWorkTimeModel(Base):
    """Aktuelles Arbeitszeitmodell eines Mitarbeiters."""
    __tablename__ = "employee_work_time_models"
    __table_args__ = (UniqueConstraint("employee_id", name="uq_employee_work_time_model_employee"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("work_time_models.id"), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    model: Mapped[WorkTimeModel] = relationship()


class TimeEntry(Base):
    """Ist-Zeitbuchung eines Mitarbeiters auf Auftrag und optional LV-Position.

    Fahrzeit wird separat gespeichert und standardmäßig nicht gegen die kalkulierten
    produktiven Soll-Stunden gerechnet. Historische Buchungen behalten über
    counts_as_productive ihre damalige fachliche Einordnung.
    """
    __tablename__ = "time_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    order_item_id: Mapped[int | None] = mapped_column(ForeignKey("order_items.id"), nullable=True, index=True)
    work_date: Mapped[date] = mapped_column(Date, index=True)
    entry_type: Mapped[str] = mapped_column(String(40), default="site", index=True)
    counts_as_productive: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    activity: Mapped[str | None] = mapped_column(String(180), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    break_minutes: Mapped[int] = mapped_column(default=0)
    # Seit 1.9.62 (Stufe 4, R3 Nachrunde): die eingetragene Mindestpause („Pause mindestens“, beim Feierabend die eingegebene Pause, ohne
    # Eingabe 0) -- „Pausen neu rechnen“ geht nie darunter. Leer bei Buchungen von vor 1.9.62: dort gilt die abgezogene Pause als
    # Mindestpause (app/time_tracking.py::mindestpause_der_buchung()).
    min_break_minutes: Mapped[int | None] = mapped_column(nullable=True)
    hours: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(30), default="manual", index=True)
    status: Mapped[str] = mapped_column(String(30), default="booked", index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    employee: Mapped["Employee"] = relationship()
    project: Mapped[Project] = relationship()
    order: Mapped[Order] = relationship()
    order_item: Mapped[OrderItem | None] = relationship()
    created_by: Mapped["AppUser | None"] = relationship()



class TimeEntryGroup(Base):
    """Klammer fuer eine Gruppen-Zeitbuchung.

    Die eigentlichen Ist-Zeiten bleiben einzelne TimeEntry-Datensaetze je Mitarbeiter.
    Dadurch bleiben Lohn-/Nachkalkulation und Audit personengenau.
    """
    __tablename__ = "time_entry_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    initiated_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True, index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    order_item_id: Mapped[int | None] = mapped_column(ForeignKey("order_items.id"), nullable=True, index=True)
    mode: Mapped[str] = mapped_column(String(20), default="manual", index=True)
    entry_type: Mapped[str] = mapped_column(String(40), default="site", index=True)
    activity: Mapped[str | None] = mapped_column(String(180), nullable=True)
    work_date: Mapped[date] = mapped_column(Date, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    break_minutes: Mapped[int] = mapped_column(default=0)
    hours: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="booked", index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class TimeEntryGroupMember(Base):
    __tablename__ = "time_entry_group_members"
    __table_args__ = (
        UniqueConstraint("group_id", "employee_id", name="uq_time_entry_group_employee"),
        UniqueConstraint("time_entry_id", name="uq_time_entry_group_entry"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("time_entry_groups.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    time_entry_id: Mapped[int] = mapped_column(ForeignKey("time_entries.id"), index=True)
    # Seit 1.7.13: gesetzt, sobald diese Mitgliedsbuchung nach der Gruppenbuchung einzeln geändert
    # oder vorzeitig einzeln gestoppt wurde (app/time_tracking.py::_mark_individual_change()).
    # Eine spätere Gruppenkorrektur/-löschung lässt sie dann unangetastet -- lohnrelevant.
    individually_changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GeneralSettings(Base):
    """Zentrale Unternehmens- und Standardstammdaten."""

    __tablename__ = "general_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    company_name: Mapped[str] = mapped_column(String(255), default="DACHKONZEPTE Rödchen GmbH")
    managing_director: Mapped[str | None] = mapped_column(String(255), nullable=True)
    street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    country: Mapped[str] = mapped_column(String(120), default="Deutschland")
    phone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tax_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    vat_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    register_court: Mapped[str | None] = mapped_column(String(160), nullable=True)
    register_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    iban: Mapped[str | None] = mapped_column(String(80), nullable=True)
    bic: Mapped[str | None] = mapped_column(String(40), nullable=True)
    default_vat_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("19.00"))
    default_quote_intro: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_quote_outro: Mapped[str | None] = mapped_column(Text, nullable=True)
    logo_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Eigenes, dediziertes Sidebar-Logo (seit 1.3.43, siehe CLAUDE.md "Firmenlogo in der
    # Sidebar") -- das Firmenlogo (logo_filename oben) enthält einen Schriftzug ("DACHKONZEPTE
    # GmbH"/"RÖDCHEN"), der in der schmalen Sidebar bei keiner erlaubten Höhe mehr lesbar wäre.
    # Hier lässt sich eine eigene, reduzierte Variante hinterlegen -- app/company_logo.py::
    # sidebar_logo_filename() löst daraus auf, was _sidebar.html tatsächlich zeigt (Sidebar-Logo
    # -> Firmenlogo -> Schriftzug).
    sidebar_logo_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Anzeigehöhe des in der Sidebar gezeigten Logos (seit 1.3.39, Bereich auf 24-120px erweitert
    # und Standardwert von 48 auf 64 angehoben seit 1.3.44, siehe CLAUDE.md "Umgestaltung der
    # Sidebar") -- einstellbar (app/company_logo.py: MIN/MAX_SIDEBAR_LOGO_HEIGHT_PX), damit der
    # Betreiber bei einem Logo mit kleinem Bildzeichen samt Schriftzug nicht bei jedem Wechsel
    # nachfragen muss. Gilt unabhängig davon, ob tatsächlich das Sidebar-Logo oder ersatzweise
    # das Firmenlogo gezeigt wird -- NICHT für die eingeklappte Sidebar, die nutzt eine eigene,
    # feste, kleinere Höhe (siehe _sidebar.html). server_default nötig, siehe Lektion aus 1.0.68
    # (NOT-NULL-Spalte auf bereits bestehender Tabelle).
    sidebar_logo_height_px: Mapped[int] = mapped_column(default=64, server_default="64")
    # Öffentliche Adresse für QR-Codes/Links (seit Betriebsmittelverwaltung Stufe 2) -- optionaler
    # Override, falls die aus der jeweiligen Anfrage abgeleitete Domain (request.base_url) hinter
    # einem Reverse-Proxy nicht das Schema/den Host zeigt, unter dem die Installation öffentlich
    # erreichbar ist. Bleibt das Feld leer, wird request.base_url verwendet -- kein hartkodierter
    # Wert, der sonst bei jeder Installation auf "localhost" zeigen würde.
    public_base_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Automatisierung im Mahnwesen (seit 1.0.71): legt automatisch einen
    # Mahnungs-ENTWURF an, sobald die nächste Mahnstufe einer Rechnung
    # fällig ist -- versendet wird dadurch nie automatisch, das bleibt
    # immer ein bewusster, manueller Schritt. server_default nötig, siehe
    # Lektion aus 1.0.68 (NOT-NULL-Spalte auf bereits bestehender Tabelle).
    # Seit 1.8.79 (Z2a Nr. 1) ungenutzt: Mahnungsentwürfe entstehen nur noch per Klick. Die Spalte bleibt stehen (kein
    # Rückweg nötig, wie Invoice.paid_date).
    reminders_auto_create_drafts: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # Mahngebühren und Verzugszinsen (seit 1.8.80, Zahlungsstufe Z2b Nr. 3), nur Admin, Vorgabe aus. Aus heißt: keine Felder,
    # keine Beträge -- auch die Gebühren je Stufe wirken nicht, keine Nebenforderung entsteht (app/dunning_charges.py).
    dunning_charges_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Individualisierbare Akzentfarbe der Oberfläche (Buttons, aktive Navigation,
    # Hervorhebungen) -- Hex-Code, gilt zentral für alle Benutzer. server_default
    # nötig, siehe Lektion aus 1.0.68 (NOT-NULL-Spalte auf bereits bestehender Tabelle).
    accent_color: Mapped[str] = mapped_column(String(20), default="#0d9488", server_default="#0d9488")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class NumberSequence(Base):
    """Konfigurierbarer Nummernkreis für Geschäftsobjekte."""

    __tablename__ = "number_sequences"
    __table_args__ = (UniqueConstraint("sequence_key", name="uq_number_sequence_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    sequence_key: Mapped[str] = mapped_column(String(50), index=True)
    label: Mapped[str] = mapped_column(String(120))
    format_pattern: Mapped[str] = mapped_column(String(120))
    start_value: Mapped[int] = mapped_column(default=1)
    next_value: Mapped[int] = mapped_column(default=1)
    reset_yearly: Mapped[bool] = mapped_column(Boolean, default=False)
    last_year: Mapped[int | None] = mapped_column(nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class EmployeeFunction(Base):
    """In den Einstellungen gepflegte Funktion/Tätigkeit eines Mitarbeiters."""

    __tablename__ = "employee_functions"
    __table_args__ = (UniqueConstraint("name", name="uq_employee_function_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), index=True)
    employee_group: Mapped[str] = mapped_column(String(30), default="gewerblich", index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(default=100)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    employee_profiles: Mapped[list["EmployeeProfile"]] = relationship(back_populates="function", order_by="EmployeeProfile.id")


class Employee(Base):
    """Schlanke Mitarbeiter-Stammdatenbasis für Kalkulation und späteres Personalmodul."""

    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_number: Mapped[str | None] = mapped_column(String(50), nullable=True, unique=True, index=True)
    first_name: Mapped[str] = mapped_column(String(120))
    last_name: Mapped[str] = mapped_column(String(120), index=True)
    # Legacy-/Kompatibilitätsfeld. Die führende Funktion liegt ab 0.5.3 in EmployeeProfile.
    job_title: Mapped[str | None] = mapped_column(String(160), nullable=True)
    employee_group: Mapped[str] = mapped_column(String(30), default="gewerblich", index=True)
    hourly_wage: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    weekly_hours: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("40.00"))
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    profile: Mapped["EmployeeProfile | None"] = relationship(
        back_populates="employee", cascade="all, delete-orphan", uselist=False
    )
    compensation: Mapped["EmployeeCompensationSettings | None"] = relationship(
        back_populates="employee", cascade="all, delete-orphan", uselist=False
    )


class EmployeeCompensationSettings(Base):
    """Vergütungsmodell eines Mitarbeiters ohne ALTER TABLE an Bestandsinstallationen.

    hourly_wage im Employee bleibt als kompatibler kalkulatorischer Stundenwert erhalten.
    Bei Festgehalt wird er aus Monatsbrutto, Wochenstunden und Wochen/Jahr abgeleitet.
    """

    __tablename__ = "employee_compensation_settings"
    __table_args__ = (UniqueConstraint("employee_id", name="uq_employee_compensation_employee"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    compensation_type: Mapped[str] = mapped_column(String(30), default="hourly", index=True)
    monthly_salary: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    employee: Mapped[Employee] = relationship(back_populates="compensation")


class EmployeeCostAllocationSettings(Base):
    """Steuert, wie ein Mitarbeiter in die Verrechnungssatz-Kalkulation einfließt.

    Additive Erweiterung ohne ALTER TABLE: bestehende gewerbliche Mitarbeiter gelten
    ohne Datensatz weiterhin als direkte Lohnkosten, kaufmännische als ausgeschlossen.
    """

    __tablename__ = "employee_cost_allocation_settings"
    __table_args__ = (UniqueConstraint("employee_id", name="uq_employee_cost_allocation_employee"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    allocation_type: Mapped[str] = mapped_column(String(40), default="labor_rate", index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EmployeeProfile(Base):
    """Erweiterte Mitarbeiter-Stammdaten ohne ALTER TABLE auf bestehenden Installationen."""

    __tablename__ = "employee_profiles"
    __table_args__ = (UniqueConstraint("employee_id", name="uq_employee_profile_employee"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    function_id: Mapped[int | None] = mapped_column(ForeignKey("employee_functions.id"), nullable=True, index=True)
    street: Mapped[str | None] = mapped_column(String(255), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    country: Mapped[str] = mapped_column(String(120), default="Deutschland")
    phone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    mobile: Mapped[str | None] = mapped_column(String(80), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    birthday: Mapped[date | None] = mapped_column(Date, nullable=True)
    important_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    employee: Mapped[Employee] = relationship(back_populates="profile")
    function: Mapped[EmployeeFunction | None] = relationship(back_populates="employee_profiles")


class LaborRateSettings(Base):
    """Parameter zur transparenten Ermittlung des Stundenkostenverrechnungssatzes.

    Bewusst eigene Tabelle: Updates von bestehenden Prototyp-Datenbanken benötigen
    dadurch keine invasive ALTER-TABLE-Migration.
    """

    __tablename__ = "labor_rate_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    employer_cost_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("25.00"))
    productive_time_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("70.00"))
    annual_overhead: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    target_profit_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("0"))
    weeks_per_year: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("52.00"))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class LaborRateOverheadSettings(Base):
    """Fixe und variable Gemeinkosten für den Stundenverrechnungssatz.

    Beide Kostenarten können als Jahresbetrag in EUR oder als Prozentsatz der
    direkten Jahreslohnkosten inkl. Arbeitgebernebenkosten gepflegt werden.
    """

    __tablename__ = "labor_rate_overhead_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    fixed_overhead_mode: Mapped[str] = mapped_column(String(10), default="eur")
    fixed_overhead_value: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    variable_overhead_mode: Mapped[str] = mapped_column(String(10), default="eur")
    variable_overhead_value: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ProductiveHoursSettings(Base):
    """Herleitung von LaborRateSettings.productive_time_pct aus einzelnen Annahmen (seit 1.5.1,
    Verrechnungssatz-Kreislauf Schicht 3, siehe CLAUDE.md "Betriebskosten-Übersicht") -- ersetzt
    keinen bestehenden Mechanismus, calculate_labor_rate() (app/labor_rate.py) liest weiterhin
    ausschließlich LaborRateSettings.productive_time_pct selbst, unverändert.

    weeks_per_year kommt bewusst NICHT hierher, sondern bleibt bei LaborRateSettings -- eine
    Quelle für dieselbe Zahl, kein zweites, eigenes Feld dafür (siehe CLAUDE.md-Lehre aus
    build_customer_and_meta_block()'s drei divergierenden Kopien).

    Schreibt das Ergebnis erst nach einem bewussten Klick
    (app/productive_hours.py::apply_productive_hours_to_labor_rate(), Muster
    apply_labor_rate_calculation()) in productive_time_pct -- kein Automatismus.

    Ist-Werte als Orientierung (seit der Nachbesserung "Ist-Werte im Produktivstunden-Rechner",
    siehe CLAUDE.md): public_holidays bekommt einen errechneten, aber übersteuerbaren Vorschlag
    aus PlanningHoliday; average_sick_days/weather_loss_days bekommen einen aus TimeEntry/
    EmployeeAbsence hergeleiteten Vergleichswert daneben, der NIE geschrieben wird -- keine
    dieser drei Spalten wird durch die Ist-Werte selbst verändert, nur update_productive_hours_
    settings() (der bewusste Speichern-Klick) schreibt sie weiterhin. Siehe
    app/productive_hours.py::weather_days_actual()/sick_days_actual()/public_holidays_suggestion()."""

    __tablename__ = "productive_hours_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    weekly_hours: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("40.00"))
    daily_hours: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("8.00"))
    vacation_days: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("30.00"))
    public_holidays: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("10.00"))
    average_sick_days: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("10.00"))
    weather_loss_days: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("5.00"))
    unproductive_time_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), default=Decimal("15.00"))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SettingOptionGroup(Base):
    """Generische, zentral pflegbare Auswahlliste für ERP-Dropdowns."""

    __tablename__ = "setting_option_groups"
    __table_args__ = (UniqueConstraint("group_key", name="uq_setting_option_group_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    group_key: Mapped[str] = mapped_column(String(80), index=True)
    label: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    options: Mapped[list["SettingOption"]] = relationship(
        back_populates="group", cascade="all, delete-orphan", order_by="SettingOption.sort_order, SettingOption.id"
    )


class SettingOption(Base):
    """Ein Wert einer generischen Auswahlliste; value ist der fachlich gespeicherte Wert."""

    __tablename__ = "setting_options"
    __table_args__ = (
        UniqueConstraint("group_id", "label", name="uq_setting_option_group_label"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("setting_option_groups.id"), index=True)
    label: Mapped[str] = mapped_column(String(180))
    value: Mapped[str] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(default=100)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    group: Mapped[SettingOptionGroup] = relationship(back_populates="options")


class EmployeeRoleSettings(Base):
    """Zusätzliche Mitarbeiter-Freigaben ohne ALTER TABLE an bestehenden Installationen."""

    __tablename__ = "employee_role_settings"
    __table_args__ = (UniqueConstraint("employee_id", name="uq_employee_role_settings_employee"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    available_as_caseworker: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # Seit 1.9.170 (Lohn L1a, Punkt 5): Vorarbeiter -- trägt wie ein Kolonnenführer Schlechtwetter für jeden gewerblichen Mitarbeiter ein und
    # bestätigt Anträge (app/schlechtwetter.py). Bis dahin war „Vorarbeiter“ nur Text (Funktion, Rolle in der Kolonne), keine Rechtegrundlage.
    vorarbeiter: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)




class EmployeePlanningSettings(Base):
    """Steuert, wie ein Mitarbeiter in Plantafel und Kapazitätsplanung steht (seit 1.9.253 das Kennzeichen „Plantafel“, bis 1.9.252 ein Häkchen
    show_on_planning_board): einplanbar | bauleitung (Abschnitt „Bauleitung“ in „Personen“, weiter einplanbar) | nicht_zeigen (weder in „Personen“ noch
    unter „+ Person“, keine Kapazität). Ohne Zeile gilt die Vorgabe aus Gruppe und Funktion (app/employees.py::_default_planning_visibility())."""
    __tablename__ = "employee_planning_settings"
    __table_args__ = (UniqueConstraint("employee_id", name="uq_employee_planning_settings_employee"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    plantafel: Mapped[str] = mapped_column(String(20), default="einplanbar", server_default="einplanbar", index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class QuoteEmployeeAssignment(Base):
    """Verknüpft das Angebot mit einem Sachbearbeiter, hält die Quote-Metatabelle migrationsarm."""

    __tablename__ = "quote_employee_assignments"
    __table_args__ = (UniqueConstraint("quote_id", name="uq_quote_employee_assignment_quote"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), index=True)
    caseworker_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AppUser(Base):
    """ERP-Benutzer für personengenaues Änderungsprotokoll."""

    __tablename__ = "app_users"
    __table_args__ = (UniqueConstraint("username", name="uq_app_user_username"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), index=True)
    password_hash: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(String(160))
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    role: Mapped[str] = mapped_column(String(30), default="user", index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Outlook-Kalendersynchronisation (Kalender-Modul, Stufe 2, seit 1.7.1) -- das Postfach
    # (O365-E-Mail-Adresse), dessen Kalender app/outlook_calendar_sync.py mit den eigenen
    # CalendarEvent-Zeilen dieser Person abgleicht. NULL bedeutet "kein Sync für dieses Konto"
    # -- weder Pull noch Push laufen dann, unabhängig vom globalen OutlookSyncSettings.enabled.
    # Nur von einem Administrator pflegbar (app/routers/users.py), kein Format-Zwang (Muster
    # Customer.email -- auch dort keine strikte E-Mail-Validierung). Seit 1.9.159 eindeutig und klein geschrieben
    # (app/outlook_calendar_sync.py::postfach_normal()): ein Postfach gehört einem Konto.
    outlook_mailbox: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True, index=True)
    # Seit 1.11.74 (W2, K-6): an -- die Einsätze des verknüpften Mitarbeiters stehen im Kalender dieses Postfachs (app/kran_kalender.py, Besitzer das
    # Konto). Nur mit Postfach und Mitarbeiter, je Mitarbeiter an höchstens einem Konto (app/routers/users.py). Vorgabe aus.
    einsaetze_im_kalender: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    # Zwei-Faktor-Authentifizierung (TOTP, seit 1.3.34, siehe CLAUDE.md
    # "Zwei-Faktor-Authentifizierung für Administratoren") -- verschlüsselt
    # abgelegt wie das SMTP-Passwort (app/crypto.py::encrypt_secret()), da der
    # Klartext zur Code-Prüfung wiederherstellbar sein muss. totp_confirmed_at
    # bleibt NULL, solange die Einrichtung nicht mit einem echten, von der App
    # gelieferten Code bestätigt wurde -- ein abgebrochener Einrichtungsversuch
    # hinterlässt dadurch nie einen halb aktiven Zustand.
    totp_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    recovery_codes: Mapped[list["TwoFactorRecoveryCode"]] = relationship(cascade="all, delete-orphan", order_by="TwoFactorRecoveryCode.id")
    trusted_devices: Mapped[list["TrustedDevice"]] = relationship(cascade="all, delete-orphan", order_by="TrustedDevice.id")
    sessions: Mapped[list["UserSession"]] = relationship(cascade="all, delete-orphan", order_by="UserSession.id")

    @property
    def two_factor_configured(self) -> bool:
        """Für AppUserOut (schemas.py) -- FastAPI liest response_model-Felder auch über
        Properties, nicht nur über echte Spalten."""
        return self.totp_confirmed_at is not None


class TwoFactorRecoveryCode(Base):
    """Einmal-Wiederherstellungscodes für die Zwei-Faktor-Authentifizierung (seit 1.3.34).

    Werden alle zusammen bei der ersten erfolgreichen Bestätigung des zweiten Faktors erzeugt und
    dem Administrator genau einmal im Klartext angezeigt -- danach nur noch als Hash
    (hash_password()/verify_password(), dieselbe Technik wie beim Benutzerpasswort) gespeichert.
    Ein Code wird beim Verbrauch nicht gelöscht, sondern über used_at markiert, damit die
    ursprüngliche Anzahl nachvollziehbar bleibt."""

    __tablename__ = "two_factor_recovery_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_users.id"), index=True)
    code_hash: Mapped[str] = mapped_column(Text)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TrustedDevice(Base):
    """"Diesem Gerät für 30 Tage vertrauen" -- ein vertrautes Gerät muss den zweiten Faktor bis
    zum Ablauf nicht bei jeder Anmeldung erneut vorzeigen (das Passwort bleibt davon unberührt,
    wird weiterhin bei jeder Anmeldung verlangt). Der Token wird wie ein Wiederherstellungscode
    NUR gehasht gespeichert (hash_password()/verify_password(), app/auth.py) -- er wird nie
    zurückgelesen, nur beim Prüfen verglichen; das zugehörige, signierte Cookie (dk_erp_trust,
    app/device_trust.py) trägt die Zeilen-ID plus das rohe Geheimnis.

    Entsteht ausschließlich bei der ROUTINE-Bestätigung des zweiten Faktors
    (POST /api/account/2fa/verify, Häkchen "Diesem Gerät vertrauen"), NIE bei der Ersteinrichtung
    (POST /api/account/2fa/setup/confirm kennt dieses Feld nicht) -- in dem Moment, in dem der
    Schutz gerade erst aufgebaut wird, ihn im selben Schritt für 30 Tage auszusetzen wäre
    widersprüchlich, siehe CLAUDE.md.

    ALLE Zeilen eines Kontos werden gelöscht (app/device_trust.py::revoke_all()), sobald sich der
    zweite Faktor oder das Passwort ändern könnten -- ein zuvor vertrautes Gerät ist danach
    wertlos, der Code wird wieder fällig: bei app/two_factor.py::reset() (Admin-Reset eines
    ANDEREN Kontos UND das Notfallskript scripts/reset_admin_2fa.py, beide rufen dieselbe
    Funktion), bei der eigenen Passwortänderung (app/routers/account.py::change_password()), beim
    admin-gesetzten Passwort eines anderen Benutzers (app/routers/users.py::update_app_user()) und
    beim expliziten Widerruf über "Alle vertrauten Geräte abmelden"."""

    __tablename__ = "trusted_devices"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class UserSession(Base):
    """Anmeldesitzung (seit 1.8.98, app/sitzungen.py). Bis 1.8.97 war das Anmelde-Cookie zustandslos (Benutzer-ID, Ablauf, HMAC):
    Abmelden löschte nur das Cookie im Browser, der alte Wert galt bis zum Ablauf (12 h) weiter, und weder ein neues Passwort noch
    ein Deaktivieren beendete eine Sitzung. Jetzt trägt das Cookie dk_erp_auth einen Zufallswert (secrets.token_urlsafe(32)); hier
    steht nur sein SHA-256 (token_hash) -- wer die Tabelle liest, kann sich damit nicht anmelden.

    Eine Sitzung endet, wenn ihre Zeile fehlt: Abmelden löscht die eigene, eine Passwort- oder 2FA-Änderung und das Deaktivieren
    eines Benutzers löschen alle seine (app/sitzungen.py::alle_beenden()). expires_at ist fest (12 h ab der Anmeldung), keine
    gleitende Verlängerung -- ein Lesepfad schreibt nie (Regel 23). second_factor_at: der zweite Faktor ist für DIESE Sitzung
    bestätigt (Code, Ersteinrichtung oder vertrautes Gerät) -- bis 1.8.97 ein eigenes Cookie dk_erp_otp_ok, das an den Benutzer
    statt an die Sitzung gebunden war und sich deshalb in eine neue Anmeldung mitnehmen ließ."""

    __tablename__ = "user_sessions"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_user_session_token_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    second_factor_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FailedLoginAttempt(Base):
    """Persistenter Fehlversuch-Zähler für die Anmeldesperre (seit 1.3.34, ersetzt den
    früheren In-Memory-Zähler in app/auth.py -- siehe CLAUDE.md "Anmeldesicherheit für den
    Onlinebetrieb"). Ein In-Memory-Zähler zählt bei mehreren uvicorn-Workern je Prozess separat
    (aus fünf zulässigen Versuchen würden bei zwei Workern zehn) und ist nach jedem Neustart
    wieder leer -- beides für einen frei aus dem Internet erreichbaren Server ungeeignet.

    Bewusst EINE Zeile pro Fehlversuch (nicht ein Zähler je Schlüssel) -- so bleibt das
    gleitende Zeitfenster ("die letzten N Versuche innerhalb von X Sekunden") exakt nachbildbar,
    ohne den Zeitpunkt jedes einzelnen Versuchs an anderer Stelle mitführen zu müssen.
    `bucket` kodiert sowohl die Art der Sperre als auch den Schlüssel selbst (z. B.
    "login_user:tobias", "login_ip:1.2.3.4", "twofa_user:tobias") -- app/login_security.py ist
    die einzige Stelle, die dieses Format kennt. Alte Zeilen werden bei jedem neuen Fehlversuch
    automatisch mit aufgeräumt (siehe register_failed_attempt()), kein separater Aufräumjob
    nötig -- damit bleibt die Tabelle auf ungefähr die Fehlversuche der letzten Zeitfenster
    begrenzt, unabhängig davon, wie viele Fehlversuche insgesamt je passiert sind."""

    __tablename__ = "failed_login_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    bucket: Mapped[str] = mapped_column(String(160), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class UserDashboardWidget(Base):
    """Pro Benutzer gespeichertes Dashboard-Layout (sichtbare Widgets + Reihenfolge).

    Neue Tabelle seit 1.0.102 -- widget_key referenziert einen Eintrag in der
    frontend-seitigen WIDGETS-Registry (dashboard.html), nicht eine eigene
    Datenbanktabelle. Künftige Module registrieren dort einfach weitere Keys."""

    __tablename__ = "user_dashboard_widgets"
    __table_args__ = (UniqueConstraint("user_id", "widget_key", name="uq_user_dashboard_widget"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_users.id"), index=True)
    widget_key: Mapped[str] = mapped_column(String(60))
    sort_order: Mapped[int] = mapped_column(default=100)
    visible: Mapped[bool] = mapped_column(Boolean, default=True)


class EnabledModule(Base):
    """Ein-/Ausschalter für optionale ERP-Module, pro Installation (seit 1.0.103).

    Fehlt eine Zeile für einen module_key, gilt das Modul als aktiv (Opt-out statt
    Opt-in) -- ein neuer Registry-Eintrag ändert dadurch nie stillschweigend etwas an
    einer bestehenden Installation. Die Kern-ERP-Kette (Kunde/Projekt/Angebot/Auftrag/
    Rechnung/Mahnung, Zeiterfassung, Planung) taucht hier bewusst nicht auf -- nur
    echte, optionale Module wie Aufgabenmanagement (siehe app/modules.py, OPTIONAL_MODULES)."""

    __tablename__ = "enabled_modules"
    __table_args__ = (UniqueConstraint("module_key", name="uq_enabled_module_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    module_key: Mapped[str] = mapped_column(String(60))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Task(Base):
    """Freie, eigenständige Aufgabe (seit 1.1.0, Modul "aufgabenmanagement") --
    unabhängig von den auftragsgebundenen WorkPreparationTask-Zeilen. Kann optional an
    ein Projekt gehängt werden, muss aber nicht.

    source_module/source_label/source_url sind die Automatisierungs-Anschlussstelle für
    künftige Module (z. B. digitale Wartungsberichte, die automatisch eine
    Rechnungs-Aufgabe für den zuständigen Sachbearbeiter anlegen wollen): bewusst drei
    freie Felder statt einer polymorphen FK-Beziehung, damit ein neues auslösendes
    Modul hier andocken kann, ohne dass tasks selbst geändert werden muss. NULL/leer bei
    manuell über die Seite angelegten Aufgaben."""

    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="offen", index=True)
    priority: Mapped[str] = mapped_column(String(30), default="normal")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    assigned_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Archivieren (seit 1.2.10) -- rein informatives Ausblenden aus dem Standard-Board,
    # jederzeit umkehrbar, gleiches Muster wie Project.archived. Echtes Löschen bleibt
    # zusätzlich möglich.
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)

    source_module: Mapped[str | None] = mapped_column(String(60), nullable=True, index=True)
    source_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Rollen-Zielgruppe einer Aufgabe (seit 1.5.0) -- allgemeine Erweiterung des claim/release-Modells
    # (1.4.3), nicht nur für Betriebskosten. NULL = wie bisher an jedes Büro-/Admin-Konto
    # (list_tasks_for_user()); z. B. "buero_finanzen" grenzt die Aufgabe auf Finanzen+Admin ein
    # (ROLE_RANK-Hierarchie, has_min_role()) -- ein buero_auftrag-Konto sieht/übernimmt sie dann nicht.
    # Wirkt auf JEDE Aufgabe, auch eine zugewiesene (task_visible_for_user(), seit 1.5.0; bis 1.9.368 stand
    # hier fälschlich, eine zugewiesene ignoriere das Feld). Seit 1.9.369 (F2 c) lehnt die Zuweisung von Hand
    # eine Person ab, deren Konto die Aufgabe nicht sähe (422); ein Modul legt sie dann empfängerlos an.
    min_visible_role: Mapped[str | None] = mapped_column(String(30), nullable=True, index=True)

    assigned_employee: Mapped["Employee | None"] = relationship()
    project: Mapped["Project | None"] = relationship()
    checklist_items: Mapped[list["TaskChecklistItem"]] = relationship(
        cascade="all, delete-orphan", order_by="TaskChecklistItem.sort_order, TaskChecklistItem.id"
    )


class TaskColumn(Base):
    """Konfigurierbare Kanban-Spalte für Aufgaben (seit 1.1.1) -- ersetzt die zuvor drei fest
    kodierten Status offen/in_arbeit/erledigt durch eine vom Admin frei erweiterbare, umbenenn-
    und sortierbare Liste. Task.status referenziert `key` (stabiler String), nicht die
    numerische id, damit ein Umbenennen (label) bestehende Aufgaben nicht verwaist."""

    __tablename__ = "task_columns"
    __table_args__ = (UniqueConstraint("key", name="uq_task_column_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(80))
    sort_order: Mapped[int] = mapped_column(default=0)
    is_done: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TaskChecklistItem(Base):
    """Abhakbarer Unterpunkt einer Aufgabe (seit 1.1.2), um sie strukturiert abzuarbeiten."""

    __tablename__ = "task_checklist_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    done: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    sort_order: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TaskSettings(Base):
    """Einstellungen für das Aufgabenmanagement-Modul (seit 1.1.3), Singleton wie
    LaborRateSettings (immer genau eine Zeile mit id=1)."""

    __tablename__ = "task_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    notify_on_assignment: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class MobileSettings(Base):
    """Einstellungen für die Monteursansicht (seit 1.3.0), Singleton wie TaskSettings/
    MaintenanceSettings (immer genau eine Zeile mit id=1). shift_end_time ist der einzige
    Zweck dieser Tabelle: eine feste Uhrzeit, ab der die Fahrzeug-Tablet-Anmeldung als beendet
    gilt (siehe is_past_shift_end() in app/mobile_settings.py) -- geprüft nur an den mobilen
    Einstiegspunkten (GET /mobil, GET /api/field-view/today -- /mobil hieß bis 1.3.60 /vor-ort), NICHT in der globalen
    Middleware, damit Schreibtisch-Nutzer mit demselben Login-Mechanismus davon unberührt
    bleiben."""

    __tablename__ = "mobile_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    shift_end_time: Mapped[dt_time] = mapped_column(Time, default=dt_time(19, 0), server_default="19:00:00")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class MaintenanceContract(Base):
    """Wiederkehrender Wartungsvertrag (seit 1.2.0, Modul "wartungen") -- erinnert zum
    Fälligkeitstermin (siehe check_due_contracts_and_create_reminders() in
    app/maintenance_contracts.py) über eine normale Aufgabe an den zuständigen Mitarbeiter,
    löst aber NIE selbständig einen neuen Vorgang aus (bewusst kein Scheduler, siehe CLAUDE.md
    -- ein Sachbearbeiter prüft und klickt bewusst). property_id (seit 1.2.9 optional, siehe
    CLAUDE.md) verweist auf ein zusätzliches "Objekt" des Kunden -- ohne Auswahl gilt die
    Hauptadresse des Kunden selbst als Einsatzort (contract_to_dict() in
    app/maintenance_contracts.py bildet diesen Rückfall nach). last_reminder_due_date ist der
    Idempotenz-Stempel, der verhindert, dass ein erneuter Seitenaufruf für denselben
    Fälligkeitszyklus ein zweites Mal erinnert.

    Positionen je Dachfläche (MaintenanceContractItem, seit 1.2.15): sobald ein Vertrag
    mindestens eine aktive (nicht archivierte) Position hat, lösen next_due_date/
    interval_months auf DIESER Klasse für Fälligkeit/Erinnerung/"Vorgang erstellen" NICHT mehr
    aus -- ausschließlich die Positionsebene entscheidet dann (siehe _is_due() in
    app/maintenance_contracts.py). Beide Spalten bleiben unangetastet für Verträge ohne
    Positionen sowie als Rückfall, falls alle Positionen wieder archiviert werden."""

    __tablename__ = "maintenance_contracts"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    interval_months: Mapped[int] = mapped_column(default=12)
    next_due_date: Mapped[date] = mapped_column(Date)
    last_reminder_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    template_project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True)
    responsible_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="aktiv", server_default="aktiv")
    # Archivieren (seit 1.2.10) -- rein informatives Ausblenden aus der Standardliste,
    # jederzeit umkehrbar, unabhängig von status (aktiv/pausiert/beendet). Gleiches Muster
    # wie Project.archived. Echtes Löschen (delete_contract()) bleibt zusätzlich möglich.
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer: Mapped["Customer"] = relationship()
    property: Mapped["Property | None"] = relationship()
    template_project: Mapped["Project | None"] = relationship()
    responsible_employee: Mapped["Employee | None"] = relationship()
    items: Mapped[list["MaintenanceContractItem"]] = relationship(
        back_populates="contract", cascade="all, delete-orphan", order_by="MaintenanceContractItem.id"
    )


class MaintenanceSettings(Base):
    """Einstellungen für das Modul "wartungen" (seit 1.2.6), Singleton wie LaborRateSettings/
    TaskSettings (immer genau eine Zeile mit id=1). reminder_lead_days steuert, ab wie vielen
    Tagen VOR next_due_date ein Wartungsvertrag bereits als fällig gilt (contract_to_dict()
    in app/maintenance_contracts.py) -- vorher galt nur "next_due_date <= heute" (rein
    überfällig, keine Vorlaufzeit), was dazu führte, dass ein erst in wenigen Tagen fälliger
    Vertrag nirgends auftauchte. default_responsible_employee_id ist der Rückfall, wenn ein
    einzelner Vertrag keinen eigenen responsible_employee_id trägt.

    use_roof_area_items (seit 1.2.19, Default False): steuert, ob "Zu wartende Dachflächen"
    (MaintenanceContractItem, seit 1.2.15 "Positionen" genannt) in der Oberfläche überhaupt
    erscheinen und ob sie die Fälligkeitssteuerung von der Vertragsebene übernehmen. Ist der
    Schalter aus, verhält sich JEDER Vertrag ausschließlich über next_due_date/interval_months,
    auch wenn er noch Altbestand-Positionen aus einer Zeit trägt, in der der Schalter an war --
    diese Zeilen bleiben in der DB, werden aber weder angezeigt noch für Fälligkeit/Erinnerung
    ausgewertet (siehe app/maintenance_contracts.py: _is_due(),
    check_due_contracts_and_create_reminders(), create_project_from_contract())."""

    __tablename__ = "maintenance_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    reminder_lead_days: Mapped[int] = mapped_column(default=30, server_default="30")
    use_roof_area_items: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    default_responsible_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    default_responsible_employee: Mapped["Employee | None"] = relationship()


class ServiceReport(Base):
    """Digitaler Einsatzbericht (seit 1.2.1, Modul "wartungen") -- Rapportbericht bei
    Reparaturen, Wartungsbericht bei Wartungen. Hängt bewusst am Order (nicht am
    MaintenanceContract), da auch spontane Reparaturen ohne Wartungsvertrag Berichte
    brauchen. Die zugehörigen Zeitbuchungen werden NICHT per eigener FK-Spalte an TimeEntry
    verknüpft -- Order verbindet beide bereits, GET /api/time-entries?order_id=... liefert die
    relevanten Buchungen direkt.

    Unveränderlich nach der Unterschrift (status="unterschrieben"), gleiches Muster wie
    Invoice/Order/Reminder. Erst die Unterschrift (sign_service_report() in
    app/service_reports.py) löst die "Rechnung erstellen"-Aufgabe für
    Order.caseworker_employee_id aus -- der erste echte Aufrufer der Automatisierungs-
    Anschlussstelle außerhalb der Wartungsverträge.

    maintenance_contract_id/maintenance_contract_item_id (seit 1.2.15, beide optional) werden
    von create_report() automatisch aus order.project.profile übernommen, sofern der Auftrag
    über create_project_from_contract() entstanden ist -- ein einmaliger Schnappschuss beim
    Anlegen, keine live nachgezogene Beziehung. Ermöglicht list_contract_history() in
    app/service_reports.py, ohne Order selbst um einen Vertragsbezug zu erweitern.

    roof_area_id/inspection_template_id/inspection_template_version (seit 1.2.16) waren der
    Auflösungs-Schnappschuss für die strukturierten Prüfpunkte (InspectionItem), als ein Bericht
    noch an genau einer Dachfläche hing. Seit 1.2.22 (mehrere Dachflächen je Bericht, siehe
    ServiceReportRoofArea) schreibt create_report() diese drei Spalten für NEUE Berichte nicht
    mehr -- sie bleiben nur zur Anzeige/Auswertung bestehender, vor 1.2.22 angelegter Berichte
    erhalten (nie verworfene Daten, gleiches Prinzip wie RoofArea.build_up). report_roof_areas
    ist die alleinige, verlässliche Quelle dafür, welche Dachflächen an einem NEUEN Bericht
    beteiligt waren -- unabhängig davon, ob die aufgelöste Vorlage für eine Fläche überhaupt
    Prüfpunkte erzeugt hat.

    advance_due_date_on_sign (seit 1.2.22): nur von create_maintenance_visit() ("Wartung
    durchführen" auf der Vertragsseite) gesetzt -- sign_report() schreibt dann bei der
    Unterschrift (nicht beim Anlegen!) die Fälligkeit des verknüpften MaintenanceContract fort.
    Ein abgebrochener/gelöschter Entwurf verschiebt den Turnus dadurch nicht. Der bestehende Weg
    "Vorgang erstellen" (create_project_from_contract()) schreibt die Fälligkeit weiterhin beim
    Anlegen fort und setzt dieses Feld nie -- beide Wege bleiben unabhängig, keine doppelte
    Fortschreibung.

    installer_signature_path/-name/-signed_at (seit 1.3.0, Monteursansicht): zweite,
    eigenständige Unterschrift -- signature_path/-name/signed_at bleiben unverändert die des
    KUNDEN (nicht umbenannt, um bestehende Referenzen/Daten nicht anzufassen), die neuen Spalten
    sind exakt parallel dazu für den MONTEUR. Beide nullable: ein vor 1.3.0 unterschriebener
    Bericht hat nur die Kunden-Unterschrift, die installer_*-Spalten bleiben NULL und werden im
    PDF/UI entsprechend ausgelassen statt eine leere zweite Spalte zu erzwingen. sign_report()
    verlangt für NEUE Unterschriften ab 1.3.0 beide auf einmal (keine eigene Tabelle -- die
    Kardinalität ist fix zwei, ein generischer Unterschriften-Join wäre eine Abstraktion ohne
    Gegenwert für einen Fall, der nie über zwei hinauswächst)."""

    __tablename__ = "service_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    report_type: Mapped[str] = mapped_column(String(30))  # rapport|wartung
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    performed_at: Mapped[date] = mapped_column(Date, default=berlin_today)  # seit 1.8.75 Berlin (Regel 20)
    signature_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    signature_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    signed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    installer_signature_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    installer_signature_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    installer_signed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="entwurf", server_default="entwurf")
    maintenance_contract_id: Mapped[int | None] = mapped_column(
        ForeignKey("maintenance_contracts.id"), nullable=True, index=True
    )
    maintenance_contract_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("maintenance_contract_items.id"), nullable=True, index=True
    )
    roof_area_id: Mapped[int | None] = mapped_column(ForeignKey("roof_areas.id"), nullable=True, index=True)
    inspection_template_id: Mapped[int | None] = mapped_column(ForeignKey("inspection_templates.id"), nullable=True)
    inspection_template_version: Mapped[int | None] = mapped_column(nullable=True)
    advance_due_date_on_sign: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Seit 1.9.42 (Stufe 4, R1 Nachrunde): die Zeiten des Berichtstags, wie sie bei der Unterschrift angezeigt waren (JSON,
    # app/service_reports.py::zeiten_des_berichts()); leer = Entwurf oder vor 1.9.42 unterschrieben.
    time_rows_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Seit 1.11.29 (Nebenbefund N3, Bauplan P2): die feste Fassung des PDFs, abgelegt im selben Commit wie die Unterschrift (Art „einsatzbericht“,
    # app/service_reports.py::sign_report()); leer = Entwurf oder vor 1.11.29 unterschrieben (PDF wie bisher bei jedem Abruf neu).
    pdf_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("sent_documents.id", name="fk_service_reports_pdf_document_id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    order: Mapped["Order"] = relationship()
    pdf_document: Mapped["SentDocument | None"] = relationship(foreign_keys=[pdf_document_id])  # seit 1.11.29
    created_by_employee: Mapped["Employee | None"] = relationship()
    maintenance_contract: Mapped["MaintenanceContract | None"] = relationship()
    maintenance_contract_item: Mapped["MaintenanceContractItem | None"] = relationship()
    roof_area: Mapped["RoofArea | None"] = relationship()
    inspection_template: Mapped["InspectionTemplate | None"] = relationship()
    report_roof_areas: Mapped[list["ServiceReportRoofArea"]] = relationship(
        cascade="all, delete-orphan", order_by="ServiceReportRoofArea.id"
    )
    inspection_items: Mapped[list["InspectionItem"]] = relationship(
        cascade="all, delete-orphan", order_by="InspectionItem.sort_order, InspectionItem.id"
    )
    findings: Mapped[list["Finding"]] = relationship(back_populates="service_report", cascade="all, delete-orphan", order_by="Finding.id")
    photos: Mapped[list["ServiceReportPhoto"]] = relationship(cascade="all, delete-orphan", order_by="ServiceReportPhoto.sort_order, ServiceReportPhoto.id")
    materials: Mapped[list["ServiceReportMaterial"]] = relationship(
        cascade="all, delete-orphan", order_by="ServiceReportMaterial.sort_order, ServiceReportMaterial.id"
    )
    assets: Mapped[list["ServiceReportAsset"]] = relationship(
        cascade="all, delete-orphan", order_by="ServiceReportAsset.sort_order, ServiceReportAsset.id"
    )


class ServiceReportRoofArea(Base):
    """Eine an einem ServiceReport beteiligte Dachfläche (seit 1.2.22, Mehrflächen-Berichte) --
    ein Objekt mit mehreren Dachflächen bekommt einen einzigen Bericht mit einer einzigen
    Unterschrift statt eines Berichts je Fläche. Trägt den je Fläche EIGENEN
    Vorlagen-Schnappschuss (verschiedene Flächen eines Berichts können unterschiedliche
    Dachtypen und damit unterschiedliche InspectionTemplate haben) -- das ersetzt die früher
    einzelne, jetzt nur noch für Altbestand gepflegte Schnappschuss-Spalte am ServiceReport
    selbst (siehe dessen Docstring). Ist zugleich die alleinige Quelle dafür, welche Flächen an
    einem Bericht beteiligt waren, auch wenn die aufgelöste Vorlage für eine Fläche keine
    Prüfpunkte erzeugt hat (inspection_template_id dann NULL).

    inspection_template_label_snapshot (seit 1.3.22) friert zusätzlich die Vorlagenbezeichnung
    zum Anlagezeitpunkt ein -- letzter loser Faden einer sonst bereits vollständig eingefrorenen
    Kette (RoofArea-Name, RoofComponent-Name, InspectionItem.text, Vorlagenversion), siehe CLAUDE.md
    "Eingefrorene Bauteil-/Dachflächennamen"/„Bekannte, bewusst offene Punkte" (1.3.12-Fund).

    Echte, neue Tabelle mit Cascade (ServiceReport.report_roof_areas) -- kein Regel-6-Fall wie
    die migrationsarmen Zusatztabellen zu bestehenden Kern-Tabellen."""

    __tablename__ = "service_report_roof_areas"

    id: Mapped[int] = mapped_column(primary_key=True)
    service_report_id: Mapped[int] = mapped_column(ForeignKey("service_reports.id"), index=True)
    roof_area_id: Mapped[int] = mapped_column(ForeignKey("roof_areas.id"), index=True)
    # Physischer Namens-Schnappschuss (seit 1.3.12) -- dieselbe Begründung wie
    # Finding.roof_component_name_snapshot: RoofArea.name kann sich nach der Unterschrift durch
    # eine Umbenennung ändern, roof_area_id selbst bleibt der reine FK. Nullable, Bestandszeilen
    # werden in der Migration aus dem heutigen Namen befüllt statt leer gelassen.
    roof_area_name_snapshot: Mapped[str | None] = mapped_column(String(255), nullable=True)
    inspection_template_id: Mapped[int | None] = mapped_column(ForeignKey("inspection_templates.id"), nullable=True)
    inspection_template_version: Mapped[int | None] = mapped_column(nullable=True)
    # Physischer Namens-Schnappschuss (seit 1.3.22) -- dieselbe Begründung wie
    # roof_area_name_snapshot oben: InspectionTemplate.label kann sich nach der Unterschrift durch
    # eine Umbenennung (update_template()) ändern, inspection_template_id selbst bleibt der reine
    # FK. Nullable, NULL wenn kein Template aufgelöst wurde (siehe inspection_template_id
    # oben) -- Bestandszeilen werden in der Migration aus dem heutigen Namen befüllt.
    inspection_template_label_snapshot: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    roof_area: Mapped["RoofArea"] = relationship()
    inspection_template: Mapped["InspectionTemplate | None"] = relationship()


class AuditLog(Base):
    """Unveränderliches fachliches Änderungsprotokoll."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    actor_user_id: Mapped[int | None] = mapped_column(nullable=True, index=True)
    actor_name: Mapped[str] = mapped_column(String(160), default="System", index=True)
    action: Mapped[str] = mapped_column(String(30), index=True)
    entity_type: Mapped[str] = mapped_column(String(80), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    entity_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    project_id: Mapped[int | None] = mapped_column(nullable=True, index=True)
    field_name: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    field_label: Mapped[str | None] = mapped_column(String(160), nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_method: Mapped[str | None] = mapped_column(String(12), nullable=True)
    request_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)


class DocumentLayoutBlock(Base):
    """Ein gezeichneter Rahmen-Baustein des gemeinsamen PDF-Rahmens (seit 1.0.58, ursprünglich für
    den positionsbasierten Angebots-Layout-Editor; dieser und sein content-tragender
    custom_text-Baustein sind beim Aufräumen nach dem PDF-Umbau in 1.3.20 entfernt worden, siehe
    CLAUDE.md "Gemeinsamer Dokumenttyp").

    Jeder Block hat eine feste Position/Größe in Millimetern auf der Seite
    (A4 = 210 x 297 mm, Ursprung oben links -- x wächst nach rechts, y wächst
    nach unten, das ist gebräuchlicher für Seitenlayout als reportlabs
    eigenes PDF-Koordinatensystem, das von unten links aus zählt; die
    Umrechnung passiert erst beim tatsächlichen Zeichnen).

    Seit 1.3.20 nur noch vier block_type-Werte in Gebrauch (FRAME_BLOCK_TYPES,
    app/document_frame.py): logo, company_header, footer_text, continuation_header -- der
    optionale, gezeichnete Rückfall neben Briefpapier-Hintergrund + Rändern (app/document_frame.py).
    `content` bleibt für alle vier leer, ihr Inhalt kommt aus den echten Einstellungen
    (GeneralSettings) bzw. wird zur Laufzeit berechnet (Seitenzahl, Wiederholungszeilen-Werte).

    document_type ist von Anfang an vorgesehen (nicht erst später nachgerüstet) -- seit 1.3.6
    teilen sich alle Dokumenttypen außer eigenen Sonderfällen denselben, unter
    document_type='default' abgelegten Satz (siehe app/document_type_fallback.py)."""

    __tablename__ = "document_layout_blocks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_type: Mapped[str] = mapped_column(String(20), index=True)  # 'quote' | 'order' | 'invoice' | 'reminder'
    block_type: Mapped[str] = mapped_column(String(30))
    label: Mapped[str] = mapped_column(String(120))
    x_mm: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    y_mm: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    width_mm: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    height_mm: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    font_size: Mapped[Decimal] = mapped_column(Numeric(4, 1), default=Decimal("9.5"))
    font_weight: Mapped[str] = mapped_column(String(10), default="normal")  # 'normal' | 'bold'
    text_align: Mapped[str] = mapped_column(String(10), default="left")  # 'left' | 'center' | 'right'
    visible: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(default=10)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DocumentLayoutBackground(Base):
    """Hintergrundbild (z.B. vorgedruckter Briefbogen) für einen
    Dokumenttyp im PDF-Layout-Editor (seit 1.0.61).

    Wird beim Rendern als volle Seite hinter allen Bausteinen gezeichnet --
    Betriebe mit fertig gestaltetem Briefbogen (Logo, Fußzeile, ggf.
    Dekorelemente bereits enthalten) können diesen direkt hinterlegen,
    statt Logo/Fußzeile aus einzelnen Bausteinen nachzubauen; die
    vorhandenen Sichtbarkeits-Schalter auf logo/footer_text erlauben es,
    diese dann einfach auszublenden, da der Briefbogen sie bereits zeigt.

    Ein Hintergrund pro (document_type, page_type) -- analog zum einen Firmenlogo in
    GeneralSettings, nur mit einer zweiten Achse. Die Datei selbst liegt im eigenen
    Speicherordner, siehe app/document_layout_background.py.

    page_type (seit 1.3.1, Muster wie DocumentPageMargins.page_type): 'first' (Seite 1) oder
    'continuation' (Folgeseiten) -- ein Betrieb kann für ein mehrseitiges Dokument
    unterschiedliches Briefpapier je Seitentyp hinterlegen (z. B. Adressfenster nur auf Seite 1).
    server_default='first' setzt beim Migrieren bestehende Zeilen (bisher genau eine je
    document_type, z. B. das Angebot) automatisch auf 'first' -- unveränderte Bedeutung für
    bestehende Aufrufer, die page_type nicht angeben (siehe get_background() in
    app/document_layout.py). repeat_on_every_page bleibt nur für diesen Altbestandsfall
    (Angebot, ein einzelner Hintergrund) relevant; bei getrennten Seitentyp-Hintergründen (neu
    seit 1.3.1, siehe app/document_frame.py) übernimmt die bloße Existenz der
    'continuation'-Zeile dieselbe Rolle, ein zusätzliches Flag wäre dort redundant.

    repeat_on_every_page (seit 1.0.67): steuert, ob der (einzelne, 'first') Hintergrund bei
    mehrseitigen Dokumenten auf jeder Seite erscheint oder nur auf der ersten -- bewusst als
    Einstellung statt fester Regel, da beide Varianten je nach vorgedrucktem Papierbestand
    sinnvoll sein können."""

    __tablename__ = "document_layout_backgrounds"
    __table_args__ = (UniqueConstraint("document_type", "page_type", name="uq_document_layout_background_type_page"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_type: Mapped[str] = mapped_column(String(20), index=True)
    page_type: Mapped[str] = mapped_column(String(20), default="first", server_default="first")
    stored_filename: Mapped[str] = mapped_column(String(255))
    repeat_on_every_page: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DocumentPageMargins(Base):
    """Feste Randabstände je Seitentyp (seit 1.0.69) -- ergänzt die bisher
    im Code fest verdrahteten Werte (PAGE_BOTTOM_MARGIN_MM,
    CONTINUATION_CONTENT_START_MM in app/quote_layout_pdf.py) um eine
    editierbare Einstellung.

    Separat für page_type='first' (Seite 1) und 'continuation'
    (Folgeseiten), da beide unterschiedliche Anforderungen haben können --
    z.B. mehr oberer Rand auf Seite 1 durch den Firmenkopf, dafür ein
    schlankerer Rand auf Folgeseiten, die nur die schlichte
    Fortsetzungs-Kopfzeile tragen.

    top_mm/bottom_mm steuern direkt die Seitenumbruch-Grenzen der
    Positionsliste (siehe _draw_items_table_paginated). left_mm/right_mm
    positionieren zusätzlich die Fortsetzungs-Kopfzeile und werden im
    Layout-Editor als Hilfslinie eingeblendet -- sie schränken bestehende
    Bausteinpositionen aber bewusst nicht automatisch ein, da die freie
    Positionierung einzelner Bausteine ein zentrales Merkmal des Editors
    bleibt."""

    __tablename__ = "document_page_margins"
    __table_args__ = (UniqueConstraint("document_type", "page_type", name="uq_document_page_margins"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_type: Mapped[str] = mapped_column(String(20), index=True)
    page_type: Mapped[str] = mapped_column(String(20))  # 'first' | 'continuation'
    top_mm: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    bottom_mm: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    left_mm: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    right_mm: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SmtpSettings(Base):
    """E-Mail-Versand-Konfiguration (seit 1.0.74, um Microsoft 365/OAuth 2.0
    seit 1.0.79 erweitert -- Tabellenname aus historischen Gründen weiterhin
    'smtp_settings', deckt inzwischen beide Versandwege ab).

    Bewusst allgemein gehalten, nicht auf das Mahnwesen beschränkt -- soll
    künftig für alle Vorgänge (Angebot/Auftrag/Rechnung/Mahnung) dieselbe,
    einmal hinterlegte Konfiguration verwenden. Ein gemeinsames
    Firmenpostfach ergibt fachlich mehr Sinn als je Benutzer eigene
    Zugangsdaten, daher als Singleton wie GeneralSettings.

    send_method wählt zwischen zwei grundsätzlich verschiedenen Versandwegen
    (Klärung: "zusätzlich als wählbare Alternative"):
    - 'smtp': klassisches SMTP mit Benutzername/Passwort (host/port/username/
      password_encrypted/encryption/sender_email/sender_name)
    - 'graph_oauth2': Microsoft Graph API mit OAuth 2.0 Client-Credentials-Flow
      (graph_*-Felder) -- für Microsoft 365/Exchange Online, wo SMTP AUTH
      zunehmend deaktiviert ist. App-only (ohne interaktive Anmeldung); Mail.Send
      ist NICHT in Entra ID erteilt, sondern über Exchange "RBAC for Applications"
      auf die Gruppe ERP-Zugriff beschränkt -- graph_sender_mailbox muss Mitglied
      dieser Gruppe sein.

    password_encrypted/graph_client_secret_encrypted liegen NIE im Klartext
    in der Datenbank -- siehe app/crypto.py (encrypt_secret/decrypt_secret),
    abgeleitet vom bereits bestehenden secret_key() aus app/auth.py. Nur für
    Administratoren einsehbar/änderbar (siehe app/routers/email_settings.py),
    und werden auch beim Bearbeiten nie entschlüsselt an die Oberfläche
    zurückgegeben -- wichtig, sobald mehrere Personen Zugriff auf das ERP
    haben.
    """

    __tablename__ = "smtp_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    send_method: Mapped[str] = mapped_column(String(20), default="smtp", server_default="smtp")  # 'smtp' | 'graph_oauth2'
    host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    port: Mapped[int] = mapped_column(default=587)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    encryption: Mapped[str] = mapped_column(String(20), default="starttls")  # 'starttls' | 'ssl' | 'none'
    sender_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Microsoft Graph / OAuth 2.0 (seit 1.0.79)
    graph_tenant_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    graph_client_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    graph_client_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    graph_sender_mailbox: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DocumentEmailTemplate(Base):
    """E-Mail-Betreff/-Text-Vorlage je Dokumenttyp (seit 1.0.82).

    Analog zu ReminderLevel.email_subject_template/email_body_template,
    aber für Dokumenttypen ohne Stufen-Konzept -- Angebot/Auftrag/Rechnung
    haben (anders als Mahnungen) keine 1./2./3. Stufe, daher genau eine
    Vorlage je Dokumenttyp statt mehrerer.

    NULL bedeutet "noch nicht angepasst" -- die jeweilige Versandfunktion
    (siehe send_quote_email/send_order_email/send_invoice_email) nutzt dann
    einen eingebauten Standardtext, damit der Versand auch ohne manuelle
    Anpassung sofort funktioniert."""

    __tablename__ = "document_email_templates"
    __table_args__ = (UniqueConstraint("document_type", name="uq_document_email_template_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_type: Mapped[str] = mapped_column(String(20), index=True)  # 'quote' | 'order' | 'invoice' | 'checklist' (seit 1.8.20) | 'contract' (seit 1.8.33)
    subject_template: Mapped[str | None] = mapped_column(String(255), nullable=True)
    body_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class RoofArea(Base):
    """Einzelne Dachfläche eines Objekts (seit 1.2.14) -- ein Dachdeckerbetrieb wartet nicht
    "ein Objekt", sondern einzelne Dachflächen mit eigenen Bauteilen (RoofComponent). Erst auf
    Bauteil-Ebene werden spätere Prüfpunkte/Mängel/Historie fachlich sinnvoll ("Gully Nordost,
    dritte Verstopfung in zwei Jahren" statt "Dach hat Probleme").

    build_up/insulation (seit 1.2.18 NUR NOCH HISTORISCH): ursprünglich freier Text für den
    Dachaufbau, seit 1.2.18 durch die strukturierte Schichtenliste (RoofLayer) abgelöst. Die
    Spalten werden NICHT gelöscht (Altbestand geht sonst verloren) und bleiben in
    roof_area_to_dict() lesbar, aber kein Code-Pfad (create_roof_area()/update_roof_area())
    schreibt sie noch -- die Oberfläche zeigt sie nur noch schreibgeschützt als "Aufbau
    (Altbestand, Freitext)", wenn befüllt.

    Gewährleistung aus Abnahmen (seit 1.8.46): nie gespeichert, sondern aus jeder nicht verworfenen Abnahme
    abgeleitet, die diese Dachfläche nennt (OrderAcceptanceRoofArea). Eine so genannte Dachfläche lässt sich nur
    noch archivieren, nicht löschen."""

    __tablename__ = "roof_areas"

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    roof_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    covering: Mapped[str | None] = mapped_column(String(120), nullable=True)
    pitch_degrees: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    area_sqm: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    build_up: Mapped[str | None] = mapped_column(Text, nullable=True)
    insulation: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_renovation: Mapped[date | None] = mapped_column(Date, nullable=True)
    contractor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Garantie Dritter (Hersteller oder Fremdfirma) bis -- seit 1.8.46 so benannt, vorher warranty_until
    # ("Gewährleistung bis", von Hand gepflegt, ohne Bezug zu Auftrag oder Abnahme). Die Gewährleistung des
    # Betriebs steht nie hier, sondern wird aus der Abnahme abgeleitet (app/acceptances.py, app/warranty.py).
    third_party_guarantee_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    sketch_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    property: Mapped["Property"] = relationship(back_populates="roof_areas")
    components: Mapped[list["RoofComponent"]] = relationship(
        back_populates="roof_area", cascade="all, delete-orphan",
        order_by="RoofComponent.sort_order, RoofComponent.id",
    )
    # Kein order_by hier: die Anzeigereihenfolge richtet sich nach RoofLayerType.sort_order
    # (einer anderen Tabelle) -- Sortierung passiert ausschließlich auf Dict-Ebene in
    # list_roof_layers() (app/roof_areas.py).
    layers: Mapped[list["RoofLayer"]] = relationship(cascade="all, delete-orphan", order_by="RoofLayer.id")


class RoofComponent(Base):
    """Einzelnes Bauteil einer Dachfläche (seit 1.2.14) -- rein neuer Tabellenbaum unterhalb
    von RoofArea, deshalb echte Relationship mit cascade statt migrationsarmem Sonderweg (Regel
    6 gilt hier nicht, da keine bestehende Kerntabelle per ALTER TABLE erweitert wird). sort_order
    (nicht die id) bestimmt die Reihenfolge, da aus dem Bauteilbestand später Prüfpunkte einer
    vom Monteur in fester Reihenfolge abzuarbeitenden Checkliste entstehen sollen."""

    __tablename__ = "roof_components"

    id: Mapped[int] = mapped_column(primary_key=True)
    roof_area_id: Mapped[int] = mapped_column(ForeignKey("roof_areas.id"), index=True)
    component_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    name: Mapped[str] = mapped_column(String(255))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    year_built: Mapped[int | None] = mapped_column(nullable=True)
    sketch_x: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    sketch_y: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    sketch_w: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    sketch_h: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    sort_order: Mapped[int] = mapped_column(default=100)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    roof_area: Mapped["RoofArea"] = relationship(back_populates="components")


class RoofComponentType(Base):
    """Bauteilart (seit 1.2.19) -- vorher eine reine SettingOptionGroup ("roof_component_types"),
    zur echten Tabelle nach dem Muster von RoofLayerType (1.2.18) hochgestuft, damit is_area
    (flächige vs. punktförmige Markierung auf der Skizze, z. B. Photovoltaik-Felder) an der
    Bauteilart selbst hängt statt inkonsistent am einzelnen RoofComponent. key bleibt bewusst
    textidentisch zu den bisherigen Options-Werten ("Gully", "Photovoltaik", ...), damit
    RoofComponent.component_type/InspectionTemplateItem.component_type (beide einfache Strings,
    kein FK -- exakt wie RoofArea.roof_type schon heute) unverändert weiter funktionieren."""

    __tablename__ = "roof_component_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True)
    label: Mapped[str] = mapped_column(String(120))
    is_area: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class MaintenanceWindow(Base):
    """Saisonales Wartungsfenster (seit 1.2.15, Modul "wartungen") -- z. B. "Frühjahr" (März-Mai),
    "Herbst" (Oktober-November). month_to < month_from ist erlaubt (Fenster über den
    Jahreswechsel, z. B. Dezember-Februar). month_from ist der Ankermonat für die jährliche
    Wiederkehr (_next_window_opening() in app/maintenance_contracts.py), month_to bestimmt
    zusammen mit month_from, wann eine fällige Position als "überfällig" gilt
    (_window_close_date()/_is_item_overdue())."""

    __tablename__ = "maintenance_windows"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(80))
    month_from: Mapped[int] = mapped_column()
    month_to: Mapped[int] = mapped_column()
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class MaintenanceContractItem(Base):
    """Position je Dachfläche innerhalb eines Wartungsvertrags (seit 1.2.15) -- rein neuer
    Tabellenbaum unterhalb von MaintenanceContract, deshalb echte Relationship mit Cascade
    (Regel 6 aus CLAUDE.md gilt hier nicht, keine bestehende Kerntabelle wird per ALTER TABLE
    erweitert). Sobald ein Vertrag mindestens eine aktive (nicht archivierte) Position hat,
    steuert ausschließlich die Positionsebene Fälligkeit/Erinnerung -- siehe
    MaintenanceContract.next_due_date/interval_months. template_project_id ist optional und
    geht dem Vertrags-Mustervorgang (MaintenanceContract.template_project_id) vor, da
    unterschiedliche Positionen unterschiedliche Mustervorgänge brauchen können (z. B.
    Flachdachwartung vs. Rinnenreinigung)."""

    __tablename__ = "maintenance_contract_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_id: Mapped[int] = mapped_column(ForeignKey("maintenance_contracts.id"), index=True)
    roof_area_id: Mapped[int] = mapped_column(ForeignKey("roof_areas.id"), index=True)
    maintenance_window_id: Mapped[int] = mapped_column(ForeignKey("maintenance_windows.id"), index=True)
    template_project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True)
    inspection_template_id: Mapped[int | None] = mapped_column(ForeignKey("inspection_templates.id"), nullable=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(nullable=True)
    next_due_date: Mapped[date] = mapped_column(Date)
    last_reminder_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    contract: Mapped["MaintenanceContract"] = relationship(back_populates="items")
    roof_area: Mapped["RoofArea"] = relationship()
    maintenance_window: Mapped["MaintenanceWindow"] = relationship()
    template_project: Mapped["Project | None"] = relationship()
    inspection_template: Mapped["InspectionTemplate | None"] = relationship()


class InspectionTemplate(Base):
    """Prüfvorlage je Dachtyp (seit 1.2.16, Modul "wartungen") -- beschreibt, was je Bauteilart
    bei einer Wartung zu prüfen ist. Wird beim Anlegen eines Wartungsberichts gegen den
    tatsächlichen Bauteilbestand der betroffenen Dachfläche "multipliziert"
    (_generate_inspection_items() in app/service_reports.py) und liefert so die konkreten
    InspectionItem-Zeilen des Berichts -- die Vorlage selbst bleibt danach frei bearbeitbar,
    da alles Relevante physisch in den Bericht kopiert wird. version wird bei jedem
    inhaltlichen Speichern (Metadaten oder Punkte, siehe app/inspection_templates.py) um eins
    erhöht -- der Schnappschuss-Stempel, gegen welchen Stand ein Bericht generiert wurde
    (ServiceReport.inspection_template_version)."""

    __tablename__ = "inspection_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(160))
    roof_type: Mapped[str | None] = mapped_column(String(80), nullable=True)  # NULL = gilt für jeden Dachtyp
    version: Mapped[int] = mapped_column(default=1, server_default="1")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    items: Mapped[list["InspectionTemplateItem"]] = relationship(
        back_populates="template", cascade="all, delete-orphan",
        order_by="InspectionTemplateItem.sort_order, InspectionTemplateItem.id",
    )


class RoofTypeInspectionTemplateDefault(Base):
    """Explizite Zuordnung "je Dachtyp genau eine Standardvorlage" (seit 1.2.22) --
    ersetzt in _resolve_inspection_template() die bisherige implizite Auflösung über den
    niedrigsten InspectionTemplate.sort_order, wenn mehrere Vorlagen denselben roof_type tragen.
    roof_type ist absichtlich ein freier String (wie überall in diesem Bereich, siehe
    RoofArea.roof_type) statt eines FK auf eine eigene Dachtyp-Tabelle, passend zur Optionsgruppe
    "roof_types". Eine fehlende Zeile für einen Dachtyp bedeutet "noch keine Standardvorlage
    zugeordnet" -- _resolve_inspection_template() fällt dann auf die vierte Stufe (roof_type IS
    NULL) zurück, kein Fehler."""

    __tablename__ = "roof_type_inspection_template_defaults"

    id: Mapped[int] = mapped_column(primary_key=True)
    roof_type: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    inspection_template_id: Mapped[int] = mapped_column(ForeignKey("inspection_templates.id"))

    inspection_template: Mapped["InspectionTemplate"] = relationship()


class InspectionTemplateItem(Base):
    """Einzelner Prüfpunkt einer Vorlage (seit 1.2.16). component_type (aus der Optionsgruppe
    roof_component_types) bestimmt, ob dieser Punkt beim Generieren genau einmal entsteht
    (component_type NULL) oder einmal je aktivem, nicht archiviertem RoofComponent passenden
    Typs der betroffenen Dachfläche. item_type ist ein festes Tupel im Code
    (INSPECTION_ITEM_TYPES in app/inspection_templates.py), keine Optionsgruppe -- die Werte
    steuern Renderlogik und Validierung, nicht nur eine Beschriftung."""

    __tablename__ = "inspection_template_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("inspection_templates.id"), index=True)
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    group_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    component_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    text: Mapped[str] = mapped_column(String(500))
    item_type: Mapped[str] = mapped_column(String(30))
    required: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    target_min: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    target_max: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    photo_required: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    photo_before_after: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    template: Mapped["InspectionTemplate"] = relationship(back_populates="items")


class InspectionItem(Base):
    """Konkreter Prüfpunkt eines Einsatzberichts (seit 1.2.16) -- entsteht durch Multiplikation
    einer InspectionTemplateItem gegen den Bauteilbestand einer Dachfläche
    (_generate_inspection_items() in app/service_reports.py). text/item_type/required/
    target_min/target_max/unit/die photo_*-Flags werden dabei PHYSISCH kopiert, nie zur
    Laufzeit von der Vorlage gelesen -- ändert sich die Vorlage später, ändert sich ein bereits
    erzeugter Bericht nicht rückwirkend. template_item_id/roof_component_id sind entsprechend
    reine, optionale Herkunftsangaben. template_item_id zeigt nie ins Leere: leer heißt "von Hand
    ergänzt" (seit 1.9.41 nur so löschbar), und ein Vorlagenpunkt, der in Berichten steckt, lässt sich
    seit 1.9.43 nicht löschen (409, delete_template_item(); bis 1.9.42 stand hier "dürfen ins Leere zeigen").

    roof_area_id (seit 1.2.22, Mehrflächen-Berichte) wird bei JEDER Generierung gesetzt --
    unabhängig davon, ob roof_component_id gesetzt ist. Für component-lose Punkte (component_type
    NULL auf der Vorlage) ist das der EINZIGE Weg, die Fläche zu kennen; für component-gebundene
    Punkte wäre roof_component.roof_area_id zwar redundant ableitbar, die direkte Spalte
    vermeidet aber einen Join bei jeder Gruppierung nach Fläche auf der Berichtsseite.

    client_uuid ist für den späteren Offline-Betrieb vorgesehen: ein mobiler Schreibvorgang
    bringt eine clientseitig erzeugte UUID mit, der Server nimmt sie idempotent an (die
    Warteschlange selbst kommt erst später, die Struktur aber schon jetzt). Der
    Unique-Constraint auf (service_report_id, client_uuid) funktioniert mit NULL wie gewünscht,
    da Standard-SQL NULL-Werte in einem UNIQUE-Constraint als paarweise verschieden behandelt
    -- beliebig viele Zeilen ohne client_uuid sind erlaubt, nur ein doppelter, tatsächlich
    gesetzter client_uuid auf demselben Bericht verstößt gegen den Constraint."""

    __tablename__ = "inspection_items"
    __table_args__ = (UniqueConstraint("service_report_id", "client_uuid", name="uq_inspection_item_client_uuid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    service_report_id: Mapped[int] = mapped_column(ForeignKey("service_reports.id"), index=True)
    template_item_id: Mapped[int | None] = mapped_column(ForeignKey("inspection_template_items.id"), nullable=True)
    roof_component_id: Mapped[int | None] = mapped_column(ForeignKey("roof_components.id"), nullable=True)
    roof_area_id: Mapped[int | None] = mapped_column(ForeignKey("roof_areas.id"), nullable=True, index=True)
    sort_order: Mapped[int] = mapped_column()
    group_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    text: Mapped[str] = mapped_column(String(500))
    item_type: Mapped[str] = mapped_column(String(30))
    required: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    target_min: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    target_max: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    photo_required: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    photo_before_after: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    result: Mapped[str | None] = mapped_column(String(20), nullable=True)  # ok|nok|na
    condition_grade: Mapped[int | None] = mapped_column(nullable=True)  # 1-4
    measured_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(nullable=True)  # nur leak_test
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    recorded_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    client_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    template_item: Mapped["InspectionTemplateItem | None"] = relationship()
    roof_component: Mapped["RoofComponent | None"] = relationship()
    roof_area: Mapped["RoofArea | None"] = relationship()
    recorded_by_employee: Mapped["Employee | None"] = relationship()


class Finding(Base):
    """Mangel aus einem Einsatzbericht (seit 1.2.17) -- macht aus einem negativen Prüfergebnis
    eine Handlung. Die FESTSTELLUNG (description, severity, Bauteilbezug, Fotos) ist nach der
    Unterschrift des Berichts eingefroren; ihre NACHVERFOLGUNG (status, action von
    "zurueckgestellt" weg, resubmission_date, follow_up_*, closed_*) bleibt bewusst lebendig --
    ein Mangel wird oft erst Wochen nach der Unterschrift erledigt. Siehe
    update_finding_followup() in app/findings.py, die einzige Stelle, die nach der Unterschrift
    noch schreiben darf.

    status="zurueckgestellt" (unabhängig von action="zurueckgestellt", gleicher Wortlaut, zwei
    getrennte Konzepte): action ist die bei Anlage getroffene Entscheidung, status kann
    unabhängig davon jederzeit manuell so gesetzt werden."""

    __tablename__ = "findings"
    __table_args__ = (UniqueConstraint("service_report_id", "client_uuid", name="uq_finding_client_uuid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    service_report_id: Mapped[int] = mapped_column(ForeignKey("service_reports.id"), index=True)
    inspection_item_id: Mapped[int | None] = mapped_column(ForeignKey("inspection_items.id"), nullable=True, index=True)
    roof_component_id: Mapped[int | None] = mapped_column(ForeignKey("roof_components.id"), nullable=True, index=True)
    # Physischer Namens-Schnappschuss (seit 1.3.12) -- roof_component_id selbst bleibt der FK
    # (Bauteilbezug ist laut Klassendocstring eingefroren, d.h. zeigt nie auf ein anderes Bauteil),
    # aber RoofComponent.name kann sich nach der Unterschrift ändern (Umbenennung); ohne diese
    # Spalte würde finding.roof_component.name den AKTUELLEN statt den damaligen Namen liefern.
    # Nullable, da Bestandszeilen ihn nicht rückwirkend historisch korrekt haben können (siehe
    # Migration, die ihn dort aus dem heutigen Namen befüllt statt leer zu lassen).
    roof_component_name_snapshot: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(30))
    action: Mapped[str] = mapped_column(String(40))
    follow_up_order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    follow_up_project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True)
    follow_up_task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    resubmission_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="offen", server_default="offen", index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    # Seit 1.9.112 (Migration 3e9b7c41d2a8): „erfasst von“ -- das Konto, das den Befund angelegt hat, und sein Name beim Anlegen; gesetzt vom
    # Server aus der Anmeldung (app/routers/findings.py). Leer bei Befunden von vor 1.9.112. Ohne Fremdschlüssel wie
    # EmailDispatch.created_by_user_id (ein Konto bleibt löschbar).
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    client_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)

    service_report: Mapped["ServiceReport"] = relationship(back_populates="findings")
    inspection_item: Mapped["InspectionItem | None"] = relationship()
    roof_component: Mapped["RoofComponent | None"] = relationship()
    closed_by_employee: Mapped["Employee | None"] = relationship(foreign_keys=[closed_by_employee_id])
    created_by_employee: Mapped["Employee | None"] = relationship(foreign_keys=[created_by_employee_id])
    # Nur Lesezugriff (kein cascade hier) -- die Löschkaskade läuft über
    # ServiceReport.photos (service_report_id), diese Relationship greift über die andere FK
    # (finding_id) auf dieselbe Tabelle zu, rein für den bequemen Zugriff finding.photos.
    photos: Mapped[list["ServiceReportPhoto"]] = relationship(back_populates="finding", order_by="ServiceReportPhoto.sort_order, ServiceReportPhoto.id")


class ServiceReportPhoto(Base):
    """Foto zu einem Einsatzbericht (seit 1.2.17) -- gehört immer zu GENAU EINEM Prüfpunkt ODER
    GENAU EINEM Mangel, nie zu beidem, nie zu keinem (Business-Logik-Prüfung in
    app/service_reports.py::add_photo(), siehe dort für die Begründung gegen einen
    CheckConstraint). kind ("vorher"/"nachher"/"allgemein") ist nur bei einem Prüfpunkt mit
    photo_before_after relevant, sonst immer "allgemein"."""

    __tablename__ = "service_report_photos"
    __table_args__ = (UniqueConstraint("service_report_id", "client_uuid", name="uq_service_report_photo_client_uuid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    service_report_id: Mapped[int] = mapped_column(ForeignKey("service_reports.id"), index=True)
    inspection_item_id: Mapped[int | None] = mapped_column(ForeignKey("inspection_items.id"), nullable=True, index=True)
    finding_id: Mapped[int | None] = mapped_column(ForeignKey("findings.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20))
    file_path: Mapped[str] = mapped_column(String(255))
    original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    caption: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    client_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)

    inspection_item: Mapped["InspectionItem | None"] = relationship()
    finding: Mapped["Finding | None"] = relationship(back_populates="photos")
    created_by_employee: Mapped["Employee | None"] = relationship()


class ServiceReportMaterial(Base):
    """Verbrauchtes Material zu einem Einsatzbericht (seit 1.2.23) -- der Monteur erfasst nur,
    WAS verbraucht wurde, NIE einen Preis (bewusst keine Preisspalte hier); die Bepreisung
    passiert ausschließlich beim Rechnungslauf im Büro (create_invoice_from_time_entries() in
    app/invoices.py).

    Zwei gleichwertige Erfassungswege: material_id gesetzt (aus dem Katalog gewählt) kopiert
    description/unit als Schnappschuss aus Material -- ändert sich der Katalogeintrag später,
    bleibt hier stehen, was tatsächlich verbaut wurde. material_id leer (frei eingetippt) --
    description/quantity kommen direkt vom Monteur, es entsteht dabei NIE ein neuer
    Material-Katalogeintrag (der Katalog ist Stammdatenpflege des Büros).

    roof_area_id/inspection_item_id/finding_id sind alle unabhängig optional und schließen sich
    NICHT aus (anders als bei ServiceReportPhoto, das genau eins von beiden verlangt) --
    Material kann pauschal am Bericht hängen, einer Fläche zugeordnet sein und/oder zu einem
    konkreten Mangel gehören.

    Unveränderlich nach der Unterschrift (status="unterschrieben"), wie Prüfpunkte und Fotos --
    anders als beim Finding gibt es hier keinen lebendigen Nachverfolgungsteil, was verbaut
    wurde ändert sich nicht mehr. sign_report() bekommt dafür KEINE neue Pflichtprüfung, ein
    Einsatz ohne Materialverbrauch ist normal."""

    __tablename__ = "service_report_materials"
    __table_args__ = (
        UniqueConstraint("service_report_id", "client_uuid", name="uq_service_report_material_client_uuid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    service_report_id: Mapped[int] = mapped_column(ForeignKey("service_reports.id"), index=True)
    material_id: Mapped[int | None] = mapped_column(ForeignKey("materials.id"), nullable=True, index=True)
    description: Mapped[str] = mapped_column(String(255))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3))
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    roof_area_id: Mapped[int | None] = mapped_column(ForeignKey("roof_areas.id"), nullable=True, index=True)
    inspection_item_id: Mapped[int | None] = mapped_column(ForeignKey("inspection_items.id"), nullable=True, index=True)
    finding_id: Mapped[int | None] = mapped_column(ForeignKey("findings.id"), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    client_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)

    material: Mapped["Material | None"] = relationship()
    roof_area: Mapped["RoofArea | None"] = relationship()
    inspection_item: Mapped["InspectionItem | None"] = relationship()
    finding: Mapped["Finding | None"] = relationship()
    created_by_employee: Mapped["Employee | None"] = relationship()


class ServiceReportAsset(Base):
    """Eingesetztes Betriebsmittel an einem Einsatzbericht (seit 1.4.5, Betriebsmittelverwaltung
    Stufe 3) -- reine Dokumentation: KEINE Menge, KEINE Kosten, KEINE Betriebsstunden in dieser
    Version (siehe CLAUDE.md "Betriebsmittelverwaltung" -> Stufe 3).

    asset_id ist Pflicht (anders als ServiceReportMaterial.material_id) -- ein Betriebsmittel
    wird immer aus dem Katalog der freigegebenen Assets gewählt, nie frei eingetippt (siehe
    operational_assets.py::list_selectable_assets()). Trotzdem zusätzlich ein physischer
    Namens-Schnappschuss (asset_name_snapshot), dasselbe Muster wie
    Finding.roof_component_name_snapshot/ServiceReportRoofArea.roof_area_name_snapshot (seit
    1.3.12): ein unterschriebener Bericht ist ein Nachweis -- wird das Betriebsmittel (oder die
    zugrunde liegende, live aufgelöste OperationalResource) später umbenannt, darf sich die
    Anzeige eines bereits unterschriebenen Berichts nicht rückwirkend ändern. asset_id bleibt
    zusätzlich als echter Verweis erhalten (für eine spätere Kostenauswertung über den
    Katalogeintrag) -- delete_asset() (app/operational_assets.py) blockiert deshalb das Löschen
    eines Betriebsmittels, das noch in mindestens einem Einsatzbericht referenziert wird (Muster
    delete_roof_component()), damit asset_id nie ins Leere zeigt; Archivieren (active=False)
    bleibt dafür uneingeschränkt möglich.

    VORBEREITET FÜR SPÄTER, NICHT VORGEBAUT (dasselbe Muster wie client_uuid bei den Fotos,
    cost_notes am Betriebsmittel selbst): diese Tabelle ist die vorgesehene Stelle für die
    spätere Kosten-/Abrechnungserweiterung (Betriebsstunden, Mietdauer, abrechenbare Menge, die
    in eine Rechnung fließen) -- ein Datensatz je Einsatz, kein Name in einer Liste. Kommt diese
    Erweiterung, sind es nullable ALTER TABLE ADD COLUMN-Ergänzungen auf genau dieser Zeile,
    keine Strukturänderung. notes ist bewusst das einzige Zusatzfeld dieser Stufe und bleibt rein
    intern -- erscheint NIE im Kundenbericht (siehe app/service_report_pdf.py).

    Unveränderlich nach der Unterschrift (status="unterschrieben"), wie Material/Fotos/
    Prüfpunkte -- _require_draft_report() (app/service_reports.py) ist dieselbe Sperre."""

    __tablename__ = "service_report_assets"
    __table_args__ = (
        UniqueConstraint("service_report_id", "client_uuid", name="uq_service_report_asset_client_uuid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    service_report_id: Mapped[int] = mapped_column(ForeignKey("service_reports.id"), index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("operational_assets.id"), index=True)
    asset_name_snapshot: Mapped[str] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    client_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)

    asset: Mapped["OperationalAsset"] = relationship()
    created_by_employee: Mapped["Employee | None"] = relationship()


class RoofLayerType(Base):
    """Schichttyp im Dachaufbau (seit 1.2.18) -- welche Schichten bei einer Dachfläche
    abgefragt werden, hängt vom Dachtyp ab (roof_type, NULL = gilt für jeden Dachtyp).
    option_group verweist auf den group_key einer SettingOptionGroup, aus der die Ausführung
    gewählt wird -- bewusst NICHT über den Leistungskatalog (Material/MaterialGroup): der
    Katalog dient der Preisfindung, der Dachaufbau der Dokumentation, was vor zwanzig Jahren
    verbaut wurde steht in keinem aktuellen Katalog. Ein Schichttyp ohne option_group
    (Konterlattung, Dachlattung, Trennlage, sowie die Gründach-spezifischen Schichten ohne
    definierte Ausführungsliste) hat in der Oberfläche nur den Ja/Nein-Umschalter und ein
    Bemerkungsfeld.

    Bekannte, bewusst offene Schwachstelle (siehe CLAUDE.md, "Bekannte, bewusst offene
    Punkte"): die Flachdach- und Gründach-Zeilen der Migrations-Seed-Daten sind aus
    Rücksicht auf roof_type als EINZELNES Feld je Schichttyp bewusst redundant (dieselbe
    Schicht unter zwei verschiedenen key-Werten) statt über eine Mehrfachzuordnung gelöst.

    has_execution/has_notes (seit 1.2.19): has_thickness war zu grob -- ein Schichttyp ohne
    option_group hat nie eine Ausführungsauswahl, unabhängig vom Flag; has_execution macht das
    explizit steuerbar (z. B. um eine vorhandene Ausführungsliste vorübergehend auszublenden,
    ohne option_group zu leeren). has_notes blendet das Bemerkungsfeld aus, wenn ein Schichttyp
    keine Freitext-Bemerkung braucht. Ein deaktiviertes Feld verschwindet nur aus der Anzeige --
    bereits erfasste Werte bleiben in der DB, die exclude_unset-Architektur von upsert_roof_layer()
    (siehe app/roof_areas.py) sendet ein nicht angezeigtes Feld nie mit, überschreibt es also
    nie."""

    __tablename__ = "roof_layer_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True)
    label: Mapped[str] = mapped_column(String(120))
    roof_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    option_group: Mapped[str | None] = mapped_column(String(80), nullable=True)
    has_execution: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    has_thickness: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    has_notes: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class RoofLayer(Base):
    """Eine Schicht einer konkreten Dachfläche (seit 1.2.18) -- ersetzt RoofArea.build_up
    (Freitext) und RoofArea.insulation, die beide NICHT gelöscht wurden, aber seither nur noch
    historisch/schreibgeschützt sind (siehe dort). Ein RoofLayerType, der zum aktuellen
    RoofArea.roof_type nicht mehr passt (nach einem nachträglichen Dachtypwechsel), bleibt
    bewusst stehen -- Löschen wäre Datenverlust einer weiterhin wahren Aussage über das
    Gebäude, die Oberfläche kennzeichnet solche Zeilen nur als "passt nicht zum aktuellen
    Dachtyp" (app/roof_areas.py::list_roof_layers()).

    Seit 1.2.19 überschreibt upsert_roof_layer() nur noch tatsächlich mitgeschickte Felder
    (siehe dort) -- vorher überschrieb jeder Aufruf unbedingt alle vier Spalten, was in
    Kombination mit parallelen, ungebremsten Autosave-Aufrufen aus roof_area.html
    (setLayerPresent() + Bemerkungsfeld kurz danach) nachweislich zu Datenverlust führen
    konnte, wenn ein älterer Schnappschuss beim Server zuletzt committete."""

    __tablename__ = "roof_layers"
    __table_args__ = (UniqueConstraint("roof_area_id", "layer_type_id", name="uq_roof_layer_area_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    roof_area_id: Mapped[int] = mapped_column(ForeignKey("roof_areas.id"), index=True)
    layer_type_id: Mapped[int] = mapped_column(ForeignKey("roof_layer_types.id"), index=True)
    present: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    execution: Mapped[str | None] = mapped_column(String(160), nullable=True)
    thickness_mm: Mapped[int | None] = mapped_column(nullable=True)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    layer_type: Mapped["RoofLayerType"] = relationship()


class OperationalAsset(Base):
    """Betriebsmittel (seit 1.4.0, Modul "betriebsmittel") -- die bewusste Form, wie
    OperationalResource für die Betriebsmittelverwaltung "erweitert" wird: NICHT durch
    zusätzliche Spalten auf OperationalResource selbst, sondern durch eine eigene
    Inventarschicht mit optionalem Bezug zu genau einer Ressource. Ein Kran ist ein
    Betriebsmittel MIT Ressourcenbezug (inventarisiert und in der Plantafel disponierbar
    über den unverändert bestehenden Weg Team/TeamResource), eine Leiter ein
    Betriebsmittel OHNE (nie in der Disposition, aber trotzdem inventarisiert/prüfpflichtig).

    Verhindert Doppelerfassung: resource_id ist unique (höchstens ein Asset je Ressource)
    UND die eigenen Identitätsfelder (name/asset_type/manufacturer/model/identifier) bleiben
    NULL, solange resource_id gesetzt ist -- Anzeige/API lösen sie in diesem Fall IMMER live
    von der verknüpften OperationalResource auf (operational_assets.py::asset_to_dict()),
    nie als eigene Kopie. Ist resource_id NULL, sind die eigenen Felder die einzige Quelle,
    name ist dann Pflicht (in der Business-Logik geprüft, nicht per DB-Constraint, da das
    Feld für den verknüpften Fall NULL bleiben muss).

    WARNUNG für künftige Änderungen: OperationalResource und OperationalAsset NICHT zu einer
    einzigen Tabelle zusammenführen -- die Plantafel/Team-Disposition (Team, TeamResource,
    WorkPreparationTeamResource, PlanningSlot) referenziert ausschließlich
    operational_resources.id und kennt OperationalAsset überhaupt nicht. Eine Zusammenführung
    würde diese Fremdschlüssel brechen oder eine Migration alter IDs erfordern -- genau das
    Risiko, vor dem diese getrennte Tabelle bewusst schützt.

    recurring_cost_per_month (Spalte entfernt, seit "Betriebsmittel-Kosten fest als
    Kostenposten"): die frühere, monatsnormalisierte Schnellnotiz ist einer echten Verknüpfung
    zu RecurringCost gewichen -- ein hier eingetragener Betrag erzeugt/ändert/entfernt seither
    einen vollwertigen RecurringCost mit RecurringCost.is_asset_quick_entry=True (siehe dort),
    statt nur eine Zahl auf dieser Zeile zu speichern. asset_to_dict() (app/operational_assets.py)
    liefert recurring_cost_per_month als API-Feld unverändert weiter, jetzt aber LIVE aus dem
    verknüpften Kostenposten gelesen, nicht mehr aus einer eigenen Spalte.

    selectable_in_reports (seit 1.4.5, Betriebsmittelverwaltung Stufe 3): steuert, ob dieses
    Betriebsmittel in der Auswahlliste eines Einsatzberichts erscheint (list_selectable_assets()
    in app/operational_assets.py) -- Standard AUS (server_default='0'), dasselbe restriktive
    Vorgabemuster wie DocumentCategory.is_field_visible: das Büro gibt bewusst frei, was in einen
    Bericht darf, statt dass jedes Kleingerät die Liste zuwachsen lässt. Nur über die
    Betriebsmittel-Bearbeitungsseite (Büro/Admin) änderbar."""

    __tablename__ = "operational_assets"
    __table_args__ = (UniqueConstraint("resource_id", name="uq_operational_asset_resource"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    resource_id: Mapped[int | None] = mapped_column(ForeignKey("operational_resources.id"), nullable=True, index=True)
    asset_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)

    # Nur befüllt/gültig, wenn resource_id NULL ist (eigenständiges Betriebsmittel).
    name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    asset_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    manufacturer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    identifier: Mapped[str | None] = mapped_column(String(120), nullable=True)

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Beschaffung (seit Stufe 2) -- Büro/Admin-only, siehe OperationalAssetFieldOut: ein Monteur
    # sieht diese beiden Felder an keiner Stelle, sie gehören zur Beschaffung, nicht zur Bedienung.
    article_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    product_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Bedienungshinweise (seit Stufe 2) -- bewusst ein EIGENES Feld, getrennt von notes: notes
    # kann beliebige interne/Beschaffungs-Vermerke enthalten, usage_notes ist das einzige
    # Freitextfeld, das ein Monteur über die rollenabhängige Betriebsmittelseite zu sehen bekommt.
    usage_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    acquisition_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    acquisition_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    cost_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    selectable_in_reports: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    resource: Mapped["OperationalResource | None"] = relationship()
    inspections: Mapped[list["OperationalAssetInspection"]] = relationship(
        back_populates="asset", cascade="all, delete-orphan", order_by="OperationalAssetInspection.next_due_date.nulls_last(), OperationalAssetInspection.id"
    )
    documents: Mapped[list["OperationalAssetDocument"]] = relationship(
        back_populates="asset", cascade="all, delete-orphan", order_by="OperationalAssetDocument.uploaded_at.desc(), OperationalAssetDocument.id.desc()"
    )


class OperationalAssetInspection(Base):
    """Prüf-/Wartungsfrist eines Betriebsmittels (seit 1.4.0) -- eigenes, frisches
    Fälligkeitsmuster (is_inspection_due()/is_inspection_overdue() in
    app/operational_assets.py), bewusst NICHT dieselben Funktionen wie
    MaintenanceContractItem (app/maintenance_contracts.py) wiederverwendet: deren
    _is_item_overdue() ist an die saisonalen MaintenanceWindow-Fenster der Wartungsverträge
    gekoppelt, was für eine turnusmäßige Gerätefrist (z. B. jährliche UVV-Prüfung) fachlich
    nicht passt. Das PATTERN (Vorlaufzeit-gesteuertes is_due, eigenständiges is_overdue) ist
    identisch übernommen -- exakt die "gleiches Muster, dokumentierte Trennung"-Vorgabe wie
    bei den Pipeline-Spalten (siehe CLAUDE.md).

    next_due_date wird seit 1.4.2 automatisch berechnet (app/operational_assets.py::
    _compute_next_due_date()), sobald interval_months gesetzt ist -- IMMER vom tatsächlichen
    last_inspection_date aus (oder, ohne dieses, vom Anschaffungsdatum des Betriebsmittels),
    NIE kumulativ fortgeschrieben. Eine Prüffrist ohne interval_months (einmalige Prüfung)
    bleibt vollständig manuell, next_due_date kommt dann direkt vom Client.
    last_reminder_due_date ist derselbe Idempotenz-Stempel wie MaintenanceContract.
    last_reminder_due_date (siehe dort) -- verhindert eine doppelte Erinnerungs-Aufgabe für
    denselben Fälligkeitstermin, bewusst NIE explizit zurückgesetzt: ändert sich next_due_date
    (Neuberechnung nach einer Prüfung), unterscheidet es sich automatisch vom alten Stempel,
    ein Reset wäre redundant."""

    __tablename__ = "operational_asset_inspections"

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("operational_assets.id"), index=True)
    inspection_type: Mapped[str] = mapped_column(String(80), index=True)
    interval_months: Mapped[int | None] = mapped_column(nullable=True)
    last_inspection_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    next_due_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    inspector: Mapped[str | None] = mapped_column(String(160), nullable=True)
    document_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    document_original_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_reminder_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    asset: Mapped[OperationalAsset] = relationship(back_populates="inspections")


class OperationalAssetDocument(Base):
    """Dokumentenablage je Betriebsmittel (seit 1.4.2, Punkt 4) -- Anschaffungsrechnung,
    Leasingvertrag u. Ä. Bewusst eine SCHLANKE, eigene Ablage OHNE die volle DocumentCategory-
    Stammdatentabelle aus 1.3.62 (Kunden-/Projektdokumente): DocumentCategory trägt
    is_sensitive/is_field_visible -- zwei Schlösser gegen "sensible Kategorie für Monteure
    sichtbar". Diese Achse existiert hier gar nicht: ALLE Betriebsmittel-Dokumente sind
    ausnahmslos Büro/Admin-only, auch über den QR-Code nie erreichbar (OperationalAssetFieldOut
    kennt dieses Feld an keiner Stelle, siehe app/schemas.py) -- ein Kategorie-Schloss für eine
    Stufe, die es nie gibt, wäre nur Ballast. document_type ist deshalb ein einfaches, freies
    String-Feld, per Dropdown aus der self-seedenden Optionsgruppe
    operational_asset_document_types befüllt -- exakt dasselbe, bereits etablierte Muster wie
    OperationalAssetInspection.inspection_type, nicht die schwergewichtigere Stammdatentabelle.

    Löschen: eine echte cascade="all, delete-orphan"-Relationship auf OperationalAsset.documents
    UND ein before_delete-Event (app/operational_assets.py, Muster app/roof_areas.py::
    _delete_roof_area_sketch_file()) räumen die Datei von der Festplatte auf -- feuert für
    JEDEN ORM-Löschweg, auch kaskadiert beim Löschen des ganzen Betriebsmittels."""

    __tablename__ = "operational_asset_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("operational_assets.id"), index=True)
    document_type: Mapped[str] = mapped_column(String(80), index=True)
    stored_filename: Mapped[str] = mapped_column(String(255))
    original_filename: Mapped[str] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    asset: Mapped[OperationalAsset] = relationship(back_populates="documents")


class OperationalAssetSettings(Base):
    """Einstellungen für das Modul "betriebsmittel" (seit 1.4.0), Singleton wie
    MaintenanceSettings/TaskSettings (immer genau eine Zeile mit id=1).
    reminder_lead_days steuert, ab wie vielen Tagen VOR next_due_date eine Prüffrist bereits
    als fällig gilt -- dasselbe Konzept wie MaintenanceSettings.reminder_lead_days, aber eine
    eigene, unabhängige Einstellung (kein gemeinsamer Datensatz mit dem Wartungsmodul)."""

    __tablename__ = "operational_asset_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    reminder_lead_days: Mapped[int] = mapped_column(default=30, server_default="30")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class RecurringCost(Base):
    """Kostenposten der Betriebskosten-Übersicht (seit 1.5.0, Modul "betriebskosten") --
    Schicht 1: reine Erfassung wiederkehrender Verträge (Miete, Leasing, Versicherung,
    Software-Abo u. Ä.). Bewusst KEINE Migration der bestehenden
    OperationalAsset.acquisition_cost/recurring_cost_per_month -- die monthly_cost am
    Betriebsmittel ist eine schnelle Notiz beim Anlegen, dieser Kostenposten der detaillierte
    Vertrag mit Partner/Kündigungsfrist/Dokument. Beide Quellen bestehen nebeneinander,
    recurring_costs.py::overview_summary() führt sie in der Summe zusammen.

    annual_amount ist ein GESPEICHERTES, normiertes Feld -- berechnet von
    normalize_to_annual() (recurring_costs.py) bei jedem Anlegen/Ändern, NICHT bei jeder
    Summierung neu aus amount/billing_interval berechnet. **ANDOCKPUNKT für den späteren
    Verrechnungssatz-Kreislauf**: Schicht 3 summiert annual_amount über alle aktiven Posten
    und speist das Ergebnis in LaborRateOverheadSettings.fixed_overhead_value (Modus "eur")
    ein -- siehe app/labor_rate.py::calculate_labor_rate(), dort ist `fixed_overhead` bereits
    heute die Summe genau solcher Fixkosten, nur noch händisch einzutragen. Diese Spalte ist
    der Wert, den ein künftiger automatischer Kreislauf dort einsetzen wird -- keine neue
    Stelle nötig, nur diese eine Summe.

    net_amount/tax_rate_pct/gross_amount (seit "Netto und Brutto bei den Betriebskosten"): das
    ursprüngliche, einzelne Feld hieß "amount" und wurde OHNE jede Steuersemantik geführt --
    weder das Modell noch normalize_to_annual() kannten einen Steuersatz. Da 0 Bestandszeilen
    existierten (real geprüft), war die Umbenennung auf net_amount folgenlos für Bestandsdaten,
    aber inhaltlich die einzig konsistente Lesart: annual_amount speiste (und speist weiterhin)
    direkt in den Verrechnungssatz-Kreislauf, und ein Aufwand für die Kalkulation ist immer der
    Netto-Betrag, nie inklusive der abzugsfähigen Vorsteuer. gross_amount wird NIE gespeichert,
    NIE in annual_amount verrechnet -- reine Anzeige-Ableitung wie cancellation_deadline() unten.

    asset_id ist OPTIONAL: ein Betriebsmittel kann mehrere unabhängige Kostenposten tragen
    (z. B. Leasingrate UND Versicherung für denselben Transporter) -- deshalb absichtlich KEIN
    Unique-Constraint auf asset_id selbst.

    is_asset_quick_entry (seit "Betriebsmittel-Kosten fest als Kostenposten") markiert den
    EINEN Kostenposten je Betriebsmittel, der von dessen eigenem "Laufende Kosten je Monat"-Feld
    (operational_asset.html) automatisch erzeugt/geändert/entfernt wird -- siehe
    app/operational_assets.py::sync_asset_recurring_cost(). Jeder andere, über die allgemeine
    Betriebskosten-Oberfläche verknüpfte Posten für dasselbe asset_id bleibt is_asset_quick_entry=
    False und damit vom Betriebsmittel-Formular unberührt (die Leasingrate-UND-Versicherung-
    Kombination bleibt dadurch möglich). "Höchstens ein is_asset_quick_entry=True-Posten je
    asset_id" ist eine reine ANWENDUNGS-Invariante (sync_asset_recurring_cost() sucht immer
    zuerst den bestehenden, bevor ein neuer angelegt wird) -- bewusst KEIN DB-Constraint dafür,
    dieselbe Zurückhaltung wie beim fehlenden Unique-Constraint auf asset_id selbst oben. Die
    frühere Doppelzählungs-Sonderbehandlung aus 1.5.0 (OperationalAsset.recurring_cost_per_month
    als zweite, parallele Kostenquelle neben RecurringCost) ist mit dieser Version ersatzlos
    entfallen -- RecurringCost ist seither die EINZIGE Quelle für Betriebsmittel-Kosten.

    billing_interval ist ein fester Code-Wert (BILLING_INTERVALS in recurring_costs.py, keine
    Optionsgruppe -- wie SEVERITIES/ACTIONS/STATUSES bei Finding). "einmalig" ist bereits ein
    gültiger Wert (kein DB-Constraint auf dieser Spalte, nur Pydantic prüft die erlaubte
    Menge) -- normalize_to_annual() liefert dafür bewusst 0 (kein laufender Jahresbetrag,
    fließt nicht in die wiederkehrende Summe ein), der Posten selbst bleibt sichtbar. Eine
    eigene Erfassungsoberfläche für einmalige Kosten ist NICHT Teil von Schicht 1 -- das
    Modell steht ihr nicht im Weg, siehe CLAUDE.md."""

    __tablename__ = "recurring_costs"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(255))
    category: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    # net_amount ist die Eingabe (seit "Netto und Brutto bei den Betriebskosten") -- annual_amount
    # (unten) wird ausschließlich daraus berechnet, NIE aus einem Bruttobetrag: die Vorsteuer ist
    # ein durchlaufender Posten, kein Aufwand, der in den Verrechnungssatz-Kreislauf einfließen
    # darf. tax_rate_pct ist bewusst ein Feld JE POSTEN, kein globaler Wert -- ein
    # Steuerberater-Honorar mit 19 % und eine Versicherung mit 0 % stehen nebeneinander (siehe
    # TAX_RATES in recurring_costs.py). gross_amount ist eine reine, nicht gespeicherte Anzeige-
    # Ableitung aus net_amount/tax_rate_pct (Muster cancellation_deadline() unten -- was
    # tatsächlich vom Konto abgeht, aber nie Rechenbasis für annual_amount).
    net_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    tax_rate_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("19.00"), server_default="19.00")
    billing_interval: Mapped[str] = mapped_column(String(20))
    annual_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # Kalkulatorische Einordnung für den Verrechnungssatz-Kreislauf (Schicht 3, seit 1.5.1) --
    # fester Code-Wert (OVERHEAD_CLASSIFICATIONS in recurring_costs.py, keine Optionsgruppe --
    # dieselbe Rechenregel-vs-freie-Auswahl-Unterscheidung wie bei billing_interval). "keine"
    # ist der restriktive Default: ein Posten fließt erst nach bewusster Einordnung in eine der
    # beiden Gemeinkosten-Summen ein. Werte vermeiden bewusst das Wort "variabel" (siehe
    # CLAUDE.md "Betriebskosten-Übersicht" -> "Terminologie 'variabel'") -- "fix"/
    # "auslastungsabhaengig"/"keine".
    overhead_classification: Mapped[str] = mapped_column(
        String(20), default="keine", server_default="keine", index=True
    )
    vendor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contract_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notice_period_months: Mapped[int | None] = mapped_column(nullable=True)
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("operational_assets.id"), nullable=True, index=True)
    is_asset_quick_entry: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_reminder_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    asset: Mapped["OperationalAsset | None"] = relationship()
    documents: Mapped[list["RecurringCostDocument"]] = relationship(
        back_populates="cost", cascade="all, delete-orphan", order_by="RecurringCostDocument.uploaded_at.desc(), RecurringCostDocument.id.desc()"
    )


class RecurringCostDocument(Base):
    """Dokumentenablage je Kostenposten (seit 1.5.0) -- Vertrag, Rechnung, Kündigungsschreiben
    u. Ä. Muster OperationalAssetDocument (1.4.2): mehrere unabhängige Dateien je Kostenposten,
    document_type aus der self-seedenden Optionsgruppe recurring_cost_document_types statt
    einer schwergewichtigen Stammdatentabelle -- Kostenposten-Dokumente sind ausnahmslos
    Büro/Admin-only, keine Feld-sichtbare Stufe existiert. Löschen räumt die Datei über ein
    before_delete-Event auf (app/recurring_costs.py, Muster app/roof_areas.py)."""

    __tablename__ = "recurring_cost_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    recurring_cost_id: Mapped[int] = mapped_column(ForeignKey("recurring_costs.id"), index=True)
    document_type: Mapped[str] = mapped_column(String(80), index=True)
    stored_filename: Mapped[str] = mapped_column(String(255))
    original_filename: Mapped[str] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    cost: Mapped[RecurringCost] = relationship(back_populates="documents")


class RecurringCostSettings(Base):
    """Einstellungen für das Modul "betriebskosten" (seit 1.5.0), Singleton wie
    OperationalAssetSettings/TaskSettings (immer genau eine Zeile mit id=1).
    reminder_lead_days steuert, ab wie vielen Tagen VOR der berechneten Kündigungsfrist eine
    Aufgabe erzeugt wird -- eigene, unabhängige Einstellung, kein gemeinsamer Datensatz mit
    einem anderen Modul."""

    __tablename__ = "recurring_cost_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    reminder_lead_days: Mapped[int] = mapped_column(default=30, server_default="30")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Account(Base):
    """Sachkonto (Kontenstamm, Buchhaltung Stufe 2 -- erster Teil, Modul "buchhaltung") --
    für die Vorkontierung von Eingangsrechnungen, Nummernkreis nach SKR 04. Reine
    Verwaltungstabelle wie `TaxKey`/`PaymentTerm` (Kontonummer + Bezeichnung + optionaler
    Standard-Steuersatz -- mehr als ein Label, deshalb echte Tabelle statt Optionsgruppe).

    **Bewusst KEIN Startbestand mit vorbelegten SKR-04-Nummern** -- siehe CLAUDE.md
    "Buchhaltung" -> "Kontenstamm" für die volle Begründung: bei den tatsächlich benötigten
    Aufwandskonten (Wareneinkauf/Miete/Versicherung/Fremdleistungen usw.) ließ sich die vom
    Auftrag geforderte Zahlengenauigkeit ("echte SKR-04-Nummern, keine erfundenen") ohne eine
    verifizierbare Quelle nicht mit der nötigen Sicherheit garantieren -- die Tabelle bleibt
    leer, bis der Betreiber Konten manuell anlegt (z. B. nach Rücksprache mit dem
    Steuerberater) oder der spätere Datei-Import (Stufe 2, zweiter Teil, noch nicht gebaut)
    sie befüllt.

    default_tax_rate_pct ist NUR EIN VORSCHLAG (viele Konten haben einen typischen Satz -- ein
    Wareneinkaufskonto 19 %, ein Versicherungskonto 0 %): beim Wählen eines Kontos an einer
    Eingangsrechnung/-position wird er client-seitig vorbelegt, ist aber jederzeit
    übersteuerbar -- DIE RECHNUNG entscheidet den tatsächlichen Steuersatz, nicht das Konto.
    Kein serverseitiger Zwang, keine Ableitung aus dem Konto beim Speichern.

    active statt Löschen -- kein Löschen vorgesehen (auch für ein nie verwendetes Konto), nur
    Archivieren/Aktivieren (Muster `TaxKey.archived`, hier als einzelnes Bool statt eines
    zusätzlichen "ist Standard"-Zustands, den es hier nicht gibt).

    **ANDOCKPUNKT für den späteren Import der Steuerberater-Kontendatei** (Stufe 2, zweiter
    Teil, NICHT Teil dieser Version): ein künftiger Import liest die Kontendatei und legt für
    jede Zeile über `account_number` (Unique-Constraint, der stabile natürliche Schlüssel) ein
    Konto an oder aktualisiert es (Upsert) -- `app/accounts.py::create_account()`/
    `update_account()` validieren bereits alles Nötige, keine Änderung an der Tabelle oder an
    diesen Funktionen nötig, wenn der Import gebaut wird.

    **Vorkontierung, keine Buchung**: siehe `IncomingInvoice.account_id` unten -- das ERP nimmt
    an keiner Stelle eine steuerliche Bewertung vor, der Steuerberater prüft und bucht."""

    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("account_number", name="uq_account_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_number: Mapped[str] = mapped_column(String(20), index=True)
    label: Mapped[str] = mapped_column(String(255))
    default_tax_rate_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CalendarEvent(Base):
    """Büro-Termin (Kalender-Modul "kalender", seit 1.7.0) -- Besichtigung/Aufmaß/Besprechung
    u. Ä., bewusst GETRENNT von PlanningSlot: die Plantafel bleibt ausschließlich für Einsatz-/
    Feldplanung (Team × Auftrag × Zeitfenster), dieser Kalender ist ein persönliches/geteiltes
    Büro-Terminbuch ohne jeden Bezug zu Team/Ressource/Auftrag. Nur für buero_auftrag/
    buero_finanzen/admin gedacht (siehe app/routers/calendar_events.py, require_min_role) --
    Monteure haben keinen Zugriff.

    Sichtbarkeit: jede Büro-/Admin-Person sieht grundsätzlich ALLE Termine (eigene + Kollegen)
    im angefragten Zeitraum. Ist is_private=True gesetzt UND der Betrachter ist nicht der
    Besitzer, liefert app/calendar_events.py::list_events_for_range() beim Lesen serverseitig
    nur noch eine "belegt"-Zusammenfassung (title/location/notes sowie project_id/quote_id
    fehlen strukturell in der Antwort, CalendarEventBusyOut statt CalendarEventOut) -- nicht nur
    clientseitig ausgeblendet. Bearbeitungsrechte sind davon bewusst UNABHÄNGIG: es gibt keine
    Eigentümerschafts-Prüfung beim Ändern/Löschen (jede Büro-/Admin-Rolle darf jeden Termin
    bearbeiten) -- dasselbe, bereits im Projekt etablierte Muster wie bei PUT/DELETE
    /api/tasks/{id} ("keine isolierte Verschärfung nur hier", siehe CLAUDE.md "Aufgabe").

    project_id/quote_id sind beide optional, aber höchstens EINER darf gesetzt sein (Muster
    IncomingInvoice._validate_single_assignment(), bewusst kein CheckConstraint).

    outlook_event_id/external_source sind Vorbereitung für die (seit 1.7.1 gebaute)
    Synchronisation mit Microsoft Graph (Stufe 2, siehe CLAUDE.md "Kalender" -> "Stufe 2") --
    external_source ist ein fester Code-Wert ("erp"/"outlook", CALENDAR_EVENT_SOURCES in
    app/calendar_events.py), keine Optionsgruppe, da er eine künftige Verarbeitungsregel trägt.

    **Korrektur (seit 1.7.2)**: diese Zeile behauptete hier ursprünglich, für "letzte Änderung
    gewinnt" reiche updated_at allein, ein zweites Feld sei überflüssig -- das erwies sich beim
    Nachbau der Push-Wiederholung als falsch (siehe CLAUDE.md "Kalender" -> "Stufe 2" ->
    "Nachtrag (seit 1.7.2)" für die volle Herleitung): updated_at bewegt sich bei JEDER
    Änderung, auch bei einer rein internen Sync-Bucherhaltung, und der einzige damals vorhandene
    Vergleichspunkt (OutlookCalendarSyncState.last_synced_at, ein einzelner Zeitstempel PRO
    POSTFACH, nicht pro Termin) rückt bei jedem erfolgreichen Lauf vorwärts -- ein einzelner,
    fehlgeschlagener Push für GENAU DIESEN Termin würde dadurch beim nächsten Lauf nicht mehr
    zuverlässig erkannt. outlook_synced_at (neu, seit 1.7.2) behebt das: der Zeitpunkt, zu dem
    DIESER Termin zuletzt nachweislich mit Outlook übereinstimmte (nach einem erfolgreichen Push
    ODER einer übernommenen eingehenden Änderung). Push ist fällig, wenn outlook_event_id fehlt
    ODER outlook_synced_at fehlt ODER updated_at > outlook_synced_at -- unabhängig vom globalen
    last_synced_at des Postfachs.

    **Nachtrag "Schaukelnder Termin" (seit 1.7.3)**: outlook_synced_at allein reicht NICHT, um
    ein eigenes Echo zuverlässig zu erkennen -- der Vergleich `graph_modified <= updated_at` ist
    eine "wer ist neuer"-HEURISTIK, die auf einem Zeitstempelvergleich beruht. Ein echter Rundlauf
    (mit einer Graph-Attrappe, die -- anders als die bisherigen Tests -- tatsächlich einen
    Zustand führt: PATCH/POST vergibt einen neuen lastModifiedDateTime UND changeKey, ein
    späterer Delta-Abruf liefert die eigene Änderung als scheinbar fremde zurück) bestätigt zwar,
    dass die Zeitstempel-Logik den einfachen Fall korrekt einmalig absorbiert und danach zur Ruhe
    kommt -- sie bleibt aber strukturell darauf angewiesen, dass Graphs Uhr niemals von unserer
    abweicht und Graph niemals denselben Inhalt anders formatiert zurückgibt, als wir ihn gesendet
    haben. Diese Spalte (ursprünglich `outlook_change_key` genannt, siehe Korrektur unten) macht
    die Echo-Erkennung EXAKT statt heuristisch: ein Treffer gegen den zuletzt selbst gespeicherten
    Versionsstempel bedeutet zweifelsfrei "diese Version kenne ich bereits", unabhängig von jeder
    Uhr. Siehe CLAUDE.md "Kalender" -> "Stufe 2" -> "Nachtrag (seit 1.7.3)" für die vollständige
    Herleitung.

    **Korrektur (seit 1.7.5) -- Feld umbenannt von `outlook_change_key` zu `outlook_etag`, weil
    Graphs `changeKey`-Eigenschaft für genau den hier gebrauchten Zweck (Delta-Antworten) nicht
    verlässlich verfügbar ist.** Die 1.7.3-Fassung ging davon aus, dass `$select=...,changeKey`
    in der Delta-Anfrage (app/outlook_calendar_sync.py::_EVENT_SELECT) Graphs `changeKey`-Feld
    tatsächlich in jeder Delta-Zeile mitliefert -- auf dem Produktivserver blieb der gespeicherte
    UND der eingehende Wert stattdessen in JEDER Diagnosezeile `None`. Direkt anhand der
    Microsoft-Graph-Dokumentation (nicht aus dem Gedächtnis) geprüft: `$select` ist für
    Kalender-Delta-Abfragen ausdrücklich NICHT unterstützt ("You cannot use $select to get only a
    subset of those properties", `event: delta`-Referenzseite) -- eine Delta-Zeile liefert einen
    festen, kleinen Satz an Standardfeldern, unabhängig vom angeforderten `$select`. Sämtliche in
    Microsofts eigener Dokumentation gezeigten Beispiel-Delta-Antworten (sowohl geänderte
    Einträge als auch die Beispielseite "Get incremental changes to events in a calendar view")
    zeigen dabei durchgängig ein `@odata.etag`-Feld, aber KEIN `changeKey`-Feld -- `changeKey`
    ist demnach für Delta-Zeilen strukturell nicht erreichbar, nicht nur ein Sonderfall dieser
    einen Installation. `@odata.etag` dagegen ist eine protokollweite OData-Annotation, die JEDE
    Entitätsdarstellung begleitet (GET, die Antwort auf POST/PATCH, UND jede Delta-Zeile
    gleichermaßen) -- sie ist deshalb sowohl beim Speichern nach einem eigenen Push als auch beim
    Vergleich gegen einen eingehenden Delta-Eintrag verlässlich vorhanden. Dieses Feld speichert
    seither `@odata.etag` statt `changeKey` -- der Name wurde entsprechend angepasst (Migration
    `1375eeeea2fa`), die Echo-Erkennung selbst (Vergleich auf exakte Übereinstimmung,
    zusätzliche statt ersetzende Absicherung neben der Zeitstempel-Heuristik) ist unverändert."""

    __tablename__ = "calendar_events"
    __table_args__ = (Index("uq_calendar_events_postfach_kennung", "outlook_postfach", "outlook_event_id", unique=True),
                      CheckConstraint("(owner_user_id IS NULL) <> (resource_id IS NULL)", name="ck_calendar_events_besitzer"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    start_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    all_day: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Seit 1.9.161 gehört ein Termin einem Konto oder einem Gerät (Kran-Kalender), genau einem von beiden.
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True, index=True)
    resource_id: Mapped[int | None] = mapped_column(ForeignKey("operational_resources.id"), nullable=True, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    quote_id: Mapped[int | None] = mapped_column(ForeignKey("quotes.id"), nullable=True, index=True)
    # seit 1.9.241 (Stufe 6, R3b, Punkt 3): Termin eines Einsatzes im Kalender seines Geräts (app/kran_kalender.py) -- die Plantafel ist führend;
    # seit 1.11.74 (W2) auch im Kalender einer Person (Besitzer ihr Konto, AppUser.einsaetze_im_kalender)
    planning_slot_id: Mapped[int | None] = mapped_column(ForeignKey("planning_slots.id", ondelete="SET NULL"), nullable=True, index=True)
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # seit 1.11.67 (K-7): wie der Termin in Outlook zeigt -- nur an Terminen der Plantafel gesetzt („tentative“ bei vorläufig, „busy“ bei fest,
    # app/kran_kalender.py::ANZEIGEN_ALS); leer: das ERP sendet kein showAs (Outlook nimmt „Gebucht“)
    show_as: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # Stufe 2 (Outlook-Sync, seit 1.7.1) -- siehe Klassendocstring.
    outlook_event_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # Seit 1.9.159: das Postfach, in dem dieser Termin unter outlook_event_id liegt -- die Kennung gilt nur dort. Mit ihr zusammen eindeutig; zwei Läufe können denselben Outlook-Termin nicht doppelt anlegen.
    outlook_postfach: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_source: Mapped[str] = mapped_column(String(20), default="erp", server_default="erp")
    # Seit 1.7.2 (siehe Klassendocstring "Korrektur") -- der PRO-TERMIN-Zeitpunkt, zu dem dieser
    # Termin zuletzt nachweislich mit Outlook übereinstimmte. Seit 1.7.6 (siehe app/
    # outlook_calendar_sync.py::_write_sync_bookkeeping()) wird diese Spalte NIE gemeinsam mit
    # updated_at in DERSELBEN Schreiboperation gesetzt -- updated_at ist dort strukturell kein
    # Parameter mehr, sie wird eigenständig auf den Wert gesetzt, den updated_at zu diesem
    # Zeitpunkt bereits (durch eine echte inhaltliche Änderung) trägt.
    outlook_synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Seit 1.7.3 (Nachtrag "Schaukelnder Termin", siehe CLAUDE.md "Kalender" -> "Stufe 2"), seit
    # 1.7.5 umbenannt von outlook_change_key zu outlook_etag (siehe Klassendocstring "Korrektur"):
    # speichert Graphs @odata.etag -- eine protokollweite OData-Annotation, die JEDE
    # Entitätsdarstellung begleitet (GET, POST-/PATCH-Antwort UND jede Delta-Zeile), anders als
    # Graphs changeKey-Eigenschaft, die in Delta-Antworten strukturell nicht mitgeliefert wird
    # ($select ist für Kalender-Delta-Abfragen laut Microsoft-Dokumentation nicht unterstützt).
    # outlook_synced_at/updated_at beantworten "WANN zuletzt übereinstimmend", outlook_etag
    # beantwortet "IST DAS EXAKT DIESELBE VERSION" -- eine uhrzeitunabhängige, exakte
    # Identitätsaussage statt der bisherigen "wer ist neuer"-Heuristik.
    # app/outlook_calendar_sync.py::_apply_delta_change() nutzt einen Treffer, um einen eingehenden
    # Delta-Eintrag als eigenes Echo zu erkennen und OHNE jede Feldübernahme zu überspringen --
    # robust auch dann, wenn Uhrenabweichung/Sub-Sekunden-Präzision einen reinen Zeitstempel-
    # Vergleich täuschen könnten.
    outlook_etag: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    owner: Mapped["AppUser | None"] = relationship()
    resource: Mapped["OperationalResource | None"] = relationship()
    project: Mapped["Project | None"] = relationship()
    quote: Mapped["Quote | None"] = relationship()


class OutlookSeriesOccurrence(Base):
    """Einzelnes Vorkommen (oder Ausnahme) einer Outlook-Terminserie, schreibgeschützt ins ERP
    übernommen (seit 1.7.8). Bewusst eine EIGENE Tabelle statt CalendarEvent-Zeilen mit einem
    Merker: die Push-Schleife, push_event_best_effort() und PUT/DELETE /api/calendar-events/{id}
    arbeiten ausschließlich auf CalendarEvent -- ein Vorkommen kann dadurch strukturell nie nach
    Outlook übertragen, im ERP bearbeitet oder gelöscht werden, nicht nur per Bedingung.
    Deshalb auch keine Spalten outlook_synced_at/project_id/quote_id.

    Gepflegt ausschließlich von app/outlook_calendar_sync.py::sync_series_occurrences() als
    vollständiger Abgleich gegen einen calendarView-Schnappschuss des aktuellen Fensters (30 Tage
    zurück, 12 Monate voraus) -- der eindeutige Index verhindert Dubletten auch strukturell (seit 1.9.159 je Postfach statt je Konto)."""

    __tablename__ = "outlook_series_occurrences"
    __table_args__ = (Index("uq_outlook_series_postfach_kennung", "outlook_postfach", "outlook_event_id", unique=True),
                      CheckConstraint("(owner_user_id IS NULL) <> (resource_id IS NULL)", name="ck_outlook_series_besitzer"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True, index=True)
    resource_id: Mapped[int | None] = mapped_column(ForeignKey("operational_resources.id"), nullable=True, index=True)  # seit 1.9.161, wie am Termin
    outlook_postfach: Mapped[str] = mapped_column(String(255))
    outlook_event_id: Mapped[str] = mapped_column(String(255))
    series_master_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    occurrence_type: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(255))
    start_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    all_day: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    outlook_etag: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    owner: Mapped["AppUser | None"] = relationship()
    resource: Mapped["OperationalResource | None"] = relationship()


class OutlookDeleteOrder(Base):
    """Ein Termin, der aus einem Postfach noch gelöscht werden muss (seit 1.9.160): im ERP ist er schon weg oder umgezogen, und das Netz kann gerade scheitern. Solange die Zeile steht, nimmt der
    Abruf diese Kennung nicht wieder auf -- bis 1.9.159 kam ein Termin nach einem gescheiterten Fernlöschen beim nächsten Lauf als neu zurück. Trägt keinen Inhalt (Regel 18)."""

    __tablename__ = "outlook_delete_orders"
    __table_args__ = (UniqueConstraint("postfach", "outlook_event_id", name="uq_outlook_delete_order"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    postfach: Mapped[str] = mapped_column(String(255))
    outlook_event_id: Mapped[str] = mapped_column(String(255))
    last_error_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OutlookSyncSettings(Base):
    """Gesamtschalter für die Outlook-Kalendersynchronisation (Kalender-Modul, Stufe 2, seit
    1.7.1) -- Singleton wie AISettings/SmtpSettings (immer genau eine Zeile mit id=1). Nur für
    Administratoren (app/routers/outlook_sync_settings.py) -- Systemkonfiguration, nicht einmal
    buero_finanzen (Muster AISettings, Betreibervorgabe).

    Nutzt BEWUSST dieselbe Azure-AD-App-Registrierung wie der E-Mail-Versand
    (SmtpSettings.graph_tenant_id/graph_client_id/graph_client_secret_encrypted, siehe
    app/email_sending.py::get_graph_access_token()) -- KEINE zweite Kopie derselben
    Zugangsdaten. Das reale Setup (siehe docs/archiv/modul-kalender-und-outlook-sync.md) vergibt
    Mail.Send UND Calendars.ReadWrite ausschließlich über Exchange "RBAC for Applications" an
    dieselbe App, beschränkt auf die Mitglieder der Gruppe ERP-Zugriff (keine Entra-Berechtigung)
    -- eine zweite, unabhängige App-Registrierung nur für den Kalender wäre unnötige Komplexität
    für dieselbe Vertrauensbeziehung.

    enabled ist Default AUS, unabhängig davon, ob SmtpSettings bereits konfiguriert ist -- eine
    E-Mail-Versand-Konfiguration bedeutet nicht automatisch, dass auch Kalender synchronisiert
    werden sollen. Zusätzlich braucht jedes einzelne AppUser-Konto noch ein eigenes,
    hinterlegtes outlook_mailbox (siehe dort) -- der Gesamtschalter allein synchronisiert
    niemanden."""

    __tablename__ = "outlook_sync_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class OutlookCalendarSyncState(Base):
    """Fortschritt der Outlook-Kalendersynchronisation je Postfach (Kalender-Modul, Stufe 2)
    -- app/outlook_calendar_sync.py ist die einzige Stelle, die hier schreibt.

    Seit 1.9.159 an der Adresse statt am Konto: der Link gilt nur für dieses Postfach. Bis dahin las ein Konto nach einem Wechsel des Postfachs über den alten Link weiter das alte (Befund
    Stufe 6, XP1). lauf_kennung und lauf_seit sind die Sperre je Postfach (app/outlook_calendar_sync.py::_sperre_nehmen()), über alle Prozesse hinweg.

    delta_link ist Microsoft Graphs eigener Fortschritts-Zeiger (siehe Graph-Dokumentation zu
    "delta query" auf /events) -- ein gespeicherter Link erspart bei jedem weiteren Lauf die
    erneute Abfrage des GESAMTEN Postfach-Kalenders, nur tatsächliche Änderungen seit dem
    letzten Lauf kommen zurück. NULL bedeutet "noch nie erfolgreich synchronisiert" -- der
    nächste Lauf beginnt dann mit einer vollständigen Erstabfrage.

    last_error_type ist -- wie AICallLog.error_type -- bewusst NUR der Exception-Klassenname,
    NIE dessen Text: eine Graph-Fehlermeldung kann Teile der fehlgeschlagenen Anfrage
    (Termintitel/Ort) im Klartext enthalten (siehe CLAUDE.md "Kalender" -> "Stufe 2" -> Punkt 6,
    "kein Termininhalt in Protokollen"). Dieselbe Zurückhaltung gilt für jedes Log dieses Moduls."""

    __tablename__ = "outlook_calendar_sync_state"
    __table_args__ = (UniqueConstraint("postfach", name="uq_outlook_sync_state_postfach"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    postfach: Mapped[str] = mapped_column(String(255))
    delta_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error_status: Mapped[int | None] = mapped_column(nullable=True)  # seit 1.9.162: HTTP-Status der Antwort von Microsoft, sagt der Anzeige, was zu tun ist (kein Inhalt)
    lauf_kennung: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lauf_seit: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class IncomingInvoice(Base):
    """Eingangsrechnung (Buchhaltung Stufe 1, Modul "buchhaltung") -- vorbereitende Erfassung
    und Ablage empfangener Lieferantenrechnungen. Bewusst eine EIGENE Tabelle, getrennt von
    Invoice (Ausgangsrechnung): Ein- und Ausgang sind fachlich verschiedene Domänen -- eine
    Eingangsrechnung ist ein empfangenes externes Dokument mit von Anfang an fixen Werten
    (so wie der Lieferant sie geschrieben hat), keine selbst erzeugte, versendete
    GoBD-Unveränderlichkeits-/Snapshot-Mechanik wie bei Invoice.

    net_amount/tax_rate_pct sind der GESAMTBETRAG der Rechnung -- immer vorhanden, unabhängig
    davon, ob Positionen (IncomingInvoiceItem) existieren. gross_amount wird NIE gespeichert
    (Muster RecurringCost.gross_amount()) -- reine Anzeige-Ableitung, aus den Positionen
    summiert, wenn vorhanden, sonst aus net_amount*(1+tax_rate_pct/100), siehe
    app/incoming_invoices.py::invoice_gross_amount().

    Positionen sind OPTIONAL (Betreiberentscheidung, siehe CLAUDE.md "Buchhaltung"): eine
    einfache Rechnung bleibt ein Gesamtbetrag, eine mit gemischten Steuersätzen wird
    aufgeschlüsselt. net_amount bleibt auch bei vorhandenen Positionen die maßgebliche Summe --
    create_invoice()/update_invoice() (app/incoming_invoices.py) prüfen, dass die Netto-Summe
    der Positionen zum Gesamtbetrag passt, und melden eine Abweichung (ValueError), statt sie
    still zuzulassen.

    payment_status trägt NUR "offen"/"bezahlt" -- "überfällig" wird NICHT gespeichert, sondern
    bei jedem Lesezugriff berechnet (app/incoming_invoices.py::is_overdue()), exakt konsistent
    mit Invoice (app/invoices.py: is_overdue = status=="versendet" and due_date < berlin_today()).
    Ein gespeicherter dritter Statuswert würde veralten, sobald das Datum verstreicht, ohne dass
    irgendetwas ihn nachzieht.

    Zuordnung: project_id/asset_id/recurring_cost_id sind alle optional, höchstens EINE davon
    darf gesetzt sein -- geprüft in der Business-Logik (Muster ServiceReportPhoto: "gehört immer
    zu GENAU EINEM ... ODER ..., nie zu beidem/keinem", bewusst kein CheckConstraint). Eine
    Rechnung kann auch unzugeordnet bleiben.

    **ANDOCKPUNKT Verrechnungssatz-Kreislauf (bestätigte, dauerhafte architektonische Grenze,
    siehe CLAUDE.md "Buchhaltung")**: recurring_cost_id verbindet eine Eingangsrechnung mit dem
    geplanten Kostenposten, gegen den sie gebucht wird -- das ist AUSSCHLIESSLICH für Anzeige/
    Plan-Ist-Vergleich gedacht. KEINE Funktion dieses Projekts darf darüber RecurringCost.
    annual_amount/den Verrechnungssatz (Schicht 3) verändern -- der geplante Kostenposten
    bleibt die alleinige Grundlage, die Eingangsrechnung ist ausschließlich der Beleg dagegen.

    document_filename/document_original_name: EIN Beleg je Rechnung, 1:1-Muster wie
    OperationalAssetInspection.document_filename (ersetzt die vorherige Datei beim erneuten
    Hochladen, app/incoming_invoice_documents.py) -- keine Mehrfachablage wie bei
    OperationalAssetDocument/RecurringCostDocument, da eine Eingangsrechnung fachlich genau
    einen Beleg hat.

    **Vorkontierung seit Buchhaltung Stufe 2 (erster Teil)**: account_id (hier UND auf
    IncomingInvoiceItem) verweist optional auf ein Sachkonto (`Account`, Kontenstamm) --
    GENAU EINES von beiden trägt das Konto, je nachdem ob die Rechnung aufgeschlüsselt ist
    (siehe app/incoming_invoices.py::is_invoice_accounted()). War in Stufe 1 ein freies
    Freitextfeld `account_code` (String) -- da zum Zeitpunkt der Umstellung 0 reale Zeilen
    existierten, wurde die Spalte ersetzt (DROP + neue FK-Spalte), keine Backfill-Migration
    nötig, siehe CLAUDE.md "Buchhaltung" -> "Kontenstamm" für die Begründung, warum eine echte
    FK sauberer ist als ein Verweis per Kontonummer-String. **Das ist eine VORKONTIERUNG, kein
    finaler Buchungssatz** -- der Steuerberater prüft und bucht, das ERP nimmt an keiner Stelle
    eine steuerliche Bewertung vor. `Account.default_tax_rate_pct` liefert beim Wählen nur einen
    Vorschlag für `tax_rate_pct` -- die Rechnung/Position entscheidet den tatsächlichen Satz,
    nicht das Konto.

    **ANDOCKPUNKT Stufe 2, zweiter Teil (DATEV-Export, NICHT Teil dieser Version)**: sobald
    Vorkontierungen vorliegen, liest ein künftiger Export `account_id`/`Account.account_number`
    -- keine weitere Vorbereitung an diesem Modell nötig.

    **ANDOCKPUNKT Stufe 3 (KI-Belegauswertung)**: supplier_id/supplier_invoice_number/
    invoice_date/net_amount/tax_rate_pct/due_date/skonto_percent/skonto_deadline sind exakt die
    Felder, die eine künftige automatische Belegauswertung füllen würde -- 1:1, keine
    Umstrukturierung nötig, wenn Stufe 3 kommt."""

    __tablename__ = "incoming_invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    supplier_invoice_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    invoice_date: Mapped[date] = mapped_column(Date, index=True)
    net_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    tax_rate_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("19.00"), server_default="19.00")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    skonto_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    skonto_deadline: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    payment_status: Mapped[str] = mapped_column(String(20), default="offen", server_default="offen", index=True)
    payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    document_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    document_original_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("operational_assets.id"), nullable=True, index=True)
    recurring_cost_id: Mapped[int | None] = mapped_column(ForeignKey("recurring_costs.id"), nullable=True, index=True)
    # Vorkontierung (Stufe 2) -- siehe Klassendocstring oben. Nur relevant, wenn KEINE
    # Positionen existieren (sonst trägt jede IncomingInvoiceItem ihr eigenes Konto).
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Idempotenz-Stempel für check_due_skonto_and_create_reminders() (Muster
    # RecurringCost.last_reminder_due_date) -- OHNE expliziten Reset, siehe dort.
    last_skonto_reminder_deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    supplier: Mapped["Supplier"] = relationship()
    project: Mapped["Project | None"] = relationship()
    asset: Mapped["OperationalAsset | None"] = relationship()
    recurring_cost: Mapped["RecurringCost | None"] = relationship()
    account: Mapped["Account | None"] = relationship()
    items: Mapped[list["IncomingInvoiceItem"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="IncomingInvoiceItem.id"
    )


class IncomingInvoiceItem(Base):
    """Optionale Positions-Aufschlüsselung einer Eingangsrechnung (Buchhaltung Stufe 1) -- nur
    nötig, wenn die Rechnung mehrere Steuersätze mischt (z. B. Material 19 % + eine steuerfreie
    Position). IncomingInvoice.net_amount bleibt auch bei vorhandenen Positionen die
    maßgebliche Gesamtsumme -- die Positionen sind eine Aufschlüsselung, keine Ersetzung, ihre
    Netto-Summe muss dazu passen (siehe app/incoming_invoices.py). Beim Speichern der Rechnung
    werden alle Positionen vollständig ersetzt (kein Teil-Update einzelner Zeilen) -- Stufe 1
    kennt keine Positions-eigene Historie, das ist für die manuelle Erfassung ausreichend.

    account_id: dieselbe Vorkontierung wie am Header (Buchhaltung Stufe 2), hier je Position --
    eine gemischte Rechnung trägt ihr Konto pro Position statt am Header (siehe
    IncomingInvoice.account_id-Dokumentation oben)."""

    __tablename__ = "incoming_invoice_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    incoming_invoice_id: Mapped[int] = mapped_column(ForeignKey("incoming_invoices.id"), index=True)
    description: Mapped[str] = mapped_column(String(255))
    net_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    tax_rate_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("19.00"), server_default="19.00")
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"), nullable=True, index=True)

    invoice: Mapped[IncomingInvoice] = relationship(back_populates="items")
    account: Mapped["Account | None"] = relationship()


class IncomingInvoiceSettings(Base):
    """Einstellungen für das Modul "buchhaltung" (Buchhaltung Stufe 1), Singleton wie
    RecurringCostSettings/OperationalAssetSettings (immer genau eine Zeile mit id=1).
    skonto_reminder_lead_days steuert, ab wie vielen Tagen VOR der Skontofrist eine Warnung
    erscheint -- eigene, unabhängige Einstellung, kein gemeinsamer Datensatz mit einem anderen
    Modul."""

    __tablename__ = "incoming_invoice_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    skonto_reminder_lead_days: Mapped[int] = mapped_column(default=5, server_default="5")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AISettings(Base):
    """Fundament für künftige KI-Funktionen (Belegauswertung, Angebotstexte,
    Berichtszusammenfassung) -- reine Konfiguration für die zentrale Schnittstelle
    app/ai_service.py::call_ai(). In DIESER Runde nutzt KEINE Fachfunktion das, nur das
    Fundament selbst (siehe CLAUDE.md "KI-Fundament" für die volle Herleitung).

    Singleton wie SmtpSettings (immer genau eine Zeile mit id=1). Nur für Administratoren --
    Systemkonfiguration, nicht einmal buero_finanzen (Betreibervorgabe, app/routers/
    ai_settings.py).

    enabled ist der Gesamtschalter, Default AUS -- solange kein AV-Vertrag mit einem Anbieter
    steht, bleibt jede KI-Funktion ausgeschaltet, unabhängig davon, ob bereits ein Anbieter/
    Schlüssel eingetragen ist (call_ai() prüft ihn zuerst, vor jeder Netzwerkaktivität).

    provider ist NULL im Normalzustand ("kein Anbieter konfiguriert") oder einer der vier Werte
    aus AI_PROVIDERS (app/ai_types.py) -- fester Code-Wert wie RecurringCost.billing_interval,
    keine Optionsgruppe, da die Auswahl bestimmt, welcher Adapter dispatcht wird. In dieser
    Runde ist für KEINEN der vier ein echter Adapter hinterlegt (siehe app/ai_adapters.py) --
    call_ai() liefert dann AIProviderNotConfigured, unabhängig vom gewählten Wert.

    api_key_encrypted: wie SmtpSettings.password_encrypted, über app/crypto.py
    (encrypt_secret/decrypt_secret), nie im Klartext zurückgegeben (siehe
    AISettingsOut.has_api_key). api_base_url/model sind reiner Freitext, sichtbar in den
    Einstellungen -- damit erkennbar ist, wohin Daten gehen würden (Datenschutz-Rahmen)."""

    __tablename__ = "ai_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    provider: Mapped[str | None] = mapped_column(String(30), nullable=True)
    api_base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AICallLog(Base):
    """Protokoll jedes KI-Aufrufs (Zeitpunkt, aufrufende Funktion, Erfolg/Fehler, Token/Kosten
    wenn geliefert) -- siehe app/ai_service.py::call_ai(), die einzige Stelle, die hier
    schreibt. NIEMALS der Anfrage- oder Antwortinhalt selbst (kein Prompt, kein Beleg/Bild,
    keine Antwort) -- das ist eine ausdrückliche Zusage, keine Bequemlichkeit: die KI-Anfrage
    geht an den Adapter und ist danach vollständig weg, sie wird an KEINER Stelle im ERP
    gespeichert, auch nicht zwischenzeitlich in einem Cache oder Debug-Log. error_type ist der
    reine Exception-Klassenname, nie dessen Text (der könnte bei einem echten Anbieter-Adapter
    Teile der Anfrage/Antwort enthalten).

    ANDERS als FailedLoginAttempt (siehe dort) bewusst OHNE automatische Bereinigung -- der
    Zweck ist hier nicht kurzlebige Sicherheits-Buchhaltung, sondern dass der Betreiber über
    die Zeit sieht, was die KI kostet und ob sie funktioniert (Betreibervorgabe). Die Tabelle
    bleibt wie AuditLog dauerhaft bestehen, kein Aufräumjob."""

    __tablename__ = "ai_call_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    caller: Mapped[str] = mapped_column(String(80), index=True)
    success: Mapped[bool] = mapped_column(Boolean)
    error_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(nullable=True)
    cost_estimate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(nullable=True)


# --- Checklisten-Baukasten (seit 1.8.0, Modul "checklisten") -------------------------------------
# Verbindliche Herleitung und Etappenplan: docs/archiv/modul-checklisten.md. Kurzfassung: eine
# Vorlage (ChecklistTemplate) hat nummerierte Fassungen (ChecklistTemplateVersion); nur eine
# Entwurfsfassung ist änderbar, eine veröffentlichte ist eingefroren und damit selbst der
# Schnappschuss, auf den eine ausgefüllte Checkliste verweist -- keine Feldkopie in jede Antwort
# wie bei InspectionItem. Bewusst ein eigenes Modell statt einer Verallgemeinerung von
# InspectionTemplate (dort Dachtyp-/Bauteil-Multiplikation und Wartungslogik, siehe Archiv).


class ChecklistTemplate(Base):
    """Identität und veränderliche Verwaltungsdaten einer Checklisten-Vorlage (seit 1.8.0).
    label/description/Kontexte/field_readable dürfen sich jederzeit ändern: eine ausgefüllte
    Checkliste friert ihr Label beim Anlegen ein (Checklist.template_label_snapshot), die vier
    context_*-Schalter wirken nur auf das Anlegen NEUER Checklisten. Der eigentliche Inhalt
    (Felder, Optionen, Regeln) hängt an ChecklistTemplateVersion, nicht hier.

    purpose (seit 1.8.16, Registry app/checklist_purposes.py): Zweck der Vorlage, änderbar nur bis
    zur ersten Veröffentlichung, beim Veröffentlichen an der Fassung eingefroren
    (ChecklistTemplateVersion.purpose) -- eine Checkliste liest den Zweck ihrer Fassung, nie diesen
    hier. Eine Vorlage mit einem anderen Zweck als "allgemein" ist nur archivierbar, nicht
    löschbar. field_readable (Betreiberentscheidung B):
    ein Monteur sieht die ANTWORTEN fremder Checklisten dieser Vorlage nur, wenn es gesetzt ist,
    sonst nur Titel/Datum/Ersteller/Status."""

    __tablename__ = "checklist_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    purpose: Mapped[str] = mapped_column(String(40), default="allgemein", server_default="allgemein")
    context_order: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    context_property: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    context_asset: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    context_company: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    field_readable: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    versions: Mapped[list["ChecklistTemplateVersion"]] = relationship(
        back_populates="template", cascade="all, delete-orphan", order_by="ChecklistTemplateVersion.version_no, ChecklistTemplateVersion.id",
    )


class ChecklistTemplateVersion(Base):
    """Fassung einer Vorlage (seit 1.8.0) -- status entwurf|veroeffentlicht|abgeloest.
    Höchstens EINE Entwurfsfassung je Vorlage (Geschäftslogik, app/checklist_templates.py);
    nur deren Felder/Optionen/Regeln sind änderbar. Veröffentlichen macht den Entwurf zur
    gültigen Fassung und die bisher gültige zu "abgeloest". Eine Fassung, auf die eine
    Checkliste verweist, ist nie löschbar.

    purpose (seit 1.8.16): beim Veröffentlichen eingefrorener Zweck der Vorlage -- maßgeblich für
    jede Checkliste dieser Fassung (erlaubte Kontexte, Folgen). Bei einem Entwurf eine Kopie von
    ChecklistTemplate.purpose."""

    __tablename__ = "checklist_template_versions"
    __table_args__ = (UniqueConstraint("template_id", "version_no", name="uq_checklist_template_version_no"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("checklist_templates.id"), index=True)
    version_no: Mapped[int] = mapped_column()
    status: Mapped[str] = mapped_column(String(20), default="entwurf", server_default="entwurf", index=True)
    purpose: Mapped[str] = mapped_column(String(40), default="allgemein", server_default="allgemein")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    template: Mapped["ChecklistTemplate"] = relationship(back_populates="versions")
    fields: Mapped[list["ChecklistTemplateField"]] = relationship(
        back_populates="version", cascade="all, delete-orphan",
        order_by="ChecklistTemplateField.sort_order, ChecklistTemplateField.id",
    )
    rules: Mapped[list["ChecklistTemplateRule"]] = relationship(
        back_populates="version", cascade="all, delete-orphan",
        order_by="ChecklistTemplateRule.sort_order, ChecklistTemplateRule.id",
    )


class ChecklistTemplateField(Base):
    """Feld einer Vorlagenfassung (seit 1.8.0). field_type ist ein Code-Tupel
    (FIELD_TYPES in app/checklist_templates.py), keine Optionsgruppe. field_key ist je Fassung
    eindeutig und bleibt beim Kopieren in eine neue Fassung erhalten -- darüber finden
    Auswertungen, Regeln, die Einsatzbereitschaft eines Geräts (field_key "einsatzbereit") und
    künftig die Stufe-2-Folgelogik ein Feld wieder, nie über die Beschriftung. is_system
    (seit 1.8.16, Vorgabe aus dem Zweck, app/checklist_purposes.py): umbenennbar und verschiebbar,
    aber nicht löschbar; Schlüssel, Typ, Pflicht, "entfällt", Mehrfach, Mindestanzahl und Optionen
    nicht änderbar."""

    __tablename__ = "checklist_template_fields"
    __table_args__ = (UniqueConstraint("version_id", "field_key", name="uq_checklist_template_field_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("checklist_template_versions.id"), index=True)
    field_key: Mapped[str] = mapped_column(String(80))
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    group_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    field_type: Mapped[str] = mapped_column(String(30))
    label: Mapped[str] = mapped_column(String(500))
    help_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    required: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    allow_na: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    multiline: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    multiple: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    min_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    max_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    decimals: Mapped[int | None] = mapped_column(nullable=True)
    min_count: Mapped[int | None] = mapped_column(nullable=True)
    max_count: Mapped[int | None] = mapped_column(nullable=True)
    prefill_now: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    signer_label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Unterzeichner (seit 1.8.57, app/checklists.py::SIGNER_MODES): frei | konto | auftraggeber | beteiligter
    signer_mode: Mapped[str] = mapped_column(String(20), default="frei", server_default="frei")
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    version: Mapped["ChecklistTemplateVersion"] = relationship(back_populates="fields")
    options: Mapped[list["ChecklistTemplateFieldOption"]] = relationship(
        back_populates="field", cascade="all, delete-orphan",
        order_by="ChecklistTemplateFieldOption.sort_order, ChecklistTemplateFieldOption.id",
    )


class ChecklistTemplateFieldOption(Base):
    """Auswahloption eines Felds vom Typ "auswahl" (seit 1.8.0). option_key ist der stabile
    Wert, den eine Antwort speichert und eine Regel ("enthaelt") vergleicht."""

    __tablename__ = "checklist_template_field_options"
    __table_args__ = (UniqueConstraint("field_id", "option_key", name="uq_checklist_field_option_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    field_id: Mapped[int] = mapped_column(ForeignKey("checklist_template_fields.id"), index=True)
    option_key: Mapped[str] = mapped_column(String(80))
    label: Mapped[str] = mapped_column(String(160))
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")

    field: Mapped["ChecklistTemplateField"] = relationship(back_populates="options")


class ChecklistTemplateRule(Base):
    """Regel "Antwort X löst Aufgabe aus" einer Vorlagenfassung (seit 1.8.0, ausgewertet erst
    seit 1.8.3 beim Abschluss, app/checklist_rules.py). field_key NULL nur bei operator "immer". min_visible_role nur
    buero_auftrag/buero_finanzen/admin -- Monteure haben keinen Aufgabenzugriff.
    assignee_mode "sachbearbeiter" = Order.caseworker_employee_id im Kontext Auftrag; fehlt er
    (oder anderer Kontext), wird die Aufgabe empfängerlos mit min_visible_role.
    link_purpose (seit 1.8.38): leer = die Aufgabe verlinkt auf die Checkliste; sonst ein Zweck
    (app/checklist_purposes.py) -- die Aufgabe verlinkt aufs Anlegen einer Checkliste dieses
    Zwecks am selben Auftrag, und solange eine solche Aufgabe offen ist, legt die Regel keine
    zweite an (app/checklist_rules.py)."""

    __tablename__ = "checklist_template_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("checklist_template_versions.id"), index=True)
    field_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    operator: Mapped[str] = mapped_column(String(20))
    operand: Mapped[str | None] = mapped_column(String(160), nullable=True)
    task_title: Mapped[str] = mapped_column(String(255))
    task_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    task_priority: Mapped[str] = mapped_column(String(30), default="normal", server_default="normal")
    due_in_days: Mapped[int | None] = mapped_column(nullable=True)
    assignee_mode: Mapped[str] = mapped_column(String(30), default="rolle", server_default="rolle")
    min_visible_role: Mapped[str] = mapped_column(String(30), default="buero_auftrag", server_default="buero_auftrag")
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    link_purpose: Mapped[str | None] = mapped_column(String(40), nullable=True)

    version: Mapped["ChecklistTemplateVersion"] = relationship(back_populates="rules")


class Checklist(Base):
    """Ausgefüllte (oder in Arbeit befindliche) Checkliste (seit 1.8.0, Ausfüllen ab 1.8.1).
    context_type auftrag|objekt|betriebsmittel|betrieb -- genau die passende der drei
    FK-Spalten ist gesetzt, bei "betrieb" keine (Geschäftslogik, kein CheckConstraint --
    Projektkonvention). Label und Kontextangaben werden beim Anlegen eingefroren
    (*_snapshot), damit ein abgeschlossenes Dokument sich nie rückwirkend ändert.
    client_uuid ist global eindeutig (Stufe 3, offline angelegte Checklisten); NULL beliebig
    oft erlaubt.

    Seit 1.8.15 legt das Abschließen wie eine Unterschrift eine feste Kopie ab: sealed_content
    (kanonisches JSON aller Felder samt Unterschriften, app/checklists.py::completion_content()),
    content_sha256 die SHA-256 genau dieser Zeichenkette. NULL bei Entwürfen und bei Checklisten,
    die vor 1.8.15 abgeschlossen wurden."""

    __tablename__ = "checklists"
    __table_args__ = (UniqueConstraint("client_uuid", name="uq_checklist_client_uuid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("checklist_templates.id"), index=True)
    template_version_id: Mapped[int] = mapped_column(ForeignKey("checklist_template_versions.id"), index=True)
    template_label_snapshot: Mapped[str] = mapped_column(String(160))
    context_type: Mapped[str] = mapped_column(String(20), index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True, index=True)
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id"), nullable=True, index=True)
    operational_asset_id: Mapped[int | None] = mapped_column(ForeignKey("operational_assets.id"), nullable=True, index=True)
    context_label_snapshot: Mapped[str | None] = mapped_column(String(255), nullable=True)
    context_detail_snapshot: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="entwurf", server_default="entwurf", index=True)
    created_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    client_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sealed_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Als gegenstandslos abgeschlossen (seit 1.8.41, Behinderungs- und Bedenkenanzeige, nur Büro): status
    # "gegenstandslos", dazu wann, wer und die Pflicht-Begründung; versiegelt wie ein Abschluss (sealed_content mit
    # der Begründung, content_sha256). Konto ohne Fremdschlüssel (Muster Versandprotokoll).
    voided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    voided_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    voided_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    void_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    template: Mapped["ChecklistTemplate"] = relationship()
    template_version: Mapped["ChecklistTemplateVersion"] = relationship()
    created_by_employee: Mapped["Employee | None"] = relationship(foreign_keys=[created_by_employee_id])
    completed_by_employee: Mapped["Employee | None"] = relationship(foreign_keys=[completed_by_employee_id])
    answers: Mapped[list["ChecklistAnswer"]] = relationship(back_populates="checklist", cascade="all, delete-orphan", order_by="ChecklistAnswer.id")
    attachments: Mapped[list["ChecklistAttachment"]] = relationship(
        back_populates="checklist", cascade="all, delete-orphan",
        order_by="ChecklistAttachment.sort_order, ChecklistAttachment.id",
    )
    rule_executions: Mapped[list["ChecklistRuleExecution"]] = relationship(
        back_populates="checklist", cascade="all, delete-orphan", order_by="ChecklistRuleExecution.id",
    )
    follow_ups: Mapped[list["ChecklistFollowUp"]] = relationship(
        back_populates="checklist", cascade="all, delete-orphan", order_by="ChecklistFollowUp.id",
    )


class ChecklistAnswer(Base):
    """Antwort auf genau ein Feld (seit 1.8.0) -- unique (checklist_id, template_field_id),
    Speichern ist damit ein Upsert und von Natur aus idempotent. value_text trägt bei ja_nein
    "ja"|"nein"|"entfaellt" und bei Einfachauswahl den option_key; Mehrfachauswahl liegt in
    ChecklistAnswerSelection. client_recorded_at (Stufe 3): eine ältere Antwort überschreibt
    keine neuere."""

    __tablename__ = "checklist_answers"
    __table_args__ = (
        UniqueConstraint("checklist_id", "template_field_id", name="uq_checklist_answer_field"),
        UniqueConstraint("checklist_id", "client_uuid", name="uq_checklist_answer_client_uuid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    checklist_id: Mapped[int] = mapped_column(ForeignKey("checklists.id"), index=True)
    template_field_id: Mapped[int] = mapped_column(ForeignKey("checklist_template_fields.id"), index=True)
    field_key: Mapped[str] = mapped_column(String(80), index=True)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_number: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    value_time: Mapped[dt_time | None] = mapped_column(Time, nullable=True)
    value_datetime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    recorded_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    client_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    client_recorded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    checklist: Mapped["Checklist"] = relationship(back_populates="answers")
    template_field: Mapped["ChecklistTemplateField"] = relationship()
    selections: Mapped[list["ChecklistAnswerSelection"]] = relationship(
        back_populates="answer", cascade="all, delete-orphan", order_by="ChecklistAnswerSelection.id",
    )


class ChecklistAnswerSelection(Base):
    """Eine gewählte Option einer Mehrfachauswahl (seit 1.8.0)."""

    __tablename__ = "checklist_answer_selections"
    __table_args__ = (UniqueConstraint("answer_id", "option_key", name="uq_checklist_answer_selection"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    answer_id: Mapped[int] = mapped_column(ForeignKey("checklist_answers.id"), index=True)
    option_key: Mapped[str] = mapped_column(String(80))

    answer: Mapped["ChecklistAnswer"] = relationship(back_populates="selections")


class ChecklistAttachment(Base):
    """Foto, Beleg oder Unterschrift zu einem Feld einer Checkliste (seit 1.8.0, Upload ab 1.8.1).
    kind foto|beleg|unterschrift (beleg seit 1.8.45: PDF oder Foto, unverändert gespeichert, der Typ steht
    in der Endung von stored_filename); signer_name nur bei Unterschriften (mehrere je Feld möglich,
    z. B. Teilnehmer einer Unterweisung).

    Seit 1.8.13 bindet eine Unterschrift den Inhalt: created_at ist ihr Zeitpunkt (UTC),
    content_sha256 die Prüfsumme des unterschriebenen Inhalts; NULL bei Fotos und bei
    Unterschriften von vor 1.8.13. Keine Unterschrift wird ersetzt oder gelöscht. Nur das Büro kann
    Unterschriften mit Begründung verwerfen -- die Zeile bleibt dann als Nachweis stehen
    (discarded_*), zählt aber nicht mehr.

    Seit 1.8.14 versiegelt eine Unterschrift nur die Felder, die in der Vorlage VOR ihr stehen.
    sealed_content ist die feste Kopie dieses Inhalts (kanonisches JSON: Fassung, Feldschlüssel,
    Antworten, Prüfsummen der Fotos, app/checklists.py::seal_content()), content_sha256 die
    SHA-256 genau dieser Zeichenkette. NULL bei Unterschriften von vor 1.8.14 -- die versiegeln
    weiterhin die ganze Checkliste (so wurden sie geleistet).

    Seit 1.8.57 der Unterzeichner je Unterschrift (Art nach dem Feld: frei, angemeldetes Konto, Auftraggeber laut
    Auftrag, Beteiligter mit Rolle und eingefrorener Vollmacht zur Abnahme als Kopie unter signer_poa_*), alles im Siegel
    beim Unterschreiben (seal_format 3: dazu Zeitpunkt und Prüfsumme des Bilds). seal_format leer = vor 1.8.57 (Kopie
    "v": 2 bzw. ohne Kopie) -- diese Siegel werden nach ihrem eigenen Format geprüft. signer_user_id ohne Fremdschlüssel
    (Benutzer löschen, Befund 1.8.13). Eine Unterschrift ist nach dem Speichern bis auf das Verwerfen unveränderlich
    (ORM-Sperre, ArchiveImmutableError).

    Seit 1.8.59 beim Unterzeichner "Auftraggeber laut Auftrag" zusätzlich die unterschreibende Person (signer_person,
    Pflicht) und ihre Funktion (signer_function, optional) -- im Siegel nur, wenn gesetzt, so bleiben Siegel von 1.8.57/1.8.58
    gültig."""

    __tablename__ = "checklist_attachments"
    __table_args__ = (UniqueConstraint("checklist_id", "client_uuid", name="uq_checklist_attachment_client_uuid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    checklist_id: Mapped[int] = mapped_column(ForeignKey("checklists.id"), index=True)
    template_field_id: Mapped[int] = mapped_column(ForeignKey("checklist_template_fields.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    stored_filename: Mapped[str] = mapped_column(String(255))
    signer_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    sort_order: Mapped[int] = mapped_column(default=100, server_default="100")
    created_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    client_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    discarded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    discarded_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    discarded_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    discard_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    sealed_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    signer_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    signer_user_id: Mapped[int | None] = mapped_column(nullable=True)
    signer_participant_id: Mapped[int | None] = mapped_column(
        ForeignKey("project_participants.id", name="fk_checklist_attachments_signer_participant_id"),
        nullable=True, index=True)  # benannt wie in der Migration -- so lässt sie sich auch zurücknehmen
    signer_role: Mapped[str | None] = mapped_column(String(120), nullable=True)
    signer_poa_stored_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    signer_poa_content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    signer_poa_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    seal_format: Mapped[int | None] = mapped_column(nullable=True)
    # seit 1.8.59: wer für den Auftraggeber laut Auftrag unterschreibt (Pflicht) und in welcher Funktion (optional)
    signer_person: Mapped[str | None] = mapped_column(String(160), nullable=True)
    signer_function: Mapped[str | None] = mapped_column(String(120), nullable=True)

    checklist: Mapped["Checklist"] = relationship(back_populates="attachments")


class ChecklistRuleExecution(Base):
    """Idempotenzsperre der Regeln (seit 1.8.0, beschrieben ab 1.8.3, app/checklist_rules.py) --
    genau eine Zeile je (Checkliste, Regel). status aufgabe_angelegt|modul_aus|ausstehend; bei
    "modul_aus" (Aufgabenmodul deaktiviert, Betreiberentscheidung C) und "ausstehend" (belegt,
    Anlegen nicht bestätigt) bleibt task_id leer und die Aufgabe ist nachholbar."""

    __tablename__ = "checklist_rule_executions"
    __table_args__ = (UniqueConstraint("checklist_id", "rule_id", name="uq_checklist_rule_execution"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    checklist_id: Mapped[int] = mapped_column(ForeignKey("checklists.id"), index=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("checklist_template_rules.id"), index=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(30))
    executed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    checklist: Mapped["Checklist"] = relationship(back_populates="rule_executions")


class ChecklistFollowUp(Base):
    """Folge des Abschlusses nach dem Zweck der Fassung (seit 1.8.16, app/checklist_follow_ups.py)
    -- zugleich die Idempotenzsperre wie ChecklistRuleExecution: genau eine Zeile je (Checkliste,
    Folgeschlüssel). target_type/target_id ist das Ziel, also was die Folge angelegt hat; leer,
    solange sie nicht erledigt ist oder wenn sie nichts anzulegen hatte. status
    erledigt|modul_aus|ausstehend; modul_aus und ausstehend sind nachholbar."""

    __tablename__ = "checklist_follow_ups"
    __table_args__ = (UniqueConstraint("checklist_id", "follow_up_key", name="uq_checklist_follow_up_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    checklist_id: Mapped[int] = mapped_column(ForeignKey("checklists.id"), index=True)
    follow_up_key: Mapped[str] = mapped_column(String(80))
    target_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    target_id: Mapped[int | None] = mapped_column(nullable=True)
    status: Mapped[str] = mapped_column(String(30), server_default="ausstehend")
    executed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    checklist: Mapped["Checklist"] = relationship(back_populates="follow_ups")


class ChecklistAssetRelease(Base):
    """"Als repariert markiert" (seit 1.8.2): das Büro hebt eine Meldung "nicht einsatzbereit"
    einer abgeschlossenen Geräte-Checkliste auf, ohne dass dafür eine neue Checkliste nötig ist.
    Hängt an GENAU der Checkliste, deren "nein" aufgehoben wird (unique checklist_id, dadurch
    idempotent) -- eine spätere, erneute Meldung "nein" ist eine neue Checkliste und damit wieder
    wirksam. released_by_name ist ein Schnappschuss (wer), released_at das Wann; die Checkliste
    selbst bleibt unverändert (abgeschlossen = eingefroren)."""

    __tablename__ = "checklist_asset_releases"
    __table_args__ = (UniqueConstraint("checklist_id", name="uq_checklist_asset_release_checklist"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    operational_asset_id: Mapped[int] = mapped_column(ForeignKey("operational_assets.id"), index=True)
    checklist_id: Mapped[int] = mapped_column(ForeignKey("checklists.id"))
    released_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    released_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_users.id"), nullable=True)
    released_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    released_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class SentDocument(Base):
    """Ablage versendeter Dokumente (seit 1.8.17, app/sent_documents.py): genau die Bytes, die als
    Anhang hinausgingen, als Datei unter SENT_DOCUMENT_ROOT, dazu SHA-256, Dokumentart/-ID, Zeitpunkt
    und Benutzer. Unveränderlich: keine Änderung, kein Löschen (ORM-Sperre unten), die Datei wird
    exklusiv angelegt und nie überschrieben. Bewusst ohne Fremdschlüssel auf Dokument und Benutzer
    (Muster AuditLog) -- die Ablage muss ein gelöschtes Angebot und einen gelöschten Benutzer
    überdauern; created_by_name ist der Schnappschuss des Namens."""

    __tablename__ = "sent_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_type: Mapped[str] = mapped_column(String(20), index=True)
    document_id: Mapped[int] = mapped_column(index=True)
    document_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    filename: Mapped[str] = mapped_column(String(255))
    stored_filename: Mapped[str] = mapped_column(String(255), unique=True)
    size_bytes: Mapped[int] = mapped_column()
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), server_default="System")
    # seit 1.8.20: neben dem PDF auch der Beleg einer nachgetragenen Zustellung (Foto oder Scan)
    content_type: Mapped[str] = mapped_column(String(100), server_default="application/pdf")


class EmailDispatch(Base):
    """Versandprotokoll (seit 1.8.17, app/email_dispatch.py): eine Zeile je Versandauftrag, angelegt
    VOR dem Senden (status in_arbeit), danach gesendet oder fehlgeschlagen. dispatch_key ist der
    Schlüssel des Versandauftrags (unique: derselbe Schlüssel wird nie zweimal verschickt),
    message_ref die eigene Kennung, die als Kopfzeile X-DK-Versand-ID mit der Mail geht.
    Regel 18: kein Mailtext, kein Anhang (der liegt in der Ablage), vom Fehler nur Klassenname und
    Code. Empfänger und Betreff stehen darin, weil der Betreiber sie für den Nachweis verlangt.
    Ohne Fremdschlüssel auf Dokument und Benutzer (wie SentDocument)."""

    __tablename__ = "email_dispatches"
    __table_args__ = (UniqueConstraint("lock_key", name="uq_email_dispatches_lock_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dispatch_key: Mapped[str] = mapped_column(String(80), unique=True)
    message_ref: Mapped[str] = mapped_column(String(36), unique=True)
    status: Mapped[str] = mapped_column(String(20), server_default="in_arbeit", index=True)
    channel: Mapped[str] = mapped_column(String(20))
    document_type: Mapped[str] = mapped_column(String(20), index=True)
    document_id: Mapped[int | None] = mapped_column(nullable=True, index=True)
    document_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    to_recipients: Mapped[str] = mapped_column(Text)
    cc_recipients: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject: Mapped[str] = mapped_column(Text)
    sent_document_id: Mapped[int | None] = mapped_column(ForeignKey("sent_documents.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), server_default="System")
    error_class: Mapped[str | None] = mapped_column(String(120), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Sperre "läuft gerade" je Dokument (seit 1.8.19): "<art>:<id>", solange der Versand in Arbeit
    # ist, danach leer. Unique: von zwei gleichzeitigen Versänden desselben Dokuments legt die
    # Datenbank genau einen an. Leere Werte dürfen mehrfach vorkommen (SQLite und PostgreSQL).
    lock_key: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Klärung eines hängengebliebenen Eintrags durch das Büro (seit 1.8.19): das Ergebnis steht in
    # status (gesendet/fehlgeschlagen), dazu wer, wann und die Pflicht-Notiz.
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    resolved_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Nachgetragene Zustellung auf anderem Weg (seit 1.8.20, channel einschreiben/persoenlich/bote/
    # fax): Datum der Zustellung, Notiz des Büros, optional Beleg (Foto/Scan) in der Ablage.
    delivered_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    delivery_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    receipt_document_id: Mapped[int | None] = mapped_column(ForeignKey("sent_documents.id"), nullable=True)
    # Empfängerauswahl einer nachgetragenen Zustellung (seit 1.8.41): ging sie an den Auftraggeber? Wahr/falsch,
    # sobald Empfänger gewählt wurden; leer bei einer Zustellung ohne Auswahl (vor 1.8.41 oder nur Freitext). Bei E-Mail
    # seit 1.11.55 (N2) für eine Mahnung: stand unter An eine Adresse des Kunden aus dem Kundenstamm? (app/email_dispatch.py::
    # NUR_AN_DEN_KUNDEN); bei jeder anderen Mail und bei Mahnungen von vor 1.11.55 leer. Beim Anlegen gesetzt, danach fest wie
    # alles am Eintrag.
    delivered_to_client: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    sent_document: Mapped["SentDocument | None"] = relationship(foreign_keys=[sent_document_id])
    receipt_document: Mapped["SentDocument | None"] = relationship(foreign_keys=[receipt_document_id])


class NoticeLetter(Base):
    """Brief an den Auftraggeber zu einer Anzeige (seit 1.8.40, Stufe 2b, Runde 2b-3 Teil 2,
    app/notice_letters.py): Behinderungsanzeige bzw. Anzeige der Wiederaufnahme zu einer Checkliste mit
    Zweck "behinderungsanzeige". Eine Fassung je Unterschrift des Abschnitts (signature_id): ihr Inhalt
    kommt aus der versiegelten Kopie dieser Unterschrift, content ist das kanonische JSON alles dessen,
    was im Brief steht (Empfänger, Betreff, Angaben, Vorbehalt, "Kopie an:", Fotos), content_sha256 seine
    Prüfsumme, sent_document_id das PDF in der Ablage. Versand, Download und nachgetragene Zustellung
    verwenden nur dieses PDF; eine Fassung wird nie neu gerendert. Unveränderlich (ORM-Sperre unten)."""

    __tablename__ = "notice_letters"
    __table_args__ = (
        UniqueConstraint("checklist_id", "kind", "version_no", name="uq_notice_letter_version"),
        UniqueConstraint("checklist_id", "kind", "signature_id", name="uq_notice_letter_signature"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    checklist_id: Mapped[int] = mapped_column(ForeignKey("checklists.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    version_no: Mapped[int] = mapped_column()
    signature_id: Mapped[int] = mapped_column(ForeignKey("checklist_attachments.id"))
    signature_sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    sent_document_id: Mapped[int] = mapped_column(ForeignKey("sent_documents.id"))
    reservation_printed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), server_default="System")

    sent_document: Mapped["SentDocument"] = relationship()


class ChecklistVersion(Base):
    """Feste Fassung einer Checkliste (seit 1.8.66, Stufe 2c-2e, app/checklist_versions.py): bei jeder Unterschrift
    (signature_id, kind "unterschrift") und beim Abschluss bzw. "gegenstandslos" (kind, signature_id leer) das PDF des Stands
    genau dieses Moments in der Ablage (sent_document_id; Art "checkliste", Dokument-ID = Checkliste). version_no fortlaufend je
    Checkliste. signature_ids: die Unterschriften, die das PDF als gültig zeigt (JSON, aufsteigend) -- ist eine davon verworfen,
    ist die Fassung überholt (abgeleitet, nicht gespeichert). seal_sha256: Prüfsumme der Kopie der Unterschrift bzw. des
    Abschlusses beim Erstellen. Nie neu erzeugt, nie geändert, nie gelöscht (ORM-Sperre unten); Konto ohne Fremdschlüssel."""

    __tablename__ = "checklist_versions"
    __table_args__ = (
        UniqueConstraint("checklist_id", "version_no", name="uq_checklist_version_no"),
        UniqueConstraint("signature_id", name="uq_checklist_version_signature"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    checklist_id: Mapped[int] = mapped_column(
        ForeignKey("checklists.id", name="fk_checklist_versions_checklist_id"), index=True)
    version_no: Mapped[int] = mapped_column()
    kind: Mapped[str] = mapped_column(String(20))
    signature_id: Mapped[int | None] = mapped_column(
        ForeignKey("checklist_attachments.id", name="fk_checklist_versions_signature_id"), nullable=True)
    signature_ids: Mapped[str] = mapped_column(Text)
    seal_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sent_document_id: Mapped[int] = mapped_column(
        ForeignKey("sent_documents.id", name="fk_checklist_versions_sent_document_id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), server_default="System")
    # seit 1.8.67: Abnahmeprotokoll -- "Kopie an:" im PDF dieser Fassung (Beteiligte mit "Kopie bei Anzeigen", JSON)
    copy_to: Mapped[str | None] = mapped_column(Text, nullable=True)

    sent_document: Mapped["SentDocument"] = relationship()


class NoticeReservation(Base):
    """Vorbehalt als Textbaustein für Briefe an den Auftraggeber (seit 1.8.40, Einstellungen ->
    Anzeigen): je Briefart (letter_kind, app/notice_letters.py::LETTER_KINDS) und Gruppe der
    Vertragsgrundlage (basis_group "vob_b" oder "bgb"). Gedruckt nur, wenn Text, "rechtlich geprüft am"
    und "durch" gesetzt sind -- wie die Klauseln (ContractBasisClause); ändert sich der Text ohne neue
    Prüfangaben, fällt die Prüfung weg. Zeilen entstehen beim ersten Speichern, kein Seeding."""

    __tablename__ = "notice_reservations"
    __table_args__ = (UniqueConstraint("letter_kind", "basis_group", name="uq_notice_reservation"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    letter_kind: Mapped[str] = mapped_column(String(30))
    basis_group: Mapped[str] = mapped_column(String(20))
    reservation_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_by_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DispatchAuthorization(Base):
    """Empfangsvollmacht zum Zeitpunkt eines Versands (seit 1.8.40, app/notice_letters.py): je Versand
    eines Briefs an den Auftraggeber und empfangsbevollmächtigtem Beteiligten, an dessen Adresse die Mail
    ging (An oder CC), eine Zeile -- mit der Vollmacht als Kopie in der Ablage (sent_document_id, Prüfsumme
    dort), angelegt vor dem Senden. Ersetzt das Büro die Vollmacht später, bleibt diese Kopie. Ohne
    hinterlegte oder ohne unversehrte Vollmacht bleibt sent_document_id leer und note sagt es. Namen und
    Rolle als Schnappschuss, participant_id ohne Fremdschlüssel (der Beteiligte darf später entfernt
    werden). Unveränderlich (ORM-Sperre unten).

    Seit 1.8.41 auch bei einer nachgetragenen Zustellung (Einschreiben, Übergabe, Bote, Fax) an einen gewählten
    empfangsbevollmächtigten Beteiligten, für jede Dokumentart -- dann ohne E-Mail-Adresse (recipient_email leer)."""

    __tablename__ = "dispatch_authorizations"
    __table_args__ = (UniqueConstraint("dispatch_id", "participant_id", name="uq_dispatch_authorization"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dispatch_id: Mapped[int] = mapped_column(ForeignKey("email_dispatches.id"), index=True)
    participant_id: Mapped[int] = mapped_column()
    contact_name: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(40))
    recipient_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sent_document_id: Mapped[int | None] = mapped_column(ForeignKey("sent_documents.id"), nullable=True)
    poa_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    sent_document: Mapped["SentDocument | None"] = relationship()


class DispatchOutcome(Base):
    """Was nach dem Versand bekannt wurde (seit 1.8.41, app/email_dispatch.py::record_dispatch_outcome()): je
    Versand bzw. nachgetragener Zustellung höchstens EIN Ergebnis -- "empfangen" (Empfang bestätigt am, Notiz
    optional, Beleg optional in der Ablage) oder "unzustellbar" (Datum, Pflicht-Notiz). UNIQUE je Eintrag: zwei
    gleichzeitige Vermerke ergeben genau einen. Eigene Tabelle statt Spalten am Protokolleintrag, damit dessen
    Sperre unverändert bleibt. Unveränderlich (ORM-Sperre unten); Konto ohne Fremdschlüssel."""

    __tablename__ = "dispatch_outcomes"
    __table_args__ = (UniqueConstraint("dispatch_id", name="uq_dispatch_outcome"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dispatch_id: Mapped[int] = mapped_column(ForeignKey("email_dispatches.id"), index=True)
    outcome: Mapped[str] = mapped_column(String(20))
    outcome_on: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    receipt_document_id: Mapped[int | None] = mapped_column(ForeignKey("sent_documents.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by_user_id: Mapped[int | None] = mapped_column(nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(160), server_default="System")

    receipt_document: Mapped["SentDocument | None"] = relationship()


class DispatchCopy(Base):
    """Kopie laut Dokument zum Versand (seit 1.8.69, app/frozen_copies.py): je Versand eines Dokuments, dessen PDF "Kopie an:"
    zeigt (Briefe der Behinderungs- und Bedenkenanzeige, Abnahmeprotokoll), und je dort eingefrorenem Empfänger eine Zeile,
    angelegt vor dem Senden: an welche Adresse die Kopie tatsächlich ging (email, die Adresse von heute) -- oder dass er keine
    Mail bekam und warum (email leer, note). Name und Rolle wie im Dokument, Beteiligter und Kontakt ohne Fremdschlüssel (dürfen
    später entfernt werden). Unveränderlich (ORM-Sperre unten)."""

    __tablename__ = "dispatch_copies"
    __table_args__ = (UniqueConstraint("dispatch_id", "participant_id", name="uq_dispatch_copy"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dispatch_id: Mapped[int] = mapped_column(ForeignKey("email_dispatches.id"), index=True)
    participant_id: Mapped[int] = mapped_column()
    contact_id: Mapped[int | None] = mapped_column(nullable=True)
    contact_name: Mapped[str] = mapped_column(String(255))
    role_label: Mapped[str] = mapped_column(String(80))
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ArchiveImmutableError(Exception):
    """Versuch, eine abgelegte Datei, ihren Ablage-Eintrag oder einen abgeschlossenen
    Protokolleintrag zu ändern oder zu löschen (seit 1.8.17)."""


# Nur diese Felder eines Protokolleintrags dürfen sich über das ORM ändern -- und nur, solange er
# "in_arbeit" ist (Abschluss als gesendet/fehlgeschlagen). sent_document_id genau einmal von leer
# auf die Ablage. Alles andere (Schlüssel, Empfänger, Betreff, Dokument, Benutzer) steht fest.
_DISPATCH_MUTABLE_FIELDS = {"status", "finished_at", "error_class", "error_code", "sent_document_id"}


@event.listens_for(SentDocument, "before_update")
def _sent_document_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs):
        raise ArchiveImmutableError("Ein abgelegtes Dokument ist unveränderlich.")


@event.listens_for(SentDocument, "before_delete")
def _sent_document_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Ein abgelegtes Dokument wird nie gelöscht.")


# Seit 1.9.226 (Lohn L1b, Punkt 3): eine abgelegte Lohndatei wie ein abgelegtes Dokument -- nie geändert, nie gelöscht. Seit 1.9.327 (Lohn L2c-2,
# Punkt 0; Entscheidung 12.11.2026: „Sperre nur für den Versand lockern“) dürfen sich genau „versendet am / von“ ändern -- setzen und zurücknehmen;
# Bytes, Prüfsumme, Monat, Art, Notiz und „erzeugt“ bleiben fest.
LOHNDATEI_VERSAND_FELDER = {"versendet_am", "versendet_von_user_id", "versendet_von_name"}


@event.listens_for(Lohndatei, "before_update")
def _lohndatei_no_update(mapper, connection, target):
    if {attr.key for attr in inspect(target).attrs if attr.history.has_changes()} - LOHNDATEI_VERSAND_FELDER:
        raise ArchiveImmutableError("Eine abgelegte Lohndatei ist unveränderlich.")


@event.listens_for(Lohndatei, "before_delete")
def _lohndatei_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Eine abgelegte Lohndatei wird nie gelöscht.")


@event.listens_for(EmailDispatch, "before_update")
def _dispatch_limited_update(mapper, connection, target):
    changed = {attr.key for attr in inspect(target).attrs if attr.history.has_changes()}
    if changed - _DISPATCH_MUTABLE_FIELDS:
        raise ArchiveImmutableError("Ein Protokolleintrag ist bis auf seinen Abschluss unveränderlich.")
    # Den gespeicherten Stand aus der Datenbank lesen: die Attribut-Historie kennt den alten Wert nur,
    # wenn er vor der Änderung geladen war.
    table = EmailDispatch.__table__
    stored = connection.execute(
        table.select().with_only_columns(table.c.status, table.c.sent_document_id).where(table.c.id == target.id)
    ).one()
    if stored.status != "in_arbeit":
        raise ArchiveImmutableError("Ein abgeschlossener Protokolleintrag ist unveränderlich.")
    if "sent_document_id" in changed and stored.sent_document_id is not None:
        raise ArchiveImmutableError("Die Ablage eines Protokolleintrags steht fest.")


@event.listens_for(EmailDispatch, "before_delete")
def _dispatch_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Ein Protokolleintrag wird nie gelöscht.")


# Feste Fassung einer Rechnung (seit 1.8.82): pdf_document_id genau einmal von leer auf die Ablage (beim Festschreiben).
@event.listens_for(Invoice, "before_update")
def _invoice_pdf_fixed(mapper, connection, target):
    if not inspect(target).attrs.pdf_document_id.history.has_changes():
        return
    table = Invoice.__table__
    stored = connection.execute(
        table.select().with_only_columns(table.c.pdf_document_id).where(table.c.id == target.id)).scalar()
    if stored is not None:
        raise ArchiveImmutableError("Die feste Fassung einer Rechnung steht fest.")


# Feste Fassung eines Einsatzberichts (seit 1.11.29): pdf_document_id genau einmal von leer auf die Ablage (bei der Unterschrift).
@event.listens_for(ServiceReport, "before_update")
def _service_report_pdf_fixed(mapper, connection, target):
    if not inspect(target).attrs.pdf_document_id.history.has_changes():
        return
    table = ServiceReport.__table__
    stored = connection.execute(
        table.select().with_only_columns(table.c.pdf_document_id).where(table.c.id == target.id)).scalar()
    if stored is not None:
        raise ArchiveImmutableError("Die feste Fassung eines Einsatzberichts steht fest.")


# Abzüge der Schlussrechnung (seit 1.8.85): beim Festschreiben angelegt, danach weder geändert noch gelöscht.
@event.listens_for(InvoiceDeduction, "before_update")
def _invoice_deduction_immutable(mapper, connection, target):
    raise ArchiveImmutableError("Die Abzüge einer festgeschriebenen Schlussrechnung stehen fest.")


@event.listens_for(InvoiceDeduction, "before_delete")
def _invoice_deduction_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Die Abzüge einer festgeschriebenen Schlussrechnung werden nie gelöscht.")


# Festgeschriebene Vertragsfassung (seit 1.8.33): nur superseded_at darf sich ändern, und nur einmal
# von leer auf einen Zeitpunkt (eine neuere Fassung wurde festgeschrieben).
@event.listens_for(OrderContractVersion, "before_update")
def _contract_version_limited_update(mapper, connection, target):
    changed = {attr.key for attr in inspect(target).attrs if attr.history.has_changes()}
    if changed - {"superseded_at", "contract"}:
        raise ArchiveImmutableError("Eine festgeschriebene Vertragsfassung ist unveränderlich.")
    table = OrderContractVersion.__table__
    stored = connection.execute(
        table.select().with_only_columns(table.c.superseded_at, table.c.contract_id).where(table.c.id == target.id)
    ).one()
    if stored.superseded_at is not None or stored.contract_id != target.contract_id:
        raise ArchiveImmutableError("Eine festgeschriebene Vertragsfassung ist unveränderlich.")


@event.listens_for(OrderContractVersion, "before_delete")
def _contract_version_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Eine festgeschriebene Vertragsfassung wird nie gelöscht.")


# Unterschrift unter dem Vertrag (seit 1.8.34): unveränderlich, nie gelöscht. Einzige Ausnahme seit 1.8.35:
# copy_document_id einer älteren Unterschrift wird einmal von leer gesetzt -- als bedingtes UPDATE in
# app/contract_signatures.py::ensure_signed_copy(), nicht über das ORM; hier bleibt jede Änderung gesperrt.
@event.listens_for(OrderContractSignature, "before_update")
def _contract_signature_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs if attr.key not in {"contract", "version"}):
        raise ArchiveImmutableError("Eine Unterschrift unter dem Vertrag ist unveränderlich.")


@event.listens_for(OrderContractSignature, "before_delete")
def _contract_signature_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Eine Unterschrift unter dem Vertrag wird nie gelöscht.")


# Brief an den Auftraggeber und Empfangsvollmacht zum Versand (seit 1.8.40): unveränderlich, nie gelöscht.
@event.listens_for(NoticeLetter, "before_update")
def _notice_letter_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs if attr.key != "sent_document"):
        raise ArchiveImmutableError("Ein erstellter Brief ist unveränderlich.")


@event.listens_for(NoticeLetter, "before_delete")
def _notice_letter_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Ein erstellter Brief wird nie gelöscht.")


# Feste Fassung einer Checkliste (seit 1.8.66): unveränderlich, nie gelöscht -- "überholt" wird abgeleitet.
@event.listens_for(ChecklistVersion, "before_update")
def _checklist_version_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs if attr.key != "sent_document"):
        raise ArchiveImmutableError("Eine feste Fassung ist unveränderlich.")


@event.listens_for(ChecklistVersion, "before_delete")
def _checklist_version_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Eine feste Fassung wird nie gelöscht.")


@event.listens_for(DispatchAuthorization, "before_update")
def _dispatch_authorization_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs if attr.key != "sent_document"):
        raise ArchiveImmutableError("Die beim Versand festgehaltene Vollmacht ist unveränderlich.")


@event.listens_for(DispatchAuthorization, "before_delete")
def _dispatch_authorization_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Die beim Versand festgehaltene Vollmacht wird nie gelöscht.")


# Empfang bestätigt / unzustellbar (seit 1.8.41): einmal vermerkt, danach fest.
@event.listens_for(DispatchOutcome, "before_update")
def _dispatch_outcome_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs if attr.key != "receipt_document"):
        raise ArchiveImmutableError("Ein vermerkter Empfang bzw. eine Unzustellbarkeit ist unveränderlich.")


@event.listens_for(DispatchOutcome, "before_delete")
def _dispatch_outcome_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Ein vermerkter Empfang bzw. eine Unzustellbarkeit wird nie gelöscht.")


# Kopie laut Dokument zum Versand (seit 1.8.69): vor dem Senden festgehalten, danach fest.
@event.listens_for(DispatchCopy, "before_update")
def _dispatch_copy_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs):
        raise ArchiveImmutableError("Die beim Versand festgehaltene Kopie ist unveränderlich.")


@event.listens_for(DispatchCopy, "before_delete")
def _dispatch_copy_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Die beim Versand festgehaltene Kopie wird nie gelöscht.")


# Unterschrift unter einer Checkliste (seit 1.8.57): nach dem Speichern bis auf das Verwerfen unveränderlich -- Name,
# Art, Konto, Beteiligter, Vollmacht, Bild, Siegel. Gelöscht wird sie nie (app/checklists.py lehnt es schon ab).
_SIGNATURE_DISCARD_FIELDS = {"discarded_at", "discarded_by_user_id", "discarded_by_name", "discard_reason", "checklist"}


def _was_signature(target) -> bool:
    return target.kind == "unterschrift" or "unterschrift" in (inspect(target).attrs.kind.history.deleted or ())


@event.listens_for(ChecklistAttachment, "before_update")
def _checklist_signature_no_update(mapper, connection, target):
    if _was_signature(target) and any(attr.history.has_changes() for attr in inspect(target).attrs
                                      if attr.key not in _SIGNATURE_DISCARD_FIELDS):
        raise ArchiveImmutableError("Eine Unterschrift ist unveränderlich – nur Verwerfen mit Begründung.")


@event.listens_for(ChecklistAttachment, "before_delete")
def _checklist_signature_no_delete(mapper, connection, target):
    if _was_signature(target):
        raise ArchiveImmutableError("Eine Unterschrift wird nie gelöscht.")


# Abnahme (seit 1.8.46): nach dem Speichern unveränderlich und nie gelöscht -- samt Dachflächen und Belegen.
# Verworfen wird mit einem bedingten UPDATE in app/acceptances.py::discard_acceptance(), nicht über das ORM.
@event.listens_for(OrderAcceptance, "before_update")
def _acceptance_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs if attr.key not in {"roof_areas", "files"}):
        raise ArchiveImmutableError("Eine gespeicherte Abnahme ist unveränderlich – Korrektur nur durch Verwerfen "
                                    "und einen neuen Eintrag.")


@event.listens_for(OrderAcceptance, "before_delete")
def _acceptance_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Eine gespeicherte Abnahme wird nie gelöscht.")


@event.listens_for(OrderAcceptanceRoofArea, "before_update")
@event.listens_for(OrderAcceptanceFile, "before_update")
def _acceptance_part_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs if attr.key != "acceptance"):
        raise ArchiveImmutableError("Dachflächen und Belege einer gespeicherten Abnahme sind unveränderlich.")


@event.listens_for(OrderAcceptanceRoofArea, "before_delete")
@event.listens_for(OrderAcceptanceFile, "before_delete")
def _acceptance_part_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Dachflächen und Belege einer gespeicherten Abnahme werden nie gelöscht.")



# Mangel (seit 1.8.49): nach dem Speichern unveränderlich und nie gelöscht -- samt Verlauf und Dateien. Verworfen wird
# mit einem bedingten UPDATE in app/defects.py::discard_defect(), nicht über das ORM.
@event.listens_for(Defect, "before_update")
def _defect_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs if attr.key not in {"files", "events"}):
        raise ArchiveImmutableError("Ein gespeicherter Mangel ist unveränderlich – Korrektur nur durch Verwerfen und "
                                    "einen neuen Eintrag.")


@event.listens_for(Defect, "before_delete")
def _defect_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Ein gespeicherter Mangel wird nie gelöscht.")


@event.listens_for(DefectEvent, "before_update")
def _defect_event_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs if attr.key not in {"defect", "files"}):
        raise ArchiveImmutableError("Ein Eintrag im Verlauf eines Mangels ist unveränderlich.")


@event.listens_for(DefectFile, "before_update")
def _defect_file_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs if attr.key not in {"defect", "event"}):
        raise ArchiveImmutableError("Eine Datei eines Mangels ist unveränderlich.")


@event.listens_for(DefectEvent, "before_delete")
@event.listens_for(DefectFile, "before_delete")
def _defect_part_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Verlauf und Dateien eines Mangels werden nie gelöscht.")


# Zahlungseingang und Zuordnung (seit 1.8.78): unveränderlich und nie gelöscht -- Korrektur nur als Gegenbuchung mit
# Begründung (app/payments.py::reverse_payment()/reverse_allocation()), keine Ausnahme. Seit 1.8.93 ebenso die Erstattung aus dem
# Rest einer Zahlung (PaymentRefundSource) -- sie fällt nur mit der Rücknahme ihres Zahlungsausgangs.
@event.listens_for(Payment, "before_update")
@event.listens_for(PaymentAllocation, "before_update")
@event.listens_for(PaymentRefundSource, "before_update")
def _payment_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs):
        raise ArchiveImmutableError("Eine gebuchte Zahlung bzw. Zuordnung ist unveränderlich – Korrektur nur als "
                                    "Gegenbuchung mit Begründung.")


@event.listens_for(Payment, "before_delete")
@event.listens_for(PaymentAllocation, "before_delete")
@event.listens_for(PaymentRefundSource, "before_delete")
def _payment_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Eine gebuchte Zahlung bzw. Zuordnung wird nie gelöscht.")


# Nebenforderung (seit 1.8.80): unveränderlich und nie gelöscht -- Korrektur oder Erlass nur als Gegenbuchung mit Begründung
# (app/dunning_charges.py::reverse_charge()). Kundenwechsel am Auftrag ebenso (Historie).
@event.listens_for(InvoiceCharge, "before_update")
@event.listens_for(OrderCustomerChange, "before_update")
def _charge_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs):
        raise ArchiveImmutableError("Eine Nebenforderung bzw. ein festgehaltener Kundenwechsel ist unveränderlich – Korrektur "
                                    "nur als Gegenbuchung mit Begründung.")


@event.listens_for(InvoiceCharge, "before_delete")
@event.listens_for(OrderCustomerChange, "before_delete")
def _charge_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Eine Nebenforderung bzw. ein festgehaltener Kundenwechsel wird nie gelöscht.")


# Statuswechsel am Auftrag (seit 1.9.124): Historie mit Begründung -- unveränderlich und nie gelöscht.
@event.listens_for(OrderStatusChange, "before_update")
def _status_change_no_update(mapper, connection, target):
    if any(attr.history.has_changes() for attr in inspect(target).attrs):
        raise ArchiveImmutableError("Ein Statuswechsel am Auftrag ist unveränderlich.")


@event.listens_for(OrderStatusChange, "before_delete")
def _status_change_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Ein Statuswechsel am Auftrag wird nie gelöscht.")


# Verzugsbeginn (seit 1.8.80): nach dem Bestätigen unveränderlich bis auf das Verwerfen mit Begründung, nie gelöscht.
_DEFAULT_START_DISCARD_FIELDS = {"discarded_at", "discarded_by_user_id", "discarded_by_name", "discard_reason"}


@event.listens_for(InvoiceDefaultStart, "before_update")
def _default_start_no_update(mapper, connection, target):
    state = inspect(target)
    if any(attr.history.has_changes() for attr in state.attrs if attr.key not in _DEFAULT_START_DISCARD_FIELDS):
        raise ArchiveImmutableError("Ein bestätigter Verzugsbeginn ist unveränderlich – Korrektur nur durch Verwerfen mit "
                                    "Begründung und einen neuen Eintrag.")
    if state.attrs.discarded_at.history.deleted and state.attrs.discarded_at.history.deleted[0] is not None:
        raise ArchiveImmutableError("Ein verworfener Verzugsbeginn bleibt verworfen.")


@event.listens_for(InvoiceDefaultStart, "before_delete")
def _default_start_no_delete(mapper, connection, target):
    raise ArchiveImmutableError("Ein bestätigter Verzugsbeginn wird nie gelöscht.")


# Seit 1.8.80 (Vorgabe Z2b "Vorweg" 1): ein Auftrag hält beim Beauftragen seinen Kunden fest. create_order_from_quote() setzt
# ihn ausdrücklich; wer einen Auftrag ohne ihn anlegt, bekommt den Kunden des Projekts in diesem Moment.
@event.listens_for(Order, "before_insert")
def _order_holds_customer(mapper, connection, target):
    if target.customer_id is None:
        from sqlalchemy import select
        target.customer_id = connection.scalar(select(Project.customer_id).where(Project.id == target.project_id))


def portal_in(spalte: str, werte: tuple[str, ...], leer: bool = False) -> str:
    """CHECK „spalte ist einer der festen Werte“ (app/portal/werte.py) -- die Migration trägt denselben Text wörtlich."""
    liste = ", ".join(f"'{w}'" for w in werte)
    return f"{spalte} IS NULL OR {spalte} IN ({liste})" if leer else f"{spalte} IN ({liste})"


class PortalZugang(Base):
    """Zugang zum Kundenportal (seit 1.11.0, Stufe P1; docs/archiv/webseite-und-kundenportal.md, „Bauplan P1“): einer je Kunde (F10, bis P5), mit eigener
    E-Mail -- Link und Code gehen dorthin (F4) -- und deren verdeckter Anzeige für das Portal (email_anzeige; die Adresse selbst sieht das Portal nie). Der
    Link steht nur als Prüfwert hier (link_sha256 = SHA-256 über app/portal/werte.py::ZWECK_LINK + Wert; leer = noch kein Link), gültig bis gueltig_bis
    (12 Monate ab dem Erzeugen, F3), gesperrt mit Grund. Der Benutzer des Portals hat auf diese und alle Tabellen portal_* kein Recht
    (app/portal/rechte.py) -- er ruft ab 1.11.1 Funktionen der Datenbank auf, die dem Benutzer des ERP gehören."""

    __tablename__ = "portal_zugaenge"
    __table_args__ = (
        UniqueConstraint("customer_id", name="uq_portal_zugang_kunde"),
        UniqueConstraint("link_sha256", name="uq_portal_zugang_link"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    email: Mapped[str] = mapped_column(String(255))
    email_anzeige: Mapped[str] = mapped_column(String(255))
    link_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    link_erzeugt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    gueltig_bis: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    gesperrt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    gesperrt_grund: Mapped[str | None] = mapped_column(Text, nullable=True)
    gesperrt_von_user_id: Mapped[int | None] = mapped_column(nullable=True)
    gesperrt_von_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    angelegt_am: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    angelegt_von_user_id: Mapped[int | None] = mapped_column(nullable=True)
    angelegt_von_name: Mapped[str] = mapped_column(String(160), server_default="System")
    zuletzt_genutzt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PortalSitzung(Base):
    """Sitzung eines Geräts im Kundenportal (seit 1.11.0): nur der Prüfwert des Cookies (wert_sha256, app/portal/werte.py::ZWECK_SITZUNG). Erst
    unbestätigt (15 Minuten, bis der Code stimmt), dann bestätigt und 30 Tage gleitend (F2); beendet mit Grund (SITZUNG_ENDE). Angelegt, bestätigt,
    verlängert und beendet nur über die Funktionen der Datenbank (ab 1.11.1) bzw. vom ERP (sperren, neu erzeugen)."""

    __tablename__ = "portal_sitzungen"
    __table_args__ = (
        UniqueConstraint("wert_sha256", name="uq_portal_sitzung_wert"),
        CheckConstraint(portal_in("beendet_grund", portal_werte.SITZUNG_ENDE, leer=True), name="ck_portal_sitzung_ende"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    zugang_id: Mapped[int] = mapped_column(ForeignKey("portal_zugaenge.id"), index=True)
    wert_sha256: Mapped[str] = mapped_column(String(64))
    angelegt_am: Mapped[datetime] = mapped_column(DateTime)
    bestaetigt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    zuletzt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    laeuft_ab: Mapped[datetime] = mapped_column(DateTime)
    beendet_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    beendet_grund: Mapped[str | None] = mapped_column(String(20), nullable=True)


class PortalCode(Base):
    """Anmeldecode einer unbestätigten Sitzung (seit 1.11.0): nur der Prüfwert (SHA-256 über ZWECK_CODE + Prüfwert der Sitzung + Code), angelegt vom
    Postboten (Benutzer des ERP, ab P1c); 10 Minuten, 5 Versuche (F2). Der Code selbst steht nirgends in der Datenbank."""

    __tablename__ = "portal_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    sitzung_id: Mapped[int] = mapped_column(ForeignKey("portal_sitzungen.id", ondelete="CASCADE"), index=True)
    pruefwert: Mapped[str] = mapped_column(String(64))
    angelegt_am: Mapped[datetime] = mapped_column(DateTime)
    gueltig_bis: Mapped[datetime] = mapped_column(DateTime)
    versuche: Mapped[int] = mapped_column(default=0, server_default="0")
    verbraucht_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ersetzt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PortalPost(Base):
    """Auftrag an den Postboten (seit 1.11.0): das Portal fordert einen Code an (über eine Funktion der Datenbank, mit NOTIFY), der Postbote -- ein Dienst
    unter dem Benutzer des ERP (ab P1c) -- erzeugt ihn, legt den Prüfwert an und sendet über dispatch_email(). Status POST_STATUS, Fehler nur fester Text."""

    __tablename__ = "portal_post"
    __table_args__ = (
        CheckConstraint(portal_in("art", portal_werte.POST_ARTEN), name="ck_portal_post_art"),
        CheckConstraint(portal_in("status", portal_werte.POST_STATUS), name="ck_portal_post_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    art: Mapped[str] = mapped_column(String(20))
    zugang_id: Mapped[int] = mapped_column(ForeignKey("portal_zugaenge.id"), index=True)
    sitzung_id: Mapped[int] = mapped_column(ForeignKey("portal_sitzungen.id", ondelete="CASCADE"), index=True)
    angefordert_am: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), server_default="wartet", index=True)
    erledigt_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_dispatch_id: Mapped[int | None] = mapped_column(ForeignKey("email_dispatches.id"), nullable=True)
    fehler: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Seit 1.11.9 (Antwort 1.11.7-1/-3): ein Admin schließt einen gescheiterten Versand mit „Erledigt“ ab -- der Hinweis auf „Start“ endet, bis ein neuer
    # Fehler kommt (app/portal_postbote.py::erledigen()). Leer = nicht erledigt; Name und Zeit stehen dazu in der Änderungshistorie.
    quittiert_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    quittiert_von_user_id: Mapped[int | None] = mapped_column(nullable=True)
    quittiert_von_name: Mapped[str | None] = mapped_column(String(160), nullable=True)


class PortalZugriff(Base):
    """Zugriffsprotokoll des Kundenportals (seit 1.11.0): nur anhängen, nur Zeitpunkt, Zugang, Sitzung, Aktion und Ergebnis als feste Wörter
    (app/portal/werte.py::AKTIONEN, ERGEBNISSE) -- nie Inhalte, nie eine Adresse (Regel 18, F14). Ein Link ohne Zugang steht ohne zugang_id. Geschrieben
    von den Funktionen der Datenbank und vom Postboten; gelöscht nach 24 Monaten (P1-2, Postbote)."""

    __tablename__ = "portal_zugriffe"
    __table_args__ = (
        CheckConstraint(portal_in("aktion", portal_werte.AKTIONEN), name="ck_portal_zugriff_aktion"),
        CheckConstraint(portal_in("ergebnis", portal_werte.ERGEBNISSE), name="ck_portal_zugriff_ergebnis"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    zeitpunkt: Mapped[datetime] = mapped_column(DateTime, index=True)
    zugang_id: Mapped[int | None] = mapped_column(ForeignKey("portal_zugaenge.id"), nullable=True, index=True)
    sitzung_id: Mapped[int | None] = mapped_column(ForeignKey("portal_sitzungen.id", ondelete="SET NULL"), nullable=True)
    aktion: Mapped[str] = mapped_column(String(30))
    ergebnis: Mapped[str] = mapped_column(String(20))
    objekt_art: Mapped[str | None] = mapped_column(String(30), nullable=True)
    objekt_id: Mapped[int | None] = mapped_column(nullable=True)


class PortalBremse(Base):
    """Bremsen des Kundenportals (seit 1.11.0): ein Zähler je Schlüssel und Zeitfenster, in der Datenbank statt im Speicher (zwei Prozesse, Neustarts).
    Der Anschluss steht nur als HMAC im Schlüssel (F14). Gezählt von den Funktionen der Datenbank, gelöscht nach 48 Stunden (Postbote)."""

    __tablename__ = "portal_bremsen"
    __table_args__ = (UniqueConstraint("schluessel", "fenster_beginn", name="uq_portal_bremse"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    schluessel: Mapped[str] = mapped_column(String(100))
    fenster_beginn: Mapped[datetime] = mapped_column(DateTime)
    zaehler: Mapped[int] = mapped_column(default=0, server_default="0")



# seit 1.11.72 (P2g-14): ein Auftrag nur an der Freigabe einer Projektdatei (wörtlich in der Migration e9c3b5a7d1f4)
PORTAL_FREIGABE_AUFTRAG = "auftrag_id IS NULL OR quelle = 'project_documents'"


class PortalFreigabe(Base):
    """Freigabe einer Unterlage fürs Kundenportal (seit 1.11.31, Stufe P2a; Bauplan P2, B4 und Nachtrag vom 26.11.2026): ohne Zeile ist nichts sichtbar.
    Der Kunde steht fest (customer_id); die Funktion der Datenbank zeigt die Freigabe nur, wenn die Kette ihrer Quelle heute noch zu ihm führt (sonst
    „ruht“ sie), sie nicht zurückgenommen ist und ihre Kopie bereit liegt (ab P2b, kopie_*). Quelle = Tabelle und ID ohne Fremdschlüssel (wie das
    Versandprotokoll): eine gelöschte Quelle lässt die Freigabe ruhen, statt das Löschen zu sperren. Nie gelöscht -- eine Rücknahme bleibt als Zeile
    (Nachweis, was der Kunde wann sehen konnte); höchstens eine nicht zurückgenommene je Quelle. Der Benutzer des Portals hat auf die Tabelle kein Recht
    (app/portal/rechte.py), er liest über app/portal/unterlagen.py.

    Seit 1.11.72 (P2g-14): bei einer Projektdatei der Auftrag, unter dem der Kunde sie sieht (auftrag_id, leer = „ohne bestimmten Auftrag“) -- nur die
    Gruppe im Portal, kein Teil der Kette; beim Freigeben gesetzt und danach fest (_portal_freigabe_auftrag_fest())."""

    __tablename__ = "portal_freigaben"
    __table_args__ = (
        CheckConstraint(portal_in("art", portal_werte.FREIGABE_ARTEN), name="ck_portal_freigabe_art"),
        CheckConstraint(portal_in("quelle", portal_werte.FREIGABE_QUELLEN), name="ck_portal_freigabe_quelle"),
        CheckConstraint(portal_in("kopie_typ", portal_werte.KOPIE_TYPEN, leer=True), name="ck_portal_freigabe_kopie_typ"),
        CheckConstraint(portal_in("kopie_fehler", portal_werte.KOPIE_FEHLER, leer=True), name="ck_portal_freigabe_kopie_fehler"),
        CheckConstraint(PORTAL_FREIGABE_AUFTRAG, name="ck_portal_freigabe_auftrag"),  # seit 1.11.72: ein Auftrag nur an Projektdateien
        UniqueConstraint("kopie_name", name="uq_portal_freigabe_kopie"),
        UniqueConstraint("kopie_vorschau", name="uq_portal_freigabe_vorschau"),
        Index("uq_portal_freigabe_aktiv", "quelle", "quelle_id", unique=True,
              sqlite_where=text("zurueckgenommen_am IS NULL"), postgresql_where=text("zurueckgenommen_am IS NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    art: Mapped[str] = mapped_column(String(20))
    quelle: Mapped[str] = mapped_column(String(30))
    quelle_id: Mapped[int] = mapped_column()
    titel: Mapped[str] = mapped_column(String(120))
    datum: Mapped[date] = mapped_column(Date)
    regel: Mapped[str | None] = mapped_column(String(30), nullable=True)  # automatische Regel (ab P2c), leer = einzeln freigegeben
    freigegeben_am: Mapped[datetime] = mapped_column(DateTime)
    freigegeben_von_user_id: Mapped[int | None] = mapped_column(nullable=True)
    freigegeben_von_name: Mapped[str] = mapped_column(String(160), server_default="System")
    zurueckgenommen_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    zurueckgenommen_von_user_id: Mapped[int | None] = mapped_column(nullable=True)
    zurueckgenommen_von_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    zurueckgenommen_grund: Mapped[str | None] = mapped_column(String(500), nullable=True)
    kopie_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kopie_typ: Mapped[str | None] = mapped_column(String(40), nullable=True)
    kopie_groesse: Mapped[int | None] = mapped_column(nullable=True)
    kopie_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kopie_bereit_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    kopie_fehler: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # seit 1.11.44 (P2e): bei einem Foto die Vorschau (längste Kante 400 px) im selben Ordner -- leer: keine (PDF, Vorschau gescheitert, noch nicht nachgeholt)
    kopie_vorschau: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # seit 1.11.72 (P2g-14): der Auftrag einer Projektdatei im Portal (leer = ohne bestimmten Auftrag); Aufträge werden nicht gelöscht
    auftrag_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", name="fk_portal_freigaben_auftrag_id"), nullable=True)


# Seit 1.11.72 (P2g-14): der Auftrag einer Freigabe steht nach dem Freigeben fest -- ändern nur über Zurücknehmen und ein neues Freigeben
# („Wieder freigeben“). Gesetzt wird er nur beim Anlegen (app/portal_freigaben.py::freigeben()).
@event.listens_for(PortalFreigabe, "before_update")
def _portal_freigabe_auftrag_fest(mapper, connection, target):
    if inspect(target).attrs.auftrag_id.history.has_changes():
        raise ArchiveImmutableError("Der Auftrag einer Freigabe steht fest – zurücknehmen und neu freigeben.")


class PortalRechnung(Base):
    """Schaufenster des Kundenportals (seit 1.11.41, Stufe P2d; Bauplan P2, B3): je festgeschriebener Rechnung eines Kunden mit Portal ihr Zahlstand, wie das
    ERP ihn zeigt (app/portal_schaufenster.py aus app/invoices.py::invoice_overview_rows()). Die Funktionen der Datenbank lesen nur das und rechnen keinen
    Zahlstand nach. Der Postbote legt die Zeilen eines Kunden je Lauf neu an; ohne Fremdschlüssel auf Rechnung und Auftrag (wie portal_freigaben). Der Benutzer
    des Portals hat auf die Tabelle kein Recht (app/portal/rechte.py)."""

    __tablename__ = "portal_rechnungen"
    __table_args__ = (
        CheckConstraint(portal_in("zustand", portal_werte.RECHNUNG_ZUSTAENDE), name="ck_portal_rechnung_zustand"),
        UniqueConstraint("invoice_id", name="uq_portal_rechnung_invoice"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    invoice_id: Mapped[int] = mapped_column()
    order_id: Mapped[int] = mapped_column()
    nummer: Mapped[str] = mapped_column(String(50))
    art_text: Mapped[str] = mapped_column(String(120))
    datum: Mapped[date] = mapped_column(Date)
    faellig: Mapped[date | None] = mapped_column(Date, nullable=True)
    brutto: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    zustand: Mapped[str] = mapped_column(String(20))
    offen: Mapped[Decimal] = mapped_column(Numeric(12, 2), server_default="0")  # offen (mahnfähig) bzw. beim Guthaben der Betrag des Guthabens
    ueberfaellig: Mapped[bool] = mapped_column(Boolean, server_default="0")
    bezug_nummer: Mapped[str | None] = mapped_column(String(50), nullable=True)  # die Schlussrechnung (enthalten) bzw. die stornierte Rechnung (Storno)
    stand_am: Mapped[datetime] = mapped_column(DateTime)


class PortalTermin(Base):
    """Schaufenster des Kundenportals (seit 1.11.41, Stufe P2d; Bauplan P2, B3, Entscheidung P2-8): je Auftrag eines Kunden mit Portal die Folgen von Tagen
    eines festen Einsatzes der Art Baustelle, an denen jemand eingeplant ist -- ohne Namen, Kolonne, Gerät oder Notiz; vorläufige nie."""

    __tablename__ = "portal_termine"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    order_id: Mapped[int] = mapped_column()
    von: Mapped[date] = mapped_column(Date)
    bis: Mapped[date] = mapped_column(Date)
    stand_am: Mapped[datetime] = mapped_column(DateTime)


class PortalSchaufenster(Base):
    """Seit 1.11.41 (P2d): wann der Postbote das Schaufenster eines Kunden zuletzt gerechnet hat -- das Portal zeigt „Stand: …“, auch ohne eine Zeile."""

    __tablename__ = "portal_schaufenster"

    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), primary_key=True)
    stand_am: Mapped[datetime] = mapped_column(DateTime)


class NasMeldungenErledigt(Base):
    """Seit 1.11.81 (NAS-Sicherung N-3c, NAS-7): „Meldungen des NAS ansehen“ für eine Woche erledigt -- je Woche (ihr Montag) höchstens eine Zeile, für
    alle Admins (app/nas_meldungen.py). Nur Woche und Zeitpunkt; wer, steht in der Änderungshistorie."""

    __tablename__ = "nas_meldungen_erledigt"

    id: Mapped[int] = mapped_column(primary_key=True)
    woche: Mapped[date] = mapped_column(Date, unique=True)
    erledigt_am: Mapped[datetime] = mapped_column(DateTime)  # naives UTC (utc_jetzt())


# Seit 1.10.23 (Antwort F10): ein Vorgang im Archiv ist nur lesbar -- der Archivschutz hängt sich an jeden Flush (vor das Änderungsprotokoll). Hier
# eingebunden, damit jede Sitzung ihn hat, sobald die Modelle geladen sind (App, Tests, Skripte).
from . import archivschutz  # noqa: E402,F401
