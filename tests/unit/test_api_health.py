"""Liveness says the process is up; readiness says its dependencies are too."""

from __future__ import annotations

from fastapi.testclient import TestClient

from dawacheck.api.app import create_app
from dawacheck.core.config import Environment, Settings
from tests.conftest import LogCapture
from tests.unit.api_support import FailingCheck, ReadyCheck, SlowCheck, make_client

PROBLEM_JSON = "application/problem+json"


def test_healthz_is_ok_without_touching_any_dependency(
    settings: Settings, logs: LogCapture
) -> None:
    readiness = ReadyCheck()
    response = make_client(settings, readiness).get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert readiness.calls == 0


def test_readyz_is_ready_when_the_database_answers(settings: Settings, logs: LogCapture) -> None:
    readiness = ReadyCheck()
    response = make_client(settings, readiness).get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    assert readiness.calls == 1


def test_readyz_is_503_problem_json_when_the_database_is_down(
    settings: Settings, logs: LogCapture
) -> None:
    response = make_client(settings, FailingCheck()).get("/readyz")

    assert response.status_code == 503
    assert response.headers["content-type"].startswith(PROBLEM_JSON)
    body = response.json()
    assert body["status"] == 503
    assert body["title"] == "Service Unavailable"
    # The cause is logged for operators, never sent to the client.
    assert "boom-secret-internal-hostname" not in response.text
    assert logs.events("readiness_check_failed")


def test_readyz_is_503_when_the_database_does_not_answer_in_time(
    settings: Settings, logs: LogCapture
) -> None:
    quick = settings.model_copy(update={"readiness_timeout_seconds": 0.05})
    response = make_client(quick, SlowCheck()).get("/readyz")

    assert response.status_code == 503
    assert response.headers["content-type"].startswith(PROBLEM_JSON)


def test_readyz_is_503_against_a_real_engine_pointed_at_nothing(
    settings: Settings, logs: LogCapture
) -> None:
    """Uses the real database check, aimed at a port where nothing listens."""
    unreachable = Settings(
        _env_file=None,
        app_env=Environment.TEST,
        database_url="postgresql://u:p@127.0.0.1:1/none",
        readiness_timeout_seconds=1.0,
    )
    with TestClient(create_app(unreachable), raise_server_exceptions=False) as client:
        response = client.get("/readyz")

    assert response.status_code == 503
    assert "127.0.0.1" not in response.text


def test_health_responses_are_never_cached(settings: Settings, logs: LogCapture) -> None:
    client = make_client(settings)
    for path in ("/healthz", "/readyz"):
        assert client.get(path).headers["cache-control"] == "no-store"
