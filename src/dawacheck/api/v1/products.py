"""Product endpoints: `GET /v1/products/{id}` and `/alternatives`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response

from dawacheck.api.caching import cached_json_response
from dawacheck.api.v1.mappers import map_product_alternatives, map_product_detail
from dawacheck.api.v1.schemas import (
    MAX_PG_INT32,
    PROBLEM_RESPONSES,
    CursorQuery,
    ProductAlternativesResponse,
    ProductDetailResponse,
)
from dawacheck.services.catalog import CatalogProtocol

router = APIRouter(prefix="/products", tags=["products"])


@router.get(
    "/{product_id}",
    response_model=ProductDetailResponse,
    responses=PROBLEM_RESPONSES,
    summary="Product details and official MRP history",
)
async def get_product(
    request: Request,
    product_id: Annotated[int, Path(ge=1, le=MAX_PG_INT32)],
) -> Response:
    catalog: CatalogProtocol = request.app.state.catalog
    detail = await catalog.get_product(product_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    return cached_json_response(request, map_product_detail(detail))


@router.get(
    "/{product_id}/alternatives",
    response_model=ProductAlternativesResponse,
    responses=PROBLEM_RESPONSES,
    summary="Tier A substitutes and Tier B related products",
)
async def get_product_alternatives(
    request: Request,
    product_id: Annotated[int, Path(ge=1, le=MAX_PG_INT32)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: CursorQuery = None,
) -> Response:
    catalog: CatalogProtocol = request.app.state.catalog
    page = await catalog.get_product_alternatives(product_id, limit=limit, cursor=cursor)
    if page is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    return cached_json_response(request, map_product_alternatives(page))
