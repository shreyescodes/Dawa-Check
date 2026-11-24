"""Read-only store locator service backed by PostgreSQL `earthdistance` GiST + `pg_trgm`.

Privacy guarantees (SPEC §6 & §8, CLAUDE.md rule 5):
- No user coordinates are ever written to PostgreSQL.
- Any structured log emitted for `/v1/stores/nearby` truncates coordinates to
  2 decimal places (~1.1 km grid) via `truncate_coords_for_log`.
- Geocoding never runs at request time (ADR-013).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Protocol

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dawacheck.core.logging import get_logger
from dawacheck.db.models import PincodeRow, StoreRow
from dawacheck.domain.geo import truncate_coords_for_log
from dawacheck.domain.search import normalize_search_text
from dawacheck.services.cursor import decode_cursor, encode_cursor

_TWO_PLACES = Decimal("0.01")
_SCORE_PLACES = Decimal("0.001")


@dataclass(frozen=True, slots=True)
class StoreDTO:
    id: int
    kendra_code: str
    name: str
    address: str
    city: str | None
    district: str
    state: str
    pincode: str
    phone: str | None
    lat: Decimal | None
    lng: Decimal | None
    geocode_confidence: Decimal
    geocode_source: str
    last_seen_at: datetime
    source_ref: str
    distance_km: Decimal | None = None
    exact_pincode_match: bool = False


@dataclass(frozen=True, slots=True)
class StoresPageDTO:
    items: tuple[StoreDTO, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class PincodeStoresDTO:
    pincode: str
    city: str | None
    district: str | None
    state: str | None
    centroid_lat: Decimal | None
    centroid_lng: Decimal | None
    items: tuple[StoreDTO, ...]
    next_cursor: str | None


class StoreServiceProtocol(Protocol):
    async def find_nearby(
        self,
        *,
        lat: Decimal,
        lng: Decimal,
        radius_km: Decimal,
        limit: int = 20,
        cursor: str | None = None,
    ) -> StoresPageDTO: ...

    async def find_by_pincode(
        self,
        pincode: str,
        *,
        radius_km: Decimal,
        limit: int = 20,
        cursor: str | None = None,
    ) -> PincodeStoresDTO | None: ...

    async def search_stores(
        self,
        query: str,
        *,
        limit: int = 20,
        cursor: str | None = None,
    ) -> StoresPageDTO: ...


# Uses `ix_store_earth_gist` (GiST index on `ll_to_earth(lat, lng)`) via `<@ earth_box(...)`
# followed by exact spherical distance check `earth_distance(...) <= :radius_m`.
_NEARBY_SQL = text(
    """
    SELECT
        s.id,
        s.kendra_code,
        s.name,
        s.address,
        s.city,
        s.district,
        s.state,
        s.pincode,
        s.phone,
        s.lat,
        s.lng,
        s.geocode_confidence,
        s.geocode_source,
        s.last_seen_at,
        s.source_ref,
        (earth_distance(
            ll_to_earth(s.lat::double precision, s.lng::double precision),
            ll_to_earth(:lat, :lng)
        ) / 1000.0) AS distance_km
    FROM store s
    WHERE s.is_active = true
      AND s.lat IS NOT NULL
      AND s.lng IS NOT NULL
      AND ll_to_earth(s.lat::double precision, s.lng::double precision)
          <@ earth_box(ll_to_earth(:lat, :lng), :radius_m)
      AND earth_distance(
          ll_to_earth(s.lat::double precision, s.lng::double precision),
          ll_to_earth(:lat, :lng)
      ) <= :radius_m
    ORDER BY distance_km ASC, s.id ASC
    LIMIT :page_limit
    OFFSET :page_offset
    """
)

# Exact-pincode stores rank first (priority 0), followed by nearby stores within `radius_m`
# of the pincode centroid (priority 1), sorted by distance ascending.
_BY_PINCODE_WITH_CENTROID_SQL = text(
    """
    WITH candidates AS (
        SELECT
            s.id,
            s.kendra_code,
            s.name,
            s.address,
            s.city,
            s.district,
            s.state,
            s.pincode,
            s.phone,
            s.lat,
            s.lng,
            s.geocode_confidence,
            s.geocode_source,
            s.last_seen_at,
            s.source_ref,
            (s.pincode = :pincode) AS exact_pincode_match,
            CASE
                WHEN s.lat IS NOT NULL AND s.lng IS NOT NULL THEN
                    earth_distance(
                        ll_to_earth(s.lat::double precision, s.lng::double precision),
                        ll_to_earth(:lat, :lng)
                    ) / 1000.0
                ELSE NULL
            END AS distance_km
        FROM store s
        WHERE s.is_active = true
          AND (
              s.pincode = :pincode
              OR (
                  s.lat IS NOT NULL
                  AND s.lng IS NOT NULL
                  AND ll_to_earth(s.lat::double precision, s.lng::double precision)
                      <@ earth_box(ll_to_earth(:lat, :lng), :radius_m)
                  AND earth_distance(
                      ll_to_earth(s.lat::double precision, s.lng::double precision),
                      ll_to_earth(:lat, :lng)
                  ) <= :radius_m
              )
          )
    )
    SELECT *
    FROM candidates
    ORDER BY
        CASE WHEN exact_pincode_match THEN 0 ELSE 1 END ASC,
        distance_km ASC NULLS LAST,
        id ASC
    LIMIT :page_limit
    OFFSET :page_offset
    """
)

_STORE_SEARCH_SQL = text(
    """
    WITH candidates AS (
        SELECT s.id
        FROM store s
        WHERE s.is_active = true
          AND to_tsvector('simple', s.search_text) @@ to_tsquery('simple', :prefix_tsq)
        UNION
        SELECT s.id
        FROM store s
        WHERE s.is_active = true
          AND :use_trgm
          AND s.search_text %> :norm_q
    )
    SELECT
        s.id,
        s.kendra_code,
        s.name,
        s.address,
        s.city,
        s.district,
        s.state,
        s.pincode,
        s.phone,
        s.lat,
        s.lng,
        s.geocode_confidence,
        s.geocode_source,
        s.last_seen_at,
        s.source_ref,
        (
            CASE WHEN s.pincode = :norm_q THEN 120.0 ELSE 0.0 END
            + CASE WHEN lower(coalesce(s.city, '')) = :norm_q
                     OR lower(s.district) = :norm_q
                   THEN 90.0 ELSE 0.0 END
            + CASE WHEN s.search_text LIKE :prefix_like THEN 45.0 ELSE 0.0 END
            + CASE WHEN to_tsvector('simple', s.search_text) @@ to_tsquery('simple', :prefix_tsq)
                   THEN 35.0 ELSE 0.0 END
            + (word_similarity(:norm_q, s.search_text) * 40.0)
        ) AS score
    FROM candidates c
    JOIN store s ON s.id = c.id
    ORDER BY score DESC, s.id ASC
    LIMIT :page_limit
    OFFSET :page_offset
    """
)


def _quant_km(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    return Decimal(str(raw)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _row_to_dto(row: Any, *, exact_pincode_match: bool = False) -> StoreDTO:
    return StoreDTO(
        id=int(row["id"]),
        kendra_code=str(row["kendra_code"]),
        name=str(row["name"]),
        address=str(row["address"]),
        city=row["city"],
        district=str(row["district"]),
        state=str(row["state"]),
        pincode=str(row["pincode"]),
        phone=row["phone"],
        lat=row["lat"],
        lng=row["lng"],
        geocode_confidence=row["geocode_confidence"],
        geocode_source=str(row["geocode_source"]),
        last_seen_at=row["last_seen_at"],
        source_ref=str(row["source_ref"]),
        distance_km=_quant_km(row.get("distance_km")),
        exact_pincode_match=bool(row.get("exact_pincode_match", exact_pincode_match)),
    )


class PostgresStoreService:
    """Async PostgreSQL implementation of `StoreServiceProtocol`."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def find_nearby(
        self,
        *,
        lat: Decimal,
        lng: Decimal,
        radius_km: Decimal,
        limit: int = 20,
        cursor: str | None = None,
    ) -> StoresPageDTO:
        offset = decode_cursor(cursor)
        radius_m = float(radius_km * Decimal("1000"))
        params = {
            "lat": float(lat),
            "lng": float(lng),
            "radius_m": radius_m,
            "page_limit": limit + 1,
            "page_offset": offset,
        }
        async with self._session_factory() as session:
            rows = (await session.execute(_NEARBY_SQL, params)).mappings().all()

        has_more = len(rows) > limit
        items = tuple(_row_to_dto(row) for row in rows[:limit])
        next_cursor = encode_cursor(offset + limit) if has_more else None

        # Privacy rule (SPEC §8): never log raw GPS coordinates; truncate to 2 decimals.
        lat_approx, lng_approx = truncate_coords_for_log(lat, lng)
        get_logger(__name__).info(
            "stores.nearby_query",
            lat_approx=lat_approx,
            lng_approx=lng_approx,
            radius_km=format(radius_km, "f"),
            results=len(items),
        )
        return StoresPageDTO(items=items, next_cursor=next_cursor)

    async def find_by_pincode(
        self,
        pincode: str,
        *,
        radius_km: Decimal,
        limit: int = 20,
        cursor: str | None = None,
    ) -> PincodeStoresDTO | None:
        offset = decode_cursor(cursor)
        async with self._session_factory() as session:
            pin_row = await session.get(PincodeRow, pincode)
            if pin_row is not None:
                params = {
                    "pincode": pincode,
                    "lat": float(pin_row.lat),
                    "lng": float(pin_row.lng),
                    "radius_m": float(radius_km * Decimal("1000")),
                    "page_limit": limit + 1,
                    "page_offset": offset,
                }
                rows = (
                    (await session.execute(_BY_PINCODE_WITH_CENTROID_SQL, params)).mappings().all()
                )
                has_more = len(rows) > limit
                items = tuple(_row_to_dto(row) for row in rows[:limit])
                next_cursor = encode_cursor(offset + limit) if has_more else None
                return PincodeStoresDTO(
                    pincode=pin_row.pincode,
                    city=pin_row.city,
                    district=pin_row.district,
                    state=pin_row.state,
                    centroid_lat=pin_row.lat,
                    centroid_lng=pin_row.lng,
                    items=items,
                    next_cursor=next_cursor,
                )

            # Pincode centroid unknown: still return active stores carrying that exact pincode.
            exact_rows = list(
                (
                    await session.scalars(
                        select(StoreRow)
                        .where(StoreRow.is_active.is_(True), StoreRow.pincode == pincode)
                        .order_by(StoreRow.id.asc())
                        .limit(limit + 1)
                        .offset(offset)
                    )
                ).all()
            )
            if not exact_rows:
                return None
            has_more = len(exact_rows) > limit
            page = exact_rows[:limit]
            items = tuple(
                StoreDTO(
                    id=s.id,
                    kendra_code=s.kendra_code,
                    name=s.name,
                    address=s.address,
                    city=s.city,
                    district=s.district,
                    state=s.state,
                    pincode=s.pincode,
                    phone=s.phone,
                    lat=s.lat,
                    lng=s.lng,
                    geocode_confidence=s.geocode_confidence,
                    geocode_source=s.geocode_source,
                    last_seen_at=s.last_seen_at,
                    source_ref=s.source_ref,
                    distance_km=None,
                    exact_pincode_match=True,
                )
                for s in page
            )
            first = page[0]
            next_cursor = encode_cursor(offset + limit) if has_more else None
            return PincodeStoresDTO(
                pincode=pincode,
                city=first.city,
                district=first.district,
                state=first.state,
                centroid_lat=None,
                centroid_lng=None,
                items=items,
                next_cursor=next_cursor,
            )

    async def search_stores(
        self,
        query: str,
        *,
        limit: int = 20,
        cursor: str | None = None,
    ) -> StoresPageDTO:
        offset = decode_cursor(cursor)
        norm = normalize_search_text(query)
        tokens = tuple(norm.split()[:10])
        if not tokens:
            return StoresPageDTO(items=(), next_cursor=None)

        prefix_tsq = " & ".join(f"{tok}:*" for tok in tokens)
        params = {
            "norm_q": norm,
            "prefix_like": f"{norm}%",
            "prefix_tsq": prefix_tsq,
            "use_trgm": len(norm) >= 5,
            "page_limit": limit + 1,
            "page_offset": offset,
        }
        async with self._session_factory() as session:
            await session.execute(text("SET LOCAL pg_trgm.word_similarity_threshold = 0.40"))
            rows = (await session.execute(_STORE_SEARCH_SQL, params)).mappings().all()

        has_more = len(rows) > limit
        items = tuple(_row_to_dto(row) for row in rows[:limit])
        next_cursor = encode_cursor(offset + limit) if has_more else None
        return StoresPageDTO(items=items, next_cursor=next_cursor)
