"""Error responses as RFC 9457 problem details (`application/problem+json`).

Two things are never sent to a client: internal detail (exception messages,
hostnames, stack traces) and the user's own input, which may be a medicine name
or text extracted from a prescription.
"""

from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from dawacheck.api.rate_limit import RateLimitExceededError, rate_limit_headers
from dawacheck.ocr.schemas import (
    ImageValidationError,
    OcrBudgetExhaustedError,
    OcrDisabledError,
    OcrProviderError,
    OcrRateLimitError,
    TurnstileVerificationError,
)
from dawacheck.services.analysis import AnalysisItemNotFoundError, AnalysisValidationError
from dawacheck.services.cursor import InvalidCursorError

PROBLEM_JSON = "application/problem+json"
REQUEST_ID_HEADER = "X-Request-ID"

# RFC 9110 names, fixed here so they do not vary with the Python version.
_TITLES = {422: "Unprocessable Content"}


def _title(status: int) -> str:
    return _TITLES.get(status) or HTTPStatus(status).phrase


def problem(
    request: Request,
    status: int,
    *,
    detail: str | None = None,
    extra: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {"type": "about:blank", "title": _title(status), "status": status}
    if detail:
        body["detail"] = detail
    response_headers = dict(headers or {})
    request_id = getattr(request.state, "request_id", None)
    if request_id:
        body["request_id"] = request_id
        response_headers[REQUEST_ID_HEADER] = request_id
    if extra:
        body.update(extra)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=response_headers)


async def _http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101  # registered for this type only
    detail: str | None = exc.detail if isinstance(exc.detail, str) else None
    if detail == _title(exc.status_code) or detail == HTTPStatus(exc.status_code).phrase:
        detail = None  # the framework default only repeats the title
    return problem(request, exc.status_code, detail=detail, headers=exc.headers)


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101  # registered for this type only
    # Keep where and why; drop `input` and `ctx`, which repeat what the user sent.
    errors = [
        {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]
    return problem(request, 422, extra={"errors": errors})


async def _rate_limited(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RateLimitExceededError)  # noqa: S101
    return problem(
        request,
        429,
        detail="Too many requests. Please wait before trying again.",
        headers=rate_limit_headers(exc.decision),
    )


async def _invalid_cursor(request: Request, exc: Exception) -> JSONResponse:
    return problem(request, 422, detail="Invalid pagination cursor.")


async def _analysis_validation(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AnalysisValidationError)  # noqa: S101
    return problem(request, 422, detail=str(exc))


async def _analysis_not_found(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AnalysisItemNotFoundError)  # noqa: S101
    return problem(request, 404, detail=str(exc))


async def _ocr_image_invalid(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ImageValidationError)  # noqa: S101
    return problem(request, 422, detail=str(exc), headers={"Cache-Control": "no-store"})


async def _ocr_turnstile_failed(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, TurnstileVerificationError)  # noqa: S101
    return problem(request, 403, detail=str(exc), headers={"Cache-Control": "no-store"})


async def _ocr_rate_limited(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, OcrRateLimitError)  # noqa: S101
    headers = {
        "Cache-Control": "no-store",
        "Retry-After": str(exc.reset_after_seconds),
        "X-OCR-RateLimit-Limit": str(exc.limit),
        "X-OCR-RateLimit-Remaining": str(exc.remaining),
        "X-OCR-RateLimit-Reset": str(exc.reset_after_seconds),
    }
    return problem(request, 429, detail=str(exc), headers=headers)


async def _ocr_unavailable(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(  # noqa: S101
        exc, (OcrDisabledError, OcrBudgetExhaustedError, OcrProviderError)
    )
    headers = {
        "Cache-Control": "no-store",
        "Retry-After": str(exc.retry_after_seconds),
    }
    return problem(request, 503, detail=str(exc), headers=headers)


async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
    # Already logged with its request ID by RequestContextMiddleware.
    return problem(request, 500)


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(RateLimitExceededError, _rate_limited)
    app.add_exception_handler(InvalidCursorError, _invalid_cursor)
    app.add_exception_handler(AnalysisValidationError, _analysis_validation)
    app.add_exception_handler(AnalysisItemNotFoundError, _analysis_not_found)
    app.add_exception_handler(ImageValidationError, _ocr_image_invalid)
    app.add_exception_handler(TurnstileVerificationError, _ocr_turnstile_failed)
    app.add_exception_handler(OcrRateLimitError, _ocr_rate_limited)
    app.add_exception_handler(OcrDisabledError, _ocr_unavailable)
    app.add_exception_handler(OcrBudgetExhaustedError, _ocr_unavailable)
    app.add_exception_handler(OcrProviderError, _ocr_unavailable)
    app.add_exception_handler(Exception, _unhandled)
