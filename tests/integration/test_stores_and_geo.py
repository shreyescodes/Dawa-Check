"""Integration tests for Phase 5 store/pincode ingest, offline geocoding and geo API."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker
from typer.testing import CliRunner

from dawacheck.api.app import create_app
from dawacheck.api.problem import PROBLEM_JSON
from dawacheck.cli.main import app as cli_app
from dawacheck.core.config import Settings
from dawacheck.db import migrate
from dawacheck.db.engine import create_engine
from dawacheck.db.models import StoreRow
from dawacheck.domain.geo import GeocodeSource
from dawacheck.ingest.bronze import FileRawStore
from dawacheck.ingest.stores.geocode import (
    GeocodeQuery,
    GeocodeResult,
    run_offline_geocoding,
)
from dawacheck.ingest.stores.kendras import ingest_kendras_csv
from dawacheck.ingest.stores.pincodes import ingest_pincodes_csv
from dawacheck.services.memory import InMemoryRateLimiter
from dawacheck.services.stores import _NEARBY_SQL
from tests.conftest import LogCapture
from tests.integration.conftest import fetch_all

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
PINCODE_FIXTURE = REPO / "tests/fixtures/stores/sample_pincodes.csv"
KENDRA_FIXTURE = REPO / "tests/fixtures/stores/sample_kendras.csv"


def _public_tables(settings: Settings) -> set[str]:
    rows = fetch_all(
        settings,
        "SELECT tablename FROM pg_tables "
        "WHERE schemaname = 'public' AND tablename != 'alembic_version'",
    )
    return {str(row[0]) for row in rows}


def _public_indexes(settings: Settings) -> set[str]:
    rows = fetch_all(
        settings,
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'",
    )
    return {str(row[0]) for row in rows}


def _extensions(settings: Settings) -> set[str]:
    rows = fetch_all(settings, "SELECT extname FROM pg_extension")
    return {str(row[0]) for row in rows}


def test_migration_0004_upgrades_and_downgrades_cleanly(db_settings: Settings) -> None:
    migrate.downgrade(db_settings, "0003_products_and_search")
    assert not ({"pincode", "store"} & _public_tables(db_settings))

    migrate.upgrade(db_settings, "0004_stores_and_pincodes")
    assert {"cube", "earthdistance"} <= _extensions(db_settings)
    assert {"pincode", "store"} <= _public_tables(db_settings)
    assert {
        "ix_pincode_search_trgm",
        "ix_store_pincode",
        "ix_store_search_trgm",
        "ix_store_search_tsv",
        "ix_store_earth_gist",
    } <= _public_indexes(db_settings)

    migrate.downgrade(db_settings, "0003_products_and_search")
    assert not ({"pincode", "store"} & _public_tables(db_settings))

    migrate.upgrade(db_settings, "head")


class _BadDriftGeocoder:
    """Fake geocoder returning New Delhi coordinates for every store (triggers 150 km gate)."""

    async def geocode(self, query: GeocodeQuery) -> GeocodeResult | None:
        return GeocodeResult(
            lat=Decimal("28.631451"),
            lng=Decimal("77.216667"),
            confidence=Decimal("0.900"),
            source=GeocodeSource.SELF_HOSTED_NOMINATIM,
        )


def test_store_ingest_gates_idempotence_and_offline_geocoding(
    db_settings: Settings, tmp_path: Path
) -> None:
    migrate.reset(db_settings)
    bronze = FileRawStore(tmp_path / "bronze")

    async def run_ingest_suite() -> None:
        engine = create_engine(db_settings)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            # 1. Pincode ingest + idempotent rerun
            p1 = await ingest_pincodes_csv(factory, csv_path=PINCODE_FIXTURE, bronze_store=bronze)
            assert p1.status == "promoted"
            assert p1.rows_out == 7
            p2 = await ingest_pincodes_csv(factory, csv_path=PINCODE_FIXTURE, bronze_store=bronze)
            assert p2.status == "no_op"

            # 2. Corrupted pincode CSV blocked by geo gate -> gold unchanged
            bad_pin_csv = tmp_path / "bad_pincodes.csv"
            bad_pin_csv.write_text(
                "pincode,lat,lng,city,district,state,source_ref\n"
                "560001,0.0,0.0,Bengaluru,Bengaluru Urban,Karnataka,corrupt\n"
                "110001,51.5,-0.1,Delhi,New Delhi,Delhi,corrupt\n",
                encoding="utf-8",
            )
            p_bad = await ingest_pincodes_csv(factory, csv_path=bad_pin_csv, bronze_store=bronze)
            assert p_bad.status == "failed"

            # 3. Kendra ingest (4 geocoded, 2 ungeocoded) + idempotent rerun
            k1 = await ingest_kendras_csv(factory, csv_path=KENDRA_FIXTURE, bronze_store=bronze)
            assert k1.status == "promoted"
            assert k1.rows_out == 6
            assert k1.rows_queued == 0
            k2 = await ingest_kendras_csv(factory, csv_path=KENDRA_FIXTURE, bronze_store=bronze)
            assert k2.status == "no_op"

            # 4. Kendra CSV with 1 out-of-India row out of 6 queues bad row without trusting it
            mixed_kendra = tmp_path / "mixed_kendras.csv"
            lines = KENDRA_FIXTURE.read_text(encoding="utf-8").splitlines()
            lines.append(
                "PMBJK-BAD-999,Bad Coords Store,Nowhere,Bengaluru,Bengaluru Urban,"
                "Karnataka,560001,,0.0,0.0,Bad fixture"
            )
            mixed_kendra.write_text("\n".join(lines) + "\n", encoding="utf-8")
            k_mixed = await ingest_kendras_csv(
                factory, csv_path=mixed_kendra, bronze_store=bronze, accept_delta=True
            )
            assert k_mixed.status == "promoted"
            assert k_mixed.rows_out == 6
            assert k_mixed.rows_queued == 1

            # 5. Malicious geocoder returning Delhi coords for Bengaluru store -> rejected!
            bad_geo = await run_offline_geocoding(factory, geocoder=_BadDriftGeocoder())
            assert bad_geo.examined == 2
            # Indiranagar (Bengaluru) rejected for >150 km drift; Safdarjung (Delhi) accepted.
            assert bad_geo.rejected_sanity_gate == 1
            assert bad_geo.updated == 1

            # 6. Default offline PincodeCentroidGeocoder fills remaining Indiranagar store.
            pin_geo = await run_offline_geocoding(factory)
            assert pin_geo.examined == 1
            assert pin_geo.updated == 1
            assert pin_geo.rejected_sanity_gate == 0

            async with factory() as session:
                indiranagar = await session.scalar(
                    select(StoreRow).where(StoreRow.kendra_code == "PMBJK-TEST-003")
                )
                assert indiranagar is not None
                assert indiranagar.lat == Decimal("12.978369")
                assert indiranagar.lng == Decimal("77.640836")
                assert indiranagar.geocode_confidence == Decimal("0.500")
                assert indiranagar.geocode_source == GeocodeSource.PINCODE_CENTROID.value
        finally:
            await engine.dispose()

    asyncio.run(run_ingest_suite())
    queued = fetch_all(
        db_settings, "SELECT reason FROM match_review_queue WHERE reason LIKE '%India%'"
    )
    assert len(queued) == 1


def test_store_geo_api_gist_index_and_coordinate_privacy(
    db_settings: Settings, tmp_path: Path, logs: LogCapture
) -> None:
    migrate.reset(db_settings)
    bronze = FileRawStore(tmp_path / "bronze")

    async def seed_and_check_gist() -> None:
        engine = create_engine(db_settings)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            assert (
                await ingest_pincodes_csv(factory, csv_path=PINCODE_FIXTURE, bronze_store=bronze)
            ).status == "promoted"
            assert (
                await ingest_kendras_csv(factory, csv_path=KENDRA_FIXTURE, bronze_store=bronze)
            ).status == "promoted"
            geo = await run_offline_geocoding(factory)
            assert geo.updated == 2

            # Verify PostgreSQL can use the GiST spatial index `ix_store_earth_gist`.
            async with factory() as session:
                await session.execute(text("SET LOCAL enable_seqscan = off"))
                plan = "\n".join(
                    str(r[0])
                    for r in (
                        await session.execute(
                            text(f"EXPLAIN (ANALYZE, FORMAT TEXT) {_NEARBY_SQL.text}"),
                            {
                                "lat": 12.971599,
                                "lng": 77.594563,
                                "radius_m": 10_000.0,
                                "page_limit": 21,
                                "page_offset": 0,
                            },
                        )
                    ).all()
                )
                assert "ix_store_earth_gist" in plan
        finally:
            await engine.dispose()

    asyncio.run(seed_and_check_gist())

    app = create_app(
        db_settings.model_copy(update={"rate_limit_requests": 1000}),
        rate_limiter=InMemoryRateLimiter(),
    )
    executed_sql: list[str] = []

    def _record_sql(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        executed_sql.append(statement)

    with TestClient(app) as client:
        sync_engine = app.state.engine.sync_engine
        event.listen(sync_engine, "before_cursor_execute", _record_sql)
        try:
            # 1. Nearby around Bengaluru MG Road (10 km radius -> 3 Bengaluru stores ordered)
            near = client.get(
                "/v1/stores/nearby",
                params={"lat": 12.971599, "lng": 77.594563, "radius_km": 10},
            )
            assert near.status_code == 200
            assert near.headers["Cache-Control"] == "no-store"
            codes = [item["kendra_code"] for item in near.json()["items"]]
            assert codes == ["PMBJK-TEST-001", "PMBJK-TEST-003", "PMBJK-TEST-002"]
            dists = [Decimal(item["distance_km"]) for item in near.json()["items"]]
            assert dists == sorted(dists)
            assert dists[0] < Decimal("2.0")

            # Tight 2 km radius returns only MG Road.
            tight = client.get(
                "/v1/stores/nearby",
                params={"lat": 12.971599, "lng": 77.594563, "radius_km": 2},
            )
            assert [i["kendra_code"] for i in tight.json()["items"]] == ["PMBJK-TEST-001"]

            # Zero DB write statements were executed for GPS queries (coordinates never stored).
            write_keywords = ("INSERT", "UPDATE", "DELETE")
            assert not any(sql.lstrip().upper().startswith(write_keywords) for sql in executed_sql)

            # 2. By-pincode lookup: exact match first, then nearby within radius + ETag 304
            pin = client.get("/v1/stores/by-pincode/560001", params={"radius_km": 10})
            assert pin.status_code == 200
            pdata = pin.json()
            assert pdata["items"][0]["kendra_code"] == "PMBJK-TEST-001"
            assert pdata["items"][0]["exact_pincode_match"] is True
            assert len(pdata["items"]) == 3
            pin304 = client.get(
                "/v1/stores/by-pincode/560001",
                params={"radius_km": 10},
                headers={"If-None-Match": pin.headers["ETag"]},
            )
            assert pin304.status_code == 304

            # Unknown pincode returns 404 problem+json
            assert client.get("/v1/stores/by-pincode/999999").status_code == 404
            assert (
                client.get("/v1/stores/by-pincode/999999").headers["content-type"] == PROBLEM_JSON
            )

            # 3. City & typo-tolerant store search
            city = client.get("/v1/stores/search", params={"q": "Bengaluru"})
            assert city.status_code == 200
            assert len(city.json()["items"]) == 3

            typo = client.get("/v1/stores/search", params={"q": "koramangla"})
            assert typo.status_code == 200
            assert typo.json()["items"][0]["kendra_code"] == "PMBJK-TEST-002"

            # 4. Freshness includes store and pincode totals
            fresh = client.get("/v1/meta/freshness").json()
            assert fresh["total_stores"] == 6
            assert fresh["total_pincodes"] == 7
        finally:
            event.remove(sync_engine, "before_cursor_execute", _record_sql)

    # Privacy check on structured logs: exact 6-decimal GPS never logged; 2-decimal truncated!
    assert "12.971599" not in logs.text
    assert "77.594563" not in logs.text
    nearby_logs = logs.events("stores.nearby_query")
    assert len(nearby_logs) == 2
    assert all(e["lat_approx"] == "12.97" and e["lng_approx"] == "77.59" for e in nearby_logs)


def test_stores_cli_end_to_end(
    db_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrate.reset(db_settings)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", db_settings.database_url.get_secret_value())
    runner = CliRunner()

    r1 = runner.invoke(
        cli_app,
        [
            "stores",
            "ingest-pincodes",
            "--file",
            str(PINCODE_FIXTURE),
            "--bronze-dir",
            str(tmp_path / "bronze"),
        ],
    )
    assert r1.exit_code == 0, r1.output
    assert "status=promoted" in r1.output

    r2 = runner.invoke(
        cli_app,
        [
            "stores",
            "ingest-kendras",
            "--file",
            str(KENDRA_FIXTURE),
            "--bronze-dir",
            str(tmp_path / "bronze"),
        ],
    )
    assert r2.exit_code == 0, r2.output
    assert "status=promoted" in r2.output

    r3 = runner.invoke(cli_app, ["stores", "geocode", "--provider", "pincode"])
    assert r3.exit_code == 0, r3.output
    assert "updated=2" in r3.output
