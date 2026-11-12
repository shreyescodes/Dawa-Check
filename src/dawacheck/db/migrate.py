"""Run Alembic migrations from code, so the CLI, tests and containers share one path."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config

from dawacheck.core.config import Settings

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def alembic_config(settings: Settings) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    # Passed as an attribute, not an ini option, so the password is never
    # written into a config value that Alembic might print.
    config.attributes["database_url"] = settings.async_database_url
    return config


def upgrade(settings: Settings, revision: str = "head") -> None:
    command.upgrade(alembic_config(settings), revision)


def downgrade(settings: Settings, revision: str) -> None:
    command.downgrade(alembic_config(settings), revision)


def reset(settings: Settings) -> None:
    """Take the schema down to nothing and build it again. Local and test only."""
    if not settings.allows_destructive_commands:
        raise PermissionError(
            f"refusing to reset the database when APP_ENV is {settings.app_env.value}"
        )
    downgrade(settings, "base")
    upgrade(settings, "head")
