"""The `dawacheck` command.

Commands for later phases exist as stubs that fail loudly, so a script or a
CI job can never mistake "not built yet" for "ran and did nothing".
"""

from __future__ import annotations

import typer

from dawacheck import __version__
from dawacheck.core.config import Settings
from dawacheck.core.logging import configure_logging
from dawacheck.db import migrate

app = typer.Typer(no_args_is_help=True, add_completion=False, help="DawaCheck command-line tool.")
db_app = typer.Typer(no_args_is_help=True, help="Database migrations.")
pipeline_app = typer.Typer(no_args_is_help=True, help="Data pipeline (arrives in Phase 3).")
eval_app = typer.Typer(no_args_is_help=True, help="OCR evaluation harness (arrives in Phase 6).")
app.add_typer(db_app, name="db")
app.add_typer(pipeline_app, name="pipeline")
app.add_typer(eval_app, name="eval")

_NOT_BUILT_EXIT_CODE = 2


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
    source: str = typer.Option(..., "--source", help="Source to ingest, for example nppa."),
) -> None:
    """Ingest one data source."""
    typer.echo(f"The data pipeline arrives in Phase 3. Nothing was run for '{source}'.", err=True)
    raise typer.Exit(_NOT_BUILT_EXIT_CODE)


@eval_app.command("run")
def eval_run() -> None:
    """Run the OCR evaluation set."""
    typer.echo("The OCR evaluation harness arrives in Phase 6. Nothing was run.", err=True)
    raise typer.Exit(_NOT_BUILT_EXIT_CODE)
