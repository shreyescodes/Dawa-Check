"""Logs are machine-readable, in UTC, and carry request context."""

from __future__ import annotations

from datetime import UTC, datetime

import structlog

from dawacheck.core.config import Settings
from dawacheck.core.logging import configure_logging, get_logger
from tests.conftest import LogCapture


def test_each_line_is_a_json_object_with_a_utc_timestamp(logs: LogCapture) -> None:
    get_logger("test").info("something_happened", items=3)

    (record,) = logs.records
    assert record["event"] == "something_happened"
    assert record["level"] == "info"
    assert record["items"] == 3
    stamp = datetime.fromisoformat(record["timestamp"])
    assert stamp.utcoffset() is not None
    assert stamp.astimezone(UTC).utcoffset() == stamp.utcoffset()


def test_bound_context_appears_on_every_line(logs: LogCapture) -> None:
    structlog.contextvars.bind_contextvars(request_id="abc123")
    get_logger("test").info("first")
    get_logger("other").warning("second")

    assert [r["request_id"] for r in logs.records] == ["abc123", "abc123"]


def test_log_level_filters_lower_severity(settings: Settings) -> None:
    capture = LogCapture()
    configure_logging(settings.model_copy(update={"log_level": "WARNING"}), stream=capture.stream)
    try:
        log = get_logger("test")
        log.info("too_quiet")
        log.warning("loud_enough")
        assert [r["event"] for r in capture.records] == ["loud_enough"]
    finally:
        structlog.reset_defaults()


def test_tracebacks_never_include_local_variables(logs: LogCapture) -> None:
    """A local variable may hold extracted prescription text or image bytes (CLAUDE.md rule 5)."""

    def handle() -> None:
        extracted_text = "private-prescription-text-xyz"
        raise RuntimeError(f"failed after reading {len(extracted_text)} characters")

    try:
        handle()
    except RuntimeError:
        get_logger("test").exception("operation_failed")

    assert "private-prescription-text-xyz" not in logs.text
    assert "RuntimeError" in logs.text


def test_the_web_server_access_log_is_switched_off(logs: LogCapture) -> None:
    """uvicorn's access log records client addresses and full URLs, so it must stay silent."""
    import logging

    access = logging.getLogger("uvicorn.access")
    access.info('203.0.113.9:51234 - "GET /v1/search?q=private-query HTTP/1.1" 200')

    assert access.disabled is True
    assert "203.0.113.9" not in logs.text
    assert "private-query" not in logs.text


def test_library_info_logs_are_dropped(logs: LogCapture) -> None:
    """HTTP clients log full URLs at INFO. A dependency must not write those into our logs."""
    import logging

    logging.getLogger("httpx2").info("HTTP Request: GET https://example.test/v1/x?q=private-query")
    logging.getLogger("sqlalchemy.engine").info("SELECT name FROM product WHERE name = 'private'")

    assert logs.text == ""


def test_startup_and_migration_messages_are_kept(logs: LogCapture) -> None:
    import logging

    logging.getLogger("uvicorn.error").info("Application startup complete.")
    logging.getLogger("alembic.runtime.migration").info("Running upgrade  -> 0001_baseline")

    assert [r["event"] for r in logs.records] == [
        "Application startup complete.",
        "Running upgrade  -> 0001_baseline",
    ]


def test_library_logs_are_rendered_in_the_same_json_format(logs: LogCapture) -> None:
    import logging

    logging.getLogger("some.library").warning("pool exhausted")

    (record,) = logs.records
    assert record["event"] == "pool exhausted"
    assert record["level"] == "warning"
    assert "timestamp" in record


def test_exceptions_are_logged_as_structured_data(logs: LogCapture) -> None:
    try:
        raise ValueError("bad thing")
    except ValueError:
        get_logger("test").exception("operation_failed")

    (record,) = logs.records
    assert record["event"] == "operation_failed"
    assert record["level"] == "error"
    assert "ValueError" in str(record["exception"])
