"""Settings come from the environment (12-factor) and fail loudly when unsafe."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from dawacheck.core.config import Environment, Settings

PROD_URL = "postgresql://app:s3cr3t-pass@db.example.internal:5432/dawacheck"
PROD_SALT = "a-deployed-salt-that-is-at-least-32-characters"
TURNSTILE_PLACEHOLDER = "0x-turnstile-test-secret"


def test_defaults_are_safe_for_local_development() -> None:
    s = Settings(_env_file=None)
    assert s.app_env is Environment.LOCAL
    assert s.log_level == "INFO"
    assert s.log_format == "json"
    assert s.async_database_url.startswith("postgresql+asyncpg://")
    assert "localhost" in s.async_database_url


def test_environment_variables_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", PROD_URL)
    monkeypatch.setenv("RATE_LIMIT_SALT", PROD_SALT)
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", TURNSTILE_PLACEHOLDER)
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    s = Settings(_env_file=None)
    assert s.app_env is Environment.PRODUCTION
    assert s.log_level == "WARNING"
    assert "db.example.internal" in s.async_database_url


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PRODUCTION])
def test_deployed_environments_refuse_the_built_in_database_url(env: Environment) -> None:
    """Falling back to the localhost default in production would hide a misconfiguration."""
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        Settings(_env_file=None, app_env=env)


def test_production_starts_with_an_explicit_database_url() -> None:
    s = Settings(
        _env_file=None,
        app_env=Environment.PRODUCTION,
        database_url=PROD_URL,
        rate_limit_salt=PROD_SALT,
        turnstile_secret_key=TURNSTILE_PLACEHOLDER,
    )
    assert s.app_env is Environment.PRODUCTION


@pytest.mark.parametrize(
    "given",
    [
        "postgres://u:p@h:5432/d",
        "postgresql://u:p@h:5432/d",
        "postgresql+asyncpg://u:p@h:5432/d",
    ],
)
def test_database_url_is_normalised_to_the_async_driver(given: str) -> None:
    """Hosting providers hand out postgres:// URLs; the app always needs the asyncpg driver."""
    s = Settings(_env_file=None, database_url=given)
    assert s.async_database_url == "postgresql+asyncpg://u:p@h:5432/d"


@pytest.mark.parametrize("bad", ["mysql://u:p@h/d", "sqlite:///x.db", "not a url"])
def test_non_postgres_database_urls_are_rejected(bad: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=bad)


def test_the_database_password_never_appears_in_repr_or_str() -> None:
    s = Settings(
        _env_file=None,
        app_env=Environment.PRODUCTION,
        database_url=PROD_URL,
        rate_limit_salt=PROD_SALT,
        turnstile_secret_key=TURNSTILE_PLACEHOLDER,
    )
    assert "s3cr3t-pass" not in repr(s)
    assert "s3cr3t-pass" not in str(s)
    assert "s3cr3t-pass" not in s.model_dump_json()


def test_unknown_log_level_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, log_level="LOUD")


def test_api_docs_are_only_served_locally() -> None:
    assert Settings(_env_file=None, app_env=Environment.LOCAL).docs_enabled is True
    prod = Settings(
        _env_file=None,
        app_env=Environment.PRODUCTION,
        database_url=PROD_URL,
        rate_limit_salt=PROD_SALT,
        turnstile_secret_key=TURNSTILE_PLACEHOLDER,
    )
    assert prod.docs_enabled is False


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PRODUCTION])
def test_deployed_environments_refuse_the_public_development_salt(env: Environment) -> None:
    """Client IPs are hashed with this salt; a salt published in the repo makes them reversible."""
    with pytest.raises(ValidationError, match="RATE_LIMIT_SALT"):
        Settings(_env_file=None, app_env=env, database_url=PROD_URL)


def test_deployed_environments_refuse_a_short_salt() -> None:
    with pytest.raises(ValidationError, match="at least 32"):
        Settings(
            _env_file=None,
            app_env=Environment.PRODUCTION,
            database_url=PROD_URL,
            rate_limit_salt="too-short",
        )


def test_local_development_keeps_the_built_in_salt() -> None:
    assert Settings(_env_file=None).rate_limit_salt.get_secret_value()


def test_the_salt_never_appears_in_repr() -> None:
    s = Settings(
        _env_file=None,
        app_env=Environment.PRODUCTION,
        database_url=PROD_URL,
        rate_limit_salt=PROD_SALT,
        turnstile_secret_key=TURNSTILE_PLACEHOLDER,
    )
    assert PROD_SALT not in repr(s)
    assert PROD_SALT not in s.model_dump_json()


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PRODUCTION])
def test_deployed_ocr_refuses_to_start_without_turnstile(env: Environment) -> None:
    """Otherwise the paid OCR endpoint would silently accept every request."""
    with pytest.raises(ValidationError, match="TURNSTILE_SECRET_KEY"):
        Settings(_env_file=None, app_env=env, database_url=PROD_URL, rate_limit_salt=PROD_SALT)


def test_deployed_without_ocr_needs_no_turnstile() -> None:
    s = Settings(
        _env_file=None,
        app_env=Environment.PRODUCTION,
        database_url=PROD_URL,
        rate_limit_salt=PROD_SALT,
        ocr_enabled=False,
    )
    assert s.ocr_enabled is False


def test_local_development_runs_without_turnstile() -> None:
    assert Settings(_env_file=None).turnstile_secret_key is None
