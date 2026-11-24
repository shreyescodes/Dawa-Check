"""Tests for `AnthropicVisionExtractor` wire contract, retries, stop_reason, cost and privacy."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from io import StringIO
from typing import Any

import httpx2
import pytest

from dawacheck.core.config import Environment, Settings
from dawacheck.core.logging import configure_logging
from dawacheck.ocr.anthropic_client import AnthropicVisionExtractor, calculate_cost_usd
from dawacheck.ocr.schemas import EXTRACTION_JSON_SCHEMA, OcrProviderError


def _anthropic_ok(
    extraction: dict[str, Any],
    *,
    stop_reason: str = "end_turn",
    input_tokens: int = 2500,
    output_tokens: int = 400,
    cache_read: int = 0,
    cache_write: int = 0,
) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_test_01",
            "type": "message",
            "role": "assistant",
            "stop_reason": stop_reason,
            "content": [{"type": "text", "text": json.dumps(extraction)}],
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_creation_input_tokens": cache_write,
                "cache_read_input_tokens": cache_read,
            },
        },
    )


def test_calculate_cost_usd_exact_decimal_for_sonnet_and_haiku() -> None:
    sonnet = calculate_cost_usd(
        "claude-sonnet-5-5",
        input_tokens=2_500,
        output_tokens=500,
        cache_creation_input_tokens=600,
        cache_read_input_tokens=1_000,
    )
    # (2500*2 + 500*10 + 600*2.5 + 1000*0.2) / 1_000_000 = 0.011700
    assert sonnet == Decimal("0.011700")

    haiku = calculate_cost_usd(
        "claude-haiku-5-5",
        input_tokens=2_500,
        output_tokens=500,
    )
    # (2500*0.10 + 500*0.50) / 1_000_000 = 0.000500
    assert haiku == Decimal("0.000500")


def test_request_uses_output_config_format_prompt_cache_and_no_sampling_params() -> None:
    captured_requests: list[dict[str, Any]] = []
    captured_headers: list[dict[str, str]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        captured_requests.append(json.loads(request.content.decode("utf-8")))
        captured_headers.append(dict(request.headers))
        return _anthropic_ok(
            {
                "is_prescription": True,
                "lines": [
                    {
                        "raw_text": "Tab Metformin 500mg BD",
                        "extracted": {
                            "name": "Metformin",
                            "strength": "500mg",
                            "form": "tablet",
                            "frequency": "BD",
                            "duration": "30 days",
                        },
                        "confidence": 0.94,
                        "legibility": "clear",
                    }
                ],
            },
            input_tokens=2000,
            output_tokens=300,
        )

    extractor = AnthropicVisionExtractor(
        api_key="sk-ant-test-key",
        model="claude-sonnet-5-5",
        transport=httpx2.MockTransport(handler),
    )

    result = asyncio.run(
        extractor.extract(b"\xff\xd8\xffdummy-jpeg-bytes", prompt_version="ocr_v1")
    )

    assert len(captured_requests) == 1
    req = captured_requests[0]
    assert req["model"] == "claude-sonnet-5-5"
    assert req["output_config"] == {
        "format": {"type": "json_schema", "schema": EXTRACTION_JSON_SCHEMA}
    }
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    # Gate G8: no sampling parameters and no forced tool_choice.
    assert "temperature" not in req
    assert "top_p" not in req
    assert "top_k" not in req
    assert "tool_choice" not in req
    assert captured_headers[0]["x-api-key"] == "sk-ant-test-key"
    assert captured_headers[0]["anthropic-version"] == "2023-06-01"

    assert result.refused is False
    assert result.stop_reason == "end_turn"
    assert result.extraction is not None
    assert result.extraction.is_prescription is True
    assert len(result.extraction.lines) == 1
    assert result.extraction.lines[0].extracted.name == "Metformin"
    assert result.extraction.lines[0].confidence == Decimal("0.940")
    assert result.usage.cost_usd == Decimal("0.007000")


def test_refusal_never_retries_and_returns_clean_refused_result() -> None:
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(
            200,
            json={
                "id": "msg_refuse",
                "stop_reason": "refusal",
                "content": [{"type": "text", "text": "I cannot process this image."}],
                "usage": {"input_tokens": 2000, "output_tokens": 50},
            },
        )

    extractor = AnthropicVisionExtractor(
        api_key="sk-ant-test",
        transport=httpx2.MockTransport(handler),
    )
    result = asyncio.run(extractor.extract(b"\xff\xd8\xffimg"))

    assert calls == 1
    assert result.refused is True
    assert result.stop_reason == "refusal"
    assert result.extraction is None
    assert result.usage.cost_usd == Decimal("0.004500")


def test_max_tokens_retries_once_and_accumulates_billed_usage() -> None:
    seen_max_tokens: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_max_tokens.append(body["max_tokens"])
        if len(seen_max_tokens) == 1:
            return httpx2.Response(
                200,
                json={
                    "stop_reason": "max_tokens",
                    "content": [{"type": "text", "text": '{"is_prescription": true, "lines": ['}],
                    "usage": {"input_tokens": 2000, "output_tokens": 2048},
                },
            )
        return _anthropic_ok(
            {"is_prescription": True, "lines": []},
            stop_reason="end_turn",
            input_tokens=2000,
            output_tokens=200,
        )

    extractor = AnthropicVisionExtractor(
        api_key="sk-ant-test",
        transport=httpx2.MockTransport(handler),
    )
    result = asyncio.run(extractor.extract(b"\xff\xd8\xffimg"))

    assert seen_max_tokens == [2048, 4096]
    assert result.refused is False
    assert result.stop_reason == "end_turn"
    assert result.usage.input_tokens == 4000
    assert result.usage.output_tokens == 2248


def test_transient_429_and_503_retry_with_backoff_then_succeed() -> None:
    attempts = 0
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx2.Response(429, headers={"retry-after": "1.5"}, json={"error": "rate"})
        if attempts == 2:
            return httpx2.Response(503, json={"error": "overloaded"})
        return _anthropic_ok({"is_prescription": False, "lines": []})

    extractor = AnthropicVisionExtractor(
        api_key="sk-ant-test",
        max_retries=2,
        transport=httpx2.MockTransport(handler),
        sleep_fn=fake_sleep,
        jitter_fn=lambda base: base,
    )
    result = asyncio.run(extractor.extract(b"\xff\xd8\xffimg"))

    assert attempts == 3
    assert sleeps == [1.5, 1.0]
    assert result.extraction is not None
    assert result.extraction.is_prescription is False


def test_pydantic_length_cap_rejects_oversized_provider_text_without_logging_it() -> None:
    oversized_raw_text = "SentinelDrugNineNine " + ("x" * 250)

    def handler(request: httpx2.Request) -> httpx2.Response:
        return _anthropic_ok(
            {
                "is_prescription": True,
                "lines": [
                    {
                        "raw_text": oversized_raw_text,
                        "extracted": {
                            "name": "SentinelDrugNineNine",
                            "strength": "500mg",
                            "form": "tablet",
                            "frequency": None,
                            "duration": None,
                        },
                        "confidence": 0.9,
                        "legibility": "clear",
                    }
                ],
            }
        )

    stream = StringIO()
    configure_logging(Settings(_env_file=None, app_env=Environment.TEST), stream=stream)

    extractor = AnthropicVisionExtractor(
        api_key="unit-test-key",
        transport=httpx2.MockTransport(handler),
    )
    with pytest.raises(OcrProviderError):
        asyncio.run(extractor.extract(b"\xff\xd8\xffIMAGE_PAYLOAD_BLOCK_MARKER"))

    logged = stream.getvalue()
    assert "ocr.schema_validation_failed" in logged
    assert "SentinelDrugNineNine" not in logged
    assert "IMAGE_PAYLOAD_BLOCK_MARKER" not in logged
    assert "unit-test-key" not in logged


def test_happy_path_logs_only_metadata_never_content_or_image_bytes() -> None:
    stream = StringIO()
    configure_logging(Settings(_env_file=None, app_env=Environment.TEST), stream=stream)

    def handler(request: httpx2.Request) -> httpx2.Response:
        return _anthropic_ok(
            {
                "is_prescription": True,
                "lines": [
                    {
                        "raw_text": "Tab UniqueSentinelDrug 500mg",
                        "extracted": {
                            "name": "UniqueSentinelDrug",
                            "strength": "500mg",
                            "form": "tablet",
                            "frequency": "BD",
                            "duration": None,
                        },
                        "confidence": 0.91,
                        "legibility": "clear",
                    }
                ],
            },
            input_tokens=1500,
            output_tokens=200,
        )

    extractor = AnthropicVisionExtractor(
        api_key="sk-ant-test",
        transport=httpx2.MockTransport(handler),
    )
    asyncio.run(extractor.extract(b"\xff\xd8\xffIMAGE_PAYLOAD_SENTINEL"))

    logged = stream.getvalue()
    assert "ocr.extract" in logged
    assert '"input_tokens": 1500' in logged
    assert '"output_tokens": 200' in logged
    assert '"cost_usd": "0.005000"' in logged
    assert "UniqueSentinelDrug" not in logged
    assert "IMAGE_PAYLOAD_SENTINEL" not in logged


def test_concurrency_semaphore_caps_parallel_inflight_calls() -> None:
    in_flight = 0
    peak_in_flight = 0

    async def slow_handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal in_flight, peak_in_flight
        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        await asyncio.sleep(0.03)
        in_flight -= 1
        return _anthropic_ok({"is_prescription": False, "lines": []})

    async def _run() -> None:
        extractor = AnthropicVisionExtractor(
            api_key="sk-ant-test",
            max_concurrency=2,
            transport=httpx2.MockTransport(slow_handler),
        )
        await asyncio.gather(*(extractor.extract(b"\xff\xd8\xffimg") for _ in range(6)))

    asyncio.run(_run())
    assert peak_in_flight == 2
