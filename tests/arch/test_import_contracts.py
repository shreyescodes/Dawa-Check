"""The layering rules in pyproject.toml hold, and would catch a real violation.

A contract that can never fail proves nothing, so each one is also run against a
copy of the code with a deliberate violation planted in it.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LINT_IMPORTS = Path(sys.executable).parent / "lint-imports"


def _lint(project_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603  # fixed command, no user input
        [str(LINT_IMPORTS), "--config", str(project_dir / "pyproject.toml"), "--no-cache"],
        cwd=project_dir,
        env={"PYTHONPATH": str(project_dir / "src"), "PATH": str(LINT_IMPORTS.parent)},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def project_copy(tmp_path: Path) -> Path:
    shutil.copy(REPO / "pyproject.toml", tmp_path / "pyproject.toml")
    shutil.copytree(
        REPO / "src",
        tmp_path / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"),
    )
    return tmp_path


def test_the_real_code_satisfies_every_contract() -> None:
    result = _lint(REPO)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Contracts: 3 kept, 0 broken." in result.stdout


@pytest.mark.parametrize(
    ("module", "planted_import", "broken_contract"),
    [
        (
            "domain/__init__.py",
            "import sqlalchemy",
            "Domain is pure: no I/O libraries and no infrastructure",
        ),
        (
            "domain/__init__.py",
            "import dawacheck.core.config",
            "Domain is pure: no I/O libraries and no infrastructure",
        ),
        (
            "domain/__init__.py",
            "import dawacheck.api.app",
            "Layers: api/cli -> services/ingest/ocr -> domain",
        ),
        (
            "services/__init__.py",
            "import dawacheck.api.app",
            "Layers: api/cli -> services/ingest/ocr -> domain",
        ),
        (
            "db/__init__.py",
            "import dawacheck.api.app",
            "Infrastructure does not reach upwards",
        ),
    ],
)
def test_a_planted_violation_breaks_the_contract(
    project_copy: Path, module: str, planted_import: str, broken_contract: str
) -> None:
    target = project_copy / "src" / "dawacheck" / module
    target.write_text(target.read_text() + f"\n{planted_import}\n")

    result = _lint(project_copy)

    assert result.returncode != 0, "the contract did not notice the violation"
    assert f"{broken_contract} BROKEN" in result.stdout, result.stdout
