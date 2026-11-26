"""The `dawacheck` command.

Commands for later phases exist as stubs that fail loudly, so a script or a
CI job can never mistake "not built yet" for "ran and did nothing".
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy.ext.asyncio import async_sessionmaker

from dawacheck import __version__
from dawacheck.core.config import Settings
from dawacheck.core.logging import configure_logging
from dawacheck.db import migrate
from dawacheck.db.engine import create_engine
from dawacheck.ingest.bronze import FileRawStore
from dawacheck.ingest.curation import (
    CurationBundle,
    CurationError,
    CurationSyncSummary,
    load_curation,
    sync_curation_to_db,
)
from dawacheck.ingest.freshness import FreshnessSummary, read_freshness
from dawacheck.ingest.http import Fetcher
from dawacheck.ingest.manifest import ManifestError
from dawacheck.ingest.nppa.pipeline import run_nppa_pipeline
from dawacheck.ingest.stores.geocode import (
    BlockedGeocoderHostError,
    GeocodeRunSummary,
    HttpNominatimGeocoder,
    run_offline_geocoding,
)
from dawacheck.ingest.stores.kendras import ingest_kendras_csv
from dawacheck.ingest.stores.pincodes import StoreIngestOutcome, ingest_pincodes_csv
from dawacheck.ocr.eval.runner import (
    EvalBudgetExceededError,
    EvalMode,
    render_eval_markdown,
    run_eval_suite,
)

app = typer.Typer(no_args_is_help=True, add_completion=False, help="DawaCheck command-line tool.")
db_app = typer.Typer(no_args_is_help=True, help="Database migrations.")
pipeline_app = typer.Typer(no_args_is_help=True, help="Data pipeline: bronze, silver and gold.")
curation_app = typer.Typer(no_args_is_help=True, help="Validate and load hand-curated CSV files.")
stores_app = typer.Typer(
    no_args_is_help=True, help="Ingest store/pincode CSVs and run offline batch geocoding."
)
eval_app = typer.Typer(
    no_args_is_help=True, help="Prescription OCR evaluation harness (fixture and live modes)."
)
app.add_typer(db_app, name="db")
app.add_typer(pipeline_app, name="pipeline")
app.add_typer(curation_app, name="curation")
app.add_typer(stores_app, name="stores")
app.add_typer(eval_app, name="eval")

_NOT_BUILT_EXIT_CODE = 2
_DEFAULT_NPPA_MANIFEST = Path("data/sources/nppa.csv")
_DEFAULT_CURATION_DIR = Path("data/curation")
_DEFAULT_BRONZE_DIR = Path("data/bronze")


def _settings() -> Settings:
    settings = Settings()
    configure_logging(settings)
    return settings


@app.command()
def version() -> None:
    """Print the installed version."""
    typer.echo(__version__)


@db_app.command("upgrade")
def db_upgrade(revision: str = typer.Argument("head", help="Target revision.")) -> None:
    """Apply migrations up to REVISION."""
    migrate.upgrade(_settings(), revision)
    typer.echo(f"Database is at {revision}.")


@db_app.command("downgrade")
def db_downgrade(revision: str = typer.Argument(..., help="Target revision, or 'base'.")) -> None:
    """Revert migrations down to REVISION."""
    migrate.downgrade(_settings(), revision)
    typer.echo(f"Database is at {revision}.")


@db_app.command("reset")
def db_reset(
    yes: bool = typer.Option(False, "--yes", help="Do not ask for confirmation."),
) -> None:
    """Drop everything and rebuild the schema. Local and test environments only."""
    settings = _settings()
    if not settings.allows_destructive_commands:
        typer.echo(
            f"Refusing to reset the database: APP_ENV is {settings.app_env.value}.", err=True
        )
        raise typer.Exit(1)
    if not yes:
        typer.confirm("This deletes all data in the local database. Continue?", abort=True)
    migrate.reset(settings)
    typer.echo("Database reset.")


@pipeline_app.command("run")
def pipeline_run(
    source: Annotated[str, typer.Option("--source", help="Source to ingest (currently: nppa).")],
    offline: Annotated[
        bool,
        typer.Option("--offline", help="Read committed fixtures instead of fetching over HTTPS."),
    ] = False,
    accept_delta: Annotated[
        bool,
        typer.Option(
            "--accept-delta",
            help="Allow a row-count change beyond +/-10% compared to the previous promoted run.",
        ),
    ] = False,
    manifest: Annotated[
        Path,
        typer.Option("--manifest", help="Path to the source manifest CSV."),
    ] = _DEFAULT_NPPA_MANIFEST,
    curation_dir: Annotated[
        Path,
        typer.Option("--curation-dir", help="Path to data/curation/."),
    ] = _DEFAULT_CURATION_DIR,
    bronze_dir: Annotated[
        Path,
        typer.Option("--bronze-dir", help="Directory for content-addressed raw files."),
    ] = _DEFAULT_BRONZE_DIR,
) -> None:
    """Ingest one data source through bronze, silver, quality gates and gold."""
    normalised = source.strip().lower()
    if normalised == "jan_aushadhi":
        typer.echo(
            "Jan Aushadhi ingestion is blocked pending PMBI written permission (gate G1).",
            err=True,
        )
        raise typer.Exit(_NOT_BUILT_EXIT_CODE)
    if normalised != "nppa":
        typer.echo(f"Unknown source '{source}'. Supported sources: nppa.", err=True)
        raise typer.Exit(_NOT_BUILT_EXIT_CODE)

    settings = _settings()
    try:
        outcomes = asyncio.run(
            run_nppa_pipeline(
                settings,
                manifest_path=manifest,
                curation_dir=curation_dir,
                bronze_dir=bronze_dir,
                repo_root=Path.cwd(),
                offline=offline,
                accept_delta=accept_delta,
            )
        )
    except (ManifestError, CurationError) as error:
        typer.echo(f"Pipeline configuration error: {error}", err=True)
        raise typer.Exit(1) from error

    any_failed = False
    for outcome in outcomes:
        line = (
            f"{outcome.series}  {outcome.notification_ref}  status={outcome.status}  "
            f"in={outcome.rows_in} out={outcome.rows_out} "
            f"queued={outcome.rows_queued} derived={outcome.rows_derived}"
        )
        if outcome.error_message:
            line += f"  note={outcome.error_message}"
        typer.echo(line)
        if outcome.status == "failed":
            any_failed = True
    if any_failed:
        raise typer.Exit(1)


@pipeline_app.command("status")
def pipeline_status() -> None:
    """Show freshness and row counts per source series."""
    settings = _settings()
    summary = asyncio.run(_load_freshness(settings))
    if not summary.series:
        typer.echo("No pipeline runs recorded yet.")
    else:
        for item in summary.series:
            promoted = (
                item.last_promoted_at.isoformat() if item.last_promoted_at is not None else "never"
            )
            sha = item.last_artifact_sha256[:12] if item.last_artifact_sha256 else "-"
            typer.echo(
                f"{item.source_slug}/{item.series}  status={item.last_run_status}  "
                f"ref={item.last_notification_ref or '-'}  promoted={promoted}  "
                f"sha256={sha}  in={item.rows_in} out={item.rows_out} "
                f"queued={item.rows_queued} derived={item.rows_derived}"
            )
    typer.echo(
        f"Totals: formulations={summary.total_formulations} "
        f"active_ceilings={summary.active_ceiling_prices} "
        f"pending_review={summary.pending_review_items}"
    )


@curation_app.command("validate")
def curation_validate(
    curation_dir: Annotated[
        Path, typer.Option("--dir", help="Path to the curation CSV directory.")
    ] = _DEFAULT_CURATION_DIR,
) -> None:
    """Validate every curation CSV against schema, citation and domain rules."""
    try:
        bundle = load_curation(curation_dir)
    except CurationError as error:
        typer.echo(f"Curation validation failed: {error}", err=True)
        raise typer.Exit(1) from error
    typer.echo(
        f"Curation valid: gst_rates={len(bundle.gst_rates)} "
        f"salt_equivalences={len(bundle.salt_equivalences)} "
        f"ceiling_notes={len(bundle.ceiling_notes)} "
        f"ratio_rules={len(bundle.ratio_rules)}"
    )


@curation_app.command("load")
def curation_load(
    curation_dir: Annotated[
        Path, typer.Option("--dir", help="Path to the curation CSV directory.")
    ] = _DEFAULT_CURATION_DIR,
) -> None:
    """Validate curation CSVs and sync them into the database."""
    try:
        bundle = load_curation(curation_dir)
    except CurationError as error:
        typer.echo(f"Curation validation failed: {error}", err=True)
        raise typer.Exit(1) from error
    settings = _settings()
    summary = asyncio.run(_sync_curation(settings, bundle))
    typer.echo(
        f"Curation synced: gst_rates={summary.gst_rates} "
        f"salt_equivalences={summary.salt_equivalences} "
        f"ceiling_notes={summary.ceiling_notes}"
    )


@stores_app.command("ingest-pincodes")
def stores_ingest_pincodes(
    file: Annotated[
        Path | None,
        typer.Option("--file", help="Path to a permitted pincode CSV file."),
    ] = None,
    source: Annotated[
        str | None,
        typer.Option("--source", help="Remote source slug (data_gov_in awaits gate G4)."),
    ] = None,
    accept_delta: Annotated[
        bool, typer.Option("--accept-delta", help="Allow row-count change beyond +/-10%.")
    ] = False,
    bronze_dir: Annotated[
        Path, typer.Option("--bronze-dir", help="Directory for content-addressed raw files.")
    ] = _DEFAULT_BRONZE_DIR,
) -> None:
    """Ingest Indian pincode centroids from a permitted CSV through bronze, gates and gold."""
    if source and source.strip().lower() == "data_gov_in":
        typer.echo(
            "Live data.gov.in pincode ingestion is blocked pending a data.gov.in API key "
            "(gate G4). Supply a permitted local file with --file <path>.",
            err=True,
        )
        raise typer.Exit(_NOT_BUILT_EXIT_CODE)
    if file is None:
        typer.echo("Supply --file <path> to a permitted pincode CSV.", err=True)
        raise typer.Exit(_NOT_BUILT_EXIT_CODE)
    if not file.is_file():
        typer.echo(f"Pincode CSV not found: {file}", err=True)
        raise typer.Exit(1)

    settings = _settings()
    outcome = asyncio.run(
        _run_pincode_ingest(settings, file, bronze_dir=bronze_dir, accept_delta=accept_delta)
    )
    _print_store_outcome("pincodes", outcome)
    if outcome.status == "failed":
        raise typer.Exit(1)


@stores_app.command("ingest-kendras")
def stores_ingest_kendras(
    file: Annotated[
        Path | None,
        typer.Option("--file", help="Path to a permitted Jan Aushadhi Kendra CSV file."),
    ] = None,
    source: Annotated[
        str | None,
        typer.Option("--source", help="Remote source slug (pmbi awaits gate G1)."),
    ] = None,
    accept_delta: Annotated[
        bool, typer.Option("--accept-delta", help="Allow row-count change beyond +/-10%.")
    ] = False,
    bronze_dir: Annotated[
        Path, typer.Option("--bronze-dir", help="Directory for content-addressed raw files.")
    ] = _DEFAULT_BRONZE_DIR,
) -> None:
    """Ingest Jan Aushadhi Kendra directory rows from a permitted CSV."""
    if source and source.strip().lower() == "pmbi":
        typer.echo(
            "Live PMBI Kendra ingestion is blocked pending written permission (gate G1). "
            "Supply a permitted local file with --file <path>.",
            err=True,
        )
        raise typer.Exit(_NOT_BUILT_EXIT_CODE)
    if file is None:
        typer.echo("Supply --file <path> to a permitted Kendra CSV.", err=True)
        raise typer.Exit(_NOT_BUILT_EXIT_CODE)
    if not file.is_file():
        typer.echo(f"Kendra CSV not found: {file}", err=True)
        raise typer.Exit(1)

    settings = _settings()
    outcome = asyncio.run(
        _run_kendra_ingest(settings, file, bronze_dir=bronze_dir, accept_delta=accept_delta)
    )
    _print_store_outcome("kendras", outcome)
    if outcome.status == "failed":
        raise typer.Exit(1)


@stores_app.command("geocode")
def stores_geocode(
    provider: Annotated[
        str,
        typer.Option("--provider", help="Offline geocoder provider: pincode | http."),
    ] = "pincode",
    base_url: Annotated[
        str | None,
        typer.Option(
            "--base-url",
            help="Self-hosted/commercial Nominatim-compatible https:// URL (for --provider http).",
        ),
    ] = None,
    limit: Annotated[
        int | None,
        typer.Option("--limit", help="Maximum number of stores to process in this batch."),
    ] = None,
) -> None:
    """Offline batch-geocode stores missing coordinates (never run at request time, ADR-013)."""
    chosen = provider.strip().lower()
    if chosen not in {"pincode", "http"}:
        typer.echo(f"Unknown provider '{provider}'. Supported: pincode, http.", err=True)
        raise typer.Exit(2)
    if chosen == "http" and not base_url:
        typer.echo("--base-url is required when --provider http is selected.", err=True)
        raise typer.Exit(2)

    settings = _settings()
    try:
        summary = asyncio.run(
            _run_geocode(settings, provider=chosen, base_url=base_url, limit=limit)
        )
    except (BlockedGeocoderHostError, ValueError) as error:
        typer.echo(f"Geocoder configuration error: {error}", err=True)
        raise typer.Exit(1) from error

    typer.echo(
        f"Geocoding finished: examined={summary.examined} updated={summary.updated} "
        f"skipped={summary.skipped_no_match} rejected={summary.rejected_sanity_gate}"
    )


@eval_app.command("run")
def eval_run(
    mode: Annotated[
        str,
        typer.Option(
            "--mode",
            help="Evaluation mode: fixture (offline CI) or live (Anthropic API).",
        ),
    ] = "fixture",
    models: Annotated[
        str | None,
        typer.Option(
            "--models",
            help="Comma-separated model IDs (default: fixture-recorded-baseline or "
            "claude-sonnet-5-5,claude-haiku-5-5 in live mode).",
        ),
    ] = None,
    prompt_version: Annotated[
        str,
        typer.Option("--prompt-version", help="Prompt file version in prompts/ (e.g. ocr_v1)."),
    ] = "ocr_v1",
    max_budget_usd: Annotated[
        str,
        typer.Option("--max-budget-usd", help="Safety spend ceiling in USD for live runs."),
    ] = "1.00",
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Optional path to write the Markdown evaluation report."),
    ] = None,
) -> None:
    """Run the synthetic prescription OCR evaluation set and check regression gates."""
    chosen_mode = mode.strip().lower()
    if chosen_mode not in {"fixture", "live"}:
        typer.echo(f"Unknown eval mode '{mode}'. Supported modes: fixture, live.", err=True)
        raise typer.Exit(2)
    eval_mode: EvalMode = "live" if chosen_mode == "live" else "fixture"

    settings = _settings()
    if eval_mode == "live" and settings.anthropic_api_key is None:
        typer.echo(
            "Live OCR evaluation requires ANTHROPIC_API_KEY in .env (gate G3). "
            "Run without --mode live (or with --mode fixture) to verify the harness offline.",
            err=True,
        )
        raise typer.Exit(_NOT_BUILT_EXIT_CODE)

    default_models = (
        ("claude-sonnet-5-5", "claude-haiku-5-5")
        if eval_mode == "live"
        else ("fixture-recorded-baseline",)
    )
    selected_models = (
        tuple(m.strip() for m in models.split(",") if m.strip()) if models else default_models
    )

    try:
        budget = Decimal(max_budget_usd)
    except Exception as error:
        typer.echo(f"Invalid --max-budget-usd value: {max_budget_usd}", err=True)
        raise typer.Exit(2) from error

    try:
        summaries = asyncio.run(
            run_eval_suite(
                mode=eval_mode,
                models=selected_models,
                prompt_version=prompt_version,
                api_key=(
                    settings.anthropic_api_key.get_secret_value()
                    if settings.anthropic_api_key is not None
                    else None
                ),
                base_url=settings.anthropic_base_url,
                api_version=settings.anthropic_api_version,
                timeout_seconds=settings.ocr_timeout_seconds,
                max_budget_usd=budget,
            )
        )
    except (ValueError, FileNotFoundError, EvalBudgetExceededError) as error:
        typer.echo(f"Eval error: {error}", err=True)
        raise typer.Exit(1) from error

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_eval_markdown(summaries), encoding="utf-8")

    any_failed = False
    for s in summaries:
        status = "PASS" if s.passed_gates else "FAIL"
        typer.echo(
            f"[{status}] model={s.model} mode={s.mode} prompt={s.prompt_version} "
            f"cases={s.total_cases} recall={s.name_recall:.3f} precision={s.name_precision:.3f} "
            f"strength={s.strength_accuracy:.3f} halluc={s.hallucinated_line_rate:.3f} "
            f"pii_leaks={s.pii_leak_count} inj_leaks={s.injection_leak_count} "
            f"non_rx={s.non_prescription_accuracy:.3f} refusal={s.refusal_rate:.3f} "
            f"p50={s.latency_p50_ms}ms p95={s.latency_p95_ms}ms "
            f"cost=${s.mean_cost_per_scan_usd:.6f}"
        )
        if not s.passed_gates:
            any_failed = True
            for failure in s.gate_failures:
                typer.echo(f"  gate failure: {failure}", err=True)

    if any_failed:
        raise typer.Exit(1)


def _print_store_outcome(label: str, outcome: StoreIngestOutcome) -> None:
    line = (
        f"{label}  series={outcome.series}  status={outcome.status}  "
        f"sha256={outcome.artifact_sha256[:12]}  in={outcome.rows_in} "
        f"out={outcome.rows_out} queued={outcome.rows_queued}"
    )
    if outcome.error_message:
        line += f"  note={outcome.error_message}"
    typer.echo(line)


async def _run_pincode_ingest(
    settings: Settings, csv_path: Path, *, bronze_dir: Path, accept_delta: bool
) -> StoreIngestOutcome:
    engine = create_engine(settings)
    try:
        return await ingest_pincodes_csv(
            async_sessionmaker(engine, expire_on_commit=False),
            csv_path=csv_path,
            bronze_store=FileRawStore(bronze_dir),
            accept_delta=accept_delta,
        )
    finally:
        await engine.dispose()


async def _run_kendra_ingest(
    settings: Settings, csv_path: Path, *, bronze_dir: Path, accept_delta: bool
) -> StoreIngestOutcome:
    engine = create_engine(settings)
    try:
        return await ingest_kendras_csv(
            async_sessionmaker(engine, expire_on_commit=False),
            csv_path=csv_path,
            bronze_store=FileRawStore(bronze_dir),
            accept_delta=accept_delta,
        )
    finally:
        await engine.dispose()


async def _run_geocode(
    settings: Settings, *, provider: str, base_url: str | None, limit: int | None
) -> GeocodeRunSummary:
    engine = create_engine(settings)
    fetcher: Fetcher | None = None
    try:
        geocoder = None
        if provider == "http":
            assert base_url is not None  # noqa: S101
            fetcher = Fetcher()
            geocoder = HttpNominatimGeocoder(base_url, fetcher)
        return await run_offline_geocoding(
            async_sessionmaker(engine, expire_on_commit=False),
            geocoder=geocoder,
            limit=limit,
        )
    finally:
        if fetcher is not None:
            fetcher.close()
        await engine.dispose()


async def _load_freshness(settings: Settings) -> FreshnessSummary:
    engine = create_engine(settings)
    try:
        return await read_freshness(async_sessionmaker(engine, expire_on_commit=False))
    finally:
        await engine.dispose()


async def _sync_curation(settings: Settings, bundle: CurationBundle) -> CurationSyncSummary:
    engine = create_engine(settings)
    try:
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session, session.begin():
            return await sync_curation_to_db(session, bundle)
    finally:
        await engine.dispose()
