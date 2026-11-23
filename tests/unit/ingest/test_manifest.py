"""Tests for the NPPA notification manifest loader."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from dawacheck.ingest.manifest import MANIFEST_COLUMNS, ManifestError, load_nppa_manifest

REPO = Path(__file__).resolve().parents[3]


def _write_manifest(path: Path, rows: list[str], header: str | None = None) -> Path:
    cols = header if header is not None else ",".join(MANIFEST_COLUMNS)
    path.write_text("\n".join([cols, *rows]) + "\n", encoding="utf-8")
    return path


def test_committed_nppa_manifest_loads_and_every_fixture_exists() -> None:
    entries = load_nppa_manifest(REPO / "data/sources/nppa.csv")

    assert len(entries) == 3
    refs = {e.notification_ref for e in entries}
    assert refs == {"S.O. 1575(E)", "S.O. 1581(E)", "S.O. 1582(E)"}
    for entry in entries:
        assert entry.fixture_path is not None
        assert (REPO / entry.fixture_path).is_file()


def test_manifest_sorts_entries_chronologically(tmp_path: Path) -> None:
    path = _write_manifest(
        tmp_path / "nppa.csv",
        [
            "amend,S.O. 2000(E),2026-09-01,2026-09-03,https://example.org/b.pdf,,1,NLEM 2022,new",
            "nlem2022,S.O. 1575(E),2026-03-25,2026-04-01,https://example.org/a.pdf,,767,NLEM 2022,",
        ],
    )

    entries = load_nppa_manifest(path)

    assert [e.notification_ref for e in entries] == ["S.O. 1575(E)", "S.O. 2000(E)"]
    assert entries[0].effective_from == date(2026, 4, 1)
    assert entries[1].effective_from == date(2026, 9, 3)


def test_manifest_rejects_missing_file_wrong_columns_and_empty(tmp_path: Path) -> None:
    with pytest.raises(ManifestError, match="not found"):
        load_nppa_manifest(tmp_path / "missing.csv")

    wrong = _write_manifest(tmp_path / "wrong.csv", [], header="series,url")
    with pytest.raises(ManifestError, match="expected columns"):
        load_nppa_manifest(wrong)

    empty = _write_manifest(tmp_path / "empty.csv", [])
    with pytest.raises(ManifestError, match="no notifications"):
        load_nppa_manifest(empty)


@pytest.mark.parametrize(
    ("rows", "match"),
    [
        (
            ["nlem2022,S.O. 1(E),2026-03-25,2026-04-01,http://nppa.gov.in/a.pdf,,,,note"],
            "https://",
        ),
        (
            ["nlem2022,S.O. 1(E),2026-04-10,2026-04-01,https://nppa.gov.in/a.pdf,,,,note"],
            "precedes notified_on",
        ),
        (
            [
                "nlem2022,S.O. 1(E),2026-03-25,2026-04-01,https://nppa.gov.in/a.pdf,,,,one",
                "nlem2022,S.O. 1(E),2026-03-25,2026-04-01,https://nppa.gov.in/b.pdf,,,,two",
            ],
            "duplicate",
        ),
        (
            [
                "nlem2022,S.O. 1(E),2026-03-25,2026-04-01,https://nppa.gov.in/same.pdf,,,,one",
                "nlem2015,S.O. 2(E),2026-03-25,2026-04-01,https://nppa.gov.in/same.pdf,,,,two",
            ],
            "duplicate URL",
        ),
        (
            ["nlem2022,S.O. 1(E),2026-03-25,2026-04-01,https://nppa.gov.in/a.pdf,,0,,note"],
            "greater than 0",
        ),
        (
            ["nlem2022,S.O. 1(E),2026-03-25,2026-04-01,https://nppa.gov.in/a.pdf,,,,note,extra"],
            "extra columns",
        ),
    ],
)
def test_manifest_rejects_invalid_entries(tmp_path: Path, rows: list[str], match: str) -> None:
    path = _write_manifest(tmp_path / "bad.csv", rows)

    with pytest.raises(ManifestError, match=match):
        load_nppa_manifest(path)
