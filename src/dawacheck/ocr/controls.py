"""Abuse and cost controls for prescription OCR (SPEC §5, CLAUDE.md rule 8).

Every layer degrades cleanly to manual search without taking read routes down:
- Cloudflare Turnstile verification (`CloudflareTurnstileVerifier` -> `siteverify`).
- Per-client sliding-window limits on salted hashed IP (`5/hour`, `20/day`).
- Global UTC daily USD spend tracker (`OCR_DAILY_BUDGET_USD`, exact `Decimal`).
- Kill-switch (`OCR_ENABLED=false`) enforced in `OcrService`.
"""

from __future__ import annotations

import hashlib
import math
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Protocol

import httpx2

from dawacheck.core.logging import get_logger

log = get_logger(__name__)

_USD_QUANT = Decimal("0.000001")
_HOUR_SECONDS = 3600
_DAY_SECONDS = 86_400


def hash_ocr_client_key(client_ip: str, salt: str) -> str:
    """One-way salted hash so raw client IPs are never stored or logged."""
    digest = hashlib.sha256(f"ocr:{salt}:{client_ip}".encode()).hexdigest()
    return digest[:32]


# --- Turnstile ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TurnstileResult:
    ok: bool
    error_codes: tuple[str, ...] = ()
    hostname: str | None = None


class TurnstileVerifier(Protocol):
    async def verify(self, token: str, *, remote_ip: str | None = None) -> TurnstileResult: ...


class AllowAllTurnstileVerifier:
    """Local development / unit-test verifier when no Turnstile secret is configured."""

    def __init__(self, *, require_non_empty: bool = False) -> None:
        self._require_non_empty = require_non_empty

    async def verify(self, token: str, *, remote_ip: str | None = None) -> TurnstileResult:
        if self._require_non_empty and not token.strip():
            return TurnstileResult(ok=False, error_codes=("missing-input-response",))
        return TurnstileResult(ok=True)


class CloudflareTurnstileVerifier:
    """Server-side verifier calling Cloudflare Turnstile `siteverify`."""

    def __init__(
        self,
        *,
        secret_key: str,
        verify_url: str = "https://challenges.cloudflare.com/turnstile/v0/siteverify",
        allowed_hostnames: frozenset[str] = frozenset(),
        timeout_seconds: float = 5.0,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        if not secret_key.strip():
            raise ValueError("Turnstile secret key must not be empty")
        self._secret_key = secret_key
        self._verify_url = verify_url
        self._allowed_hostnames = frozenset(h.lower() for h in allowed_hostnames)
        self._timeout_seconds = timeout_seconds
        self._transport = transport

    async def verify(self, token: str, *, remote_ip: str | None = None) -> TurnstileResult:
        cleaned_token = token.strip()
        if not cleaned_token or len(cleaned_token) > 2048:
            return TurnstileResult(ok=False, error_codes=("missing-input-response",))

        payload: dict[str, str] = {
            "secret": self._secret_key,
            "response": cleaned_token,
        }
        if remote_ip:
            payload["remoteip"] = remote_ip

        try:
            async with httpx2.AsyncClient(
                timeout=httpx2.Timeout(self._timeout_seconds),
                transport=self._transport,
            ) as client:
                response = await client.post(self._verify_url, data=payload)
        except (httpx2.TimeoutException, httpx2.TransportError) as exc:
            log.warning("ocr.turnstile_transport_error", error_type=type(exc).__name__)
            return TurnstileResult(ok=False, error_codes=("siteverify-unreachable",))

        if response.status_code != 200:
            log.warning("ocr.turnstile_http_error", status_code=response.status_code)
            return TurnstileResult(ok=False, error_codes=("siteverify-http-error",))

        data = response.json()
        if not isinstance(data, dict):
            return TurnstileResult(ok=False, error_codes=("siteverify-invalid-response",))

        raw_codes = data.get("error-codes")
        error_codes = tuple(str(code) for code in raw_codes) if isinstance(raw_codes, list) else ()
        hostname = data.get("hostname")
        hostname_str = str(hostname) if isinstance(hostname, str) and hostname else None
        success = data.get("success") is True

        if not success:
            log.info("ocr.turnstile_rejected", error_codes=list(error_codes))
            return TurnstileResult(ok=False, error_codes=error_codes, hostname=hostname_str)

        if self._allowed_hostnames and (
            hostname_str is None or hostname_str.lower() not in self._allowed_hostnames
        ):
            log.warning("ocr.turnstile_hostname_mismatch", received_hostname=hostname_str)
            return TurnstileResult(
                ok=False,
                error_codes=("hostname-mismatch",),
                hostname=hostname_str,
            )

        return TurnstileResult(ok=True, error_codes=(), hostname=hostname_str)


# --- Per-client OCR limits (5/hour, 20/day on hashed IP) ---------------------


@dataclass(frozen=True, slots=True)
class OcrRateLimitDecision:
    allowed: bool
    window: Literal["hourly", "daily"]
    limit: int
    remaining: int
    reset_after_seconds: int


class OcrClientLimiter(Protocol):
    async def check_and_consume(
        self,
        hashed_client_key: str,
        *,
        hourly_limit: int,
        daily_limit: int,
    ) -> OcrRateLimitDecision: ...


class InMemoryOcrClientLimiter:
    """Dual sliding-window (hourly + daily) OCR rate limiter in process memory."""

    def __init__(
        self,
        *,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_keys = max_keys
        self._clock = clock
        self._hourly: dict[str, deque[float]] = {}
        self._daily: dict[str, deque[float]] = {}

    async def check_and_consume(
        self,
        hashed_client_key: str,
        *,
        hourly_limit: int,
        daily_limit: int,
    ) -> OcrRateLimitDecision:
        now = self._clock()
        hour_bucket = self._get_bucket(self._hourly, hashed_client_key, now - _HOUR_SECONDS)
        day_bucket = self._get_bucket(self._daily, hashed_client_key, now - _DAY_SECONDS)

        if len(day_bucket) >= daily_limit:
            reset_day = max(1, math.ceil(day_bucket[0] + _DAY_SECONDS - now))
            return OcrRateLimitDecision(
                allowed=False,
                window="daily",
                limit=daily_limit,
                remaining=0,
                reset_after_seconds=reset_day,
            )

        if len(hour_bucket) >= hourly_limit:
            reset_hour = max(1, math.ceil(hour_bucket[0] + _HOUR_SECONDS - now))
            return OcrRateLimitDecision(
                allowed=False,
                window="hourly",
                limit=hourly_limit,
                remaining=0,
                reset_after_seconds=reset_hour,
            )

        hour_bucket.append(now)
        day_bucket.append(now)
        remaining_hour = max(0, hourly_limit - len(hour_bucket))
        reset_hour = max(1, math.ceil(hour_bucket[0] + _HOUR_SECONDS - now))
        return OcrRateLimitDecision(
            allowed=True,
            window="hourly",
            limit=hourly_limit,
            remaining=remaining_hour,
            reset_after_seconds=reset_hour,
        )

    def _get_bucket(self, store: dict[str, deque[float]], key: str, cutoff: float) -> deque[float]:
        bucket = store.get(key)
        if bucket is None:
            if len(store) >= self._max_keys:
                stale = [k for k, q in store.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    store.pop(k, None)
                if len(store) >= self._max_keys:
                    store.pop(next(iter(store)), None)
            bucket = deque()
            store[key] = bucket
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        return bucket


# --- Global daily USD budget tracker (UTC day bucket) ------------------------


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    allowed: bool
    spent_usd: Decimal
    remaining_usd: Decimal
    retry_after_seconds: int


class OcrBudgetTracker(Protocol):
    async def check_available(self, daily_budget_usd: Decimal) -> BudgetStatus: ...

    async def record_spend(self, amount_usd: Decimal) -> Decimal: ...


def _seconds_until_utc_midnight(now: datetime) -> int:
    tomorrow = datetime(now.year, now.month, now.day, tzinfo=UTC) + timedelta(days=1)
    remaining = math.ceil((tomorrow - now).total_seconds())
    return max(60, remaining)


class InMemoryOcrBudgetTracker:
    """UTC-day global USD spend cap tracker using exact `Decimal` arithmetic."""

    def __init__(self, *, now_fn: Callable[[], datetime] | None = None) -> None:
        self._now_fn: Callable[[], datetime] = now_fn or (lambda: datetime.now(UTC))
        self._spend_by_day: dict[date, Decimal] = {}

    async def check_available(self, daily_budget_usd: Decimal) -> BudgetStatus:
        now = self._now_fn()
        today = now.date()
        self._prune_old_days(today)
        spent = self._spend_by_day.get(today, Decimal("0.000000"))
        remaining = max(Decimal("0.000000"), daily_budget_usd - spent).quantize(
            _USD_QUANT, rounding=ROUND_HALF_UP
        )
        allowed = daily_budget_usd > Decimal("0") and spent < daily_budget_usd
        return BudgetStatus(
            allowed=allowed,
            spent_usd=spent,
            remaining_usd=remaining,
            retry_after_seconds=0 if allowed else _seconds_until_utc_midnight(now),
        )

    async def record_spend(self, amount_usd: Decimal) -> Decimal:
        if amount_usd < Decimal("0"):
            raise ValueError("OCR spend amount cannot be negative")
        today = self._now_fn().date()
        self._prune_old_days(today)
        updated = (self._spend_by_day.get(today, Decimal("0.000000")) + amount_usd).quantize(
            _USD_QUANT, rounding=ROUND_HALF_UP
        )
        self._spend_by_day[today] = updated
        return updated

    def _prune_old_days(self, today: date) -> None:
        stale = [day for day in self._spend_by_day if day < today]
        for day in stale:
            self._spend_by_day.pop(day, None)
