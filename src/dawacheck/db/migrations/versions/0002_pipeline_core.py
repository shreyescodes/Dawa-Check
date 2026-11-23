"""Phase 3 pipeline tables: provenance, formulations, SCD2 ceilings, curation and review queue.

Revision ID: 0002_pipeline_core
Revises: 0001_baseline
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_pipeline_core"
down_revision: str | None = "0001_baseline"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "source",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(length=64), nullable=False, unique=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("homepage_url", sa.Text(), nullable=False),
        sa.Column("licence_note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "raw_artifact",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("source.id"), nullable=False),
        sa.Column("series", sa.String(length=64), nullable=False),
        sa.Column("notification_ref", sa.String(length=64), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("http_etag", sa.String(length=200), nullable=True),
        sa.Column("http_last_modified", sa.String(length=100), nullable=True),
        sa.Column("http_content_type", sa.String(length=200), nullable=True),
        sa.UniqueConstraint("source_id", "sha256", name="uq_raw_artifact_source_sha256"),
        sa.CheckConstraint("size_bytes > 0", name="ck_raw_artifact_size_positive"),
    )
    op.create_index("ix_raw_artifact_source_series", "raw_artifact", ["source_id", "series"])

    op.create_table(
        "ingest_run",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("source.id"), nullable=False),
        sa.Column("raw_artifact_id", sa.Integer(), sa.ForeignKey("raw_artifact.id"), nullable=True),
        sa.Column("series", sa.String(length=64), nullable=False),
        sa.Column("notification_ref", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rows_in", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rows_out", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rows_queued", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rows_derived", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("gate_results_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('promoted', 'no_op', 'failed')",
            name="ck_ingest_run_status",
        ),
    )
    op.create_index(
        "ix_ingest_run_source_series_status",
        "ingest_run",
        ["source_id", "series", "status", "finished_at"],
    )

    op.create_table(
        "ingredient",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("inn_name", sa.String(length=255), nullable=False, unique=True),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column(
            "synonyms",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("atc_code", sa.String(length=16), nullable=True),
    )

    op.create_table(
        "formulation",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(length=512), nullable=False, unique=True),
        sa.Column("dosage_form", sa.String(length=64), nullable=False),
        sa.Column("release_type", sa.String(length=16), nullable=False),
        sa.Column("route", sa.String(length=32), nullable=False),
        sa.Column("is_scheduled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("separately_priced", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("nlem_ref", sa.String(length=64), nullable=True),
    )

    op.create_table(
        "formulation_component",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "formulation_id",
            sa.Integer(),
            sa.ForeignKey("formulation.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ingredient_id", sa.Integer(), sa.ForeignKey("ingredient.id"), nullable=False),
        sa.Column("salt_form", sa.String(length=128), nullable=True),
        sa.Column("strength_value", sa.Numeric(18, 6), nullable=False),
        sa.Column("strength_unit", sa.String(length=32), nullable=False),
        sa.Column("per_value", sa.Numeric(18, 6), nullable=True),
        sa.Column("per_unit", sa.String(length=32), nullable=True),
        sa.Column("strength_key", sa.String(length=128), nullable=False),
        sa.UniqueConstraint("formulation_id", "ingredient_id", name="uq_formulation_component"),
    )
    op.create_index(
        "ix_formulation_component_ingredient", "formulation_component", ["ingredient_id"]
    )

    op.create_table(
        "ceiling_price",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("formulation_id", sa.Integer(), sa.ForeignKey("formulation.id"), nullable=False),
        sa.Column("unit_price_ex_gst", sa.Numeric(12, 4), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("notification_ref", sa.String(length=64), nullable=False),
        sa.Column("notified_on", sa.Date(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("derived_from_note", sa.String(length=16), nullable=True),
        sa.Column(
            "raw_artifact_id", sa.Integer(), sa.ForeignKey("raw_artifact.id"), nullable=False
        ),
        sa.CheckConstraint("unit_price_ex_gst > 0", name="ck_ceiling_price_positive"),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to >= valid_from",
            name="ck_ceiling_price_dates",
        ),
        sa.UniqueConstraint(
            "formulation_id",
            "unit",
            "valid_from",
            name="uq_ceiling_price_formulation_unit_from",
        ),
    )
    op.create_index(
        "uq_ceiling_price_active",
        "ceiling_price",
        ["formulation_id", "unit"],
        unique=True,
        postgresql_where=sa.text("valid_to IS NULL"),
    )
    op.create_index(
        "ix_ceiling_price_formulation_unit", "ceiling_price", ["formulation_id", "unit"]
    )

    op.create_table(
        "gst_rate",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scope", sa.String(length=64), nullable=False, server_default="medicines"),
        sa.Column("rate", sa.Numeric(6, 4), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.CheckConstraint("rate >= 0 AND rate < 1", name="ck_gst_rate_range"),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to >= valid_from",
            name="ck_gst_rate_dates",
        ),
        sa.UniqueConstraint("scope", "valid_from", name="uq_gst_rate_scope_from"),
    )

    op.create_table(
        "salt_form_equivalence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ingredient_name", sa.String(length=255), nullable=False),
        sa.Column("salt_form_a", sa.String(length=128), nullable=False),
        sa.Column("salt_form_b", sa.String(length=128), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("reviewed_by", sa.String(length=200), nullable=False),
        sa.UniqueConstraint(
            "ingredient_name",
            "salt_form_a",
            "salt_form_b",
            name="uq_salt_form_equivalence",
        ),
    )

    op.create_table(
        "ceiling_note",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("note_code", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("ingredient_name", sa.String(length=255), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.UniqueConstraint("note_code", "ingredient_name", "source_ref", name="uq_ceiling_note"),
    )

    op.create_table(
        "match_review_queue",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("source.id"), nullable=False),
        sa.Column(
            "raw_artifact_id", sa.Integer(), sa.ForeignKey("raw_artifact.id"), nullable=False
        ),
        sa.Column("notification_ref", sa.String(length=64), nullable=False),
        sa.Column("row_ref", sa.String(length=64), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("raw_fields_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'resolved', 'ignored')",
            name="ck_review_queue_status",
        ),
        sa.UniqueConstraint("raw_artifact_id", "row_ref", name="uq_review_queue_artifact_row"),
    )
    op.create_index("ix_review_queue_status", "match_review_queue", ["status"])


def downgrade() -> None:
    op.drop_index("ix_review_queue_status", table_name="match_review_queue")
    op.drop_table("match_review_queue")
    op.drop_table("ceiling_note")
    op.drop_table("salt_form_equivalence")
    op.drop_table("gst_rate")
    op.drop_index("ix_ceiling_price_formulation_unit", table_name="ceiling_price")
    op.drop_index("uq_ceiling_price_active", table_name="ceiling_price")
    op.drop_table("ceiling_price")
    op.drop_index("ix_formulation_component_ingredient", table_name="formulation_component")
    op.drop_table("formulation_component")
    op.drop_table("formulation")
    op.drop_table("ingredient")
    op.drop_index("ix_ingest_run_source_series_status", table_name="ingest_run")
    op.drop_table("ingest_run")
    op.drop_index("ix_raw_artifact_source_series", table_name="raw_artifact")
    op.drop_table("raw_artifact")
    op.drop_table("source")
