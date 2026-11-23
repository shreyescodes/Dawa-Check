"""Integration tests for Phase 4 read API, PostgreSQL search relevance and no-N+1 queries."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from dawacheck.api.app import create_app
from dawacheck.api.problem import PROBLEM_JSON
from dawacheck.core.config import Environment, Settings
from dawacheck.db import migrate
from dawacheck.db.engine import create_engine
from dawacheck.db.models import CautionFlagRow, FormulationRow, Ingredient, PriceRow, ProductRow
from dawacheck.domain.search import build_product_search_text
from dawacheck.ingest.nppa.pipeline import run_nppa_pipeline
from dawacheck.services.memory import InMemoryRateLimiter
from tests.integration.conftest import DEFAULT_TEST_DATABASE_URL, fetch_all

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "data/sources/nppa.csv"
CURATION = REPO / "data/curation"
GOLDEN_QUERIES = REPO / "tests/golden/search_queries.json"


@dataclass(frozen=True)
class SeededIds:
    metformin_ir_fid: int
    metformin_mr_fid: int
    warfarin_fid: int
    valproate_fid: int
    budesonide_mdi_fid: int
    ja_metformin_pid: int
    glycomet_pid: int
    generic_metformin_pid: int
    metformin_mr_pid: int
    unverified_pid: int
    dolo_pid: int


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


def test_migration_0003_upgrades_backfills_and_downgrades_cleanly(db_settings: Settings) -> None:
    migrate.downgrade(db_settings, "0001_baseline")
    migrate.upgrade(db_settings, "0002_pipeline_core")

    # Seed one formulation + component at 0002 before search_text exists.
    async def seed_pre_0003() -> None:
        engine = create_engine(db_settings)
        try:
            async with engine.begin() as conn:
                ing_id = (
                    await conn.execute(
                        text(
                            "INSERT INTO ingredient (inn_name, display_name, synonyms) "
                            "VALUES ('metformin', 'Metformin', ARRAY[]::varchar[]) RETURNING id"
                        )
                    )
                ).scalar_one()
                fid = (
                    await conn.execute(
                        text(
                            "INSERT INTO formulation ("
                            "key, dosage_form, release_type, route, is_scheduled, separately_priced"
                            ") VALUES ("
                            "'metformin|500mg|tablet|ir|oral', 'tablet', 'ir', 'oral', true, false"
                            ") RETURNING id"
                        )
                    )
                ).scalar_one()
                await conn.execute(
                    text(
                        "INSERT INTO formulation_component ("
                        "formulation_id, ingredient_id, strength_value, strength_unit, strength_key"
                        ") VALUES (:fid, :ing_id, 500, 'mg', '500mg')"
                    ),
                    {"fid": fid, "ing_id": ing_id},
                )
        finally:
            await engine.dispose()

    asyncio.run(seed_pre_0003())

    # Upgrade to 0003 and confirm backfill + new tables + GIN indexes.
    migrate.upgrade(db_settings, "0003_products_and_search")
    assert {"product", "price", "caution_flag"} <= _public_tables(db_settings)
    assert {
        "ix_ingredient_inn_trgm",
        "ix_formulation_search_trgm",
        "ix_formulation_search_tsv",
        "ix_product_search_trgm",
        "ix_product_search_tsv",
        "uq_price_active",
    } <= _public_indexes(db_settings)

    backfilled = fetch_all(
        db_settings,
        "SELECT search_text FROM formulation WHERE key = 'metformin|500mg|tablet|ir|oral'",
    )
    assert len(backfilled) == 1
    tokens = str(backfilled[0][0]).split()
    assert {"metformin", "500", "mg", "tablet", "oral"} <= set(tokens)

    # Downgrade back to 0002 removes Phase 4 tables cleanly.
    migrate.downgrade(db_settings, "0002_pipeline_core")
    tables_after_down = _public_tables(db_settings)
    assert not ({"product", "price", "caution_flag"} & tables_after_down)

    migrate.upgrade(db_settings, "head")


async def _seed_products_and_cautions(db_settings: Settings) -> SeededIds:
    engine = create_engine(db_settings)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime(2026, 11, 23, 0, 0, tzinfo=UTC)
    try:
        async with factory() as session:
            frows = {row.key: row for row in (await session.scalars(select(FormulationRow))).all()}
            met_ir = frows["metformin|500mg|tablet|ir|oral"]
            met_mr = frows["metformin|1000mg|tablet|mr|oral"]
            para_650 = frows["paracetamol|650mg|tablet|ir|oral"]
            amox_clav = frows["amoxicillin+clavulanic acid|500mg+125mg|tablet|ir|oral"]
            warfarin = frows["warfarin|5mg|tablet|ir|oral"]
            valproate = frows["sodium valproate|500mg|tablet|ir|oral"]
            bud_mdi = frows["budesonide|0.2mg/dose|metered_dose_inhaler|ir|inhaled"]

            def make_product(
                f: FormulationRow,
                brand: str,
                mfr: str | None,
                channel: str,
                qty: Decimal,
                unit: str,
                desc: str,
                source: str,
                conf: Decimal,
            ) -> ProductRow:
                return ProductRow(
                    formulation_id=f.id,
                    brand_name=brand,
                    manufacturer=mfr,
                    channel=channel,
                    pack_qty=qty,
                    pack_unit=unit,
                    pack_desc=desc,
                    mapping_source=source,
                    mapping_confidence=conf,
                    source_ref="Phase 4 integration test fixture",
                    search_text=build_product_search_text(brand, mfr, f.search_text),
                )

            ja_met = make_product(
                met_ir,
                "Jan Aushadhi Metformin 500",
                "PMBI",
                "jan_aushadhi",
                Decimal("10"),
                "tablet",
                "10 tablets",
                "official_list",
                Decimal("1.000"),
            )
            glycomet = make_product(
                met_ir,
                "Glycomet 500",
                "USV",
                "brand",
                Decimal("10"),
                "tablet",
                "10 tablets",
                "curated_csv",
                Decimal("1.000"),
            )
            gen_met = make_product(
                met_ir,
                "Generic Metformin 500",
                "Generic India",
                "generic",
                Decimal("10"),
                "tablet",
                "10 tablets",
                "curated_csv",
                Decimal("1.000"),
            )
            mr_met = make_product(
                met_mr,
                "Glycomet GP MR 1000",
                "USV",
                "brand",
                Decimal("10"),
                "tablet",
                "10 tablets",
                "curated_csv",
                Decimal("1.000"),
            )
            unverified = make_product(
                met_ir,
                "Unverified Parser Metformin 500",
                "Unknown",
                "brand",
                Decimal("10"),
                "tablet",
                "10 tablets",
                "parser_inferred",
                Decimal("0.650"),
            )
            dolo = make_product(
                para_650,
                "Dolo 650",
                "Micro Labs",
                "brand",
                Decimal("15"),
                "tablet",
                "15 tablets",
                "curated_csv",
                Decimal("1.000"),
            )
            ja_para = make_product(
                para_650,
                "Jan Aushadhi Paracetamol 650",
                "PMBI",
                "jan_aushadhi",
                Decimal("15"),
                "tablet",
                "15 tablets",
                "official_list",
                Decimal("1.000"),
            )
            augmentin = make_product(
                amox_clav,
                "Augmentin 625 Duo",
                "GSK",
                "brand",
                Decimal("10"),
                "tablet",
                "10 tablets",
                "curated_csv",
                Decimal("1.000"),
            )
            session.add_all(
                [ja_met, glycomet, gen_met, mr_met, unverified, dolo, ja_para, augmentin]
            )
            await session.flush()

            session.add_all(
                [
                    PriceRow(
                        product_id=ja_met.id,
                        mrp_pack=Decimal("8.0000"),
                        mrp_unit=Decimal("0.8000"),
                        unit="tablet",
                        valid_from=date(2026, 4, 1),
                        valid_to=None,
                        retrieved_at=now,
                        source_ref="PMBI integration fixture",
                    ),
                    PriceRow(
                        product_id=gen_met.id,
                        mrp_pack=Decimal("12.0000"),
                        mrp_unit=Decimal("1.2000"),
                        unit="tablet",
                        valid_from=date(2026, 4, 1),
                        valid_to=None,
                        retrieved_at=now,
                        source_ref="Curated generic fixture",
                    ),
                    PriceRow(
                        product_id=unverified.id,
                        mrp_pack=Decimal("1.0000"),
                        mrp_unit=Decimal("0.1000"),
                        unit="tablet",
                        valid_from=date(2026, 4, 1),
                        valid_to=None,
                        retrieved_at=now,
                        source_ref="Untrusted parser fixture",
                    ),
                    PriceRow(
                        product_id=ja_para.id,
                        mrp_pack=Decimal("12.0000"),
                        mrp_unit=Decimal("0.8000"),
                        unit="tablet",
                        valid_from=date(2026, 4, 1),
                        valid_to=None,
                        retrieved_at=now,
                        source_ref="PMBI integration fixture",
                    ),
                ]
            )

            warfarin_ing = await session.scalar(
                select(Ingredient).where(Ingredient.inn_name == "warfarin")
            )
            assert warfarin_ing is not None
            session.add(
                CautionFlagRow(
                    ingredient_id=warfarin_ing.id,
                    kind="nti",
                    text_en=(
                        "Narrow therapeutic index medicine: talk to your doctor before switching."
                    ),
                    text_hi="संकरा चिकित्सीय सूचकांक वाली दवा: बदलने से पहले डॉक्टर से सलाह लें।",
                    source_ref="DawaCheck curated NTI list (fixture)",
                )
            )
            await session.commit()

            return SeededIds(
                metformin_ir_fid=met_ir.id,
                metformin_mr_fid=met_mr.id,
                warfarin_fid=warfarin.id,
                valproate_fid=valproate.id,
                budesonide_mdi_fid=bud_mdi.id,
                ja_metformin_pid=ja_met.id,
                glycomet_pid=glycomet.id,
                generic_metformin_pid=gen_met.id,
                metformin_mr_pid=mr_met.id,
                unverified_pid=unverified.id,
                dolo_pid=dolo.id,
            )
    finally:
        await engine.dispose()


@pytest.fixture(scope="module")
def seeded_api_db(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Settings, SeededIds]:
    settings = Settings(
        _env_file=None,
        app_env=Environment.TEST,
        database_url=os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL),
    )
    migrate.reset(settings)
    bronze_dir = tmp_path_factory.mktemp("bronze_api")
    outcomes = asyncio.run(
        run_nppa_pipeline(
            settings,
            manifest_path=MANIFEST,
            curation_dir=CURATION,
            bronze_dir=bronze_dir,
            repo_root=REPO,
            offline=True,
        )
    )
    assert [o.status for o in outcomes] == ["promoted", "promoted", "promoted"]
    ids = asyncio.run(_seed_products_and_cautions(settings))
    return settings, ids


def _build_real_app(db_settings: Settings) -> Any:
    cfg = db_settings.model_copy(update={"rate_limit_requests": 1000})
    return create_app(cfg, rate_limiter=InMemoryRateLimiter())


def test_golden_search_queries_rank_expected_hit_in_top_3(
    seeded_api_db: tuple[Settings, SeededIds],
) -> None:
    db_settings, _ids = seeded_api_db
    cases = json.loads(GOLDEN_QUERIES.read_text(encoding="utf-8"))
    assert len(cases) >= 20

    app = _build_real_app(db_settings)
    with TestClient(app) as client:
        failures: list[str] = []
        for case in cases:
            resp = client.get("/v1/search", params={"q": case["query"], "limit": 5})
            assert resp.status_code == 200, f"query={case['query']!r} -> {resp.text}"
            top3 = resp.json()["items"][:3]

            # Untrusted parser_inferred products must never appear in search.
            for item in resp.json()["items"]:
                assert "Unverified Parser" not in item["title"]

            matched = False
            for hit in top3:
                key = hit["formulation_key"]
                kind_ok = "expected_kind" not in case or hit["kind"] == case["expected_kind"]
                if not kind_ok:
                    continue
                if "expected_formulation_key" in case:
                    if key == case["expected_formulation_key"]:
                        matched = True
                        break
                else:
                    prefix_ok = key.startswith(case.get("expected_formulation_prefix", ""))
                    contains_ok = case.get("expected_formulation_contains", "") in key
                    if prefix_ok and contains_ok:
                        matched = True
                        break
            if not matched:
                got = [(h["kind"], h["title"], h["formulation_key"], h["score"]) for h in top3]
                failures.append(f"{case['category']} {case['query']!r}: got top3={got}")
        assert not failures, "Golden search relevance failures:\n" + "\n".join(failures)


def test_api_v1_end_to_end_against_real_postgres(
    seeded_api_db: tuple[Settings, SeededIds],
) -> None:
    db_settings, ids = seeded_api_db
    app = _build_real_app(db_settings)
    with TestClient(app) as client:
        # 1. Search caching & ETag 304
        s1 = client.get("/v1/search", params={"q": "metformin 500"})
        assert s1.status_code == 200
        assert "ETag" in s1.headers
        assert "s-maxage=300" in s1.headers["Cache-Control"]
        s2 = client.get(
            "/v1/search",
            params={"q": "metformin 500"},
            headers={"If-None-Match": s1.headers["ETag"]},
        )
        assert s2.status_code == 304

        # 2. Formulation details: real NPPA ceiling + provenance + notes + cautions
        valp = client.get(f"/v1/formulations/{ids.valproate_fid}")
        assert valp.status_code == 200
        vdata = valp.json()
        assert vdata["active_ceiling"] is not None
        assert vdata["active_ceiling"]["notification_ref"] == "S.O. 1575(E)"
        assert len(vdata["active_ceiling"]["artifact_sha256"]) == 64
        assert any(n["note_code"] == "g" for n in vdata["ceiling_notes"])

        # Modified-release auto caution + suppress_cheaper_prompt
        met_mr = client.get(f"/v1/formulations/{ids.metformin_mr_fid}")
        assert met_mr.status_code == 200
        assert met_mr.json()["suppress_cheaper_prompt"] is True
        assert any(c["kind"] == "modified_release" for c in met_mr.json()["cautions"])

        # Inhaler device auto caution
        bud_mdi = client.get(f"/v1/formulations/{ids.budesonide_mdi_fid}")
        assert bud_mdi.status_code == 200
        assert bud_mdi.json()["suppress_cheaper_prompt"] is True
        assert any(c["kind"] == "device" for c in bud_mdi.json()["cautions"])

        # Curated NTI caution on Warfarin
        warf = client.get(f"/v1/formulations/{ids.warfarin_fid}")
        assert warf.status_code == 200
        assert warf.json()["suppress_cheaper_prompt"] is True
        assert any(c["kind"] == "nti" for c in warf.json()["cautions"])

        # 3. Formulation products: only trusted products (parser_inferred excluded!)
        fprods = client.get(f"/v1/formulations/{ids.metformin_ir_fid}/products")
        assert fprods.status_code == 200
        pids = [p["id"] for p in fprods.json()["items"]]
        assert ids.ja_metformin_pid in pids
        assert ids.glycomet_pid in pids
        assert ids.generic_metformin_pid in pids
        assert ids.unverified_pid not in pids

        # 4. Product detail: trusted succeeds, parser_inferred returns 404
        p_ok = client.get(f"/v1/products/{ids.ja_metformin_pid}")
        assert p_ok.status_code == 200
        assert p_ok.json()["product"]["active_price"]["mrp_unit"] == "0.8000"

        p_untrusted = client.get(f"/v1/products/{ids.unverified_pid}")
        assert p_untrusted.status_code == 404
        assert p_untrusted.headers["content-type"] == PROBLEM_JSON

        # 5. Product alternatives: Tier A cheapest-first before Tier B; no parser_inferred
        alts = client.get(f"/v1/products/{ids.glycomet_pid}/alternatives")
        assert alts.status_code == 200
        alt_items = alts.json()["items"]
        assert [a["product"]["id"] for a in alt_items[:2]] == [
            ids.ja_metformin_pid,
            ids.generic_metformin_pid,
        ]
        assert [a["relation"] for a in alt_items[:2]] == ["tier_a", "tier_a"]
        tier_b = [a for a in alt_items if a["relation"] == "tier_b"]
        assert len(tier_b) == 1
        assert tier_b[0]["product"]["id"] == ids.metformin_mr_pid
        assert set(tier_b[0]["differences"]) == {"strength", "release"}
        assert all(a["product"]["id"] != ids.unverified_pid for a in alt_items)

        # 6. Stateless analysis against real NPPA ceiling + GST table + Jan Aushadhi savings
        recent_mrp_date = datetime.now(UTC).date().isoformat()
        analysis = client.post(
            "/v1/analysis",
            json={
                "items": [
                    {
                        "product_id": ids.glycomet_pid,
                        "user_mrp_pack": "50.00",
                        "user_pack_desc": "strip of 10",
                        "user_mrp_date": recent_mrp_date,
                        "quantity_needed": "30",
                        "pack_confirmed": True,
                    },
                    {
                        "formulation_id": ids.warfarin_fid,
                        "user_mrp_pack": "100.00",
                        "user_pack_qty": "10",
                        "user_pack_unit": "tablet",
                        "quantity_needed": "10",
                    },
                ]
            },
        )
        assert analysis.status_code == 200
        assert analysis.headers["Cache-Control"] == "no-store"
        adata = analysis.json()
        met_res, warf_res = adata["items"]
        assert met_res["user_unit_price"] == "5.0000"
        assert met_res["ceiling_check"]["status"] == "above_user_entered"
        assert met_res["ceiling_check"]["gst_rate"] == "0.0500"
        assert "1800 111 255" in met_res["ceiling_check"]["escalation_notice"]
        assert met_res["best_tier_a_saving"] == "126.0000"
        assert adata["total_potential_saving_display"] == "126.00"
        assert warf_res["suppress_cheaper_prompt"] is True
        assert warf_res["best_tier_a_saving"] is None

        # 7. Freshness reflects live DB state
        fresh = client.get("/v1/meta/freshness")
        assert fresh.status_code == 200
        fdata = fresh.json()
        assert len(fdata["series"]) == 3
        assert fdata["active_ceiling_prices"] == 738
        assert fdata["pending_review_items"] == 179
        # 7 trusted products seeded (unverified parser_inferred excluded from count)
        assert fdata["total_products"] == 7


def test_alternatives_and_analysis_have_constant_query_count_no_n_plus_1(
    seeded_api_db: tuple[Settings, SeededIds],
) -> None:
    db_settings, ids = seeded_api_db
    app = _build_real_app(db_settings)
    query_counts: list[int] = []
    counting = False

    def _before_execute(*_args: Any) -> None:
        if counting:
            query_counts[-1] += 1

    def count_queries(fn: Any) -> int:
        nonlocal counting
        query_counts.append(0)
        counting = True
        try:
            fn()
        finally:
            counting = False
        return query_counts[-1]

    async def add_extra_products() -> list[int]:
        helper_engine = create_engine(db_settings)
        factory = async_sessionmaker(helper_engine, expire_on_commit=False)
        now = datetime(2026, 11, 23, 0, 0, tzinfo=UTC)
        created: list[int] = []
        try:
            async with factory() as session:
                met_ir = await session.get(FormulationRow, ids.metformin_ir_fid)
                assert met_ir is not None
                for i in range(15):
                    prod = ProductRow(
                        formulation_id=met_ir.id,
                        brand_name=f"Extra Metformin Brand {i}",
                        manufacturer="Test Labs",
                        channel="generic",
                        pack_qty=Decimal("10"),
                        pack_unit="tablet",
                        pack_desc="10 tablets",
                        mapping_source="curated_csv",
                        mapping_confidence=Decimal("1.000"),
                        source_ref="N+1 test fixture",
                        search_text=build_product_search_text(
                            f"Extra Metformin Brand {i}", "Test Labs", met_ir.search_text
                        ),
                    )
                    session.add(prod)
                    await session.flush()
                    created.append(prod.id)
                    session.add(
                        PriceRow(
                            product_id=prod.id,
                            mrp_pack=Decimal("15.0000"),
                            mrp_unit=Decimal("1.5000"),
                            unit="tablet",
                            valid_from=date(2026, 4, 1),
                            valid_to=None,
                            retrieved_at=now,
                            source_ref="N+1 test fixture",
                        )
                    )
                await session.commit()
        finally:
            await helper_engine.dispose()
        return created

    async def remove_extra_products(extra_ids: list[int]) -> None:
        helper_engine = create_engine(db_settings)
        factory = async_sessionmaker(helper_engine, expire_on_commit=False)
        try:
            async with factory() as session:
                await session.execute(
                    text("DELETE FROM product WHERE id = ANY(:ids)"),
                    {"ids": extra_ids},
                )
                await session.commit()
        finally:
            await helper_engine.dispose()

    extra_ids: list[int] = []
    try:
        with TestClient(app) as client:
            sync_engine = app.state.engine.sync_engine
            event.listen(sync_engine, "before_cursor_execute", _before_execute)
            try:
                alt_before = count_queries(
                    lambda: client.get(f"/v1/products/{ids.glycomet_pid}/alternatives")
                )
                analysis_before = count_queries(
                    lambda: client.post(
                        "/v1/analysis", json={"items": [{"product_id": ids.glycomet_pid}]}
                    )
                )
                extra_ids = asyncio.run(add_extra_products())
                alt_after = count_queries(
                    lambda: client.get(f"/v1/products/{ids.glycomet_pid}/alternatives")
                )
                analysis_after = count_queries(
                    lambda: client.post(
                        "/v1/analysis", json={"items": [{"product_id": ids.glycomet_pid}]}
                    )
                )
                assert alt_after == alt_before
                assert analysis_after == analysis_before
                assert alt_before <= 15
            finally:
                event.remove(sync_engine, "before_cursor_execute", _before_execute)
    finally:
        if extra_ids:
            asyncio.run(remove_extra_products(extra_ids))
