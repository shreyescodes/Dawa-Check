"""External I/O boundaries (CLAUDE.md): SearchProvider, Cache, RateLimiter.

Putting search, caching and rate limiting behind small Protocols lets unit tests
use fast in-memory fakes and lets ADR-002 (or Redis in production) swap the
implementation without changing API routes or callers.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    reset_after_seconds: int


class Cache(Protocol):
    async def get(self, key: str) -> bytes | None: ...

    async def set(self, key: str, value: bytes, *, ttl_seconds: int) -> None: ...


class RateLimiter(Protocol):
    async def check(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision: ...


@dataclass(frozen=True, slots=True)
class SearchHit:
    kind: Literal["formulation", "product"]
    id: int
    title: str
    subtitle: str
    formulation_id: int
    formulation_key: str
    is_scheduled: bool
    channel: str | None = None
    ceiling_unit_price_ex_gst: Decimal | None = None
    ceiling_unit: str | None = None
    mrp_unit: Decimal | None = None
    pack_unit: str | None = None
    score: Decimal = Decimal("0")


@dataclass(frozen=True, slots=True)
class SearchPage:
    items: tuple[SearchHit, ...]
    next_cursor: str | None = None


class SearchProvider(Protocol):
    async def search(
        self, query: str, *, limit: int = 20, cursor: str | None = None
    ) -> SearchPage: ...
