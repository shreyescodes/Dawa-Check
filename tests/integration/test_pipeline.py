"""Integration tests for the Phase 3 NPPA data pipeline against a real PostgreSQL 16."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest
from pypdf import PdfReader, PdfWriter
from sqlalchemy.ext.asyncio import async_sessionmaker
from typer.testing import CliRunner

from dawacheck.cli.main import app
from dawacheck.core.config import Settings
from dawacheck.db import migrate
from dawacheck.db.engine import create_engine
from dawacheck.domain.forms import DosageForm, ReleaseType, Route
from dawacheck.domain.formulation import Component, Formulation
from dawacheck.domain.pack import PackUnit
from dawacheck.domain.quantity import Strength, Unit
from dawacheck.ingest.bronze import sha256_hex
from dawacheck.ingest.freshness import read_freshness
from dawacheck.ingest.gates import SilverBatch, SilverCeiling
from dawacheck.ingest.http import Fetcher
from dawacheck.ingest.nppa.pipeline import run_nppa_pipeline
from dawacheck.ingest.promote import NPPA_SOURCE, ArtifactSpec, promote_silver_batch
from tests.integration.conftest import fetch_all

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "data/sources/nppa.csv"
CURATION = REPO / "data/curation"
PDF_1575 = REPO / "data/fixtures/nppa/so-1575e-2026-03-25-ceiling-prices-nlem2022.pdf"
PDF_1582 = REPO / "data/fixtures/nppa/so-1582e-2026-03-25-ceiling-prices-nlem2011.pdf"

PIPELINE_TABLES = {
    "source",
    "raw_artifact",
    "ingest_run",
    "ingredient",
    "formulation",
    "formulation_component",
    "ceiling_price",
    "gst_rate",
    "salt_form_equivalence",
    "ceiling_note",
    "match_review_queue",
}


def _public_tables(settings: Settings) -> set[str]:
    rows = fetch_all(
        settings,
        "SELECT tablename FROM pg_tables "
        "WHERE schemaname = 'public' AND tablename != 'alembic_version'",
    )
    return {str(row[0]) for row in rows}


def _gold_snapshot(settings: Settings) -> dict[str, list[tuple[object, ...]]]:
    queries = {
        "ingredient": (
            "SELECT inn_name, display_name, synonyms, atc_code FROM ingredient ORDER BY inn_name"
        ),
        "formulation": (
            "SELECT key, dosage_form, release_type, route, is_scheduled, "
            "separately_priced, nlem_ref FROM formulation ORDER BY key"
        ),
        "formulation_component": (
            "SELECT f.key, i.inn_name, fc.salt_form, fc.strength_value, fc.strength_unit, "
            "fc.per_value, fc.per_unit, fc.strength_key "
            "FROM formulation_component fc "
            "JOIN formulation f ON f.id = fc.formulation_id "
            "JOIN ingredient i ON i.id = fc.ingredient_id "
            "ORDER BY f.key, i.inn_name"
        ),
        "ceiling_price": (
            "SELECT f.key, cp.unit, cp.unit_price_ex_gst, cp.notification_ref, "
            "cp.notified_on, cp.valid_from, cp.valid_to, cp.derived_from_note "
            "FROM ceiling_price cp "
            "JOIN formulation f ON f.id = cp.formulation_id "
            "ORDER BY f.key, cp.unit, cp.valid_from"
        ),
        "gst_rate": (
            "SELECT scope, rate, valid_from, valid_to, source_ref, notes "
            "FROM gst_rate ORDER BY scope, valid_from"
        ),
        "salt_form_equivalence": (
            "SELECT ingredient_name, salt_form_a, salt_form_b, source_ref, reviewed_by "
            "FROM salt_form_equivalence ORDER BY ingredient_name, salt_form_a, salt_form_b"
        ),
        "ceiling_note": (
            "SELECT note_code, kind, ingredient_name, detail, source_ref "
            "FROM ceiling_note ORDER BY note_code, ingredient_name"
        ),
        "match_review_queue": (
            "SELECT notification_ref, row_ref, raw_text, reason, status "
            "FROM match_review_queue ORDER BY notification_ref, row_ref"
        ),
    }
    return {name: [tuple(r) for r in fetch_all(settings, sql)] for name, sql in queries.items()}


def test_migration_0002_upgrades_and_downgrades_cleanly(db_settings: Settings) -> None:
    migrate.downgrade(db_settings, "0001_baseline")
    assert _public_tables(db_settings) == set()

    migrate.upgrade(db_settings, "0002_pipeline_core")
    assert _public_tables(db_settings) == PIPELINE_TABLES

    migrate.downgrade(db_settings, "0001_baseline")
    assert _public_tables(db_settings) == set()

    migrate.upgrade(db_settings, "head")


def test_full_offline_raw_to_gold_and_idempotent_rerun(
    db_settings: Settings, tmp_path: Path
) -> None:
    migrate.reset(db_settings)
    bronze_dir = tmp_path / "bronze"

    first = asyncio.run(
        run_nppa_pipeline(
            db_settings,
            manifest_path=MANIFEST,
            curation_dir=CURATION,
            bronze_dir=bronze_dir,
            repo_root=REPO,
            offline=True,
        )
    )
    assert len(first) == 3
    assert [o.status for o in first] == ["promoted", "promoted", "promoted"]
    assert sum(o.rows_in for o in first) == 911
    assert sum(o.rows_derived for o in first) == 6

    # Every row is accounted for: direct ceilings + queued rows == 911.
    total_active = sum(o.rows_out for o in first)
    total_queued = sum(o.rows_queued for o in first)
    assert (total_active - 6) + total_queued == 911

    # Freshness summary matches gold table counts.
    async def check_freshness() -> None:
        engine = create_engine(db_settings)
        try:
            summary = await read_freshness(async_sessionmaker(engine, expire_on_commit=False))
        finally:
            await engine.dispose()
        assert len(summary.series) == 3
        assert all(item.last_run_status == "promoted" for item in summary.series)
        assert all(item.last_artifact_sha256 is not None for item in summary.series)
        assert summary.active_ceiling_prices == total_active
        assert summary.pending_review_items == total_queued

    asyncio.run(check_freshness())

    # Curation tables were loaded atomically.
    assert len(fetch_all(db_settings, "SELECT id FROM gst_rate")) == 2
    assert len(fetch_all(db_settings, "SELECT id FROM ceiling_note")) == 4

    # Re-running the exact same artifacts is a no-op and changes nothing in gold.
    snapshot_before = _gold_snapshot(db_settings)
    second = asyncio.run(
        run_nppa_pipeline(
            db_settings,
            manifest_path=MANIFEST,
            curation_dir=CURATION,
            bronze_dir=bronze_dir,
            repo_root=REPO,
            offline=True,
        )
    )
    assert [o.status for o in second] == ["no_op", "no_op", "no_op"]
    assert _gold_snapshot(db_settings) == snapshot_before


_MANIFEST_HEADER = (
    "series,notification_ref,notified_on,effective_from,url,"
    "fixture_path,expected_rows,nlem_ref,notes\n"
)


def _write_single_manifest(
    path: Path,
    *,
    series: str,
    ref: str,
    url: str,
    fixture: Path | str,
    expected_rows: int,
    nlem: str,
) -> Path:
    row = f"{series},{ref},2026-03-25,2026-04-01,{url},{fixture},{expected_rows},{nlem},test\n"
    path.write_text(_MANIFEST_HEADER + row, encoding="utf-8")
    return path


def test_corrupted_pdf_and_failed_gate_leave_gold_unchanged(
    db_settings: Settings, tmp_path: Path
) -> None:
    migrate.reset(db_settings)
    bronze_dir = tmp_path / "bronze"
    asyncio.run(
        run_nppa_pipeline(
            db_settings,
            manifest_path=MANIFEST,
            curation_dir=CURATION,
            bronze_dir=bronze_dir,
            repo_root=REPO,
            offline=True,
        )
    )
    gold_before = _gold_snapshot(db_settings)

    # 1. Truncated PDF (fails schema contract before promotion).
    reader = PdfReader(PDF_1575)
    truncated = PdfWriter()
    for page in reader.pages[29:33]:
        truncated.add_page(page)
    bad_pdf = tmp_path / "truncated.pdf"
    with bad_pdf.open("wb") as handle:
        truncated.write(handle)

    bad_manifest = _write_single_manifest(
        tmp_path / "bad_manifest.csv",
        series="nlem2022",
        ref="S.O. 1575(E)",
        url="https://www.nppa.gov.in/bad.pdf",
        fixture=bad_pdf,
        expected_rows=767,
        nlem="NLEM 2022",
    )
    bad_outcomes = asyncio.run(
        run_nppa_pipeline(
            db_settings,
            manifest_path=bad_manifest,
            curation_dir=CURATION,
            bronze_dir=bronze_dir,
            repo_root=Path("/"),
            offline=True,
        )
    )
    assert len(bad_outcomes) == 1
    assert bad_outcomes[0].status == "failed"
    assert bad_outcomes[0].error_message is not None
    assert "schema contract failed" in bad_outcomes[0].error_message
    assert _gold_snapshot(db_settings) == gold_before

    # 2. Synthetic batch violating quality gates (outlier price + >10% row delta).
    bad_form = Formulation(
        components=(Component("metformin", Strength(Decimal("500"), Unit.MG)),),
        form=DosageForm.TABLET,
        route=Route.ORAL,
        release=ReleaseType.IR,
    )
    bad_batch = SilverBatch(
        series="nlem2022",
        notification_ref="S.O. 9999(E)",
        rows_in=1,
        direct_ceilings=(
            SilverCeiling(
                serial=1,
                formulation=bad_form,
                ingredient_display_names={"metformin": "Metformin"},
                unit=PackUnit.TABLET,
                unit_price_ex_gst=Decimal("999999.0000"),
                notification_ref="S.O. 9999(E)",
                notified_on=date(2026, 9, 1),
                valid_from=date(2026, 9, 3),
            ),
        ),
        derived_ceilings=(),
        queued=(),
    )
    fake_bytes = b"corrupted-silver-artifact"
    bad_artifact = ArtifactSpec(
        series="nlem2022",
        notification_ref="S.O. 9999(E)",
        url="https://www.nppa.gov.in/outlier.pdf",
        sha256=sha256_hex(fake_bytes),
        size_bytes=len(fake_bytes),
        retrieved_at=datetime.now(UTC),
    )

    async def run_bad_gate() -> None:
        engine = create_engine(db_settings)
        try:
            outcome = await promote_silver_batch(
                async_sessionmaker(engine, expire_on_commit=False),
                NPPA_SOURCE,
                bad_artifact,
                bad_batch,
            )
        finally:
            await engine.dispose()
        assert outcome.status == "failed"
        assert outcome.gate_report is not None
        failed_gates = {f.gate for f in outcome.gate_report.failures}
        assert {"plausible_unit_price_band", "row_count_delta"} <= failed_gates

    asyncio.run(run_bad_gate())
    assert _gold_snapshot(db_settings) == gold_before

    # Verify the failed runs are recorded in ingest_run with their gate results.
    failed_runs = fetch_all(
        db_settings,
        "SELECT notification_ref, status, error_message "
        "FROM ingest_run WHERE status = 'failed' ORDER BY id",
    )
    assert len(failed_runs) == 2


def test_scd2_amendment_closes_previous_ceiling_and_rejects_older_order(
    db_settings: Settings, tmp_path: Path
) -> None:
    migrate.reset(db_settings)
    # Seed with the 6-row NLEM 2011 notification (includes Dapsone Tablet 50 mg at Rs. 0.30).
    seed_manifest = _write_single_manifest(
        tmp_path / "seed.csv",
        series="nlem2011",
        ref="S.O. 1582(E)",
        url="https://www.nppa.gov.in/1582.pdf",
        fixture=PDF_1582,
        expected_rows=6,
        nlem="NLEM 2011",
    )
    outcomes = asyncio.run(
        run_nppa_pipeline(
            db_settings,
            manifest_path=seed_manifest,
            curation_dir=CURATION,
            bronze_dir=tmp_path / "bronze",
            repo_root=Path("/"),
            offline=True,
        )
    )
    assert [o.status for o in outcomes] == ["promoted"]

    dapsone = Formulation(
        components=(Component("dapsone", Strength(Decimal("50"), Unit.MG)),),
        form=DosageForm.TABLET,
        route=Route.ORAL,
        release=ReleaseType.IR,
    )
    amendment_batch = SilverBatch(
        series="amendment",
        notification_ref="S.O. 4100(E)",
        rows_in=1,
        direct_ceilings=(
            SilverCeiling(
                serial=1,
                formulation=dapsone,
                ingredient_display_names={"dapsone": "Dapsone"},
                unit=PackUnit.TABLET,
                unit_price_ex_gst=Decimal("0.4200"),
                notification_ref="S.O. 4100(E)",
                notified_on=date(2026, 9, 1),
                valid_from=date(2026, 9, 3),
                nlem_ref="NLEM 2011",
            ),
        ),
        derived_ceilings=(),
        queued=(),
    )

    async def apply_amendments() -> None:
        engine = create_engine(db_settings)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            art1 = ArtifactSpec(
                series="amendment",
                notification_ref="S.O. 4100(E)",
                url="https://www.nppa.gov.in/4100.pdf",
                sha256=sha256_hex(b"amendment-4100"),
                size_bytes=14,
                retrieved_at=datetime.now(UTC),
            )
            ok = await promote_silver_batch(factory, NPPA_SOURCE, art1, amendment_batch)
            assert ok.status == "promoted"

            # Out-of-order older notification must fail and roll back cleanly.
            older_batch = SilverBatch(
                series="amendment",
                notification_ref="S.O. 100(E)",
                rows_in=1,
                direct_ceilings=(
                    SilverCeiling(
                        serial=1,
                        formulation=dapsone,
                        ingredient_display_names={"dapsone": "Dapsone"},
                        unit=PackUnit.TABLET,
                        unit_price_ex_gst=Decimal("0.2500"),
                        notification_ref="S.O. 100(E)",
                        notified_on=date(2025, 12, 1),
                        valid_from=date(2026, 1, 1),
                    ),
                ),
                derived_ceilings=(),
                queued=(),
            )
            art2 = ArtifactSpec(
                series="amendment",
                notification_ref="S.O. 100(E)",
                url="https://www.nppa.gov.in/100.pdf",
                sha256=sha256_hex(b"amendment-100"),
                size_bytes=13,
                retrieved_at=datetime.now(UTC),
            )
            rejected = await promote_silver_batch(factory, NPPA_SOURCE, art2, older_batch)
            assert rejected.status == "failed"
            assert rejected.error_message is not None
            assert "rolled back" in rejected.error_message
        finally:
            await engine.dispose()

    asyncio.run(apply_amendments())

    history = fetch_all(
        db_settings,
        "SELECT cp.valid_from, cp.valid_to, cp.unit_price_ex_gst, cp.notification_ref "
        "FROM ceiling_price cp JOIN formulation f ON f.id = cp.formulation_id "
        "WHERE f.key = 'dapsone|50mg|tablet|ir|oral' ORDER BY cp.valid_from",
    )
    assert history == [
        (date(2026, 4, 1), date(2026, 9, 2), Decimal("0.3000"), "S.O. 1582(E)"),
        (date(2026, 9, 3), None, Decimal("0.4200"), "S.O. 4100(E)"),
    ]


def test_online_pipeline_sends_conditional_headers_and_handles_304(
    db_settings: Settings, tmp_path: Path
) -> None:
    migrate.reset(db_settings)
    pdf_bytes = PDF_1582.read_bytes()
    manifest = _write_single_manifest(
        tmp_path / "online.csv",
        series="nlem2011",
        ref="S.O. 1582(E)",
        url="https://www.nppa.gov.in/live-1582.pdf",
        fixture="",
        expected_rows=6,
        nlem="NLEM 2011",
    )
    seen_etags: list[str | None] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        inm = request.headers.get("if-none-match")
        seen_etags.append(inm)
        if inm == '"etag-1582"':
            return httpx2.Response(304)
        return httpx2.Response(
            200,
            content=pdf_bytes,
            headers={"ETag": '"etag-1582"', "Content-Type": "application/pdf"},
        )

    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    fetcher = Fetcher(client, clock=lambda: 0.0, sleep=lambda _s: None)
    try:
        first = asyncio.run(
            run_nppa_pipeline(
                db_settings,
                manifest_path=manifest,
                curation_dir=CURATION,
                bronze_dir=tmp_path / "bronze",
                repo_root=REPO,
                offline=False,
                fetcher=fetcher,
            )
        )
        second = asyncio.run(
            run_nppa_pipeline(
                db_settings,
                manifest_path=manifest,
                curation_dir=CURATION,
                bronze_dir=tmp_path / "bronze",
                repo_root=REPO,
                offline=False,
                fetcher=fetcher,
            )
        )
    finally:
        fetcher.close()

    assert [o.status for o in first] == ["promoted"]
    assert [o.status for o in second] == ["no_op"]
    assert seen_etags == [None, '"etag-1582"']


def test_cli_pipeline_run_status_and_curation_load(
    db_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrate.reset(db_settings)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", db_settings.database_url.get_secret_value())
    runner = CliRunner()

    run_res = runner.invoke(
        app,
        [
            "pipeline",
            "run",
            "--source",
            "nppa",
            "--offline",
            "--manifest",
            str(MANIFEST),
            "--curation-dir",
            str(CURATION),
            "--bronze-dir",
            str(tmp_path / "bronze"),
        ],
    )
    assert run_res.exit_code == 0, run_res.output
    assert "S.O. 1575(E)" in run_res.output
    assert "status=promoted" in run_res.output

    status_res = runner.invoke(app, ["pipeline", "status"])
    assert status_res.exit_code == 0, status_res.output
    assert "nppa/nlem2022" in status_res.output
    assert "active_ceilings=" in status_res.output

    cur_res = runner.invoke(app, ["curation", "load", "--dir", str(CURATION)])
    assert cur_res.exit_code == 0, cur_res.output
    assert "gst_rates=2" in cur_res.output
