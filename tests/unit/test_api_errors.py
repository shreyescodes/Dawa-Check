"""All errors are RFC 9457 problem+json and never leak internals or user input."""

from __future__ import annotations

from dawacheck.core.config import Settings
from tests.conftest import LogCapture
from tests.unit.api_support import make_client

PROBLEM_JSON = "application/problem+json"


def test_unknown_path_is_a_404_problem(settings: Settings, logs: LogCapture) -> None:
    response = make_client(settings).get("/no-such-thing")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith(PROBLEM_JSON)
    body = response.json()
    assert body["type"] == "about:blank"
    assert body["title"] == "Not Found"
    assert body["status"] == 404
    assert body["request_id"] == response.headers["x-request-id"]


def test_wrong_method_is_a_405_problem(settings: Settings, logs: LogCapture) -> None:
    response = make_client(settings).post("/healthz")

    assert response.status_code == 405
    assert response.headers["content-type"].startswith(PROBLEM_JSON)
    assert response.json()["title"] == "Method Not Allowed"


def test_invalid_input_is_a_422_problem_that_does_not_echo_the_input(
    settings: Settings, logs: LogCapture
) -> None:
    client = make_client(settings, with_probe_routes=True)
    response = client.get("/_probe/items/private-typed-text")

    assert response.status_code == 422
    assert response.headers["content-type"].startswith(PROBLEM_JSON)
    body = response.json()
    assert body["title"] == "Unprocessable Content"
    assert body["errors"] == [
        {"loc": ["path", "item_id"], "msg": body["errors"][0]["msg"], "type": "int_parsing"}
    ]
    # What the user typed may be a medicine name or extracted prescription text.
    assert "private-typed-text" not in response.text
    assert "private-typed-text" not in logs.text


def test_unexpected_error_is_a_generic_500_problem(settings: Settings, logs: LogCapture) -> None:
    client = make_client(settings, with_probe_routes=True)
    response = client.get("/_probe/boom")

    assert response.status_code == 500
    assert response.headers["content-type"].startswith(PROBLEM_JSON)
    body = response.json()
    assert body["title"] == "Internal Server Error"
    assert body["status"] == 500
    assert body["request_id"] == response.headers["x-request-id"]
    assert "secret-internal-detail" not in response.text
    assert "Traceback" not in response.text


def test_unexpected_error_is_logged_for_operators_with_the_request_id(
    settings: Settings, logs: LogCapture
) -> None:
    client = make_client(settings, with_probe_routes=True)
    response = client.get("/_probe/boom")

    (record,) = logs.events("unhandled_exception")
    assert record["level"] == "error"
    assert record["request_id"] == response.headers["x-request-id"]
    assert "RuntimeError" in str(record["exception"])
    (request_record,) = logs.events("http_request")
    assert request_record["status"] == 500


def test_openapi_document_is_served_under_the_versioned_api(
    settings: Settings, logs: LogCapture
) -> None:
    response = make_client(settings).get("/openapi.json")

    assert response.status_code == 200
    document = response.json()
    assert document["info"]["title"] == "DawaCheck API"
    assert {"/healthz", "/readyz"} <= document["paths"].keys()
