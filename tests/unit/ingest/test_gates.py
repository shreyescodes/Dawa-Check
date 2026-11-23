"""Unit tests for every pipeline quality gate, pass and fail at the boundary."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from dawacheck.domain.forms import DosageForm, ReleaseType, Route
from dawacheck.domain.formulation import Component, Formulation
from dawacheck.domain.pack import PackUnit
from dawacheck.domain.quantity import Strength, Unit
from dawacheck.ingest.gates import (
    QueuedRow,
    SilverBatch,
    SilverCeiling,
    evaluate_gates,
)


def _ceiling(
    *,
    serial: int = 1,
    ingredient: str = "metformin",
    amount: Decimal = Decimal("500"),
    unit: PackUnit = PackUnit.TABLET,
    price: Decimal = Decimal("1.5000"),
    notification_ref: str = "S.O. 1575(E)",
    notified_on: date = date(2026, 3, 25),
    valid_from: date = date(2026, 4, 1),
    display_names: dict[str, str] | None = None,
) -> SilverCeiling:
    form = Formulation(
        components=(Component(ingredient, Strength(amount, Unit.MG)),),
        form=DosageForm.TABLET,
        route=Route.ORAL,
        release=ReleaseType.IR,
    )
    return SilverCeiling(
        serial=serial,
        formulation=form,
        ingredient_display_names=(
            display_names if display_names is not None else {ingredient: ingredient.title()}
        ),
        unit=unit,
        unit_price_ex_gst=price,
        notification_ref=notification_ref,
        notified_on=notified_on,
        valid_from=valid_from,
    )


def _batch(
    ceilings: tuple[SilverCeiling, ...] | None = None,
    *,
    queued: tuple[QueuedRow, ...] = (),
    rows_in: int | None = None,
) -> SilverBatch:
    items = ceilings if ceilings is not None else (_ceiling(),)
    return SilverBatch(
        series="nlem2022",
        notification_ref="S.O. 1575(E)",
        rows_in=rows_in if rows_in is not None else len(items) + len(queued),
        direct_ceilings=items,
        derived_ceilings=(),
        queued=queued,
    )


def _gate(
    batch: SilverBatch,
    name: str,
    *,
    expected_rows: int | None = None,
    previous_rows_in: int | None = None,
    accept_delta: bool = False,
) -> bool:
    report = evaluate_gates(
        batch,
        expected_rows=expected_rows,
        previous_rows_in=previous_rows_in,
        accept_delta=accept_delta,
    )
    return next(r for r in report.results if r.gate == name).passed


def test_clean_batch_passes_every_gate() -> None:
    report = evaluate_gates(_batch(), expected_rows=1, previous_rows_in=1)
    assert report.passed
    assert report.failures == ()
    assert len(report.results) == 10


def test_non_empty_input_fails_when_zero_rows_or_zero_parsed() -> None:
    assert not _gate(_batch((), rows_in=0), "non_empty_input")
    queued = (QueuedRow("serial:1", "raw", {}, "unparsed"),)
    assert not _gate(_batch((), queued=queued, rows_in=1), "non_empty_input")


def test_expected_row_count_gate() -> None:
    assert _gate(_batch(), "expected_row_count", expected_rows=1)
    assert not _gate(_batch(), "expected_row_count", expected_rows=2)


def test_accounting_complete_catches_silently_dropped_rows() -> None:
    assert not _gate(_batch((_ceiling(),), rows_in=2), "accounting_complete")


def test_non_null_keys_catches_blank_ref_and_reversed_dates() -> None:
    assert not _gate(_batch((_ceiling(notification_ref=""),)), "non_null_keys")
    assert not _gate(
        _batch((_ceiling(notified_on=date(2026, 5, 1), valid_from=date(2026, 4, 1)),)),
        "non_null_keys",
    )


@pytest.mark.parametrize("bad_price", [Decimal("0"), Decimal("-1.00"), Decimal("NaN")])
def test_positive_prices_rejects_non_positive_and_nan(bad_price: Decimal) -> None:
    assert not _gate(_batch((_ceiling(price=bad_price),)), "positive_prices")


@pytest.mark.parametrize(
    ("unit", "price", "expected"),
    [
        (PackUnit.TABLET, Decimal("0.01"), True),
        (PackUnit.TABLET, Decimal("0.0099"), False),
        (PackUnit.TABLET, Decimal("25000"), True),
        (PackUnit.TABLET, Decimal("25000.01"), False),
        (PackUnit.VIAL, Decimal("0.50"), True),
        (PackUnit.VIAL, Decimal("0.49"), False),
        (PackUnit.VIAL, Decimal("250000"), True),
        (PackUnit.VIAL, Decimal("250000.01"), False),
    ],
)
def test_plausible_unit_price_band_at_boundaries(
    unit: PackUnit, price: Decimal, expected: bool
) -> None:
    assert (
        _gate(_batch((_ceiling(unit=unit, price=price),)), "plausible_unit_price_band") is expected
    )


def test_no_duplicate_keys_rejects_same_formulation_and_unit() -> None:
    dup = _batch((_ceiling(serial=1), _ceiling(serial=2)))
    assert not _gate(dup, "no_duplicate_keys")

    different_unit = _batch(
        (_ceiling(serial=1, unit=PackUnit.TABLET), _ceiling(serial=2, unit=PackUnit.ML))
    )
    assert _gate(different_unit, "no_duplicate_keys")


def test_min_parse_ratio_at_boundary() -> None:
    # 7 of 20 = 0.35 passes; 6 of 20 = 0.30 fails.
    seven = tuple(_ceiling(serial=i, amount=Decimal(i)) for i in range(1, 8))
    thirteen_q = tuple(QueuedRow(f"serial:{i}", "x", {}, "r") for i in range(8, 21))
    assert _gate(_batch(seven, queued=thirteen_q), "min_parse_ratio")

    six = seven[:6]
    fourteen_q = tuple(QueuedRow(f"serial:{i}", "x", {}, "r") for i in range(7, 21))
    assert not _gate(_batch(six, queued=fourteen_q), "min_parse_ratio")


def test_row_count_delta_at_10_percent_and_with_accept_delta() -> None:
    ten = tuple(_ceiling(serial=i, amount=Decimal(i)) for i in range(1, 11))
    batch_110 = _batch(ten, queued=tuple(QueuedRow(f"s:{i}", "x", {}, "r") for i in range(100)))
    assert _gate(batch_110, "row_count_delta", previous_rows_in=100)

    batch_111 = _batch(ten, queued=tuple(QueuedRow(f"s:{i}", "x", {}, "r") for i in range(101)))
    assert not _gate(batch_111, "row_count_delta", previous_rows_in=100)
    assert _gate(batch_111, "row_count_delta", previous_rows_in=100, accept_delta=True)


def test_referential_integrity_and_all_failures_reported_together() -> None:
    broken = _batch(
        (_ceiling(price=Decimal("-5"), display_names={}),),
        rows_in=5,
    )
    report = evaluate_gates(broken, expected_rows=10)
    failed_names = {f.gate for f in report.failures}
    assert {
        "expected_row_count",
        "accounting_complete",
        "positive_prices",
        "referential_integrity",
    } <= failed_names
