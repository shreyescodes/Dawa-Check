"""Unit tests for Phase 5 store/pincode CSV parsing, geo gates, offline Geocoder and CLI."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest
from typer.testing import CliRunner

from dawacheck.cli.main import app
from dawacheck.domain.geo import GeocodeSource
from dawacheck.ingest.http import Fetcher
from dawacheck.ingest.stores.geocode import (
    BlockedGeocoderHostError,
    GeocodeQuery,
    GeocodeResult,
    HttpNominatimGeocoder,
    PincodeCentroidGeocoder,
    haversine_km,
    passes_geo_sanity_gate,
)
from dawacheck.ingest.stores.kendras import evaluate_kendra_gates, parse_kendras_csv
from dawacheck.ingest.stores.pincodes import (
    StoreSchemaError,
    evaluate_pincode_gates,
    parse_pincodes_csv,
)

REPO = Path(__file__).resolve().parents[2]
PINCODE_FIXTURE = REPO / "tests/fixtures/stores/sample_pincodes.csv"
KENDRA_FIXTURE = REPO / "tests/fixtures/stores/sample_kendras.csv"


def test_parse_and_gate_pincodes_csv() -> None:
    batch = parse_pincodes_csv(PINCODE_FIXTURE.read_bytes())
    assert batch.rows_in == 7
    assert len(batch.valid) == 7
    assert len(batch.queued) == 0
    assert evaluate_pincode_gates(batch).passed is True

    # Delta gate triggers on >10% change unless accept_delta=True.
    assert evaluate_pincode_gates(batch, previous_rows_out=20).passed is False
    assert evaluate_pincode_gates(batch, previous_rows_out=20, accept_delta=True).passed is True

    # Schema contract catches missing columns and empty payloads.
    with pytest.raises(StoreSchemaError, match="empty"):
        parse_pincodes_csv(b"   \n")
    with pytest.raises(StoreSchemaError, match="missing required columns"):
        parse_pincodes_csv(b"pincode,lat\n560001,12.9\n")

    # Bad pincodes and out-of-India coords queue cleanly and trip min_valid_ratio.
    bad_csv = (
        b"pincode,lat,lng,city,district,state,source_ref\n"
        b"560001,12.9716,77.5946,Bengaluru,Bengaluru Urban,Karnataka,fix\n"
        b"011001,28.6139,77.2090,Delhi,New Delhi,Delhi,fix\n"
        b"110001,0.0,0.0,Delhi,New Delhi,Delhi,fix\n"
        b"400001,51.5074,-0.1278,Mumbai,,Maharashtra,fix\n"
        b"600001,13.0827,80.2707,Chennai,,Tamil Nadu,fix\n"
    )
    bad_batch = parse_pincodes_csv(bad_csv)
    assert bad_batch.rows_in == 5
    assert len(bad_batch.valid) == 1
    assert len(bad_batch.queued) == 4
    report = evaluate_pincode_gates(bad_batch)
    assert report.passed is False
    assert "min_valid_ratio" in {f.gate for f in report.failures}

    # Duplicate pincodes fail no_duplicate_pincodes gate.
    dupe_csv = (
        b"pincode,lat,lng,city,district,state,source_ref\n"
        b"560001,12.9716,77.5946,Bengaluru,Bengaluru Urban,Karnataka,fix\n"
        b"560001,12.9716,77.5946,Bengaluru,Bengaluru Urban,Karnataka,fix\n"
    )
    dupe_report = evaluate_pincode_gates(parse_pincodes_csv(dupe_csv))
    assert dupe_report.passed is False
    assert "no_duplicate_pincodes" in {f.gate for f in dupe_report.failures}


def test_parse_and_gate_kendras_csv() -> None:
    batch = parse_kendras_csv(KENDRA_FIXTURE.read_bytes())
    assert batch.rows_in == 6
    assert len(batch.valid) == 6
    assert len(batch.queued) == 0
    assert sum(1 for k in batch.valid if k.geocode_source is GeocodeSource.SOURCE_PROVIDED) == 4
    assert sum(1 for k in batch.valid if k.geocode_source is GeocodeSource.UNGEOCODED) == 2
    assert evaluate_kendra_gates(batch).passed is True

    with pytest.raises(StoreSchemaError, match="empty"):
        parse_kendras_csv(b"")
    with pytest.raises(StoreSchemaError, match="missing required columns"):
        parse_kendras_csv(b"kendra_code,name\nK1,Store\n")

    # Bad rows (missing field, bad pincode, incomplete coord pair, outside India) all queue.
    mixed_csv = (
        b"kendra_code,name,address,city,district,state,pincode,phone,lat,lng,source_ref\n"
        b"K1,Store 1,Addr 1,Bengaluru,Bengaluru Urban,Karnataka,560001,,12.97,77.59,fix\n"
        b"K2,,Addr 2,Bengaluru,Bengaluru Urban,Karnataka,560001,,,,fix\n"
        b"K3,Store 3,Addr 3,Bengaluru,Bengaluru Urban,Karnataka,056001,,,,fix\n"
        b"K4,Store 4,Addr 4,Bengaluru,Bengaluru Urban,Karnataka,560001,,12.97,,fix\n"
        b"K5,Store 5,Addr 5,Bengaluru,Bengaluru Urban,Karnataka,560001,,51.50,-0.12,fix\n"
    )
    mixed = parse_kendras_csv(mixed_csv)
    assert mixed.rows_in == 5
    assert len(mixed.valid) == 1
    assert len(mixed.queued) == 4
    reasons = [q.reason for q in mixed.queued]
    assert any("missing required" in r for r in reasons)
    assert any("pincode" in r for r in reasons)
    assert any("incomplete coordinate" in r for r in reasons)
    assert any("outside India" in r for r in reasons)


def test_offline_geocoders_and_sanity_gate() -> None:
    # Haversine distance sanity: MG Road -> Koramangala (~4.5-5.2 km), Bengaluru -> Delhi (~1740 km)
    d_local = haversine_km(
        Decimal("12.971599"), Decimal("77.594563"), Decimal("12.935193"), Decimal("77.624481")
    )
    assert Decimal("4.5") <= d_local <= Decimal("6.0")
    d_long = haversine_km(
        Decimal("12.971599"), Decimal("77.594563"), Decimal("28.631451"), Decimal("77.216667")
    )
    assert d_long > Decimal("1700")

    query = GeocodeQuery(
        kendra_code="PMBJK-TEST-003",
        name="Test Kendra Indiranagar",
        address="100 Feet Road",
        city="Bengaluru",
        district="Bengaluru Urban",
        state="Karnataka",
        pincode="560038",
    )

    # 1. PincodeCentroidGeocoder returns confidence 0.500 offline.
    pin_geo = PincodeCentroidGeocoder({"560038": (Decimal("12.978369"), Decimal("77.640836"))})
    res = asyncio.run(pin_geo.geocode(query))
    assert res is not None
    assert res.confidence == Decimal("0.500")
    assert res.source is GeocodeSource.PINCODE_CENTROID

    missing = asyncio.run(PincodeCentroidGeocoder({}).geocode(query))
    assert missing is None

    # 2. Sanity gate rejects outside India and >150 km centroid drift.
    ok, _ = passes_geo_sanity_gate(res, (Decimal("12.978369"), Decimal("77.640836")))
    assert ok is True

    bad_london = GeocodeResult(
        lat=Decimal("51.507400"),
        lng=Decimal("-0.127800"),
        confidence=Decimal("0.900"),
        source=GeocodeSource.SELF_HOSTED_NOMINATIM,
    )
    ok_london, reason_london = passes_geo_sanity_gate(bad_london, None)
    assert ok_london is False
    assert "outside India" in reason_london

    bad_drift = GeocodeResult(
        lat=Decimal("28.631451"),
        lng=Decimal("77.216667"),
        confidence=Decimal("0.900"),
        source=GeocodeSource.SELF_HOSTED_NOMINATIM,
    )
    ok_drift, reason_drift = passes_geo_sanity_gate(
        bad_drift, (Decimal("12.978369"), Decimal("77.640836"))
    )
    assert ok_drift is False
    assert "pincode centroid" in reason_drift

    # 3. HttpNominatimGeocoder refuses public nominatim.openstreetmap.org (ADR-013).
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        body = json.dumps([{"lat": "12.9784", "lon": "77.6408", "importance": 0.55}]).encode()
        return httpx2.Response(200, content=body, headers={"Content-Type": "application/json"})

    fetcher = Fetcher(
        httpx2.Client(transport=httpx2.MockTransport(handler)),
        clock=lambda: 0.0,
        sleep=lambda _s: None,
    )
    try:
        with pytest.raises(BlockedGeocoderHostError, match="OSMF"):
            HttpNominatimGeocoder("https://nominatim.openstreetmap.org", fetcher)
        with pytest.raises(ValueError, match="https://"):
            HttpNominatimGeocoder("http://localhost:8080", fetcher)

        self_hosted = HttpNominatimGeocoder("https://nominatim.internal.example", fetcher)
        r1 = asyncio.run(self_hosted.geocode(query))
        r2 = asyncio.run(self_hosted.geocode(query))  # served from in-memory cache
        assert r1 is not None
        assert r1 == r2
        assert r1.source is GeocodeSource.SELF_HOSTED_NOMINATIM
        assert Decimal("0.600") <= r1.confidence <= Decimal("0.950")
        assert calls == 1
    finally:
        fetcher.close()


def test_stores_cli_gate_guards() -> None:
    runner = CliRunner()

    g4 = runner.invoke(app, ["stores", "ingest-pincodes", "--source", "data_gov_in"])
    assert g4.exit_code == 2
    assert "gate G4" in g4.output

    g1 = runner.invoke(app, ["stores", "ingest-kendras", "--source", "pmbi"])
    assert g1.exit_code == 2
    assert "gate G1" in g1.output

    no_file = runner.invoke(app, ["stores", "ingest-pincodes"])
    assert no_file.exit_code == 2

    bad_prov = runner.invoke(app, ["stores", "geocode", "--provider", "magic"])
    assert bad_prov.exit_code == 2

    no_url = runner.invoke(app, ["stores", "geocode", "--provider", "http"])
    assert no_url.exit_code == 2

    blocked_host = runner.invoke(
        app,
        [
            "stores",
            "geocode",
            "--provider",
            "http",
            "--base-url",
            "https://nominatim.openstreetmap.org",
        ],
    )
    assert blocked_host.exit_code == 1
    assert "OSMF" in blocked_host.output
