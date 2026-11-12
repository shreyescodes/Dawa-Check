"""Every request gets an ID, and the request log never contains private data (CLAUDE.md rule 5)."""

from __future__ import annotations

import re

import pytest

from dawacheck.core.config import Settings
from tests.conftest import LogCapture
from tests.unit.api_support import make_client

HEX32 = re.compile(r"^[0-9a-f]{32}$")


def test_a_request_id_is_generated_when_none_is_sent(settings: Settings, logs: LogCapture) -> None:
    response = make_client(settings).get("/healthz")
    assert HEX32.match(response.headers["x-request-id"])


def test_a_well_formed_incoming_request_id_is_kept(settings: Settings, logs: LogCapture) -> None:
    response = make_client(settings).get("/healthz", headers={"X-Request-ID": "trace-ABC_12345"})
    assert response.headers["x-request-id"] == "trace-ABC_12345"


@pytest.mark.parametrize(
    "hostile",
    [
        "short",  # too short to be useful
        "x" * 200,  # unbounded length
        "abc def ghi jkl",  # spaces
        'abc"}{"injected":"1',  # tries to break out of the JSON log line
        "../../etc/passwd",
    ],
)
def test_a_malformed_incoming_request_id_is_replaced(
    settings: Settings, logs: LogCapture, hostile: str
) -> None:
    response = make_client(settings).get("/healthz", headers={"X-Request-ID": hostile})

    assert HEX32.match(response.headers["x-request-id"])
    assert hostile not in logs.text


def test_each_request_is_logged_once_with_its_id(settings: Settings, logs: LogCapture) -> None:
    response = make_client(settings).get("/healthz")

    (record,) = logs.events("http_request")
    assert record["request_id"] == response.headers["x-request-id"]
    assert record["method"] == "GET"
    assert record["route"] == "/healthz"
    assert record["status"] == 200
    assert isinstance(record["duration_ms"], int | float)
    assert record["duration_ms"] >= 0


def test_the_request_log_omits_query_strings_and_client_addresses(
    settings: Settings, logs: LogCapture
) -> None:
    make_client(settings).get("/healthz?q=crocin-secret-query")

    assert "crocin-secret-query" not in logs.text
    assert "testclient" not in logs.text  # the test client's stand-in for a client address
    (record,) = logs.events("http_request")
    assert not {"client", "client_ip", "ip", "query", "path", "url"} & record.keys()


def test_unmatched_paths_are_logged_without_the_path(settings: Settings, logs: LogCapture) -> None:
    """A mistyped URL can contain anything, including a medicine name or a report token."""
    make_client(settings).get("/r/private-report-token-123")

    assert "private-report-token-123" not in logs.text
    (record,) = logs.events("http_request")
    assert record["route"] == "unmatched"
    assert record["status"] == 404


def test_parameterised_routes_are_logged_as_templates(settings: Settings, logs: LogCapture) -> None:
    make_client(settings, with_probe_routes=True).get("/_probe/items/987654")

    (record,) = logs.events("http_request")
    assert record["route"] == "/_probe/items/{item_id}"
    assert "987654" not in logs.text


def test_request_context_does_not_leak_between_requests(
    settings: Settings, logs: LogCapture
) -> None:
    client = make_client(settings)
    first = client.get("/healthz").headers["x-request-id"]
    second = client.get("/healthz").headers["x-request-id"]

    assert first != second
    assert [r["request_id"] for r in logs.events("http_request")] == [first, second]
