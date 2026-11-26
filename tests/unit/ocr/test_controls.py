"""Tests for OCR abuse & cost controls: Turnstile, dual rate limits, UTC daily USD budget."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx2

from dawacheck.ocr.controls import (
    CloudflareTurnstileVerifier,
    InMemoryOcrBudgetTracker,
    InMemoryOcrClientLimiter,
    hash_ocr_client_key,
)


def test_turnstile_verifier_validates_token_and_hostname() -> None:
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        body = request.content.decode("utf-8")
        if "response=good-token" in body:
            return httpx2.Response(
                200,
                json={"success": True, "hostname": "dawacheck.in", "error-codes": []},
            )
        if "response=wrong-host-token" in body:
            return httpx2.Response(
                200,
                json={"success": True, "hostname": "evil.example", "error-codes": []},
            )
        return httpx2.Response(
            200,
            json={"success": False, "error-codes": ["invalid-input-response"]},
        )

    async def _run() -> None:
        test_key = "turnstile-unit-fixture"
        verifier = CloudflareTurnstileVerifier(
            secret_key=test_key,
            allowed_hostnames=frozenset({"dawacheck.in", "www.dawacheck.in"}),
            transport=httpx2.MockTransport(handler),
        )

        # Empty token fails fast without making a network request.
        empty = await verifier.verify("   ")
        assert empty.ok is False
        assert calls == 0

        ok = await verifier.verify("good-token", remote_ip="203.0.113.10")
        assert ok.ok is True
        assert ok.hostname == "dawacheck.in"

        bad_host = await verifier.verify("wrong-host-token")
        assert bad_host.ok is False
        assert bad_host.error_codes == ("hostname-mismatch",)

        rejected = await verifier.verify("bad-token")
        assert rejected.ok is False
        assert "invalid-input-response" in rejected.error_codes

    asyncio.run(_run())


def test_turnstile_fails_closed_on_upstream_error() -> None:
    def failing_handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(502, text="bad gateway")

    test_key = "turnstile-fail-fixture"
    verifier = CloudflareTurnstileVerifier(
        secret_key=test_key,
        transport=httpx2.MockTransport(failing_handler),
    )
    res = asyncio.run(verifier.verify("some-token"))
    assert res.ok is False
    assert res.error_codes == ("siteverify-http-error",)


def test_ocr_client_limiter_enforces_both_hourly_and_daily_windows() -> None:
    clock = [10_000.0]
    limiter = InMemoryOcrClientLimiter(clock=lambda: clock[0])
    key = hash_ocr_client_key("198.51.100.42", "salt-value")
    assert "198.51.100.42" not in key

    async def _run() -> None:
        # 5 scans allowed in hour 1, 6th denied.
        for i in range(5):
            dec = await limiter.check_and_consume(key, hourly_limit=5, daily_limit=12)
            assert dec.allowed is True
            assert dec.remaining == 4 - i

        denied_hour = await limiter.check_and_consume(key, hourly_limit=5, daily_limit=12)
        assert denied_hour.allowed is False
        assert denied_hour.window == "hourly"
        assert denied_hour.reset_after_seconds > 0

        # Advance past hour 1 -> 5 more allowed (total 10/12 daily).
        clock[0] += 3601.0
        for _ in range(5):
            assert (await limiter.check_and_consume(key, hourly_limit=5, daily_limit=12)).allowed

        # Advance past hour 2 -> only 2 more allowed before hitting daily limit 12!
        clock[0] += 3601.0
        assert (await limiter.check_and_consume(key, hourly_limit=5, daily_limit=12)).allowed
        assert (await limiter.check_and_consume(key, hourly_limit=5, daily_limit=12)).allowed

        denied_day = await limiter.check_and_consume(key, hourly_limit=5, daily_limit=12)
        assert denied_day.allowed is False
        assert denied_day.window == "daily"
        assert denied_day.reset_after_seconds > 3600

        # Advance past 24 hours -> resets cleanly.
        clock[0] += 86_400.0
        after_day = await limiter.check_and_consume(key, hourly_limit=5, daily_limit=12)
        assert after_day.allowed is True

    asyncio.run(_run())


def test_daily_usd_budget_tracker_caps_exact_decimal_and_resets_at_utc_midnight() -> None:
    now = [datetime(2026, 11, 24, 23, 30, 0, tzinfo=UTC)]
    tracker = InMemoryOcrBudgetTracker(now_fn=lambda: now[0])
    cap = Decimal("0.050000")

    async def _run() -> None:
        before = await tracker.check_available(cap)
        assert before.allowed is True
        assert before.remaining_usd == cap

        await tracker.record_spend(Decimal("0.030000"))
        mid = await tracker.check_available(cap)
        assert mid.allowed is True
        assert mid.remaining_usd == Decimal("0.020000")

        await tracker.record_spend(Decimal("0.025000"))
        exhausted = await tracker.check_available(cap)
        assert exhausted.allowed is False
        assert exhausted.spent_usd == Decimal("0.055000")
        assert exhausted.remaining_usd == Decimal("0.000000")
        # 30 minutes until UTC midnight -> ~1800 seconds.
        assert 1700 <= exhausted.retry_after_seconds <= 1860

        # Cross UTC midnight -> budget refreshes automatically.
        now[0] = now[0] + timedelta(minutes=31)
        next_day = await tracker.check_available(cap)
        assert next_day.allowed is True
        assert next_day.spent_usd == Decimal("0.000000")
        assert next_day.remaining_usd == cap

    asyncio.run(_run())
