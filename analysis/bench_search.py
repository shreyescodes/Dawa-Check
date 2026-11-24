"""Reproducible 10x synthetic corpus search benchmark for ADR-002.

Seeds PostgreSQL with the real 3 NPPA 2026 notifications (~738 formulations) plus
synthetic formulations and trusted products totaling 7,500 formulations and
15,000 products (10x the official corpus), then:

1. Verifies GIN index usage via `EXPLAIN (ANALYZE, BUFFERS)` on exact, typo,
   joined-word and combination queries.
2. Verifies all golden relevance queries (`tests/golden/search_queries.json`)
   still place the expected hit in the top 3 at 10x scale.
3. Drives sustained 50 requests/second load for 10 seconds (500 searches) and
   reports p50, p95, p99 and max latency against the SPEC §7 target (< 150 ms).

Usage:
    TEST_DATABASE_URL=postgresql://dawacheck:dawacheck@localhost:55432/dawacheck_test \
        uv run python analysis/bench_search.py
"""

from __future__ import annotations

import asyncio
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from dawacheck.core.config import Environment, Settings
from dawacheck.db import migrate
from dawacheck.db.engine import create_engine
from dawacheck.db.models import (
    FormulationComponentRow,
    FormulationRow,
    Ingredient,
    PriceRow,
    ProductRow,
)
from dawacheck.domain.forms import DosageForm, ReleaseType, Route
from dawacheck.domain.formulation import Component, Formulation
from dawacheck.domain.quantity import Strength, Unit, strength_key
from dawacheck.domain.search import (
    build_formulation_search_text,
    build_product_search_text,
    parse_search_query,
)
from dawacheck.ingest.nppa.pipeline import run_nppa_pipeline
from dawacheck.services.search import _SEARCH_SQL, PostgresSearchProvider, _build_params

REPO = Path(__file__).resolve().parents[1]
MANIFEST = REPO / "data/sources/nppa.csv"
CURATION = REPO / "data/curation"
GOLDEN_QUERIES = REPO / "tests/golden/search_queries.json"

TARGET_FORMULATIONS = 7_500
TARGET_PRODUCTS = 15_000
TARGET_RPS = 50
DURATION_SECONDS = 10
P95_BUDGET_MS = 150.0

_SYNTH_PREFIXES = (
    "aceto",
    "albu",
    "bacl",
    "beclo",
    "cande",
    "carve",
    "cefpo",
    "clopi",
    "dapag",
    "deslo",
    "dompe",
    "dulox",
    "empag",
    "escit",
    "etori",
    "febux",
    "fenof",
    "fexof",
    "fluv",
    "gabap",
    "glime",
    "irbes",
    "ivabr",
    "ketor",
    "lacos",
    "leflun",
    "linag",
    "lorat",
    "mefen",
    "melox",
    "mirtaz",
    "monte",
    "moxif",
    "nebiv",
    "nifed",
    "olmes",
    "ondan",
    "oxcar",
    "piogl",
    "prami",
    "prega",
    "queti",
    "rabep",
    "ramip",
    "rosuv",
    "sertr",
    "sitag",
    "tamsu",
    "telmi",
    "torse",
    "trama",
    "vilda",
    "voglib",
    "zolpi",
)
_SYNTH_SUFFIXES = ("zol", "pril", "sartan", "statin", "gliptin", "prazole", "vir", "mab", "mycin")
_SYNTH_STRENGTHS = (5, 10, 20, 25, 40, 50, 75, 100, 150, 200, 250, 500)
_SYNTH_FORMS = (
    (DosageForm.TABLET, Route.ORAL, ReleaseType.IR, "tablet"),
    (DosageForm.CAPSULE, Route.ORAL, ReleaseType.IR, "capsule"),
    (DosageForm.TABLET, Route.ORAL, ReleaseType.SR, "tablet"),
)
_BRAND_SUFFIXES = ("Plus", "Forte", "Max", "Care", "Life", "Med", "Cure", "Relief")


def _settings() -> Settings:
    url = os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql://dawacheck:dawacheck@localhost:55432/dawacheck_test",
    )
    return Settings(_env_file=None, app_env=Environment.TEST, database_url=url)


async def _seed_10x_corpus(settings: Settings) -> tuple[int, int]:
    with tempfile.TemporaryDirectory() as tmp:
        outcomes = await run_nppa_pipeline(
            settings,
            manifest_path=MANIFEST,
            curation_dir=CURATION,
            bronze_dir=Path(tmp) / "bronze",
            repo_root=REPO,
            offline=True,
        )
        if not all(o.status == "promoted" for o in outcomes):
            raise RuntimeError(
                f"Expected all NPPA runs promoted, got {[o.status for o in outcomes]}"
            )

    engine = create_engine(settings)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime(2026, 11, 23, 0, 0, tzinfo=UTC)

    try:
        async with factory() as session:
            existing_forms = list((await session.scalars(select(FormulationRow))).all())
            form_by_key = {f.key: f for f in existing_forms}

            # Seed realistic known brands for golden brand queries.
            known_products = [
                ("paracetamol|650mg|tablet|ir|oral", "Dolo 650", "Micro Labs", "brand", "15"),
                (
                    "paracetamol|650mg|tablet|ir|oral",
                    "Jan Aushadhi Paracetamol 650",
                    "PMBI",
                    "jan_aushadhi",
                    "15",
                ),
                ("metformin|500mg|tablet|ir|oral", "Glycomet 500", "USV", "brand", "10"),
                (
                    "metformin|500mg|tablet|ir|oral",
                    "Jan Aushadhi Metformin 500",
                    "PMBI",
                    "jan_aushadhi",
                    "10",
                ),
                (
                    "amoxicillin+clavulanic acid|500mg+125mg|tablet|ir|oral",
                    "Augmentin 625 Duo",
                    "GSK",
                    "brand",
                    "10",
                ),
            ]
            for fkey, brand, mfr, channel, qty in known_products:
                f = form_by_key[fkey]
                prod = ProductRow(
                    formulation_id=f.id,
                    brand_name=brand,
                    manufacturer=mfr,
                    channel=channel,
                    pack_qty=Decimal(qty),
                    pack_unit="tablet",
                    pack_desc=f"{qty} tablets",
                    mapping_source="curated_csv",
                    mapping_confidence=Decimal("1.000"),
                    source_ref="ADR-002 benchmark fixture",
                    search_text=build_product_search_text(brand, mfr, f.search_text),
                )
                session.add(prod)

            # Generate synthetic ingredients and formulations up to TARGET_FORMULATIONS.
            needed_forms = max(0, TARGET_FORMULATIONS - len(existing_forms))
            existing_inns = set((await session.scalars(select(Ingredient.inn_name))).all())
            synth_names = [
                f"{p}{s}"
                for p in _SYNTH_PREFIXES
                for s in _SYNTH_SUFFIXES
                if f"{p}{s}" not in existing_inns
            ]
            synth_ings: list[Ingredient] = []
            for name in synth_names:
                ing = Ingredient(inn_name=name, display_name=name.title(), synonyms=[])
                session.add(ing)
                synth_ings.append(ing)
            await session.flush()

            created_forms: list[FormulationRow] = []
            idx = 0
            for ing in synth_ings:
                for mg in _SYNTH_STRENGTHS:
                    for form_enum, route_enum, rel_enum, _unit in _SYNTH_FORMS:
                        if idx >= needed_forms:
                            break
                        strength = Strength(Decimal(mg), Unit.MG)
                        dom = Formulation(
                            components=(Component(ing.inn_name, strength),),
                            form=form_enum,
                            route=route_enum,
                            release=rel_enum,
                        )
                        if dom.key in form_by_key:
                            continue
                        stext = build_formulation_search_text(
                            dom, display_names={ing.inn_name: ing.display_name}
                        )
                        frow = FormulationRow(
                            key=dom.key,
                            dosage_form=form_enum.value,
                            release_type=rel_enum.value,
                            route=route_enum.value,
                            is_scheduled=(idx % 5 == 0),
                            separately_priced=False,
                            search_text=stext,
                        )
                        session.add(frow)
                        created_forms.append(frow)
                        form_by_key[dom.key] = frow
                        idx += 1
                    if idx >= needed_forms:
                        break
                if idx >= needed_forms:
                    break

            await session.flush()

            # Attach components in bulk.
            ing_by_name = {i.inn_name: i.id for i in synth_ings}
            comp_rows: list[FormulationComponentRow] = []
            for frow in created_forms:
                inn, strength_part, *_ = frow.key.split("|")
                mg_val = Decimal(strength_part.removesuffix("mg"))
                comp_rows.append(
                    FormulationComponentRow(
                        formulation_id=frow.id,
                        ingredient_id=ing_by_name[inn],
                        strength_value=mg_val,
                        strength_unit="mg",
                        strength_key=strength_key(Strength(mg_val, Unit.MG)),
                    )
                )
            session.add_all(comp_rows)

            # Generate synthetic products up to TARGET_PRODUCTS (2 per formulation).
            all_forms = list(form_by_key.values())
            prod_count = len(known_products)
            batch_prods: list[ProductRow] = []
            for i in range(TARGET_PRODUCTS - prod_count):
                frow = all_forms[i % len(all_forms)]
                base_name = frow.search_text.split()[0].title()
                suffix = _BRAND_SUFFIXES[i % len(_BRAND_SUFFIXES)]
                brand = f"{base_name}{suffix} {i}"
                mfr = f"SynthPharma {i % 50}"
                channel = "jan_aushadhi" if i % 6 == 0 else ("generic" if i % 3 == 0 else "brand")
                prod = ProductRow(
                    formulation_id=frow.id,
                    brand_name=brand,
                    manufacturer=mfr,
                    channel=channel,
                    pack_qty=Decimal("10"),
                    pack_unit="tablet",
                    pack_desc="10 tablets",
                    mapping_source="official_list" if channel == "jan_aushadhi" else "curated_csv",
                    mapping_confidence=Decimal("1.000"),
                    source_ref="ADR-002 synthetic benchmark",
                    search_text=build_product_search_text(brand, mfr, frow.search_text),
                )
                batch_prods.append(prod)
                if len(batch_prods) >= 2000:
                    session.add_all(batch_prods)
                    await session.flush()
                    session.add_all(
                        [
                            PriceRow(
                                product_id=p.id,
                                mrp_pack=Decimal("25.0000"),
                                mrp_unit=Decimal("2.5000"),
                                unit="tablet",
                                valid_from=date(2026, 4, 1),
                                valid_to=None,
                                retrieved_at=now,
                                source_ref="ADR-002 synthetic benchmark",
                            )
                            for p in batch_prods
                            if p.channel == "jan_aushadhi"
                        ]
                    )
                    batch_prods = []
            if batch_prods:
                session.add_all(batch_prods)
                await session.flush()

            await session.commit()

        # Run VACUUM ANALYZE outside a transaction block.
        async with engine.connect() as conn:
            autocommit = await conn.execution_options(isolation_level="AUTOCOMMIT")
            await autocommit.execute(text("VACUUM ANALYZE ingredient"))
            await autocommit.execute(text("VACUUM ANALYZE formulation"))
            await autocommit.execute(text("VACUUM ANALYZE formulation_component"))
            await autocommit.execute(text("VACUUM ANALYZE product"))
            await autocommit.execute(text("VACUUM ANALYZE price"))

        async with factory() as session:
            f_total = int(
                (await session.execute(text("SELECT count(*) FROM formulation"))).scalar_one()
            )
            p_total = int(
                (await session.execute(text("SELECT count(*) FROM product"))).scalar_one()
            )
            return f_total, p_total
    finally:
        await engine.dispose()


async def _run_explain_checks(settings: Settings) -> dict[str, dict[str, Any]]:
    engine = create_engine(settings)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    queries = ["metformin 500", "paracetmol 500", "dolo650", "amoxicillin clavulanic"]
    plans: dict[str, dict[str, Any]] = {}
    explain_sql = text(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) {_SEARCH_SQL.text}")
    try:
        async with factory() as session:
            for q in queries:
                parsed = parse_search_query(q)
                params = _build_params(parsed, limit=20, offset=0)
                await session.execute(text("SET LOCAL pg_trgm.word_similarity_threshold = 0.40"))
                await session.execute(text("SET LOCAL pg_trgm.similarity_threshold = 0.30"))
                lines = [str(r[0]) for r in (await session.execute(explain_sql, params)).all()]
                plan_text = "\n".join(lines)
                exec_line = next((ln for ln in lines if "Execution Time:" in ln), "")
                gin_indexes = [
                    idx
                    for idx in (
                        "ix_formulation_search_tsv",
                        "ix_formulation_search_trgm",
                        "ix_ingredient_inn_trgm",
                        "ix_product_search_tsv",
                        "ix_product_search_trgm",
                    )
                    if idx in plan_text
                ]
                plans[q] = {
                    "execution_time": exec_line.strip(),
                    "gin_indexes_used": gin_indexes,
                }
    finally:
        await engine.dispose()
    return plans


async def _verify_golden_at_10x(provider: PostgresSearchProvider) -> tuple[int, list[str]]:
    cases = json.loads(GOLDEN_QUERIES.read_text(encoding="utf-8"))
    failures: list[str] = []
    for case in cases:
        page = await provider.search(case["query"], limit=5)
        top3 = page.items[:3]
        matched = False
        for hit in top3:
            kind_ok = "expected_kind" not in case or hit.kind == case["expected_kind"]
            if not kind_ok:
                continue
            if "expected_formulation_key" in case:
                if hit.formulation_key == case["expected_formulation_key"]:
                    matched = True
                    break
            else:
                prefix_ok = hit.formulation_key.startswith(
                    case.get("expected_formulation_prefix", "")
                )
                contains_ok = case.get("expected_formulation_contains", "") in hit.formulation_key
                if prefix_ok and contains_ok:
                    matched = True
                    break
        if not matched:
            got = [(h.kind, h.title, h.formulation_key, str(h.score)) for h in top3]
            failures.append(f"{case['query']!r}: got={got}")
    return len(cases), failures


async def _run_50rps_benchmark(settings: Settings) -> dict[str, Any]:
    engine = create_engine(settings)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    provider = PostgresSearchProvider(factory)
    cases = json.loads(GOLDEN_QUERIES.read_text(encoding="utf-8"))
    queries = [c["query"] for c in cases]

    try:
        # Warm up pool and shared buffers.
        for q in queries[:5]:
            await provider.search(q, limit=20)

        golden_total, golden_failures = await _verify_golden_at_10x(provider)

        total_requests = TARGET_RPS * DURATION_SECONDS
        interval = 1.0 / TARGET_RPS
        latencies_ms: list[float] = []
        sem = asyncio.Semaphore(20)

        async def fire(query: str, scheduled_at: float) -> None:
            delay = scheduled_at - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
            async with sem:
                t0 = time.perf_counter()
                await provider.search(query, limit=20)
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        start = time.perf_counter()
        tasks = [
            asyncio.create_task(fire(queries[i % len(queries)], start + i * interval))
            for i in range(total_requests)
        ]
        await asyncio.gather(*tasks)
        wall_s = time.perf_counter() - start
    finally:
        await engine.dispose()

    latencies_ms.sort()

    def pct(p: float) -> float:
        idx = min(len(latencies_ms) - 1, max(0, round((p / 100.0) * (len(latencies_ms) - 1))))
        return round(latencies_ms[idx], 2)

    return {
        "total_requests": total_requests,
        "wall_seconds": round(wall_s, 2),
        "achieved_rps": round(total_requests / wall_s, 1),
        "p50_ms": pct(50),
        "p95_ms": pct(95),
        "p99_ms": pct(99),
        "max_ms": round(max(latencies_ms), 2),
        "mean_ms": round(statistics.mean(latencies_ms), 2),
        "golden_total": golden_total,
        "golden_passed": golden_total - len(golden_failures),
        "golden_failures": golden_failures,
        "passes_budget": pct(95) < P95_BUDGET_MS and not golden_failures,
    }


def _out(line: str) -> None:
    sys.stdout.write(f"{line}\n")


async def _run_benchmark(settings: Settings) -> int:
    _out(f"Host: {platform.platform()} · Python {platform.python_version()}")
    _out(
        f"Seeding 10x synthetic corpus "
        f"({TARGET_FORMULATIONS} formulations, {TARGET_PRODUCTS} products)..."
    )
    t0 = time.perf_counter()
    f_total, p_total = await _seed_10x_corpus(settings)
    elapsed = time.perf_counter() - t0
    _out(f"Seeded {f_total} formulations and {p_total} products in {elapsed:.2f}s")

    _out("\n--- EXPLAIN (ANALYZE, BUFFERS) index verification ---")
    plans = await _run_explain_checks(settings)
    for q, info in plans.items():
        _out(f"  query={q!r:26s} {info['execution_time']}  indexes={info['gin_indexes_used']}")

    _out(f"\n--- Sustained {TARGET_RPS} rps x {DURATION_SECONDS}s load benchmark ---")
    report = await _run_50rps_benchmark(settings)
    _out(json.dumps(report, indent=2))
    return 0 if report["passes_budget"] else 1


def main() -> int:
    settings = _settings()
    migrate.reset(settings)
    return asyncio.run(_run_benchmark(settings))


if __name__ == "__main__":
    raise SystemExit(main())
