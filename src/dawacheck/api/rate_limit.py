"""FastAPI rate-limiting dependency for `/v1` routes.

Client IPs are hashed with a configured salt before entering the `RateLimiter`
interface so raw IP addresses are never stored or logged (CLAUDE.md rule 5).
"""

from __future__ import annotations

from fastapi import Request

from dawacheck.core.config import Settings
from dawacheck.services.memory import hash_client_key
from dawacheck.services.ports import RateLimitDecision, RateLimiter


class RateLimitExceededError(Exception):
    """Raised when a client exceeds the configured request window."""

    def __init__(self, decision: RateLimitDecision) -> None:
        super().__init__("rate limit exceeded")
        self.decision = decision


def rate_limit_headers(decision: RateLimitDecision) -> dict[str, str]:
    headers = {
        "RateLimit-Limit": str(decision.limit),
        "RateLimit-Remaining": str(decision.remaining),
        "RateLimit-Reset": str(decision.reset_after_seconds),
    }
    if not decision.allowed:
        headers["Retry-After"] = str(decision.reset_after_seconds)
    return headers


async def enforce_rate_limit(request: Request) -> None:
    limiter: RateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        return
    settings: Settings = request.app.state.settings
    client_host = request.client.host if request.client is not None else "unknown"
    key = hash_client_key(client_host, settings.rate_limit_salt.get_secret_value())
    decision = await limiter.check(
        key,
        limit=settings.rate_limit_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )
    request.state.rate_limit_headers = rate_limit_headers(decision)
    if not decision.allowed:
        raise RateLimitExceededError(decision)
