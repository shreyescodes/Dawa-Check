"""Phase 5 tables & spatial indexes: pincode, store, cube + earthdistance GiST (ADR-013).

Revision ID: 0004_stores_and_pincodes
Revises: 0003_products_and_search
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0004_stores_and_pincodes"
down_revision: str | None = "0003_products_and_search"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS cube")
    op.execute("CREATE EXTENSION IF NOT EXISTS earthdistance")

    op.create_table(
        "pincode",
        sa.Column("pincode", sa.String(length=6), primary_key=True),
        sa.Column("lat", sa.Numeric(9, 6), nullable=False),
        sa.Column("lng", sa.Numeric(9, 6), nullable=False),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column("district", sa.String(length=128), nullable=False),
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("search_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("raw_artifact_id", sa.Integer(), sa.ForeignKey("raw_artifact.id"), nullable=True),
        sa.CheckConstraint("pincode ~ '^[1-9][0-9]{5}$'", name="ck_pincode_format"),
        sa.CheckConstraint("lat >= 6.5 AND lat <= 37.5", name="ck_pincode_lat_india"),
        sa.CheckConstraint("lng >= 68.0 AND lng <= 97.5", name="ck_pincode_lng_india"),
    )
    op.execute(
        "CREATE INDEX ix_pincode_search_trgm ON pincode USING gin (search_text gin_trgm_ops)"
    )

    op.create_table(
        "store",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kendra_code", sa.String(length=64), unique=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column("district", sa.String(length=128), nullable=False),
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("pincode", sa.String(length=6), nullable=False),
        sa.Column("phone", sa.String(length=64), nullable=True),
        sa.Column("lat", sa.Numeric(9, 6), nullable=True),
        sa.Column("lng", sa.Numeric(9, 6), nullable=True),
        sa.Column(
            "geocode_confidence",
            sa.Numeric(4, 3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "geocode_source",
            sa.String(length=32),
            nullable=False,
            server_default="ungeocoded",
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("search_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("raw_artifact_id", sa.Integer(), sa.ForeignKey("raw_artifact.id"), nullable=True),
        sa.CheckConstraint("pincode ~ '^[1-9][0-9]{5}$'", name="ck_store_pincode_format"),
        sa.CheckConstraint(
            "(lat IS NULL AND lng IS NULL) OR "
            "(lat >= 6.5 AND lat <= 37.5 AND lng >= 68.0 AND lng <= 97.5)",
            name="ck_store_coords_india",
        ),
        sa.CheckConstraint(
            "geocode_confidence >= 0 AND geocode_confidence <= 1",
            name="ck_store_geocode_confidence",
        ),
        sa.CheckConstraint(
            "geocode_source IN ('source_provided', 'self_hosted_nominatim', "
            "'pincode_centroid', 'ungeocoded')",
            name="ck_store_geocode_source",
        ),
    )
    op.create_index("ix_store_pincode", "store", ["pincode"])
    op.create_index("ix_store_active_pincode", "store", ["is_active", "pincode"])
    op.execute("CREATE INDEX ix_store_search_trgm ON store USING gin (search_text gin_trgm_ops)")
    op.execute(
        "CREATE INDEX ix_store_search_tsv ON store USING gin (to_tsvector('simple', search_text))"
    )
    op.execute(
        "CREATE INDEX ix_store_earth_gist ON store "
        "USING gist (ll_to_earth(lat::double precision, lng::double precision)) "
        "WHERE lat IS NOT NULL AND lng IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_index("ix_store_earth_gist", table_name="store")
    op.drop_index("ix_store_search_tsv", table_name="store")
    op.drop_index("ix_store_search_trgm", table_name="store")
    op.drop_index("ix_store_active_pincode", table_name="store")
    op.drop_index("ix_store_pincode", table_name="store")
    op.drop_table("store")
    op.drop_index("ix_pincode_search_trgm", table_name="pincode")
    op.drop_table("pincode")
    op.execute("DROP EXTENSION IF EXISTS earthdistance")
    op.execute("DROP EXTENSION IF EXISTS cube")
