"""Search endpoint: `GET /v1/search`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from dawacheck.api.caching import cached_json_response
from dawacheck.api.v1.mappers import map_search_page
from dawacheck.api.v1.schemas import PROBLEM_RESPONSES, CursorQuery, SearchResponse
from dawacheck.domain.search import parse_search_query
from dawacheck.services.ports import SearchProvider

router = APIRouter(tags=["search"])


@router.get(
    "/search",
    response_model=SearchResponse,
    responses=PROBLEM_RESPONSES,
    summary="Search medicines by ingredient, strength or brand name",
)
async def search_medicines(
    request: Request,
    q: Annotated[
        str,
        Query(
            min_length=1,
            max_length=120,
            pattern=r"^[^\x00-\x1f\x7f]+$",
            description="Medicine name, salt or strength (typo-tolerant).",
        ),
    ],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: CursorQuery = None,
) -> Response:
    provider: SearchProvider = request.app.state.search_provider
    page = await provider.search(q, limit=limit, cursor=cursor)
    normalized = parse_search_query(q).normalized
    return cached_json_response(request, map_search_page(normalized, page))
