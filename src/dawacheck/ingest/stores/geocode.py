"""Offline batch geocoding behind the `Geocoder` protocol (SPEC §8, ADR-013).

Geocoding NEVER runs inside an HTTP request handler. Two implementations ship:
- `PincodeCentroidGeocoder`: zero-network lookup against the `pincode` table
  (`confidence=0.500`, `source='pincode_centroid'`).
- `HttpNominatimGeocoder`: rate-limited client for a self-hosted or commercial
  Nominatim-compatible endpoint. Explicitly refuses the public OSMF host
  (`nominatim.openstreetmap.org`) because OSMF's Usage Policy prohibits bulk
  automated geocoding.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol
from urllib.parse import urlencode, urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dawacheck.db.models import PincodeRow, StoreRow
from dawacheck.domain.geo import (
    MAX_PINCODE_CENTROID_DRIFT_KM,
    GeocodeSource,
    is_in_india,
    parse_coordinates,
)
from dawacheck.domain.results import NotRecognised
from dawacheck.ingest.http import Fetcher, FetchStatus

_EARTH_RADIUS_KM = 6371.0088
_BLOCKED_PUBLIC_HOSTS = frozenset({"nominatim.openstreetmap.org"})
_TWO_PLACES = Decimal("0.01")
_PINCODE_CONFIDENCE = Decimal("0.500")
_HTTP_DEFAULT_CONFIDENCE = Decimal("0.850")


class BlockedGeocoderHostError(ValueError):
    """Raised when batch geocoding is pointed at a host whose policy forbids bulk use."""


@dataclass(frozen=True, slots=True)
class GeocodeQuery:
    kendra_code: str
    name: str
    address: str
    city: str | None
    district: str
    state: str
    pincode: str


@dataclass(frozen=True, slots=True)
class GeocodeResult:
    lat: Decimal
    lng: Decimal
    confidence: Decimal
    source: GeocodeSource


class Geocoder(Protocol):
    """Offline geocoding interface (CLAUDE.md: all external I/O sits behind an interface)."""

    async def geocode(self, query: GeocodeQuery) -> GeocodeResult | None: ...


@dataclass(frozen=True, slots=True)
class GeocodeRunSummary:
    examined: int
    updated: int
    skipped_no_match: int
    rejected_sanity_gate: int


def haversine_km(lat1: Decimal, lng1: Decimal, lat2: Decimal, lng2: Decimal) -> Decimal:
    """Great-circle distance between two coordinates in kilometres (2 decimal places)."""
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    dphi = math.radians(float(lat2 - lat1))
    dlambda = math.radians(float(lng2 - lng1))
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    dist = 2.0 * _EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))
    return Decimal(str(dist)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


class PincodeCentroidGeocoder:
    """Deterministic, zero-network offline geocoder backed by the `pincode` table."""

    def __init__(self, centroids: dict[str, tuple[Decimal, Decimal]]) -> None:
        self._centroids = centroids

    async def geocode(self, query: GeocodeQuery) -> GeocodeResult | None:
        pair = self._centroids.get(query.pincode)
        if pair is None:
            return None
        lat, lng = pair
        return GeocodeResult(
            lat=lat,
            lng=lng,
            confidence=_PINCODE_CONFIDENCE,
            source=GeocodeSource.PINCODE_CENTROID,
        )


class HttpNominatimGeocoder:
    """Offline Nominatim-compatible geocoder for self-hosted or licensed endpoints only."""

    def __init__(self, base_url: str, fetcher: Fetcher) -> None:
        parsed = urlparse(base_url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host:
            raise ValueError("geocoder base_url must be a valid https:// URL")
        if host in _BLOCKED_PUBLIC_HOSTS:
            raise BlockedGeocoderHostError(
                "Bulk geocoding against public nominatim.openstreetmap.org violates OSMF "
                "Nominatim Usage Policy (ADR-013). Use a self-hosted or commercial endpoint."
            )
        self._base_url = base_url.rstrip("/")
        self._fetcher = fetcher
        self._cache: dict[str, GeocodeResult | None] = {}

    async def geocode(self, query: GeocodeQuery) -> GeocodeResult | None:
        parts = [
            query.address,
            query.city or "",
            query.district,
            query.state,
            query.pincode,
            "India",
        ]
        text_query = ", ".join(p for p in parts if p)
        if text_query in self._cache:
            return self._cache[text_query]

        params = urlencode({"q": text_query, "format": "jsonv2", "limit": 1, "countrycodes": "in"})
        url = f"{self._base_url}/search?{params}"
        response = self._fetcher.fetch(url)
        if response.status is FetchStatus.NOT_MODIFIED or not response.content:
            self._cache[text_query] = None
            return None

        payload = json.loads(response.content.decode("utf-8"))
        if not isinstance(payload, list) or not payload:
            self._cache[text_query] = None
            return None

        first = payload[0]
        coords = parse_coordinates(str(first.get("lat", "")), str(first.get("lon", "")))
        if isinstance(coords, NotRecognised):
            self._cache[text_query] = None
            return None

        importance_raw = first.get("importance")
        confidence = _HTTP_DEFAULT_CONFIDENCE
        if isinstance(importance_raw, (int, float)):
            clamped = max(0.60, min(0.95, float(importance_raw) + 0.35))
            confidence = Decimal(f"{clamped:.3f}")

        result = GeocodeResult(
            lat=coords.lat,
            lng=coords.lng,
            confidence=confidence,
            source=GeocodeSource.SELF_HOSTED_NOMINATIM,
        )
        self._cache[text_query] = result
        return result


def passes_geo_sanity_gate(
    result: GeocodeResult,
    pincode_centroid: tuple[Decimal, Decimal] | None,
) -> tuple[bool, str]:
    """Reject coordinates outside India or >150 km away from the store's own pincode centroid."""
    if not is_in_india(result.lat, result.lng):
        return False, "geocoded coordinates outside India bounding box"
    if pincode_centroid is not None:
        drift = haversine_km(result.lat, result.lng, pincode_centroid[0], pincode_centroid[1])
        if drift > MAX_PINCODE_CENTROID_DRIFT_KM:
            return (
                False,
                f"geocoded point is {drift} km from pincode centroid "
                f"(max {MAX_PINCODE_CENTROID_DRIFT_KM} km)",
            )
    return True, "ok"


async def run_offline_geocoding(
    session_factory: async_sessionmaker[AsyncSession],
    geocoder: Geocoder | None = None,
    *,
    min_confidence: Decimal = _PINCODE_CONFIDENCE,
    limit: int | None = None,
) -> GeocodeRunSummary:
    """Batch-geocode active stores lacking coordinates or below `min_confidence`."""
    async with session_factory() as session:
        centroids = {
            row.pincode: (row.lat, row.lng)
            for row in (await session.scalars(select(PincodeRow))).all()
        }
        stmt = (
            select(StoreRow)
            .where(
                StoreRow.is_active.is_(True),
                (StoreRow.lat.is_(None)) | (StoreRow.geocode_confidence < min_confidence),
            )
            .order_by(StoreRow.id.asc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        stores = list((await session.scalars(stmt)).all())

    active_geocoder: Geocoder = (
        geocoder if geocoder is not None else PincodeCentroidGeocoder(centroids)
    )

    updates: list[tuple[int, GeocodeResult]] = []
    skipped = 0
    rejected = 0

    for store in stores:
        query = GeocodeQuery(
            kendra_code=store.kendra_code,
            name=store.name,
            address=store.address,
            city=store.city,
            district=store.district,
            state=store.state,
            pincode=store.pincode,
        )
        result = await active_geocoder.geocode(query)
        if result is None:
            skipped += 1
            continue
        ok, _reason = passes_geo_sanity_gate(result, centroids.get(store.pincode))
        if not ok:
            rejected += 1
            continue
        if store.lat is None or result.confidence >= store.geocode_confidence:
            updates.append((store.id, result))

    if updates:
        async with session_factory() as session, session.begin():
            for store_id, res in updates:
                row = await session.get(StoreRow, store_id)
                if row is not None:
                    row.lat = res.lat
                    row.lng = res.lng
                    row.geocode_confidence = res.confidence
                    row.geocode_source = res.source.value

    return GeocodeRunSummary(
        examined=len(stores),
        updated=len(updates),
        skipped_no_match=skipped,
        rejected_sanity_gate=rejected,
    )
