"""Baseline: PostgreSQL extensions the search layer depends on.

pg_trgm gives typo-tolerant matching and unaccent folds accents (SPEC §7).
PostGIS is added in Phase 5, where store locations first need it.

Revision ID: 0001_baseline
Revises:
"""

from __future__ import annotations

from alembic import op

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS unaccent")
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
