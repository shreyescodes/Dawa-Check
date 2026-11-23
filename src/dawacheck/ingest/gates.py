"""Quality gates between silver parsing and gold promotion (SPEC §4.3).

Every gate runs so a failed run reports every problem at once. If any gate
fails, promotion aborts and gold tables remain untouched.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from dawacheck.domain.formulation import Formulation
from dawacheck.domain.pack import PackUnit

# Plausible unit-price bands (INR, ex-GST), calibrated against all 911 rows of
# the March 2026 NPPA ceiling-price notifications (real maxima: tablet Rs. 3,848,
# capsule Rs. 4,407, ml Rs. 6,253, vial Rs. 56,039) with headroom for biologics
# while still catching decimal-shift or column-misalignment errors.
PRICE_BANDS_INR: dict[PackUnit, tuple[Decimal, Decimal]] = {
    PackUnit.TABLET: (Decimal("0.01"), Decimal("25000")),
    PackUnit.CAPSULE: (Decimal("0.01"), Decimal("25000")),
    PackUnit.ML: (Decimal("0.01"), Decimal("25000")),
    PackUnit.G: (Decimal("0.01"), Decimal("25000")),
    PackUnit.VIAL: (Decimal("0.50"), Decimal("250000")),
    PackUnit.AMPOULE: (Decimal("0.50"), Decimal("250000")),
    PackUnit.BOTTLE: (Decimal("0.50"), Decimal("250000")),
    PackUnit.DOSE: (Decimal("0.05"), Decimal("5000")),
    PackUnit.LOZENGE: (Decimal("0.05"), Decimal("5000")),
    PackUnit.PASTILLE: (Decimal("0.05"), Decimal("5000")),
    PackUnit.GUM: (Decimal("0.05"), Decimal("5000")),
    PackUnit.SUPPOSITORY: (Decimal("0.05"), Decimal("5000")),
    PackUnit.PESSARY: (Decimal("0.05"), Decimal("5000")),
    PackUnit.SACHET: (Decimal("0.05"), Decimal("5000")),
    PackUnit.TUBE: (Decimal("0.05"), Decimal("5000")),
}

DEFAULT_MAX_DELTA_RATIO = Decimal("0.10")
DEFAULT_MIN_PARSE_RATIO = Decimal("0.35")


@dataclass(frozen=True, slots=True)
class SilverCeiling:
    serial: int
    formulation: Formulation
    ingredient_display_names: dict[str, str]
    unit: PackUnit
    unit_price_ex_gst: Decimal
    notification_ref: str
    notified_on: date
    valid_from: date
    nlem_ref: str | None = None
    derived_from_note: str | None = None


@dataclass(frozen=True, slots=True)
class QueuedRow:
    row_ref: str
    raw_text: str
    raw_fields: dict[str, str]
    reason: str
    separately_priced_formulation_key: str | None = None


@dataclass(frozen=True, slots=True)
class SilverBatch:
    series: str
    notification_ref: str
    rows_in: int
    direct_ceilings: tuple[SilverCeiling, ...]
    derived_ceilings: tuple[SilverCeiling, ...]
    queued: tuple[QueuedRow, ...]

    @property
    def all_ceilings(self) -> tuple[SilverCeiling, ...]:
        return (*self.direct_ceilings, *self.derived_ceilings)


@dataclass(frozen=True, slots=True)
class GateResult:
    gate: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"gate": self.gate, "passed": self.passed, "detail": self.detail}


@dataclass(frozen=True, slots=True)
class GateReport:
    results: tuple[GateResult, ...]

    @property
    def passed(self) -> bool:
        return all(result.passed for result in self.results)

    @property
    def failures(self) -> tuple[GateResult, ...]:
        return tuple(result for result in self.results if not result.passed)

    def to_list(self) -> list[dict[str, Any]]:
        return [result.to_dict() for result in self.results]


def evaluate_gates(
    batch: SilverBatch,
    *,
    expected_rows: int | None = None,
    previous_rows_in: int | None = None,
    accept_delta: bool = False,
    max_delta_ratio: Decimal = DEFAULT_MAX_DELTA_RATIO,
    min_parse_ratio: Decimal = DEFAULT_MIN_PARSE_RATIO,
) -> GateReport:
    """Run every quality gate on a silver batch and return the full report."""
    checks = (
        _gate_non_empty_input(batch),
        _gate_expected_row_count(batch, expected_rows),
        _gate_accounting_complete(batch),
        _gate_non_null_keys(batch),
        _gate_positive_prices(batch),
        _gate_plausible_unit_price_band(batch),
        _gate_no_duplicate_keys(batch),
        _gate_min_parse_ratio(batch, min_parse_ratio),
        _gate_row_count_delta(batch, previous_rows_in, accept_delta, max_delta_ratio),
        _gate_referential_integrity(batch),
    )
    return GateReport(checks)


def _gate_non_empty_input(batch: SilverBatch) -> GateResult:
    if batch.rows_in <= 0:
        return GateResult("non_empty_input", False, "rows_in is 0")
    if not batch.direct_ceilings:
        return GateResult(
            "non_empty_input", False, f"0 of {batch.rows_in} rows parsed into ceilings"
        )
    return GateResult(
        "non_empty_input",
        True,
        f"{batch.rows_in} rows in, {len(batch.direct_ceilings)} direct ceilings",
    )


def _gate_expected_row_count(batch: SilverBatch, expected_rows: int | None) -> GateResult:
    if expected_rows is None:
        return GateResult("expected_row_count", True, "no expected row count pinned in manifest")
    if batch.rows_in != expected_rows:
        return GateResult(
            "expected_row_count",
            False,
            f"extracted {batch.rows_in} rows, manifest expects {expected_rows}",
        )
    return GateResult("expected_row_count", True, f"extracted expected {expected_rows} rows")


def _gate_accounting_complete(batch: SilverBatch) -> GateResult:
    accounted = len(batch.direct_ceilings) + len(batch.queued)
    if accounted != batch.rows_in:
        return GateResult(
            "accounting_complete",
            False,
            f"direct ({len(batch.direct_ceilings)}) + queued ({len(batch.queued)}) = "
            f"{accounted} != rows_in ({batch.rows_in})",
        )
    return GateResult(
        "accounting_complete",
        True,
        f"{len(batch.direct_ceilings)} parsed + {len(batch.queued)} queued = {batch.rows_in}",
    )


def _gate_non_null_keys(batch: SilverBatch) -> GateResult:
    bad: list[str] = []
    for item in batch.all_ceilings:
        if not item.formulation.key.strip():
            bad.append(f"serial {item.serial}: empty formulation key")
        elif not item.notification_ref.strip():
            bad.append(f"serial {item.serial}: empty notification_ref")
        elif item.valid_from < item.notified_on:
            bad.append(
                f"serial {item.serial}: valid_from {item.valid_from} < "
                f"notified_on {item.notified_on}"
            )
    if bad:
        return GateResult("non_null_keys", False, "; ".join(bad[:5]))
    return GateResult("non_null_keys", True, f"all {len(batch.all_ceilings)} keys valid")


def _gate_positive_prices(batch: SilverBatch) -> GateResult:
    bad = [
        f"serial {item.serial} ({item.formulation.key}): {item.unit_price_ex_gst}"
        for item in batch.all_ceilings
        if not item.unit_price_ex_gst.is_finite() or item.unit_price_ex_gst <= 0
    ]
    if bad:
        return GateResult("positive_prices", False, "; ".join(bad[:5]))
    return GateResult("positive_prices", True, "all ceiling prices > 0")


def _gate_plausible_unit_price_band(batch: SilverBatch) -> GateResult:
    outliers: list[str] = []
    for item in batch.all_ceilings:
        band = PRICE_BANDS_INR.get(item.unit)
        if band is None:
            outliers.append(f"serial {item.serial}: no price band for unit {item.unit.value}")
            continue
        low, high = band
        if not item.unit_price_ex_gst.is_finite() or not (low <= item.unit_price_ex_gst <= high):
            outliers.append(
                f"serial {item.serial} ({item.formulation.key}): "
                f"Rs. {item.unit_price_ex_gst}/{item.unit.value} outside [{low}, {high}]"
            )
    if outliers:
        return GateResult("plausible_unit_price_band", False, "; ".join(outliers[:5]))
    return GateResult(
        "plausible_unit_price_band",
        True,
        f"all {len(batch.all_ceilings)} prices inside unit bands",
    )


def _gate_no_duplicate_keys(batch: SilverBatch) -> GateResult:
    counts = Counter((item.formulation.key, item.unit) for item in batch.all_ceilings)
    dups = [f"{key} ({unit.value}) x{count}" for (key, unit), count in counts.items() if count > 1]
    if dups:
        return GateResult("no_duplicate_keys", False, "; ".join(sorted(dups)[:5]))
    return GateResult(
        "no_duplicate_keys",
        True,
        f"{len(batch.all_ceilings)} unique (formulation, unit) pairs",
    )


def _gate_min_parse_ratio(batch: SilverBatch, min_parse_ratio: Decimal) -> GateResult:
    if batch.rows_in <= 0:
        return GateResult("min_parse_ratio", False, "no rows to measure")
    ratio = Decimal(len(batch.direct_ceilings)) / Decimal(batch.rows_in)
    if ratio < min_parse_ratio:
        return GateResult(
            "min_parse_ratio",
            False,
            f"parse ratio {ratio:.3f} ({len(batch.direct_ceilings)}/{batch.rows_in}) "
            f"< floor {min_parse_ratio}",
        )
    return GateResult(
        "min_parse_ratio",
        True,
        f"parse ratio {ratio:.3f} ({len(batch.direct_ceilings)}/{batch.rows_in})",
    )


def _gate_row_count_delta(
    batch: SilverBatch,
    previous_rows_in: int | None,
    accept_delta: bool,
    max_delta_ratio: Decimal,
) -> GateResult:
    if previous_rows_in is None or previous_rows_in <= 0:
        return GateResult("row_count_delta", True, "first promoted run for this series")
    delta = abs(batch.rows_in - previous_rows_in)
    ratio = Decimal(delta) / Decimal(previous_rows_in)
    if ratio > max_delta_ratio:
        if accept_delta:
            return GateResult(
                "row_count_delta",
                True,
                f"delta {ratio:.3f} ({previous_rows_in} -> {batch.rows_in}) "
                f"exceeds {max_delta_ratio}, accepted via --accept-delta",
            )
        return GateResult(
            "row_count_delta",
            False,
            f"delta {ratio:.3f} ({previous_rows_in} -> {batch.rows_in}) "
            f"exceeds {max_delta_ratio}; re-run with --accept-delta if intentional",
        )
    return GateResult(
        "row_count_delta",
        True,
        f"delta {ratio:.3f} ({previous_rows_in} -> {batch.rows_in}) within {max_delta_ratio}",
    )


def _gate_referential_integrity(batch: SilverBatch) -> GateResult:
    bad: list[str] = []
    for item in batch.all_ceilings:
        for component in item.formulation.components:
            if component.ingredient not in item.ingredient_display_names:
                bad.append(
                    f"serial {item.serial}: missing display name for {component.ingredient!r}"
                )
    if bad:
        return GateResult("referential_integrity", False, "; ".join(bad[:5]))
    return GateResult(
        "referential_integrity",
        True,
        f"all {len(batch.all_ceilings)} formulations have complete component metadata",
    )
