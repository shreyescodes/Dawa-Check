"""In-memory Cache and RateLimiter implementations for local development and tests.

Redis can sit behind the exact same `Cache` and `RateLimiter` protocols in
production without touching any caller (CLAUDE.md).
"""

from __future__ import annotations

import hashlib
import math
import time
from collections import deque
from collections.abc import Callable

from dawacheck.services.ports import RateLimitDecision


def hash_client_key(client_ip: str, salt: str) -> str:
    """One-way hash for rate-limit keys so raw client IPs are never stored or logged."""
    digest = hashlib.sha256(f"{salt}:{client_ip}".encode()).hexdigest()
    return digest[:32]


class InMemoryCache:
    """Bounded TTL cache in process memory."""

    def __init__(
        self,
        *,
        max_entries: int = 1024,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_entries = max_entries
        self._clock = clock
        self._store: dict[str, tuple[float, bytes]] = {}

    async def get(self, key: str) -> bytes | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, payload = entry
        if self._clock() >= expires_at:
            self._store.pop(key, None)
            return None
        return payload

    async def set(self, key: str, value: bytes, *, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            self._store.pop(key, None)
            return
        now = self._clock()
        if len(self._store) >= self._max_entries and key not in self._store:
            expired = [k for k, (exp, _) in self._store.items() if exp <= now]
            for k in expired:
                self._store.pop(k, None)
            if len(self._store) >= self._max_entries:
                oldest = next(iter(self._store))
                self._store.pop(oldest, None)
        self._store[key] = (now + ttl_seconds, value)


class InMemoryRateLimiter:
    """Sliding-window rate limiter in process memory."""

    def __init__(
        self,
        *,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_keys = max_keys
        self._clock = clock
        self._buckets: dict[str, deque[float]] = {}

    async def check(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        now = self._clock()
        cutoff = now - window_seconds
        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= self._max_keys:
                self._evict_stale(cutoff)
            bucket = deque()
            self._buckets[key] = bucket

        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= limit:
            oldest = bucket[0]
            reset = max(1, math.ceil(oldest + window_seconds - now))
            return RateLimitDecision(
                allowed=False,
                limit=limit,
                remaining=0,
                reset_after_seconds=reset,
            )

        bucket.append(now)
        remaining = max(0, limit - len(bucket))
        reset = max(1, math.ceil(bucket[0] + window_seconds - now))
        return RateLimitDecision(
            allowed=True,
            limit=limit,
            remaining=remaining,
            reset_after_seconds=reset,
        )

    def _evict_stale(self, cutoff: float) -> None:
        stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
        for k in stale:
            self._buckets.pop(k, None)
        if len(self._buckets) >= self._max_keys:
            oldest_key = next(iter(self._buckets))
            self._buckets.pop(oldest_key, None)
