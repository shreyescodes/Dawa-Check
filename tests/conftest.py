"""Shared fixtures. Unit tests never touch a real database or the developer's environment."""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
import structlog

from dawacheck.core.config import Environment, Settings
from dawacheck.core.logging import configure_logging

_ENV_VARS = (
    "APP_ENV",
    "DATABASE_URL",
    "LOG_LEVEL",
    "LOG_FORMAT",
    "READINESS_TIMEOUT_SECONDS",
    "RATE_LIMIT_SALT",
    "OCR_ENABLED",
    "TURNSTILE_SECRET_KEY",
    "TURNSTILE_ALLOWED_HOSTNAMES",
    "ANTHROPIC_API_KEY",
    "OCR_DAILY_BUDGET_USD",
)


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A DATABASE_URL exported in the developer's shell must not change test behaviour."""
    for name in _ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    yield
    structlog.contextvars.clear_contextvars()
    structlog.reset_defaults()
    root = logging.getLogger()
    for handler in [h for h in root.handlers if h.get_name() == "dawacheck"]:
        root.removeHandler(handler)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, app_env=Environment.TEST)


class LogCapture:
    """Collects exactly what production would write: one JSON object per line."""

    def __init__(self) -> None:
        self.stream = io.StringIO()

    @property
    def text(self) -> str:
        return self.stream.getvalue()

    @property
    def records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.text.splitlines() if line.strip()]

    def events(self, name: str) -> list[dict[str, Any]]:
        return [r for r in self.records if r.get("event") == name]


@pytest.fixture
def logs(settings: Settings) -> Iterator[LogCapture]:
    capture = LogCapture()
    configure_logging(settings, stream=capture.stream)
    yield capture
    structlog.contextvars.clear_contextvars()
    structlog.reset_defaults()
