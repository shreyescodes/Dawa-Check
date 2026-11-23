"""The `dawacheck` command.

Commands for later phases exist as stubs that fail loudly, so a script or a
CI job can never mistake "not built yet" for "ran and did nothing".
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy.ext.asyncio import async_sessionmaker

from dawacheck import __version__
from dawacheck.core.config import Settings
from dawacheck.core.logging import configure_logging
from dawacheck.db import migrate
from dawacheck.db.engine import create_engine
from dawacheck.ingest.curation import (
    CurationBundle,
    CurationError,
    CurationSyncSummary,
    load_curation,
    sync_curation_to_db,
)
from dawacheck.ingest.freshness import FreshnessSummary, read_freshness
from dawacheck.ingest.manifest import ManifestError
from dawacheck.ingest.nppa.pipeline import run_nppa_pipeline

app = typer.Typer(no_args_is_help=True, add_completion=False, help="DawaCheck command-line tool.")
db_app = typer.Typer(no_args_is_help=True, help="Database migrations.")
pipeline_app = typer.Typer(no_args_is_help=True, help="Data pipeline: bronze, silver and gold.")
curation_app = typer.Typer(no_args_is_help=True, help="Validate and load hand-curated CSV files.")
eval_app = typer.Typer(no_args_is_help=True, help="OCR evaluation harness (arrives in Phase 6).")
app.add_typer(db_app, name="db")
app.add_typer(pipeline_app, name="pipeline")
app.add_typer(curation_app, name="curation")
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


@eval_app.command("run")
def eval_run() -> None:
    """Run the OCR evaluation set."""
    typer.echo("The OCR evaluation harness arrives in Phase 6. Nothing was run.", err=True)
    raise typer.Exit(_NOT_BUILT_EXIT_CODE)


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
