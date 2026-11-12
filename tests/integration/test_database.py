"""Migrations and the readiness check, against a real PostgreSQL 16."""

from __future__ import annotations

import asyncio

import pytest
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import text

from dawacheck.api.app import create_app
from dawacheck.core.config import Settings
from dawacheck.db import migrate
from dawacheck.db.engine import create_engine
from tests.integration.conftest import fetch_all

pytestmark = pytest.mark.integration

SEARCH_EXTENSIONS = {"pg_trgm", "unaccent"}


def _extensions(settings: Settings) -> set[str]:
    return {row[0] for row in fetch_all(settings, "SELECT extname FROM pg_extension")}


def test_upgrade_creates_the_search_extensions(db_settings: Settings) -> None:
    migrate.downgrade(db_settings, "base")
    assert not SEARCH_EXTENSIONS & _extensions(db_settings)

    migrate.upgrade(db_settings, "head")

    assert _extensions(db_settings) >= SEARCH_EXTENSIONS


def test_downgrade_removes_everything_the_upgrade_created(db_settings: Settings) -> None:
    migrate.upgrade(db_settings, "head")

    migrate.downgrade(db_settings, "base")

    assert not SEARCH_EXTENSIONS & _extensions(db_settings)
    assert fetch_all(db_settings, "SELECT version_num FROM alembic_version") == []


def test_upgrade_is_safe_to_run_twice(db_settings: Settings) -> None:
    migrate.upgrade(db_settings, "head")
    migrate.upgrade(db_settings, "head")

    head = ScriptDirectory.from_config(migrate.alembic_config(db_settings)).get_current_head()
    assert fetch_all(db_settings, "SELECT version_num FROM alembic_version") == [(head,)]


def test_the_extensions_are_usable_not_just_installed(db_settings: Settings) -> None:
    migrate.upgrade(db_settings, "head")

    ((similarity, folded),) = fetch_all(
        db_settings,
        "SELECT similarity('paracetamol', 'paracetmol'), unaccent('Crème')",
    )

    assert similarity > 0.5  # a one-letter typo still matches
    assert folded == "Creme"


def test_reset_rebuilds_the_schema(db_settings: Settings) -> None:
    migrate.reset(db_settings)

    assert _extensions(db_settings) >= SEARCH_EXTENSIONS


def test_readyz_is_ready_against_the_real_database(db_settings: Settings) -> None:
    with TestClient(create_app(db_settings)) as client:
        response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_connections_carry_a_statement_timeout_and_an_application_name(
    db_settings: Settings,
) -> None:
    async def read() -> tuple[str, str]:
        engine = create_engine(db_settings)
        try:
            async with engine.connect() as connection:
                timeout = (await connection.execute(text("SHOW statement_timeout"))).scalar_one()
                name = (await connection.execute(text("SHOW application_name"))).scalar_one()
                return str(timeout), str(name)
        finally:
            await engine.dispose()

    assert asyncio.run(read()) == ("5s", "dawacheck")


def test_the_cli_runs_migrations_down_and_up(
    db_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from dawacheck.cli.main import app

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", db_settings.database_url.get_secret_value())
    runner = CliRunner()

    down = runner.invoke(app, ["db", "downgrade", "base"])
    assert down.exit_code == 0, down.output
    assert not SEARCH_EXTENSIONS & _extensions(db_settings)

    up = runner.invoke(app, ["db", "upgrade"])
    assert up.exit_code == 0, up.output
    assert _extensions(db_settings) >= SEARCH_EXTENSIONS

    reset = runner.invoke(app, ["db", "reset", "--yes"])
    assert reset.exit_code == 0, reset.output
    assert "Database reset." in reset.output
