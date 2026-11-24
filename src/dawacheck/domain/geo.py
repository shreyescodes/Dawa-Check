"""Pure geographic validation, coordinate privacy truncation and directions helpers (SPEC §8).

No `float` anywhere in this module (enforced by `tests/arch/test_no_float_in_domain.py`):
all coordinates, India bounding-box limits and search radii use exact `Decimal`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from enum import StrEnum

from dawacheck.domain.results import NotRecognised
from dawacheck.domain.search import normalize_search_text

# Conservative bounding box covering mainland India, Ladakh, Andaman & Nicobar and Lakshadweep.
INDIA_MIN_LAT = Decimal("6.500000")
INDIA_MAX_LAT = Decimal("37.500000")
INDIA_MIN_LNG = Decimal("68.000000")
INDIA_MAX_LNG = Decimal("97.500000")

MIN_RADIUS_KM = Decimal("0.5")
MAX_RADIUS_KM = Decimal("50")
DEFAULT_NEARBY_RADIUS_KM = Decimal("10")
DEFAULT_PINCODE_RADIUS_KM = Decimal("15")
MAX_PINCODE_CENTROID_DRIFT_KM = Decimal("150")

HOURS_UNKNOWN_NOTE = "Hours unknown — call before visiting."

_PINCODE_RE = re.compile(r"^[1-9][0-9]{5}$")
_SIX_PLACES = Decimal("0.000001")
_TWO_PLACES = Decimal("0.01")


class GeocodeSource(StrEnum):
    SOURCE_PROVIDED = "source_provided"
    SELF_HOSTED_NOMINATIM = "self_hosted_nominatim"
    PINCODE_CENTROID = "pincode_centroid"
    UNGEOCODED = "ungeocoded"


@dataclass(frozen=True, slots=True)
class Coordinates:
    lat: Decimal
    lng: Decimal


def is_in_india(lat: Decimal, lng: Decimal) -> bool:
    """Return True iff `(lat, lng)` are finite Decimals inside India's bounding box."""
    if not (lat.is_finite() and lng.is_finite()):
        return False
    return INDIA_MIN_LAT <= lat <= INDIA_MAX_LAT and INDIA_MIN_LNG <= lng <= INDIA_MAX_LNG


def parse_coordinates(
    lat_raw: Decimal | str, lng_raw: Decimal | str
) -> Coordinates | NotRecognised:
    """Parse and validate coordinates inside India's bounding box."""
    raw_repr = f"{lat_raw},{lng_raw}"
    try:
        lat = lat_raw if isinstance(lat_raw, Decimal) else Decimal(lat_raw.strip())
        lng = lng_raw if isinstance(lng_raw, Decimal) else Decimal(lng_raw.strip())
    except InvalidOperation:
        return NotRecognised(raw_repr, "invalid decimal coordinate")
    if not (lat.is_finite() and lng.is_finite()):
        return NotRecognised(raw_repr, "non-finite coordinate")
    if not is_in_india(lat, lng):
        return NotRecognised(raw_repr, "coordinates outside India bounding box")
    return Coordinates(
        lat=lat.quantize(_SIX_PLACES, rounding=ROUND_DOWN),
        lng=lng.quantize(_SIX_PLACES, rounding=ROUND_DOWN),
    )


def validate_pincode(raw: str) -> str | NotRecognised:
    """Validate a 6-digit Indian postal pincode (never starts with 0)."""
    cleaned = raw.strip()
    if not _PINCODE_RE.fullmatch(cleaned):
        return NotRecognised(raw, "invalid Indian 6-digit pincode")
    return cleaned


def validate_radius_km(radius_km: Decimal) -> Decimal | NotRecognised:
    """Enforce bounded search radius (`0.5 km <= radius_km <= 50 km`)."""
    if not radius_km.is_finite():
        return NotRecognised(str(radius_km), "non-finite radius")
    if radius_km < MIN_RADIUS_KM or radius_km > MAX_RADIUS_KM:
        return NotRecognised(str(radius_km), "radius outside 0.5..50 km bounds")
    return radius_km


def truncate_coord(value: Decimal) -> Decimal:
    """Truncate a coordinate to 2 decimal places (~1.1 km grid) for privacy-safe logs (SPEC §8)."""
    return value.quantize(_TWO_PLACES, rounding=ROUND_DOWN)


def truncate_coords_for_log(lat: Decimal, lng: Decimal) -> tuple[str, str]:
    """Return `(lat_approx, lng_approx)` truncated to 2 decimals as exact strings."""
    return format(truncate_coord(lat), "f"), format(truncate_coord(lng), "f")


def maps_directions_url(lat: Decimal, lng: Decimal) -> str:
    """Build a key-free maps directions URL (never links to janaushadhi.gov.in per SPEC §8)."""
    lat_s = format(lat.quantize(_SIX_PLACES, rounding=ROUND_DOWN), "f")
    lng_s = format(lng.quantize(_SIX_PLACES, rounding=ROUND_DOWN), "f")
    return f"https://www.google.com/maps/search/?api=1&query={lat_s},{lng_s}"


def build_store_search_text(
    *,
    name: str,
    address: str,
    city: str | None,
    district: str,
    state: str,
    pincode: str,
) -> str:
    """Normalized deduplicated search text for city/district/pincode/store-name lookup."""
    parts = [name, city or "", district, state, pincode, address]
    seen: set[str] = set()
    ordered: list[str] = []
    for tok in normalize_search_text(" ".join(parts)).split():
        if tok not in seen:
            seen.add(tok)
            ordered.append(tok)
    return " ".join(ordered)


def build_pincode_search_text(*, pincode: str, city: str | None, district: str, state: str) -> str:
    """Normalized deduplicated search text for pincode records."""
    parts = [pincode, city or "", district, state]
    seen: set[str] = set()
    ordered: list[str] = []
    for tok in normalize_search_text(" ".join(parts)).split():
        if tok not in seen:
            seen.add(tok)
            ordered.append(tok)
    return " ".join(ordered)
