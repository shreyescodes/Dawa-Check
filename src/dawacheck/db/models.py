"""SQLAlchemy 2.0 table definitions for the Phase 3 data pipeline.

ORM rows stay inside `db/` and `ingest/` / repository modules — they are never
returned directly from API endpoints (SPEC §9). All timestamps are UTC, and all
money and strength columns use exact `NUMERIC` types (`Decimal`, never float).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Source(Base):
    __tablename__ = "source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    homepage_url: Mapped[str] = mapped_column(Text, nullable=False)
    licence_note: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RawArtifact(Base):
    __tablename__ = "raw_artifact"
    __table_args__ = (
        UniqueConstraint("source_id", "sha256", name="uq_raw_artifact_source_sha256"),
        CheckConstraint("size_bytes > 0", name="ck_raw_artifact_size_positive"),
        Index("ix_raw_artifact_source_series", "source_id", "series"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("source.id"), nullable=False)
    series: Mapped[str] = mapped_column(String(64), nullable=False)
    notification_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    http_etag: Mapped[str | None] = mapped_column(String(200), nullable=True)
    http_last_modified: Mapped[str | None] = mapped_column(String(100), nullable=True)
    http_content_type: Mapped[str | None] = mapped_column(String(200), nullable=True)


class IngestRun(Base):
    __tablename__ = "ingest_run"
    __table_args__ = (
        CheckConstraint(
            "status IN ('promoted', 'no_op', 'failed')",
            name="ck_ingest_run_status",
        ),
        Index(
            "ix_ingest_run_source_series_status",
            "source_id",
            "series",
            "status",
            "finished_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("source.id"), nullable=False)
    raw_artifact_id: Mapped[int | None] = mapped_column(
        ForeignKey("raw_artifact.id"), nullable=True
    )
    series: Mapped[str] = mapped_column(String(64), nullable=False)
    notification_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    rows_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_queued: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_derived: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gate_results_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class Ingredient(Base):
    __tablename__ = "ingredient"
    __table_args__ = (
        Index(
            "ix_ingredient_inn_trgm",
            "inn_name",
            postgresql_using="gin",
            postgresql_ops={"inn_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_ingredient_display_trgm",
            "display_name",
            postgresql_using="gin",
            postgresql_ops={"display_name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    inn_name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    synonyms: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    atc_code: Mapped[str | None] = mapped_column(String(16), nullable=True)


class FormulationRow(Base):
    __tablename__ = "formulation"
    __table_args__ = (
        Index(
            "ix_formulation_search_trgm",
            "search_text",
            postgresql_using="gin",
            postgresql_ops={"search_text": "gin_trgm_ops"},
        ),
        Index(
            "ix_formulation_search_tsv",
            text("to_tsvector('simple', search_text)"),
            postgresql_using="gin",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    dosage_form: Mapped[str] = mapped_column(String(64), nullable=False)
    release_type: Mapped[str] = mapped_column(String(16), nullable=False)
    route: Mapped[str] = mapped_column(String(32), nullable=False)
    is_scheduled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    separately_priced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    nlem_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")


class FormulationComponentRow(Base):
    __tablename__ = "formulation_component"
    __table_args__ = (
        UniqueConstraint("formulation_id", "ingredient_id", name="uq_formulation_component"),
        Index("ix_formulation_component_ingredient", "ingredient_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    formulation_id: Mapped[int] = mapped_column(
        ForeignKey("formulation.id", ondelete="CASCADE"), nullable=False
    )
    ingredient_id: Mapped[int] = mapped_column(ForeignKey("ingredient.id"), nullable=False)
    salt_form: Mapped[str | None] = mapped_column(String(128), nullable=True)
    strength_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    strength_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    per_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    per_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    strength_key: Mapped[str] = mapped_column(String(128), nullable=False)


class CeilingPriceRow(Base):
    __tablename__ = "ceiling_price"
    __table_args__ = (
        CheckConstraint("unit_price_ex_gst > 0", name="ck_ceiling_price_positive"),
        CheckConstraint(
            "valid_to IS NULL OR valid_to >= valid_from",
            name="ck_ceiling_price_dates",
        ),
        UniqueConstraint(
            "formulation_id",
            "unit",
            "valid_from",
            name="uq_ceiling_price_formulation_unit_from",
        ),
        Index(
            "uq_ceiling_price_active",
            "formulation_id",
            "unit",
            unique=True,
            postgresql_where=text("valid_to IS NULL"),
        ),
        Index("ix_ceiling_price_formulation_unit", "formulation_id", "unit"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    formulation_id: Mapped[int] = mapped_column(ForeignKey("formulation.id"), nullable=False)
    unit_price_ex_gst: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    notification_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    notified_on: Mapped[date] = mapped_column(Date, nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    derived_from_note: Mapped[str | None] = mapped_column(String(16), nullable=True)
    raw_artifact_id: Mapped[int] = mapped_column(ForeignKey("raw_artifact.id"), nullable=False)


class GstRateRow(Base):
    __tablename__ = "gst_rate"
    __table_args__ = (
        CheckConstraint("rate >= 0 AND rate < 1", name="ck_gst_rate_range"),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="ck_gst_rate_dates"),
        UniqueConstraint("scope", "valid_from", name="uq_gst_rate_scope_from"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope: Mapped[str] = mapped_column(String(64), nullable=False, default="medicines")
    rate: Mapped[Decimal] = mapped_column(Numeric(6, 4), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")


class SaltFormEquivalenceRow(Base):
    __tablename__ = "salt_form_equivalence"
    __table_args__ = (
        UniqueConstraint(
            "ingredient_name",
            "salt_form_a",
            "salt_form_b",
            name="uq_salt_form_equivalence",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ingredient_name: Mapped[str] = mapped_column(String(255), nullable=False)
    salt_form_a: Mapped[str] = mapped_column(String(128), nullable=False)
    salt_form_b: Mapped[str] = mapped_column(String(128), nullable=False)
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)
    reviewed_by: Mapped[str] = mapped_column(String(200), nullable=False)


class CeilingNoteRow(Base):
    __tablename__ = "ceiling_note"
    __table_args__ = (
        UniqueConstraint("note_code", "ingredient_name", "source_ref", name="uq_ceiling_note"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    note_code: Mapped[str] = mapped_column(String(16), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    ingredient_name: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)


class MatchReviewQueueRow(Base):
    __tablename__ = "match_review_queue"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'resolved', 'ignored')",
            name="ck_review_queue_status",
        ),
        UniqueConstraint("raw_artifact_id", "row_ref", name="uq_review_queue_artifact_row"),
        Index("ix_review_queue_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("source.id"), nullable=False)
    raw_artifact_id: Mapped[int] = mapped_column(ForeignKey("raw_artifact.id"), nullable=False)
    notification_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    row_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    raw_fields_json: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProductRow(Base):
    __tablename__ = "product"
    __table_args__ = (
        CheckConstraint(
            "channel IN ('brand', 'jan_aushadhi', 'generic')",
            name="ck_product_channel",
        ),
        CheckConstraint(
            "mapping_source IN ('official_list', 'curated_csv', 'parser_inferred')",
            name="ck_product_mapping_source",
        ),
        CheckConstraint("pack_qty > 0", name="ck_product_pack_qty_positive"),
        CheckConstraint(
            "mapping_confidence >= 0 AND mapping_confidence <= 1",
            name="ck_product_mapping_confidence",
        ),
        Index("ix_product_formulation_mapping", "formulation_id", "mapping_source"),
        Index(
            "ix_product_search_trgm",
            "search_text",
            postgresql_using="gin",
            postgresql_ops={"search_text": "gin_trgm_ops"},
        ),
        Index(
            "ix_product_search_tsv",
            text("to_tsvector('simple', search_text)"),
            postgresql_using="gin",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    formulation_id: Mapped[int | None] = mapped_column(ForeignKey("formulation.id"), nullable=True)
    brand_name: Mapped[str] = mapped_column(String(255), nullable=False)
    manufacturer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    pack_qty: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    pack_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    pack_desc: Mapped[str] = mapped_column(String(200), nullable=False)
    mapping_source: Mapped[str] = mapped_column(String(32), nullable=False)
    mapping_confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)
    raw_artifact_id: Mapped[int | None] = mapped_column(
        ForeignKey("raw_artifact.id"), nullable=True
    )
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")


class PriceRow(Base):
    """Officially published MRPs only (SCD2). User-entered MRPs are never stored (SPEC §2 R3)."""

    __tablename__ = "price"
    __table_args__ = (
        CheckConstraint("mrp_pack > 0", name="ck_price_mrp_pack_positive"),
        CheckConstraint("mrp_unit > 0", name="ck_price_mrp_unit_positive"),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="ck_price_dates"),
        UniqueConstraint("product_id", "valid_from", name="uq_price_product_from"),
        Index(
            "uq_price_active",
            "product_id",
            unique=True,
            postgresql_where=text("valid_to IS NULL"),
        ),
        Index("ix_price_product", "product_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("product.id", ondelete="CASCADE"), nullable=False
    )
    mrp_pack: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    mrp_unit: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)
    raw_artifact_id: Mapped[int | None] = mapped_column(
        ForeignKey("raw_artifact.id"), nullable=True
    )


class CautionFlagRow(Base):
    __tablename__ = "caution_flag"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('nti', 'biologic', 'device', 'controlled', "
            "'antimicrobial', 'modified_release', 'other')",
            name="ck_caution_flag_kind",
        ),
        CheckConstraint(
            "(formulation_id IS NOT NULL) <> (ingredient_id IS NOT NULL)",
            name="ck_caution_flag_single_target",
        ),
        Index("ix_caution_flag_formulation", "formulation_id"),
        Index("ix_caution_flag_ingredient", "ingredient_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    formulation_id: Mapped[int | None] = mapped_column(
        ForeignKey("formulation.id", ondelete="CASCADE"), nullable=True
    )
    ingredient_id: Mapped[int | None] = mapped_column(
        ForeignKey("ingredient.id", ondelete="CASCADE"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    text_en: Mapped[str] = mapped_column(Text, nullable=False)
    text_hi: Mapped[str] = mapped_column(Text, nullable=False)
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)


class PincodeRow(Base):
    """Indian postal pincode centroid for offline geocoding fallback & pincode search."""

    __tablename__ = "pincode"
    __table_args__ = (
        CheckConstraint("pincode ~ '^[1-9][0-9]{5}$'", name="ck_pincode_format"),
        CheckConstraint("lat >= 6.5 AND lat <= 37.5", name="ck_pincode_lat_india"),
        CheckConstraint("lng >= 68.0 AND lng <= 97.5", name="ck_pincode_lng_india"),
        Index(
            "ix_pincode_search_trgm",
            "search_text",
            postgresql_using="gin",
            postgresql_ops={"search_text": "gin_trgm_ops"},
        ),
    )

    pincode: Mapped[str] = mapped_column(String(6), primary_key=True)
    lat: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    lng: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    district: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str] = mapped_column(String(128), nullable=False)
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)
    raw_artifact_id: Mapped[int | None] = mapped_column(
        ForeignKey("raw_artifact.id"), nullable=True
    )


class StoreRow(Base):
    """Jan Aushadhi Kendra directory entry with offline-geocoded coordinates (SPEC §8)."""

    __tablename__ = "store"
    __table_args__ = (
        CheckConstraint("pincode ~ '^[1-9][0-9]{5}$'", name="ck_store_pincode_format"),
        CheckConstraint(
            "(lat IS NULL AND lng IS NULL) OR "
            "(lat >= 6.5 AND lat <= 37.5 AND lng >= 68.0 AND lng <= 97.5)",
            name="ck_store_coords_india",
        ),
        CheckConstraint(
            "geocode_confidence >= 0 AND geocode_confidence <= 1",
            name="ck_store_geocode_confidence",
        ),
        CheckConstraint(
            "geocode_source IN ('source_provided', 'self_hosted_nominatim', "
            "'pincode_centroid', 'ungeocoded')",
            name="ck_store_geocode_source",
        ),
        Index("ix_store_pincode", "pincode"),
        Index("ix_store_active_pincode", "is_active", "pincode"),
        Index(
            "ix_store_search_trgm",
            "search_text",
            postgresql_using="gin",
            postgresql_ops={"search_text": "gin_trgm_ops"},
        ),
        Index(
            "ix_store_search_tsv",
            text("to_tsvector('simple', search_text)"),
            postgresql_using="gin",
        ),
        Index(
            "ix_store_earth_gist",
            text("ll_to_earth(lat::double precision, lng::double precision)"),
            postgresql_using="gist",
            postgresql_where=text("lat IS NOT NULL AND lng IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kendra_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    district: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str] = mapped_column(String(128), nullable=False)
    pincode: Mapped[str] = mapped_column(String(6), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    geocode_confidence: Mapped[Decimal] = mapped_column(
        Numeric(4, 3), nullable=False, default=Decimal("0.000")
    )
    geocode_source: Mapped[str] = mapped_column(String(32), nullable=False, default="ungeocoded")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)
    raw_artifact_id: Mapped[int | None] = mapped_column(
        ForeignKey("raw_artifact.id"), nullable=True
    )
