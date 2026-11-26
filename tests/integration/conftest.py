"""Fixtures for tests that need a real PostgreSQL. Run with `make test-int`.

These tests are never skipped: if the database is not reachable they fail, so a
green run always means the database path was exercised.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Sequence
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from dawacheck.core.config import Environment, Settings
from dawacheck.db import migrate

DEFAULT_TEST_DATABASE_URL = "postgresql://dawacheck:dawacheck@localhost:55432/dawacheck_test"


@pytest.fixture
def db_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env=Environment.TEST,
        database_url=os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL),
    )


@pytest.fixture(autouse=True)
def _schema_at_head(db_settings: Settings) -> None:
    """Start every test from the latest migration, whatever the previous test left behind.

    CI starts from an empty database; a developer's database persists between runs.
    Without this, a test's outcome depended on which tests ran before it, and a
    migration test passed locally while failing on every fresh CI database.
    """
    migrate.upgrade(db_settings, "head")


def fetch_all(settings: Settings, sql: str) -> Sequence[Any]:
    """Run one query on a fresh connection and return every row."""

    async def run() -> Sequence[Any]:
        engine = create_async_engine(settings.async_database_url)
        try:
            async with engine.connect() as connection:
                return (await connection.execute(text(sql))).all()
        finally:
            await engine.dispose()

    return asyncio.run(run())
