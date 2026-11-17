"""The dated GST table, using the real curation file."""

from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from dawacheck.domain.gst import GstRate, GstTable, gst_table_from_rows

CURATION = Path(__file__).resolve().parents[3] / "data" / "curation"


@pytest.fixture(scope="module")
def table() -> GstTable:
    with (CURATION / "gst_rates.csv").open(newline="", encoding="utf-8") as handle:
        return gst_table_from_rows(csv.DictReader(handle))


@pytest.mark.parametrize(
    ("day", "rate"),
    [
        (date(2025, 9, 21), "0.12"),  # last day before the rate cut
        (date(2025, 9, 22), "0.05"),  # first day of the 5% rate
        (date(2026, 11, 17), "0.05"),
        (date(2017, 7, 1), "0.12"),
        (date(2017, 6, 30), "0.12"),  # before the table starts: the highest rate
        (None, "0.12"),  # date unknown: the highest rate
    ],
)
def test_rate_on_a_date(table: GstTable, day: date | None, rate: str) -> None:
    assert table.rate_on(day) == Decimal(rate)


def test_the_highest_rate(table: GstTable) -> None:
    assert table.highest == Decimal("0.12")


def test_overlapping_rates_are_refused() -> None:
    a = GstRate(Decimal("0.12"), date(2020, 1, 1), date(2021, 1, 1), "x")
    b = GstRate(Decimal("0.05"), date(2021, 1, 1), None, "y")
    with pytest.raises(ValueError, match="overlap"):
        GstTable([a, b])


@pytest.mark.parametrize(
    ("rate", "start", "end", "source", "message"),
    [
        ("5", date(2020, 1, 1), None, "x", "fraction"),
        ("-0.01", date(2020, 1, 1), None, "x", "fraction"),
        ("0.05", date(2020, 1, 2), date(2020, 1, 1), "x", "end before"),
        ("0.05", date(2020, 1, 1), None, " ", "source"),
    ],
)
def test_invalid_rates_are_refused(
    rate: str, start: date, end: date | None, source: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        GstRate(Decimal(rate), start, end, source)


def test_an_empty_table_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one"):
        GstTable([])
