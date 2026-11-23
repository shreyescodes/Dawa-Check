"""Meta & data-freshness endpoint: `GET /v1/meta/freshness`."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from dawacheck.api.caching import cached_json_response
from dawacheck.api.v1.mappers import map_freshness
from dawacheck.api.v1.schemas import PROBLEM_RESPONSES, FreshnessResponse
from dawacheck.services.catalog import CatalogProtocol

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get(
    "/freshness",
    response_model=FreshnessResponse,
    responses=PROBLEM_RESPONSES,
    summary="Per-source last-updated timestamps, row counts and licences",
)
async def get_freshness(request: Request) -> Response:
    catalog: CatalogProtocol = request.app.state.catalog
    freshness = await catalog.get_freshness()
    return cached_json_response(request, map_freshness(freshness))
