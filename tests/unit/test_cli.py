"""The command-line tool is honest about what exists and validates inputs cleanly."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from dawacheck import __version__
from dawacheck.cli.main import app

runner = CliRunner()


def test_help_lists_the_command_groups() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    for command in ("version", "db", "pipeline", "curation", "eval"):
        assert command in result.output


def test_version_prints_the_package_version() -> None:
    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert result.output.strip() == __version__


def test_pipeline_blocks_jan_aushadhi_with_gate_g1_and_rejects_unknown_source() -> None:
    blocked = runner.invoke(app, ["pipeline", "run", "--source", "jan_aushadhi"])
    assert blocked.exit_code == 2
    assert "G1" in blocked.output

    unknown = runner.invoke(app, ["pipeline", "run", "--source", "mystery"])
    assert unknown.exit_code == 2
    assert "Unknown source" in unknown.output


def test_pipeline_fails_cleanly_on_missing_manifest(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        [
            "pipeline",
            "run",
            "--source",
            "nppa",
            "--offline",
            "--manifest",
            str(tmp_path / "missing.csv"),
        ],
    )
    assert result.exit_code == 1
    assert "Pipeline configuration error" in result.output


def test_curation_validate_passes_on_committed_files_and_fails_on_broken_dir(
    tmp_path: Path,
) -> None:
    ok = runner.invoke(app, ["curation", "validate"])
    assert ok.exit_code == 0, ok.output
    assert "Curation valid" in ok.output

    bad = runner.invoke(app, ["curation", "validate", "--dir", str(tmp_path)])
    assert bad.exit_code == 1
    assert "Curation validation failed" in bad.output


def test_eval_fixture_mode_passes_and_live_mode_requires_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    report_path = tmp_path / "eval.md"

    ok = runner.invoke(app, ["eval", "run", "--out", str(report_path)])
    assert ok.exit_code == 0, ok.output
    assert "[PASS]" in ok.output
    assert "mode=fixture" in ok.output
    assert report_path.is_file()
    assert "Prescription OCR Evaluation Report" in report_path.read_text(encoding="utf-8")

    live_blocked = runner.invoke(app, ["eval", "run", "--mode", "live"])
    assert live_blocked.exit_code == 2
    assert "G3" in live_blocked.output


def test_db_reset_refuses_to_run_outside_local_and_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dropping every table is for a developer's machine only."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")
    monkeypatch.setenv("RATE_LIMIT_SALT", "x" * 32)
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "x")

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
