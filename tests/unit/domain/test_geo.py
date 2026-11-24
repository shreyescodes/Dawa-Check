"""Unit and Hypothesis property tests for pure domain geographic rules (SPEC §8)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dawacheck.domain.geo import (
    HOURS_UNKNOWN_NOTE,
    INDIA_MAX_LAT,
    INDIA_MAX_LNG,
    INDIA_MIN_LAT,
    INDIA_MIN_LNG,
    Coordinates,
    GeocodeSource,
    build_pincode_search_text,
    build_store_search_text,
    is_in_india,
    maps_directions_url,
    parse_coordinates,
    truncate_coord,
    truncate_coords_for_log,
    validate_pincode,
    validate_radius_km,
)
from dawacheck.domain.results import NotRecognised


@pytest.mark.parametrize(
    ("lat", "lng", "expected"),
    [
        (Decimal("12.971599"), Decimal("77.594563"), True),  # Bengaluru
        (Decimal("28.613939"), Decimal("77.209021"), True),  # New Delhi
        (Decimal("19.075984"), Decimal("72.877656"), True),  # Mumbai
        (INDIA_MIN_LAT, INDIA_MIN_LNG, True),
        (INDIA_MAX_LAT, INDIA_MAX_LNG, True),
        (Decimal("0"), Decimal("0"), False),  # Gulf of Guinea placeholder
        (Decimal("51.5074"), Decimal("-0.1278"), False),  # London
        (Decimal("77.594563"), Decimal("12.971599"), False),  # swapped lng/lat
        (Decimal("NaN"), Decimal("77.5"), False),
        (Decimal("12.9"), Decimal("Infinity"), False),
    ],
)
def test_india_bounding_box(lat: Decimal, lng: Decimal, expected: bool) -> None:
    assert is_in_india(lat, lng) is expected


def test_parse_coordinates_accepts_valid_and_rejects_invalid() -> None:
    ok = parse_coordinates(" 12.9715999 ", "77.5945627")
    assert ok == Coordinates(lat=Decimal("12.971599"), lng=Decimal("77.594562"))

    ok_dec = parse_coordinates(Decimal("28.6139"), Decimal("77.2090"))
    assert ok_dec == Coordinates(lat=Decimal("28.613900"), lng=Decimal("77.209000"))

    assert isinstance(parse_coordinates("abc", "77.5"), NotRecognised)
    assert isinstance(parse_coordinates(Decimal("NaN"), Decimal("77.5")), NotRecognised)
    assert isinstance(parse_coordinates("0.0", "0.0"), NotRecognised)
    assert isinstance(parse_coordinates("51.5", "-0.1"), NotRecognised)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("560001", "560001"),
        (" 110016 ", "110016"),
        ("011001", None),
        ("56001", None),
        ("5600012", None),
        ("56A001", None),
        ("", None),
    ],
)
def test_validate_pincode(raw: str, expected: str | None) -> None:
    result = validate_pincode(raw)
    if expected is None:
        assert isinstance(result, NotRecognised)
    else:
        assert result == expected


def test_validate_radius_km() -> None:
    assert validate_radius_km(Decimal("0.5")) == Decimal("0.5")
    assert validate_radius_km(Decimal("10")) == Decimal("10")
    assert validate_radius_km(Decimal("50")) == Decimal("50")
    assert isinstance(validate_radius_km(Decimal("0.49")), NotRecognised)
    assert isinstance(validate_radius_km(Decimal("50.01")), NotRecognised)
    assert isinstance(validate_radius_km(Decimal("NaN")), NotRecognised)


def test_directions_url_and_search_text_helpers() -> None:
    url = maps_directions_url(Decimal("12.971599"), Decimal("77.594563"))
    assert url == "https://www.google.com/maps/search/?api=1&query=12.971599,77.594563"
    assert "janaushadhi.gov.in" not in url
    assert "call before visiting" in HOURS_UNKNOWN_NOTE.lower()
    assert GeocodeSource.PINCODE_CENTROID.value == "pincode_centroid"

    stext = build_store_search_text(
        name="Jan Aushadhi Kendra - MG Road",
        address="12 MG Road, Bengaluru",
        city="Bengaluru",
        district="Bengaluru Urban",
        state="Karnataka",
        pincode="560001",
    )
    assert {"kendra", "mg", "road", "bengaluru", "karnataka", "560001"} <= set(stext.split())
    assert stext.split().count("bengaluru") == 1

    ptext = build_pincode_search_text(
        pincode="560001", city="Bengaluru", district="Bengaluru Urban", state="Karnataka"
    )
    assert ptext == "560001 bengaluru urban karnataka"


@given(
    lat=st.decimals(min_value=INDIA_MIN_LAT, max_value=INDIA_MAX_LAT, places=6, allow_nan=False),
    lng=st.decimals(min_value=INDIA_MIN_LNG, max_value=INDIA_MAX_LNG, places=6, allow_nan=False),
)
def test_coordinate_truncation_hides_sub_km_precision(lat: Decimal, lng: Decimal) -> None:
    lat_t = truncate_coord(lat)
    lng_t = truncate_coord(lng)
    assert Decimal("0") <= (lat - lat_t) < Decimal("0.01")
    assert Decimal("0") <= (lng - lng_t) < Decimal("0.01")

    lat_s, lng_s = truncate_coords_for_log(lat, lng)
    assert len(lat_s.split(".")[1]) == 2
    assert len(lng_s.split(".")[1]) == 2
