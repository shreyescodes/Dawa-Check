"""The command-line tool is honest about what exists yet."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from dawacheck import __version__
from dawacheck.cli.main import app

runner = CliRunner()


def test_help_lists_the_command_groups() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    for command in ("version", "db", "pipeline", "eval"):
        assert command in result.output


def test_version_prints_the_package_version() -> None:
    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert result.output.strip() == __version__


def test_pipeline_says_it_arrives_in_phase_3_and_fails() -> None:
    result = runner.invoke(app, ["pipeline", "run", "--source", "nppa"])

    assert result.exit_code == 2
    assert "Phase 3" in result.output


def test_eval_says_it_arrives_in_phase_6_and_fails() -> None:
    result = runner.invoke(app, ["eval", "run"])

    assert result.exit_code == 2
    assert "Phase 6" in result.output


def test_db_reset_refuses_to_run_outside_local_and_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dropping every table is for a developer's machine only."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")

    result = runner.invoke(app, ["db", "reset", "--yes"])

    assert result.exit_code == 1
    assert "refus" in result.output.lower()


def test_db_reset_asks_first_and_stops_when_the_answer_is_no(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Port 1: had the command gone ahead, it would fail on a connection, not abort cleanly.
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")

    result = runner.invoke(app, ["db", "reset"], input="n\n")

    assert result.exit_code == 1
    assert "Aborted" in result.output
