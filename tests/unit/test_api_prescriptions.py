"""API unit tests for `POST /v1/prescriptions/parse` (controls, fallback, privacy)."""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO, StringIO

from PIL import Image

from dawacheck.core.config import Environment, Settings
from dawacheck.core.logging import configure_logging
from dawacheck.ocr.controls import (
    AllowAllTurnstileVerifier,
    InMemoryOcrBudgetTracker,
    InMemoryOcrClientLimiter,
    TurnstileResult,
)
from dawacheck.ocr.schemas import (
    ExtractedLine,
    ExtractedMedicine,
    ExtractionOutput,
    VisionResult,
    VisionUsage,
)
from tests.unit.api_support import FakeVisionExtractor, make_client


def _sample_jpeg() -> bytes:
    img = Image.new("RGB", (600, 400), (255, 255, 255))
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue()


class _RejectTurnstile:
    async def verify(self, token: str, *, remote_ip: str | None = None) -> TurnstileResult:
        return TurnstileResult(ok=False, error_codes=("invalid-input-response",))


def test_parse_prescription_happy_path_grounds_and_sets_no_store() -> None:
    cfg = Settings(_env_file=None, app_env=Environment.TEST)
    client = make_client(cfg, vision_extractor=FakeVisionExtractor())

    resp = client.post(
        "/v1/prescriptions/parse",
        files={"image": ("rx.jpg", _sample_jpeg(), "image/jpeg")},
        data={"turnstile_token": "dev-token"},
    )

    assert resp.status_code == 200, resp.text
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["x-ocr-ratelimit-limit"] == "5"
    assert resp.headers["x-ocr-ratelimit-remaining"] == "4"

    body = resp.json()
    assert body["status"] == "completed"
    assert body["is_prescription"] is True
    assert body["refused"] is False
    assert body["fallback_to_manual"] is False
    assert "Anthropic" in body["privacy_notice"]
    assert "30 days" in body["privacy_notice"]
    assert "outside India" in body["privacy_notice"]
    assert body["disclaimer"]
    assert len(body["lines"]) == 1

    line = body["lines"][0]
    assert line["requires_confirmation"] is True
    assert line["abstained"] is False
    assert line["suggested_candidate_index"] == 0
    assert line["candidates"][0]["formulation_id"] == 1


def test_parse_prescription_refusal_degrades_cleanly_to_manual() -> None:
    cfg = Settings(_env_file=None, app_env=Environment.TEST)
    refusing = FakeVisionExtractor(
        result=VisionResult(
            extraction=None,
            stop_reason="refusal",
            refused=True,
            model="fake-vision",
            prompt_version="ocr_v1",
            latency_ms=25,
            usage=VisionUsage(input_tokens=1000, output_tokens=20, cost_usd=Decimal("0.002200")),
        )
    )
    client = make_client(cfg, vision_extractor=refusing)

    resp = client.post(
        "/v1/prescriptions/parse",
        files={"image": ("rx.jpg", _sample_jpeg(), "image/jpeg")},
        data={"turnstile_token": "tok"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["refused"] is True
    assert body["fallback_to_manual"] is True
    assert body["lines"] == []


def test_parse_prescription_non_prescription_returns_manual_fallback() -> None:
    cfg = Settings(_env_file=None, app_env=Environment.TEST)
    non_rx = FakeVisionExtractor(
        result=VisionResult(
            extraction=ExtractionOutput(is_prescription=False, lines=[]),
            stop_reason="end_turn",
            refused=False,
            model="fake-vision",
            prompt_version="ocr_v1",
            latency_ms=20,
            usage=VisionUsage(input_tokens=1000, output_tokens=30, cost_usd=Decimal("0.002300")),
        )
    )
    client = make_client(cfg, vision_extractor=non_rx)

    resp = client.post(
        "/v1/prescriptions/parse",
        files={"image": ("lab.jpg", _sample_jpeg(), "image/jpeg")},
        data={"turnstile_token": "tok"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_prescription"] is False
    assert body["refused"] is False
    assert body["fallback_to_manual"] is True
    assert body["lines"] == []


def test_parse_prescription_rejects_non_image_with_422_problem_json() -> None:
    cfg = Settings(_env_file=None, app_env=Environment.TEST)
    client = make_client(cfg, vision_extractor=FakeVisionExtractor())

    resp = client.post(
        "/v1/prescriptions/parse",
        files={"image": ("patient-secret.jpg", b"%PDF-1.7 fake pdf content", "image/jpeg")},
        data={"turnstile_token": "tok"},
    )
    assert resp.status_code == 422
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.headers["cache-control"] == "no-store"
    assert "patient-secret" not in resp.text
    assert "%PDF" not in resp.text


def test_kill_switch_disables_ocr_with_503_while_read_routes_stay_200() -> None:
    cfg = Settings(_env_file=None, app_env=Environment.TEST, ocr_enabled=False)
    client = make_client(cfg, vision_extractor=FakeVisionExtractor())

    ocr_resp = client.post(
        "/v1/prescriptions/parse",
        files={"image": ("rx.jpg", _sample_jpeg(), "image/jpeg")},
        data={"turnstile_token": "tok"},
    )
    assert ocr_resp.status_code == 503
    assert ocr_resp.headers["content-type"].startswith("application/problem+json")
    assert int(ocr_resp.headers["retry-after"]) >= 60

    # Non-OCR read routes stay completely healthy.
    assert client.get("/healthz").status_code == 200
    assert client.get("/v1/search?q=metformin").status_code == 200


def test_daily_budget_exhaustion_returns_503_with_retry_after_and_keeps_search_up() -> None:
    cfg = Settings(
        _env_file=None,
        app_env=Environment.TEST,
        ocr_daily_budget_usd=Decimal("0.010000"),
    )
    budget = InMemoryOcrBudgetTracker()
    expensive_extractor = FakeVisionExtractor(cost_usd=Decimal("0.012000"))
    client = make_client(
        cfg,
        vision_extractor=expensive_extractor,
        ocr_budget_tracker=budget,
    )

    first = client.post(
        "/v1/prescriptions/parse",
        files={"image": ("rx.jpg", _sample_jpeg(), "image/jpeg")},
        data={"turnstile_token": "tok"},
    )
    assert first.status_code == 200

    second = client.post(
        "/v1/prescriptions/parse",
        files={"image": ("rx.jpg", _sample_jpeg(), "image/jpeg")},
        data={"turnstile_token": "tok"},
    )
    assert second.status_code == 503
    assert second.headers["content-type"].startswith("application/problem+json")
    assert int(second.headers["retry-after"]) >= 60
    assert "manually" in second.json()["detail"].lower()

    # Search remains unaffected.
    assert client.get("/v1/search?q=metformin").status_code == 200


def test_per_client_ocr_rate_limit_returns_429_with_retry_after() -> None:
    cfg = Settings(
        _env_file=None,
        app_env=Environment.TEST,
        ocr_client_limit_hourly=2,
        ocr_client_limit_daily=20,
    )
    client = make_client(
        cfg,
        vision_extractor=FakeVisionExtractor(),
        ocr_client_limiter=InMemoryOcrClientLimiter(),
    )

    for _ in range(2):
        ok = client.post(
            "/v1/prescriptions/parse",
            files={"image": ("rx.jpg", _sample_jpeg(), "image/jpeg")},
            data={"turnstile_token": "tok"},
        )
        assert ok.status_code == 200

    limited = client.post(
        "/v1/prescriptions/parse",
        files={"image": ("rx.jpg", _sample_jpeg(), "image/jpeg")},
        data={"turnstile_token": "tok"},
    )
    assert limited.status_code == 429
    assert limited.headers["content-type"].startswith("application/problem+json")
    assert int(limited.headers["retry-after"]) > 0
    assert limited.headers["x-ocr-ratelimit-remaining"] == "0"


def test_turnstile_rejection_returns_403_problem_json() -> None:
    cfg = Settings(_env_file=None, app_env=Environment.TEST)
    client = make_client(
        cfg,
        vision_extractor=FakeVisionExtractor(),
        turnstile_verifier=_RejectTurnstile(),
    )
    resp = client.post(
        "/v1/prescriptions/parse",
        files={"image": ("rx.jpg", _sample_jpeg(), "image/jpeg")},
        data={"turnstile_token": "forged-token"},
    )
    assert resp.status_code == 403
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert "forged-token" not in resp.text


def test_parse_prescription_never_logs_filename_extracted_text_or_image_bytes() -> None:
    stream = StringIO()
    cfg = Settings(_env_file=None, app_env=Environment.TEST)
    configure_logging(cfg, stream=stream)

    sentinel_extractor = FakeVisionExtractor(
        result=VisionResult(
            extraction=ExtractionOutput(
                is_prescription=True,
                lines=[
                    ExtractedLine(
                        raw_text="Tab Metformin 500mg SecretSentinelLine",
                        extracted=ExtractedMedicine(
                            name="Metformin",
                            strength="500mg",
                            form="tablet",
                        ),
                        confidence=Decimal("0.930"),
                        legibility="clear",
                    )
                ],
            ),
            stop_reason="end_turn",
            refused=False,
            model="fake-vision",
            prompt_version="ocr_v1",
            latency_ms=10,
            usage=VisionUsage(input_tokens=1000, output_tokens=100, cost_usd=Decimal("0.003000")),
        )
    )
    client = make_client(
        cfg,
        vision_extractor=sentinel_extractor,
        turnstile_verifier=AllowAllTurnstileVerifier(),
    )
    resp = client.post(
        "/v1/prescriptions/parse",
        files={"image": ("patient-rahul-sharma-private.jpg", _sample_jpeg(), "image/jpeg")},
        data={"turnstile_token": "turnstile-secret-tok-777"},
    )
    assert resp.status_code == 200

    logged = stream.getvalue()
    assert "patient-rahul-sharma-private" not in logged
    assert "SecretSentinelLine" not in logged
    assert "turnstile-secret-tok-777" not in logged
    assert "Metformin" not in logged
