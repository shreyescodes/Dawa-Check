"""Anthropic Messages API implementation of `VisionExtractor` (SPEC §5, ADR-004).

Verified contract (Gate G8, 2026-11-24):
- Uses `output_config.format` (`type: "json_schema"`) — no beta header, no forced tool_choice.
- Sends NO `temperature`, `top_p`, or `top_k` sampling parameters.
- Marks the static versioned system prompt with `cache_control: {"type": "ephemeral"}`.
- Inspects `stop_reason` BEFORE parsing JSON:
  - `"refusal"` -> NEVER retry; degrade cleanly to manual entry.
  - `"max_tokens"` -> retry once with a higher output token limit.
- Logs ONLY model, prompt version, token counts, exact `Decimal` USD cost,
  latency and `stop_reason` — NEVER image bytes or extracted text.
"""

from __future__ import annotations

import asyncio
import base64
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import httpx2
from pydantic import ValidationError

from dawacheck.core.logging import get_logger
from dawacheck.ocr.prompts import load_prompt
from dawacheck.ocr.schemas import (
    EXTRACTION_JSON_SCHEMA,
    ExtractionOutput,
    OcrProviderError,
    StopReason,
    VisionResult,
    VisionUsage,
)

log = get_logger(__name__)

_USD_QUANT = Decimal("0.000001")
_ONE_MILLION = Decimal("1000000")
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504, 529})
_DEFAULT_MAX_TOKENS = 2048
_RETRY_MAX_TOKENS = 4096


@dataclass(frozen=True, slots=True)
class ModelPricing:
    input_per_million: Decimal
    output_per_million: Decimal
    cache_write_per_million: Decimal
    cache_read_per_million: Decimal


# Pricing verified against https://platform.claude.com/docs/en/about-claude/pricing
# (docs/phase-0/ocr-feasibility.md §1). Cache write = 1.25x input, cache read = 0.10x input.
MODEL_PRICING: dict[str, ModelPricing] = {
    "claude-sonnet-5-5": ModelPricing(
        input_per_million=Decimal("2.00"),
        output_per_million=Decimal("10.00"),
        cache_write_per_million=Decimal("2.50"),
        cache_read_per_million=Decimal("0.20"),
    ),
    "claude-haiku-5-5": ModelPricing(
        input_per_million=Decimal("0.10"),
        output_per_million=Decimal("0.50"),
        cache_write_per_million=Decimal("0.125"),
        cache_read_per_million=Decimal("0.01"),
    ),
    "claude-opus-5-5": ModelPricing(
        input_per_million=Decimal("4.00"),
        output_per_million=Decimal("20.00"),
        cache_write_per_million=Decimal("5.00"),
        cache_read_per_million=Decimal("0.40"),
    ),
}
_FALLBACK_PRICING = MODEL_PRICING["claude-sonnet-5-5"]


def calculate_cost_usd(
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_creation_input_tokens: int = 0,
    cache_read_input_tokens: int = 0,
) -> Decimal:
    """Exact USD cost from token counts using `Decimal` arithmetic."""
    pricing = MODEL_PRICING.get(model)
    if pricing is None:
        for prefix, candidate in MODEL_PRICING.items():
            if model.startswith(prefix):
                pricing = candidate
                break
        else:
            pricing = _FALLBACK_PRICING

    total = (
        Decimal(input_tokens) * pricing.input_per_million
        + Decimal(output_tokens) * pricing.output_per_million
        + Decimal(cache_creation_input_tokens) * pricing.cache_write_per_million
        + Decimal(cache_read_input_tokens) * pricing.cache_read_per_million
    ) / _ONE_MILLION
    return total.quantize(_USD_QUANT, rounding=ROUND_HALF_UP)


def _normalize_stop_reason(raw: Any) -> StopReason:
    if raw == "end_turn":
        return "end_turn"
    if raw == "max_tokens":
        return "max_tokens"
    if raw == "refusal":
        return "refusal"
    if raw == "stop_sequence":
        return "stop_sequence"
    return "other"


def _extract_text_payload(payload: dict[str, Any]) -> str:
    content = payload.get("content")
    if not isinstance(content, list):
        raise OcrProviderError()
    chunks = [
        block["text"]
        for block in content
        if isinstance(block, dict)
        and block.get("type") == "text"
        and isinstance(block.get("text"), str)
    ]
    joined = "".join(chunks).strip()
    if not joined:
        raise OcrProviderError()
    return joined


def _parse_usage(model: str, payload: dict[str, Any]) -> VisionUsage:
    raw_usage = payload.get("usage")
    if not isinstance(raw_usage, dict):
        return VisionUsage(input_tokens=0, output_tokens=0)
    in_tok = int(raw_usage.get("input_tokens") or 0)
    out_tok = int(raw_usage.get("output_tokens") or 0)
    cache_write = int(raw_usage.get("cache_creation_input_tokens") or 0)
    cache_read = int(raw_usage.get("cache_read_input_tokens") or 0)
    cost = calculate_cost_usd(
        model,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cache_creation_input_tokens=cache_write,
        cache_read_input_tokens=cache_read,
    )
    return VisionUsage(
        input_tokens=in_tok,
        output_tokens=out_tok,
        cache_creation_input_tokens=cache_write,
        cache_read_input_tokens=cache_read,
        cost_usd=cost,
    )


def _sum_usage(a: VisionUsage, b: VisionUsage) -> VisionUsage:
    return VisionUsage(
        input_tokens=a.input_tokens + b.input_tokens,
        output_tokens=a.output_tokens + b.output_tokens,
        cache_creation_input_tokens=a.cache_creation_input_tokens + b.cache_creation_input_tokens,
        cache_read_input_tokens=a.cache_read_input_tokens + b.cache_read_input_tokens,
        cost_usd=(a.cost_usd + b.cost_usd).quantize(_USD_QUANT, rounding=ROUND_HALF_UP),
    )


def _default_jitter(base: float) -> float:
    # Security note: backoff jitter is non-cryptographic timing spread (not secret generation).
    return base * (0.5 + random.SystemRandom().random() * 0.5)


class AnthropicVisionExtractor:
    """Async Anthropic `/v1/messages` client with retries, concurrency cap and cost logging."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "claude-sonnet-5-5",
        base_url: str = "https://api.anthropic.com",
        api_version: str = "2023-06-01",
        timeout_seconds: float = 30.0,
        max_concurrency: int = 4,
        max_retries: int = 2,
        prompts_dir: Path | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter_fn: Callable[[float], float] = _default_jitter,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Anthropic API key must not be empty")
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._api_version = api_version
        self._timeout_seconds = timeout_seconds
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._max_retries = max_retries
        self._prompts_dir = prompts_dir
        self._transport = transport
        self._sleep = sleep_fn
        self._jitter = jitter_fn

    @property
    def model(self) -> str:
        return self._model

    async def extract(
        self,
        image_bytes: bytes,
        *,
        media_type: str = "image/jpeg",
        prompt_version: str = "ocr_v1",
    ) -> VisionResult:
        prompt = load_prompt(prompt_version, prompts_dir=self._prompts_dir)
        encoded_b64 = base64.b64encode(image_bytes).decode("ascii")
        started = time.monotonic()

        total_usage = VisionUsage(input_tokens=0, output_tokens=0)

        async with (
            self._semaphore,
            httpx2.AsyncClient(
                base_url=self._base_url,
                timeout=httpx2.Timeout(self._timeout_seconds),
                transport=self._transport,
            ) as client,
        ):
            payload = await self._call_with_retries(
                client,
                prompt_text=prompt.system_prompt,
                user_instruction=prompt.user_instruction,
                media_type=media_type,
                encoded_b64=encoded_b64,
                max_tokens=_DEFAULT_MAX_TOKENS,
            )
            total_usage = _sum_usage(total_usage, _parse_usage(self._model, payload))
            stop_reason = _normalize_stop_reason(payload.get("stop_reason"))

            # Retry once ONLY when truncated by max_tokens. Never retry refusals.
            if stop_reason == "max_tokens":
                log.warning(
                    "ocr.max_tokens_retry",
                    model=self._model,
                    prompt_version=prompt.version,
                )
                payload = await self._call_with_retries(
                    client,
                    prompt_text=prompt.system_prompt,
                    user_instruction=prompt.user_instruction,
                    media_type=media_type,
                    encoded_b64=encoded_b64,
                    max_tokens=_RETRY_MAX_TOKENS,
                )
                total_usage = _sum_usage(total_usage, _parse_usage(self._model, payload))
                stop_reason = _normalize_stop_reason(payload.get("stop_reason"))

        latency_ms = max(0, round((time.monotonic() - started) * 1000))

        if stop_reason == "refusal":
            self._log_call(
                prompt_version=prompt.version,
                stop_reason=stop_reason,
                usage=total_usage,
                latency_ms=latency_ms,
                is_prescription=False,
                line_count=0,
            )
            return VisionResult(
                extraction=None,
                stop_reason="refusal",
                refused=True,
                model=self._model,
                prompt_version=prompt.version,
                latency_ms=latency_ms,
                usage=total_usage,
            )

        if stop_reason == "max_tokens":
            self._log_call(
                prompt_version=prompt.version,
                stop_reason=stop_reason,
                usage=total_usage,
                latency_ms=latency_ms,
                is_prescription=False,
                line_count=0,
            )
            raise OcrProviderError(
                "The prescription image had too much text to read cleanly. "
                "Please crop to the medicine list or type the names manually."
            )

        raw_json_text = _extract_text_payload(payload)
        try:
            extraction = ExtractionOutput.model_validate_json(raw_json_text)
        except ValidationError as exc:
            # Never log raw_json_text or Pydantic input values (may contain PHI).
            log.warning(
                "ocr.schema_validation_failed",
                model=self._model,
                prompt_version=prompt.version,
                stop_reason=stop_reason,
                error_count=exc.error_count(),
                cost_usd=format(total_usage.cost_usd, "f"),
                latency_ms=latency_ms,
            )
            raise OcrProviderError() from exc

        self._log_call(
            prompt_version=prompt.version,
            stop_reason=stop_reason,
            usage=total_usage,
            latency_ms=latency_ms,
            is_prescription=extraction.is_prescription,
            line_count=len(extraction.lines),
        )
        return VisionResult(
            extraction=extraction,
            stop_reason=stop_reason,
            refused=False,
            model=self._model,
            prompt_version=prompt.version,
            latency_ms=latency_ms,
            usage=total_usage,
        )

    async def _call_with_retries(
        self,
        client: httpx2.AsyncClient,
        *,
        prompt_text: str,
        user_instruction: str,
        media_type: str,
        encoded_b64: str,
        max_tokens: int,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "max_tokens": max_tokens,
            "system": [
                {
                    "type": "text",
                    "text": prompt_text,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": encoded_b64,
                            },
                        },
                        {"type": "text", "text": user_instruction},
                    ],
                }
            ],
            "output_config": {
                "format": {
                    "type": "json_schema",
                    "schema": EXTRACTION_JSON_SCHEMA,
                }
            },
        }
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": self._api_version,
            "content-type": "application/json",
        }

        last_status: int | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await client.post("/v1/messages", json=body, headers=headers)
            except (httpx2.TimeoutException, httpx2.TransportError) as exc:
                if attempt < self._max_retries:
                    await self._sleep(self._jitter(0.5 * (2**attempt)))
                    continue
                log.warning(
                    "ocr.provider_transport_error",
                    model=self._model,
                    error_type=type(exc).__name__,
                )
                raise OcrProviderError() from exc

            if response.status_code == 200:
                data = response.json()
                if not isinstance(data, dict):
                    raise OcrProviderError()
                return data

            last_status = response.status_code
            if response.status_code in _RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                retry_after = _parse_retry_after(response.headers.get("retry-after"))
                delay = retry_after if retry_after is not None else self._jitter(0.5 * (2**attempt))
                await self._sleep(delay)
                continue

            log.warning(
                "ocr.provider_http_error",
                model=self._model,
                status_code=response.status_code,
            )
            raise OcrProviderError()

        log.warning("ocr.provider_retries_exhausted", model=self._model, status_code=last_status)
        raise OcrProviderError()

    def _log_call(
        self,
        *,
        prompt_version: str,
        stop_reason: StopReason,
        usage: VisionUsage,
        latency_ms: int,
        is_prescription: bool,
        line_count: int,
    ) -> None:
        log.info(
            "ocr.extract",
            model=self._model,
            prompt_version=prompt_version,
            stop_reason=stop_reason,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_creation_input_tokens=usage.cache_creation_input_tokens,
            cache_read_input_tokens=usage.cache_read_input_tokens,
            cost_usd=format(usage.cost_usd, "f"),
            latency_ms=latency_ms,
            is_prescription=is_prescription,
            line_count=line_count,
        )


def _parse_retry_after(raw: str | None) -> float | None:
    if not raw:
        return None
    try:
        seconds = float(raw.strip())
    except ValueError:
        return None
    if seconds <= 0:
        return None
    return min(seconds, 5.0)
