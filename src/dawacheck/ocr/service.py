"""Prescription OCR orchestration service (SPEC §5).

Enforces the exact order of operations for every scan:
1. Kill-switch & extractor availability -> 503 fallback to manual search
2. Cloudflare Turnstile check -> 403 rejection
3. Per-client hourly/daily quota on salted hashed IP -> 429 with Retry-After
4. Global UTC daily USD spend budget -> 503 with Retry-After
5. In-memory Pillow hardening (magic bytes, bomb cap, EXIF strip, resize) -> 422
6. Vision extraction via `VisionExtractor` (records actual USD spend immediately)
7. Deterministic DB grounding + abstention (`requires_confirmation = True`)

Nothing is written to disk, database, caches or logs containing PHI/image bytes.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Protocol

from dawacheck.core.config import Settings
from dawacheck.core.logging import get_logger
from dawacheck.ocr.controls import (
    AllowAllTurnstileVerifier,
    InMemoryOcrBudgetTracker,
    InMemoryOcrClientLimiter,
    OcrBudgetTracker,
    OcrClientLimiter,
    OcrRateLimitDecision,
    TurnstileVerifier,
    hash_ocr_client_key,
)
from dawacheck.ocr.grounding import CandidateSearchProtocol, GroundedLine, PrescriptionGrounder
from dawacheck.ocr.hardening import harden_image
from dawacheck.ocr.schemas import (
    OcrBudgetExhaustedError,
    OcrDisabledError,
    OcrRateLimitError,
    TurnstileVerificationError,
    VisionExtractor,
)

log = get_logger(__name__)

OCR_PRIVACY_NOTICE_EN = (
    "Your prescription photo is processed in memory and never stored by DawaCheck. "
    "To read the medicine lines, the cleaned image (with camera EXIF/GPS metadata removed) "
    "is sent to Anthropic's API outside India; under Anthropic's default commercial terms, "
    "API inputs are automatically deleted within 30 days unless flagged by safety systems."
)


@dataclass(frozen=True, slots=True)
class PrescriptionParseDTO:
    is_prescription: bool
    refused: bool
    fallback_to_manual: bool
    lines: tuple[GroundedLine, ...]
    model: str
    prompt_version: str
    rate_limit: OcrRateLimitDecision
    privacy_notice: str = OCR_PRIVACY_NOTICE_EN


class OcrServiceProtocol(Protocol):
    async def parse_prescription(
        self,
        image_bytes: bytes,
        *,
        turnstile_token: str,
        client_ip: str,
    ) -> PrescriptionParseDTO: ...


class OcrService:
    """Stateless, privacy-preserving prescription OCR orchestrator."""

    def __init__(
        self,
        settings: Settings,
        *,
        search_provider: CandidateSearchProtocol,
        extractor: VisionExtractor | None,
        turnstile: TurnstileVerifier | None = None,
        client_limiter: OcrClientLimiter | None = None,
        budget_tracker: OcrBudgetTracker | None = None,
        grounder: PrescriptionGrounder | None = None,
    ) -> None:
        self._settings = settings
        self._extractor = extractor
        self._turnstile = turnstile or AllowAllTurnstileVerifier()
        self._client_limiter = client_limiter or InMemoryOcrClientLimiter()
        self._budget_tracker = budget_tracker or InMemoryOcrBudgetTracker()
        self._grounder = grounder or PrescriptionGrounder(search_provider)

    async def parse_prescription(
        self,
        image_bytes: bytes,
        *,
        turnstile_token: str,
        client_ip: str,
    ) -> PrescriptionParseDTO:
        if not self._settings.ocr_enabled or self._extractor is None:
            log.info("ocr.unavailable", ocr_enabled=self._settings.ocr_enabled)
            raise OcrDisabledError()

        turnstile_result = await self._turnstile.verify(turnstile_token, remote_ip=client_ip)
        if not turnstile_result.ok:
            raise TurnstileVerificationError(
                "Human verification failed. Please refresh and try again, "
                "or search for your medicine manually."
            )

        hashed_key = hash_ocr_client_key(
            client_ip, self._settings.rate_limit_salt.get_secret_value()
        )
        rate_decision = await self._client_limiter.check_and_consume(
            hashed_key,
            hourly_limit=self._settings.ocr_client_limit_hourly,
            daily_limit=self._settings.ocr_client_limit_daily,
        )
        if not rate_decision.allowed:
            log.info(
                "ocr.client_rate_limited",
                window=rate_decision.window,
                limit=rate_decision.limit,
            )
            raise OcrRateLimitError(
                window=rate_decision.window,
                limit=rate_decision.limit,
                remaining=rate_decision.remaining,
                reset_after_seconds=rate_decision.reset_after_seconds,
            )

        budget = await self._budget_tracker.check_available(self._settings.ocr_daily_budget_usd)
        if not budget.allowed:
            log.warning(
                "ocr.daily_budget_exhausted",
                spent_usd=format(budget.spent_usd, "f"),
                budget_usd=format(self._settings.ocr_daily_budget_usd, "f"),
            )
            raise OcrBudgetExhaustedError(retry_after_seconds=budget.retry_after_seconds)

        # Decode, verify magic bytes/dimensions and strip EXIF in RAM off the event loop.
        hardened = await asyncio.to_thread(harden_image, image_bytes)

        vision_result = await self._extractor.extract(
            hardened.data,
            media_type=hardened.media_type,
            prompt_version=self._settings.ocr_prompt_version,
        )

        # Record spend even on refusals: Anthropic bills refused calls.
        await self._budget_tracker.record_spend(vision_result.usage.cost_usd)

        if vision_result.refused or vision_result.extraction is None:
            return PrescriptionParseDTO(
                is_prescription=False,
                refused=True,
                fallback_to_manual=True,
                lines=(),
                model=vision_result.model,
                prompt_version=vision_result.prompt_version,
                rate_limit=rate_decision,
            )

        extraction = vision_result.extraction
        if not extraction.is_prescription:
            return PrescriptionParseDTO(
                is_prescription=False,
                refused=False,
                fallback_to_manual=True,
                lines=(),
                model=vision_result.model,
                prompt_version=vision_result.prompt_version,
                rate_limit=rate_decision,
            )

        grounded_lines = tuple(
            [await self._grounder.ground_line(line) for line in extraction.lines]
        )
        return PrescriptionParseDTO(
            is_prescription=True,
            refused=False,
            fallback_to_manual=len(grounded_lines) == 0,
            lines=grounded_lines,
            model=vision_result.model,
            prompt_version=vision_result.prompt_version,
            rate_limit=rate_decision,
        )
