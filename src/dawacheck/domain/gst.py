"""The GST rate that applies to a medicine's MRP on a given date.

The rates themselves are data, kept with their sources in
`data/curation/gst_rates.csv`. This module only applies them:

- the rate used is the one in force on the MRP's date;
- when the date is unknown, or falls outside the table, the **highest** rate
  that has applied is used. A higher rate allows a higher MRP, so it can only
  make an "above ceiling" result rarer, never more frequent.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class GstRate:
    rate: Decimal  # 0.05 means 5%
    valid_from: date
    valid_to: date | None  # inclusive; None means still in force
    source: str

    def __post_init__(self) -> None:
        if not self.rate.is_finite() or not Decimal(0) <= self.rate < Decimal(1):
            raise ValueError("a GST rate is a fraction between 0 and 1, e.g. 0.05")
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValueError("a GST rate cannot end before it starts")
        if not self.source.strip():
            raise ValueError("every GST rate needs a source")

    def covers(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_to is None or day <= self.valid_to)


class GstTable:
    def __init__(self, rates: Iterable[GstRate]) -> None:
        self._rates = tuple(sorted(rates, key=lambda r: r.valid_from))
        if not self._rates:
            raise ValueError("a GST table needs at least one rate")
        for earlier, later in zip(self._rates, self._rates[1:], strict=False):
            if earlier.valid_to is None or earlier.valid_to >= later.valid_from:
                raise ValueError("GST rates overlap")

    @property
    def highest(self) -> Decimal:
        return max(r.rate for r in self._rates)

    def rate_on(self, day: date | None) -> Decimal:
        if day is None:
            return self.highest
        for rate in self._rates:
            if rate.covers(day):
                return rate.rate
        return self.highest


def gst_table_from_rows(rows: Iterable[Mapping[str, str]]) -> GstTable:
    """Build a table from text rows (for example a CSV file read by the caller)."""
    return GstTable(
        GstRate(
            rate=Decimal(row["rate"]),
            valid_from=date.fromisoformat(row["valid_from"]),
            valid_to=date.fromisoformat(row["valid_to"]) if row["valid_to"].strip() else None,
            source=row["source"],
        )
        for row in rows
    )
