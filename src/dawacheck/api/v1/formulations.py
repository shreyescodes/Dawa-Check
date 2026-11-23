"""Formulation endpoints: `GET /v1/formulations/{id}` and `/products`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response

from dawacheck.api.caching import cached_json_response
from dawacheck.api.v1.mappers import map_formulation, map_formulation_products
from dawacheck.api.v1.schemas import (
    MAX_PG_INT32,
    PROBLEM_RESPONSES,
    CursorQuery,
    FormulationDetailResponse,
    FormulationProductsResponse,
)
from dawacheck.services.catalog import CatalogProtocol

router = APIRouter(prefix="/formulations", tags=["formulations"])


@router.get(
    "/{formulation_id}",
    response_model=FormulationDetailResponse,
    responses=PROBLEM_RESPONSES,
    summary="Formulation details, NPPA ceiling price and cautions",
)
async def get_formulation(
    request: Request,
    formulation_id: Annotated[int, Path(ge=1, le=MAX_PG_INT32)],
) -> Response:
    catalog: CatalogProtocol = request.app.state.catalog
    detail = await catalog.get_formulation(formulation_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Formulation not found.")
    return cached_json_response(request, map_formulation(detail))


@router.get(
    "/{formulation_id}/products",
    response_model=FormulationProductsResponse,
    responses=PROBLEM_RESPONSES,
    summary="Verified products matching a formulation",
)
async def get_formulation_products(
    request: Request,
    formulation_id: Annotated[int, Path(ge=1, le=MAX_PG_INT32)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: CursorQuery = None,
) -> Response:
    catalog: CatalogProtocol = request.app.state.catalog
    page = await catalog.get_formulation_products(formulation_id, limit=limit, cursor=cursor)
    if page is None:
        raise HTTPException(status_code=404, detail="Formulation not found.")
    return cached_json_response(request, map_formulation_products(page))
