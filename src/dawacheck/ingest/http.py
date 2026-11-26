"""Polite downloads (CLAUDE.md rule 7).

- Identifies itself with a User-Agent that carries a contact URL.
- At most one request per second from one fetcher.
- Conditional GET: sends the ETag and Last-Modified seen last time, so an
  unchanged file costs the server a 304 and nothing more.
- HTTPS only, no redirects, a size cap and a timeout. Only documents listed in
  the source manifest are ever requested; nothing is crawled.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

import httpx2

from dawacheck import __version__

# The owner's public GitHub profile. The repository itself is private, so a link
# to it would be a dead end for a site operator (decided 2026-11-26).
CONTACT_URL = "https://github.com/shreyescodes"
USER_AGENT = f"DawaCheck-pipeline/{__version__} (+{CONTACT_URL})"
MIN_SECONDS_BETWEEN_REQUESTS = 1.0
MAX_BYTES = 50 * 1024 * 1024
TIMEOUT_SECONDS = 30.0


class FetchError(Exception):
    """The download failed or was refused. The message is safe to log."""


class FetchStatus(StrEnum):
    FETCHED = "fetched"
    NOT_MODIFIED = "not_modified"


@dataclass(frozen=True, slots=True)
class FetchResult:
    url: str
    status: FetchStatus
    retrieved_at: datetime
    content: bytes | None = None
    etag: str | None = None
    last_modified: str | None = None
    content_type: str | None = None


class Fetcher:
    def __init__(
        self,
        client: httpx2.Client | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client or httpx2.Client(timeout=TIMEOUT_SECONDS)
        self._clock = clock
        self._sleep = sleep
        self._now = now
        self._last_request: float | None = None

    def close(self) -> None:
        self._client.close()

    def _wait_for_turn(self) -> None:
        if self._last_request is not None:
            waited = self._clock() - self._last_request
            if waited < MIN_SECONDS_BETWEEN_REQUESTS:
                self._sleep(MIN_SECONDS_BETWEEN_REQUESTS - waited)
        self._last_request = self._clock()

    def fetch(
        self, url: str, *, etag: str | None = None, last_modified: str | None = None
    ) -> FetchResult:
        if not url.startswith("https://"):
            raise FetchError(f"refusing a non-HTTPS URL: {url}")
        headers = {"User-Agent": USER_AGENT}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        self._wait_for_turn()
        try:
            response = self._client.get(
                url, headers=headers, follow_redirects=False, timeout=TIMEOUT_SECONDS
            )
        except httpx2.HTTPError as error:
            raise FetchError(f"could not download {url}: {type(error).__name__}") from error
        retrieved_at = self._now()
        if response.status_code == httpx2.codes.NOT_MODIFIED:
            return FetchResult(url, FetchStatus.NOT_MODIFIED, retrieved_at, etag=etag)
        if response.status_code != httpx2.codes.OK:
            raise FetchError(f"{url} answered HTTP {response.status_code}")
        content = response.content
        if len(content) > MAX_BYTES:
            raise FetchError(f"{url} is larger than {MAX_BYTES} bytes")
        if not content:
            raise FetchError(f"{url} returned an empty body")
        return FetchResult(
            url,
            FetchStatus.FETCHED,
            retrieved_at,
            content=content,
            etag=response.headers.get("ETag"),
            last_modified=response.headers.get("Last-Modified"),
            content_type=response.headers.get("Content-Type"),
        )
