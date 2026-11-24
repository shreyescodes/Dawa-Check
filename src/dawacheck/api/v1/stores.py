"""Store locator endpoints: `/v1/stores/nearby`, `/by-pincode/{pin}`, `/search` (SPEC §6 & §8)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response

from dawacheck.api.caching import NO_STORE_CACHE_CONTROL, cached_json_response
from dawacheck.api.v1.mappers import map_pincode_stores, map_stores_nearby, map_stores_search
from dawacheck.api.v1.schemas import (
    PROBLEM_RESPONSES,
    CursorQuery,
    PincodeStoresResponse,
    StoresNearbyResponse,
    StoresSearchResponse,
)
from dawacheck.domain.search import normalize_search_text
from dawacheck.services.stores import StoreServiceProtocol

router = APIRouter(prefix="/stores", tags=["stores"])


@router.get(
    "/nearby",
    response_model=StoresNearbyResponse,
    responses=PROBLEM_RESPONSES,
    summary="Find nearby Jan Aushadhi Kendras by GPS coordinates (not stored; truncated in logs)",
)
async def stores_nearby(
    request: Request,
    lat: Annotated[
        float,
        Query(
            ge=6.5,
            le=37.5,
            allow_inf_nan=False,
            description="Latitude in decimal degrees within India's bounding box (6.5..37.5).",
        ),
    ],
    lng: Annotated[
        float,
        Query(
            ge=68.0,
            le=97.5,
            allow_inf_nan=False,
            description="Longitude in decimal degrees within India's bounding box (68.0..97.5).",
        ),
    ],
    radius_km: Annotated[
        float,
        Query(
            ge=0.5,
            le=50.0,
            allow_inf_nan=False,
            description="Bounded search radius in kilometres (0.5..50.0).",
        ),
    ] = 10.0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: CursorQuery = None,
) -> Response:
    store_service: StoreServiceProtocol = request.app.state.store_service
    lat_dec = Decimal(f"{lat:.6f}")
    lng_dec = Decimal(f"{lng:.6f}")
    radius_dec = Decimal(f"{radius_km:.2f}")
    page = await store_service.find_nearby(
        lat=lat_dec,
        lng=lng_dec,
        radius_km=radius_dec,
        limit=limit,
        cursor=cursor,
    )
    payload = map_stores_nearby(radius_dec, page)
    return Response(
        content=payload.model_dump_json().encode("utf-8"),
        status_code=200,
        media_type="application/json",
        headers={"Cache-Control": NO_STORE_CACHE_CONTROL},
    )


@router.get(
    "/by-pincode/{pin}",
    response_model=PincodeStoresResponse,
    responses=PROBLEM_RESPONSES,
    summary="Find Jan Aushadhi Kendras in and around an Indian 6-digit pincode",
)
async def stores_by_pincode(
    request: Request,
    pin: Annotated[
        str,
        Path(
            pattern=r"^[1-9][0-9]{5}$",
            description="6-digit Indian postal pincode.",
            examples=["560001"],
        ),
    ],
    radius_km: Annotated[
        float,
        Query(
            ge=0.5,
            le=50.0,
            allow_inf_nan=False,
            description="Additional radius around the pincode centroid in km (0.5..50.0).",
        ),
    ] = 15.0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: CursorQuery = None,
) -> Response:
    store_service: StoreServiceProtocol = request.app.state.store_service
    radius_dec = Decimal(f"{radius_km:.2f}")
    result = await store_service.find_by_pincode(
        pin, radius_km=radius_dec, limit=limit, cursor=cursor
    )
    if result is None:
        raise HTTPException(status_code=404, detail="No pincode or stores found.")
    return cached_json_response(request, map_pincode_stores(radius_dec, result))


@router.get(
    "/search",
    response_model=StoresSearchResponse,
    responses=PROBLEM_RESPONSES,
    summary="Search Jan Aushadhi Kendras by city, district, state, pincode or store name",
)
async def search_stores(
    request: Request,
    q: Annotated[
        str,
        Query(
            min_length=1,
            max_length=120,
            pattern=r"^[^\x00-\x1f\x7f]+$",
            description="City, district, state, pincode or store name.",
        ),
    ],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: CursorQuery = None,
) -> Response:
    store_service: StoreServiceProtocol = request.app.state.store_service
    page = await store_service.search_stores(q, limit=limit, cursor=cursor)
    return cached_json_response(request, map_stores_search(normalize_search_text(q), page))
