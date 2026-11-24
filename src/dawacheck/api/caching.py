"""HTTP caching helpers: ETag generation, conditional 304 and Cache-Control headers."""

from __future__ import annotations

import hashlib

from fastapi import Request, Response
from pydantic import BaseModel

PUBLIC_CACHE_CONTROL = "public, max-age=60, s-maxage=300, stale-while-revalidate=3600"
NO_STORE_CACHE_CONTROL = "no-store"


def compute_etag(payload: bytes) -> str:
    digest = hashlib.sha256(payload).hexdigest()[:24]
    return f'"{digest}"'


def _matches_if_none_match(header_value: str | None, etag: str) -> bool:
    if not header_value:
        return False
    target = etag.removeprefix("W/").strip()
    for raw_tag in header_value.split(","):
        candidate = raw_tag.strip()
        if candidate == "*":
            return True
        if candidate.removeprefix("W/").strip() == target:
            return True
    return False


def cached_json_response(
    request: Request,
    model: BaseModel,
    *,
    cache_control: str = PUBLIC_CACHE_CONTROL,
) -> Response:
    """Serialize a Pydantic model with an ETag and return 304 if `If-None-Match` matches."""
    body = model.model_dump_json().encode("utf-8")
    etag = compute_etag(body)
    headers = {
        "ETag": etag,
        "Cache-Control": cache_control,
        "Vary": "Accept-Encoding",
    }
    if _matches_if_none_match(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=body, status_code=200, media_type="application/json", headers=headers)
