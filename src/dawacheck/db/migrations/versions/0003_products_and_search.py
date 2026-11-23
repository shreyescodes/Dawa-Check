"""Phase 4 tables & search indexes: product, price (SCD2), caution_flag, pg_trgm + tsvector GIN.

Revision ID: 0003_products_and_search
Revises: 0002_pipeline_core
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0003_products_and_search"
down_revision: str | None = "0002_pipeline_core"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # 1. Searchable normalized text on formulation + backfill existing rows.
    op.add_column(
        "formulation",
        sa.Column("search_text", sa.Text(), nullable=False, server_default=""),
    )
    op.execute(
        """
        UPDATE formulation f
        SET search_text = trim(
            regexp_replace(
                regexp_replace(
                    regexp_replace(
                        lower(
                            coalesce(
                                (
                                    SELECT string_agg(
                                        i.inn_name || ' ' || i.display_name || ' ' ||
                                        coalesce(fc.salt_form, ''),
                                        ' '
                                        ORDER BY i.inn_name
                                    ) || ' ' || string_agg(
                                        fc.strength_key,
                                        ' '
                                        ORDER BY i.inn_name
                                    )
                                    FROM formulation_component fc
                                    JOIN ingredient i ON i.id = fc.ingredient_id
                                    WHERE fc.formulation_id = f.id
                                ),
                                ''
                            )
                            || ' ' || CASE f.dosage_form
                                WHEN 'metered_dose_inhaler'
                                    THEN 'metered dose inhaler mdi inhaler'
                                WHEN 'dry_powder_inhaler'
                                    THEN 'dry powder inhaler dpi inhaler'
                                WHEN 'orally_disintegrating_tablet'
                                    THEN 'orally disintegrating tablet odt'
                                WHEN 'inhalation_solution'
                                    THEN 'inhalation solution respirator nebulizer respules'
                                ELSE replace(f.dosage_form, '_', ' ')
                            END
                            || ' ' || CASE
                                WHEN f.release_type = 'ir' THEN ''
                                ELSE f.release_type
                            END
                            || ' ' || f.route
                        ),
                        '([a-z])([0-9])',
                        '\\1 \\2',
                        'g'
                    ),
                    '([0-9])([a-z])',
                    '\\1 \\2',
                    'g'
                ),
                '[^a-z0-9.]+',
                ' ',
                'g'
            )
        )
        """
    )

    op.execute(
        "CREATE INDEX ix_ingredient_inn_trgm ON ingredient USING gin (inn_name gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_ingredient_display_trgm ON ingredient "
        "USING gin (display_name gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_formulation_search_trgm ON formulation "
        "USING gin (search_text gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_formulation_search_tsv ON formulation "
        "USING gin (to_tsvector('simple', search_text))"
    )

    # 2. Product table (trusted mappings only drive Tier A/B).
    op.create_table(
        "product",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("formulation_id", sa.Integer(), sa.ForeignKey("formulation.id"), nullable=True),
        sa.Column("brand_name", sa.String(length=255), nullable=False),
        sa.Column("manufacturer", sa.String(length=255), nullable=True),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("pack_qty", sa.Numeric(12, 4), nullable=False),
        sa.Column("pack_unit", sa.String(length=32), nullable=False),
        sa.Column("pack_desc", sa.String(length=200), nullable=False),
        sa.Column("mapping_source", sa.String(length=32), nullable=False),
        sa.Column("mapping_confidence", sa.Numeric(4, 3), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("raw_artifact_id", sa.Integer(), sa.ForeignKey("raw_artifact.id"), nullable=True),
        sa.Column("search_text", sa.Text(), nullable=False, server_default=""),
        sa.CheckConstraint(
            "channel IN ('brand', 'jan_aushadhi', 'generic')",
            name="ck_product_channel",
        ),
        sa.CheckConstraint(
            "mapping_source IN ('official_list', 'curated_csv', 'parser_inferred')",
            name="ck_product_mapping_source",
        ),
        sa.CheckConstraint("pack_qty > 0", name="ck_product_pack_qty_positive"),
        sa.CheckConstraint(
            "mapping_confidence >= 0 AND mapping_confidence <= 1",
            name="ck_product_mapping_confidence",
        ),
    )
    op.create_index(
        "ix_product_formulation_mapping", "product", ["formulation_id", "mapping_source"]
    )
    op.execute(
        "CREATE INDEX ix_product_search_trgm ON product USING gin (search_text gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_product_search_tsv ON product "
        "USING gin (to_tsvector('simple', search_text))"
    )

    # 3. Official SCD2 price table (never stores user-entered MRPs).
    op.create_table(
        "price",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("product.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("mrp_pack", sa.Numeric(12, 4), nullable=False),
        sa.Column("mrp_unit", sa.Numeric(12, 4), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("raw_artifact_id", sa.Integer(), sa.ForeignKey("raw_artifact.id"), nullable=True),
        sa.CheckConstraint("mrp_pack > 0", name="ck_price_mrp_pack_positive"),
        sa.CheckConstraint("mrp_unit > 0", name="ck_price_mrp_unit_positive"),
        sa.CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="ck_price_dates"),
        sa.UniqueConstraint("product_id", "valid_from", name="uq_price_product_from"),
    )
    op.create_index(
        "uq_price_active",
        "price",
        ["product_id"],
        unique=True,
        postgresql_where=sa.text("valid_to IS NULL"),
    )
    op.create_index("ix_price_product", "price", ["product_id"])

    # 4. Curated caution flags.
    op.create_table(
        "caution_flag",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "formulation_id",
            sa.Integer(),
            sa.ForeignKey("formulation.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "ingredient_id",
            sa.Integer(),
            sa.ForeignKey("ingredient.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("text_en", sa.Text(), nullable=False),
        sa.Column("text_hi", sa.Text(), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('nti', 'biologic', 'device', 'controlled', "
            "'antimicrobial', 'modified_release', 'other')",
            name="ck_caution_flag_kind",
        ),
        sa.CheckConstraint(
            "(formulation_id IS NOT NULL) <> (ingredient_id IS NOT NULL)",
            name="ck_caution_flag_single_target",
        ),
    )
    op.create_index("ix_caution_flag_formulation", "caution_flag", ["formulation_id"])
    op.create_index("ix_caution_flag_ingredient", "caution_flag", ["ingredient_id"])


def downgrade() -> None:
    op.drop_index("ix_caution_flag_ingredient", table_name="caution_flag")
    op.drop_index("ix_caution_flag_formulation", table_name="caution_flag")
    op.drop_table("caution_flag")
    op.drop_index("ix_price_product", table_name="price")
    op.drop_index("uq_price_active", table_name="price")
    op.drop_table("price")
    op.drop_index("ix_product_search_tsv", table_name="product")
    op.drop_index("ix_product_search_trgm", table_name="product")
    op.drop_index("ix_product_formulation_mapping", table_name="product")
    op.drop_table("product")
    op.drop_index("ix_formulation_search_tsv", table_name="formulation")
    op.drop_index("ix_formulation_search_trgm", table_name="formulation")
    op.drop_index("ix_ingredient_display_trgm", table_name="ingredient")
    op.drop_index("ix_ingredient_inn_trgm", table_name="ingredient")
    op.drop_column("formulation", "search_text")
