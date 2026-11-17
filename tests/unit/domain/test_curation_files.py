"""Every curation file has the expected columns and a source on every row."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from dawacheck.domain.gst import gst_table_from_rows
from dawacheck.domain.matching import SaltEquivalences

CURATION = Path(__file__).resolve().parents[3] / "data" / "curation"

COLUMNS = {
    "gst_rates.csv": ["rate", "valid_from", "valid_to", "source", "notes"],
    "salt_form_equivalence.csv": [
        "ingredient",
        "salt_form_a",
        "salt_form_b",
        "source",
        "reviewed_by",
    ],
    "ceiling_notes.csv": ["note", "kind", "ingredient", "detail", "source"],
}


def rows(name: str) -> list[dict[str, str]]:
    with (CURATION / name).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == COLUMNS[name]
        return list(reader)


def test_every_curation_file_is_checked_here() -> None:
    assert {p.name for p in CURATION.glob("*.csv")} == set(COLUMNS)


@pytest.mark.parametrize("name", sorted(COLUMNS))
def test_every_row_has_a_source(name: str) -> None:
    for row in rows(name):
        assert row["source"].strip(), row


def test_gst_rates_load() -> None:
    assert gst_table_from_rows(rows("gst_rates.csv")).highest > 0


def test_salt_equivalences_load_and_every_row_was_reviewed() -> None:
    salt_rows = rows("salt_form_equivalence.csv")
    for row in salt_rows:
        assert row["reviewed_by"].strip(), f"unreviewed salt equivalence: {row}"
    SaltEquivalences((r["ingredient"], r["salt_form_a"], r["salt_form_b"]) for r in salt_rows)
