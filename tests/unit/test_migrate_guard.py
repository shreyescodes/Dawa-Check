"""Destructive database commands are refused outside local and test, before any connection."""

from __future__ import annotations

import pytest

from dawacheck.core.config import Environment, Settings
from dawacheck.db import migrate

# Port 1: if the guard failed, the test would error on a connection attempt instead of passing.
UNREACHABLE = "postgresql://u:p@127.0.0.1:1/none"
TURNSTILE_PLACEHOLDER = "not-a-real-turnstile-key"


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PRODUCTION])
def test_reset_is_refused_in_deployed_environments(env: Environment) -> None:
    settings = Settings(
        _env_file=None,
        app_env=env,
        database_url=UNREACHABLE,
        rate_limit_salt="x" * 32,
        turnstile_secret_key=TURNSTILE_PLACEHOLDER,
    )

    with pytest.raises(PermissionError, match="refusing to reset"):
        migrate.reset(settings)


def test_the_database_url_is_not_stored_where_alembic_could_print_it() -> None:
    settings = Settings(_env_file=None, database_url="postgresql://u:s3cr3t-pass@h:5432/d")

    config = migrate.alembic_config(settings)

    assert config.get_main_option("sqlalchemy.url") is None
    assert "s3cr3t-pass" not in str(config.get_section(config.config_ini_section) or {})
