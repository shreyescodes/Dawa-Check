"""Tests for the polite HTTP fetcher (User-Agent, conditional GET, rate limit, safety caps)."""

from __future__ import annotations

from collections.abc import Callable

import httpx2
import pytest

from dawacheck.ingest.http import (
    CONTACT_URL,
    MAX_BYTES,
    MIN_SECONDS_BETWEEN_REQUESTS,
    USER_AGENT,
    Fetcher,
    FetchError,
    FetchStatus,
)


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _fetcher(
    handler: Callable[[httpx2.Request], httpx2.Response], clock: FakeClock | None = None
) -> Fetcher:
    fake_clock = clock or FakeClock()
    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    return Fetcher(client, clock=fake_clock, sleep=fake_clock.sleep)


def test_sends_user_agent_and_conditional_headers_and_returns_metadata() -> None:
    seen_headers: dict[str, str] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen_headers.update(dict(request.headers))
        return httpx2.Response(
            200,
            content=b"%PDF-1.7 sample",
            headers={
                "ETag": '"abc-123"',
                "Last-Modified": "Wed, 08 Apr 2026 04:36:54 GMT",
                "Content-Type": "application/pdf",
            },
        )

    fetcher = _fetcher(handler)
    try:
        result = fetcher.fetch(
            "https://www.nppa.gov.in/sample.pdf",
            etag='"old-etag"',
            last_modified="Tue, 07 Apr 2026 00:00:00 GMT",
        )
    finally:
        fetcher.close()

    assert seen_headers["user-agent"] == USER_AGENT
    assert CONTACT_URL in seen_headers["user-agent"]
    assert seen_headers["if-none-match"] == '"old-etag"'
    assert seen_headers["if-modified-since"] == "Tue, 07 Apr 2026 00:00:00 GMT"
    assert result.status is FetchStatus.FETCHED
    assert result.content == b"%PDF-1.7 sample"
    assert result.etag == '"abc-123"'
    assert result.last_modified == "Wed, 08 Apr 2026 04:36:54 GMT"
    assert result.content_type == "application/pdf"


def test_returns_not_modified_on_http_304() -> None:
    fetcher = _fetcher(lambda _req: httpx2.Response(304))
    try:
        result = fetcher.fetch("https://www.nppa.gov.in/sample.pdf", etag='"same"')
    finally:
        fetcher.close()

    assert result.status is FetchStatus.NOT_MODIFIED
    assert result.content is None
    assert result.etag == '"same"'


def test_enforces_one_request_per_second_rate_limit() -> None:
    clock = FakeClock(start=50.0)
    fetcher = _fetcher(lambda _req: httpx2.Response(200, content=b"ok"), clock=clock)
    try:
        fetcher.fetch("https://www.nppa.gov.in/a.pdf")
        clock.now += 0.25  # only 0.25s elapsed
        fetcher.fetch("https://www.nppa.gov.in/b.pdf")
        clock.now += 2.0  # > 1s elapsed: no sleep needed
        fetcher.fetch("https://www.nppa.gov.in/c.pdf")
    finally:
        fetcher.close()

    assert len(clock.sleeps) == 1
    assert clock.sleeps[0] == pytest.approx(MIN_SECONDS_BETWEEN_REQUESTS - 0.25)


def test_refuses_non_https_urls() -> None:
    fetcher = _fetcher(lambda _req: httpx2.Response(200, content=b"ok"))
    try:
        with pytest.raises(FetchError, match="non-HTTPS"):
            fetcher.fetch("http://www.nppa.gov.in/sample.pdf")
    finally:
        fetcher.close()


@pytest.mark.parametrize("status_code", [302, 403, 404, 500])
def test_refuses_non_200_and_redirects(status_code: int) -> None:
    fetcher = _fetcher(lambda _req: httpx2.Response(status_code, content=b"err"))
    try:
        with pytest.raises(FetchError, match=f"HTTP {status_code}"):
            fetcher.fetch("https://www.nppa.gov.in/sample.pdf")
    finally:
        fetcher.close()


def test_refuses_empty_body_and_oversized_body_and_transport_errors() -> None:
    empty_fetcher = _fetcher(lambda _req: httpx2.Response(200, content=b""))
    try:
        with pytest.raises(FetchError, match="empty"):
            empty_fetcher.fetch("https://www.nppa.gov.in/empty.pdf")
    finally:
        empty_fetcher.close()

    big_fetcher = _fetcher(lambda _req: httpx2.Response(200, content=b"x" * (MAX_BYTES + 1)))
    try:
        with pytest.raises(FetchError, match="larger than"):
            big_fetcher.fetch("https://www.nppa.gov.in/big.pdf")
    finally:
        big_fetcher.close()

    def failing(_req: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("network unreachable")

    err_fetcher = _fetcher(failing)
    try:
        with pytest.raises(FetchError, match="ConnectError"):
            err_fetcher.fetch("https://www.nppa.gov.in/fail.pdf")
    finally:
        err_fetcher.close()
