"""Prescription OCR endpoint: `POST /v1/prescriptions/parse` (SPEC §5 & §6).

Ephemeral, memory-only, `Cache-Control: no-store`. Never persists images,
filenames, or extracted text to disk, database, caches or logs.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, Request, Response, UploadFile

from dawacheck.api.v1.mappers import map_prescription_parse
from dawacheck.api.v1.schemas import OCR_PROBLEM_RESPONSES, PrescriptionParseResponse
from dawacheck.ocr.hardening import MAX_UPLOAD_BYTES
from dawacheck.ocr.schemas import ImageValidationError
from dawacheck.ocr.service import OcrServiceProtocol

router = APIRouter(tags=["prescriptions"])


@router.post(
    "/prescriptions/parse",
    response_model=PrescriptionParseResponse,
    responses=OCR_PROBLEM_RESPONSES,
    summary="Extract and ground medicine lines from a prescription photo (ephemeral, never stored)",
)
async def parse_prescription(
    request: Request,
    response: Response,
    image: Annotated[
        UploadFile,
        File(description="Prescription photo (JPEG, PNG, or WebP, max 8 MB)."),
    ],
    turnstile_token: Annotated[
        str,
        Form(
            max_length=2048,
            description="Cloudflare Turnstile verification token.",
        ),
    ] = "",
) -> PrescriptionParseResponse:
    response.headers["Cache-Control"] = "no-store"

    # Read at most MAX_UPLOAD_BYTES + 1 byte in memory so oversized uploads fail
    # fast without buffering arbitrary payloads. Never log filename or content.
    try:
        raw_bytes = await image.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await image.close()

    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ImageValidationError("Image exceeds the 8 MB upload limit.")

    service: OcrServiceProtocol = request.app.state.ocr_service
    client_ip = request.client.host if request.client is not None else "unknown"
    result = await service.parse_prescription(
        raw_bytes,
        turnstile_token=turnstile_token,
        client_ip=client_ip,
    )
    response.headers["X-OCR-RateLimit-Limit"] = str(result.rate_limit.limit)
    response.headers["X-OCR-RateLimit-Remaining"] = str(result.rate_limit.remaining)
    response.headers["X-OCR-RateLimit-Reset"] = str(result.rate_limit.reset_after_seconds)
    return map_prescription_parse(result)
