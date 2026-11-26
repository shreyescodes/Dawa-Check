"""Application settings, read from the environment (12-factor).

Nothing here is a secret: real values live in the platform's secret store or a
local, untracked `.env` file. `.env.example` documents every variable.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Matches docker-compose.yml. A development-only credential for a database that
# listens on localhost; deployed environments must supply their own (see below).
LOCAL_DATABASE_URL = "postgresql+asyncpg://dawacheck:dawacheck@localhost:55432/dawacheck"

_ASYNC_SCHEME = "postgresql+asyncpg://"
_ACCEPTED_SCHEMES = (_ASYNC_SCHEME, "postgresql://", "postgres://")


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


_DEPLOYED = frozenset({Environment.STAGING, Environment.PRODUCTION})
# Public in this repository, so only fit for local development and tests.
LOCAL_RATE_LIMIT_SALT = "local-dev-rate-limit-salt"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    app_env: Environment = Environment.LOCAL
    database_url: SecretStr = SecretStr(LOCAL_DATABASE_URL)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"
    readiness_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    rate_limit_requests: int = Field(default=120, gt=0, le=10_000)
    rate_limit_window_seconds: int = Field(default=60, gt=0, le=3600)
    rate_limit_salt: SecretStr = SecretStr(LOCAL_RATE_LIMIT_SALT)

    @field_validator("database_url")
    @classmethod
    def _must_be_postgres(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(_ACCEPTED_SCHEMES):
            # The value is deliberately not echoed: it contains a password.
            raise ValueError("DATABASE_URL must be a PostgreSQL URL (postgresql://...)")
        return value

    @model_validator(mode="after")
    def _deployed_environments_need_an_explicit_database(self) -> Self:
        if self.app_env in _DEPLOYED and "database_url" not in self.model_fields_set:
            raise ValueError(
                f"DATABASE_URL must be set explicitly when APP_ENV is {self.app_env.value}; "
                "refusing to fall back to the local development database"
            )
        return self

    @model_validator(mode="after")
    def _deployed_environments_need_a_secret_salt(self) -> Self:
        """Client IPs are hashed with this salt. With a public salt the hashes are reversible,
        because there are few enough IPv4 addresses to try them all."""
        if self.app_env in _DEPLOYED and (
            self.rate_limit_salt.get_secret_value() == LOCAL_RATE_LIMIT_SALT
            or len(self.rate_limit_salt.get_secret_value()) < 32
        ):
            raise ValueError(
                f"RATE_LIMIT_SALT must be set to a secret of at least 32 characters when "
                f"APP_ENV is {self.app_env.value}"
            )
        return self

    @property
    def async_database_url(self) -> str:
        """The database URL with the asyncpg driver, whatever scheme the host supplied."""
        raw = self.database_url.get_secret_value()
        for scheme in _ACCEPTED_SCHEMES:
            if raw.startswith(scheme):
                return _ASYNC_SCHEME + raw[len(scheme) :]
        raise AssertionError("unreachable: database_url is validated on construction")

    @property
    def docs_enabled(self) -> bool:
        """Interactive API docs are a development aid, not a public page."""
        return self.app_env is Environment.LOCAL

    @property
    def allows_destructive_commands(self) -> bool:
        return self.app_env in {Environment.LOCAL, Environment.TEST}
