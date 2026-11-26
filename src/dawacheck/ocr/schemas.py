"""OCR extraction schemas, Anthropic JSON Schema, errors and `VisionExtractor` port.

Anthropic's `output_config.format` (`type: "json_schema"`) guarantees structural
conformance when `stop_reason == "end_turn"`, but does not enforce `maxLength`
or numeric bounds (SPEC §5, Gate G8). Those limits are enforced here in Pydantic
immediately after parsing every provider response.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

Legibility = Literal["clear", "partially_illegible", "illegible"]
StopReason = Literal["end_turn", "max_tokens", "refusal", "stop_sequence", "other"]

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")
_CONFIDENCE_QUANT = Decimal("0.001")

# JSON Schema passed to Anthropic Messages API `output_config.format`.
# Intentionally omits `maxLength` and `minimum`/`maximum` (unsupported by
# Anthropic constrained decoding) and uses 5 nullable string unions (well below
# Anthropic's 16-union limit).
EXTRACTION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["is_prescription", "lines"],
    "properties": {
        "is_prescription": {"type": "boolean"},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["raw_text", "extracted", "confidence", "legibility"],
                "properties": {
                    "raw_text": {"type": "string"},
                    "extracted": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["name", "strength", "form", "frequency", "duration"],
                        "properties": {
                            "name": {"type": ["string", "null"]},
                            "strength": {"type": ["string", "null"]},
                            "form": {"type": ["string", "null"]},
                            "frequency": {"type": ["string", "null"]},
                            "duration": {"type": ["string", "null"]},
                        },
                    },
                    "confidence": {"type": "number"},
                    "legibility": {
                        "type": "string",
                        "enum": ["clear", "partially_illegible", "illegible"],
                    },
                },
            },
        },
    },
}


def _clean_text(value: str) -> str:
    cleaned = _CONTROL_CHARS.sub(" ", value).strip()
    return " ".join(cleaned.split())


class ExtractedMedicine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=120)
    strength: str | None = Field(default=None, max_length=64)
    form: str | None = Field(default=None, max_length=64)
    frequency: str | None = Field(default=None, max_length=40)
    duration: str | None = Field(default=None, max_length=40)

    @field_validator("name", "strength", "form", "frequency", "duration", mode="before")
    @classmethod
    def _sanitize_optional_str(cls, value: Any) -> Any:
        if value is None or not isinstance(value, str):
            return value
        cleaned = _clean_text(value)
        return cleaned or None


class ExtractedLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_text: str = Field(min_length=1, max_length=200)
    extracted: ExtractedMedicine
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    legibility: Legibility

    @field_validator("raw_text", mode="before")
    @classmethod
    def _sanitize_raw_text(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        return _clean_text(value)

    @field_validator("confidence", mode="before")
    @classmethod
    def _quantize_confidence(cls, value: Any) -> Decimal:
        if isinstance(value, bool):
            raise ValueError("confidence must be numeric, not boolean")
        try:
            dec = value if isinstance(value, Decimal) else Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError("confidence must be a valid decimal number") from exc
        if not dec.is_finite():
            raise ValueError("confidence must be finite")
        return dec.quantize(_CONFIDENCE_QUANT, rounding=ROUND_HALF_UP)


class ExtractionOutput(BaseModel):
    """Structured output validated strictly by Pydantic after provider decoding."""

    model_config = ConfigDict(extra="forbid")

    is_prescription: bool
    lines: list[ExtractedLine] = Field(default_factory=list, max_length=25)


@dataclass(frozen=True, slots=True)
class VisionUsage:
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    cost_usd: Decimal = Decimal("0.000000")


@dataclass(frozen=True, slots=True)
class VisionResult:
    extraction: ExtractionOutput | None
    stop_reason: StopReason
    refused: bool
    model: str
    prompt_version: str
    latency_ms: int
    usage: VisionUsage


class VisionExtractor(Protocol):
    """Provider-agnostic interface for prescription image transcription."""

    async def extract(
        self,
        image_bytes: bytes,
        *,
        media_type: str = "image/jpeg",
        prompt_version: str = "ocr_v1",
    ) -> VisionResult: ...


# --- OCR domain/runtime errors (safe for RFC 9457 mapping; never echo PHI) ---


class OcrError(Exception):
    """Base error for prescription OCR operations."""


class ImageValidationError(OcrError):
    """Uploaded bytes failed size, magic-byte, decompression-bomb, or decode checks."""


class TurnstileVerificationError(OcrError):
    """Cloudflare Turnstile human-verification check failed."""


class OcrRateLimitError(OcrError):
    """Client exceeded per-client hourly or daily OCR scan quota."""

    def __init__(
        self,
        *,
        window: Literal["hourly", "daily"],
        limit: int,
        remaining: int,
        reset_after_seconds: int,
    ) -> None:
        super().__init__(
            "Prescription scan limit reached. You can still search for medicines manually."
        )
        self.window = window
        self.limit = limit
        self.remaining = remaining
        self.reset_after_seconds = reset_after_seconds


class OcrDisabledError(OcrError):
    """OCR kill-switch is active or no provider key is configured."""

    def __init__(self, *, retry_after_seconds: int = 3600) -> None:
        super().__init__(
            "Prescription scanning is temporarily unavailable. "
            "Please type the medicine name in search instead."
        )
        self.retry_after_seconds = retry_after_seconds


class OcrBudgetExhaustedError(OcrError):
    """Global UTC daily OCR spend cap has been reached."""

    def __init__(self, *, retry_after_seconds: int) -> None:
        super().__init__(
            "Today's prescription scanning capacity has been reached. "
            "You can still search and compare medicines manually."
        )
        self.retry_after_seconds = max(60, retry_after_seconds)


class OcrProviderError(OcrError):
    """Upstream vision provider timed out, errored, or returned unusable output."""

    def __init__(
        self,
        message: str = (
            "We could not read this prescription image right now. "
            "Please try again or type the medicine name manually."
        ),
        *,
        retry_after_seconds: int = 30,
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
