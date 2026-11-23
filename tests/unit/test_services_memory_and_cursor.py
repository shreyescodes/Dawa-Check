"""Unit tests for InMemoryCache, InMemoryRateLimiter and pagination cursors."""

from __future__ import annotations

import asyncio

import pytest

from dawacheck.services.cursor import InvalidCursorError, decode_cursor, encode_cursor
from dawacheck.services.memory import InMemoryCache, InMemoryRateLimiter, hash_client_key


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def test_in_memory_cache_ttl_and_eviction() -> None:
    clock = FakeClock()
    cache = InMemoryCache(max_entries=2, clock=clock)

    async def scenario() -> None:
        assert await cache.get("a") is None
        await cache.set("a", b"1", ttl_seconds=10)
        await cache.set("b", b"2", ttl_seconds=5)
        assert await cache.get("a") == b"1"
        assert await cache.get("b") == b"2"

        clock.now += 6
        assert await cache.get("b") is None  # expired
        await cache.set("c", b"3", ttl_seconds=10)
        await cache.set("d", b"4", ttl_seconds=10)  # evicts oldest ("a")
        assert await cache.get("a") is None
        assert await cache.get("d") == b"4"

        await cache.set("d", b"4", ttl_seconds=0)  # non-positive removes entry
        assert await cache.get("d") is None

    asyncio.run(scenario())


def test_in_memory_rate_limiter_sliding_window_and_eviction() -> None:
    clock = FakeClock()
    limiter = InMemoryRateLimiter(max_keys=2, clock=clock)

    async def scenario() -> None:
        d1 = await limiter.check("k1", limit=2, window_seconds=10)
        d2 = await limiter.check("k1", limit=2, window_seconds=10)
        d3 = await limiter.check("k1", limit=2, window_seconds=10)
        assert (d1.allowed, d1.remaining) == (True, 1)
        assert (d2.allowed, d2.remaining) == (True, 0)
        assert (d3.allowed, d3.remaining) == (False, 0)
        assert d3.reset_after_seconds == 10

        clock.now += 11
        d4 = await limiter.check("k1", limit=2, window_seconds=10)
        assert d4.allowed
        assert d4.remaining == 1

        # Trigger max_keys eviction
        await limiter.check("k2", limit=2, window_seconds=10)
        await limiter.check("k3", limit=2, window_seconds=10)

    asyncio.run(scenario())


def test_hash_client_key_is_salted_and_never_reveals_ip() -> None:
    ip = "203.0.113.42"
    k1 = hash_client_key(ip, "salt-a")
    k2 = hash_client_key(ip, "salt-b")
    assert k1 != k2
    assert ip not in k1
    assert len(k1) == 32


def test_cursor_round_trip_and_rejection() -> None:
    assert decode_cursor(None) == 0
    for offset in (0, 20, 500):
        assert decode_cursor(encode_cursor(offset)) == offset

    with pytest.raises(InvalidCursorError):
        encode_cursor(-1)
    for bad in ("", "!!!not-base64!!!", "e30", "eyJvIjotMX0", "eyJvIjoiMSJ9", "a" * 200):
        with pytest.raises(InvalidCursorError):
            decode_cursor(bad)
