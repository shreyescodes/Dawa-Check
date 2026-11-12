"""The server entry point builds a working app from environment settings alone."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
import structlog
from fastapi.testclient import TestClient

from dawacheck.api.asgi import build


@pytest.fixture
def _restore_logging() -> Iterator[None]:
    yield
    structlog.contextvars.clear_contextvars()
    structlog.reset_defaults()


@pytest.mark.usefixtures("_restore_logging")
def test_build_reads_settings_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir("/")  # no stray .env file can be picked up
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LOG_FORMAT", "json")

    app = build()
    response = TestClient(app).get("/healthz")

    assert response.status_code == 200
    assert app.title == "DawaCheck API"
    assert app.docs_url is None  # interactive docs are local-only
    assert '"event": "http_request"' in capsys.readouterr().out
