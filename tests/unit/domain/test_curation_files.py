"""Every curation file has the expected columns and a source on every row."""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

import pytest

from dawacheck.domain.forms import FormReading, parse_dosage_form
from dawacheck.domain.gst import gst_table_from_rows
from dawacheck.domain.matching import SaltEquivalences
from dawacheck.domain.pack import PackUnit
from dawacheck.domain.quantity import parse_strengths
from dawacheck.domain.results import NotRecognised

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
    "ceiling_ratio_rules.csv": [
        "note",
        "source_notification_ref",
        "source_serial",
        "ingredient",
        "dosage_form",
        "strength",
        "unit",
        "price_multiplier",
        "source",
    ],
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


def test_ceiling_ratio_rules_parse_with_the_domain_parsers() -> None:
    note_codes = {row["note"] for row in rows("ceiling_notes.csv")}
    for row in rows("ceiling_ratio_rules.csv"):
        assert row["note"] in note_codes
        assert int(row["source_serial"]) > 0
        assert isinstance(parse_dosage_form(row["dosage_form"]), FormReading), row
        assert not isinstance(parse_strengths(row["strength"]), NotRecognised), row
        assert PackUnit(row["unit"])
        assert Decimal(row["price_multiplier"]) > 0
