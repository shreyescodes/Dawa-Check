"""Unit prices and potential savings: golden values and symmetry."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dawacheck.domain.pack import Pack, PackUnit
from dawacheck.domain.pricing import (
    PotentialSaving,
    for_display,
    potential_saving,
    unit_price,
)

D = Decimal
TEN_TABLETS = Pack(count=D(10), count_unit=PackUnit.TABLET)
VIAL_2ML = Pack(count=D(1), count_unit=PackUnit.VIAL, measure=D(2), measure_unit=PackUnit.ML)


@pytest.mark.parametrize(
    ("price", "pack", "basis", "expected"),
    [
        (D("32.50"), TEN_TABLETS, PackUnit.TABLET, D("3.2500")),
        (D("10.00"), Pack(count=D(3), count_unit=PackUnit.TABLET), PackUnit.TABLET, D("3.3333")),
        (D("20.00"), Pack(count=D(3), count_unit=PackUnit.TABLET), PackUnit.TABLET, D("6.6667")),
        (D("45.00"), Pack(measure=D(100), measure_unit=PackUnit.ML), PackUnit.ML, D("0.4500")),
        (D("18.15"), VIAL_2ML, PackUnit.VIAL, D("18.1500")),
        (D("18.15"), VIAL_2ML, PackUnit.ML, D("9.0750")),
    ],
)
def test_unit_prices_golden(price: Decimal, pack: Pack, basis: PackUnit, expected: Decimal) -> None:
    result = unit_price(price, pack, basis)
    assert result == expected
    assert result is not None
    assert result.as_tuple().exponent == -4


def test_no_unit_price_in_a_unit_the_pack_does_not_state() -> None:
    assert unit_price(D("32.50"), TEN_TABLETS, PackUnit.ML) is None


@pytest.mark.parametrize("bad", [D("0"), D("-1"), D("NaN"), D("Infinity")])
def test_a_price_must_be_a_positive_number(bad: Decimal) -> None:
    with pytest.raises(ValueError, match="positive"):
        unit_price(bad, TEN_TABLETS, PackUnit.TABLET)


def test_saving_golden() -> None:
    saving = potential_saving(D("3.2500"), D("0.8000"), pack_quantity=D(10), quantity=D(30))
    assert saving == PotentialSaving(per_unit=D("2.45"), per_pack=D("24.5"), total=D("73.5"))
    assert saving is not None
    assert saving.total is not None
    assert for_display(saving.total) == D("73.50")


def test_without_an_entered_price_there_is_no_saving() -> None:
    assert potential_saving(None, D("0.8000"), quantity=D(30)) is None


def test_without_quantities_only_the_per_unit_saving_is_given() -> None:
    assert potential_saving(D("2"), D("1.5")) == PotentialSaving(D("0.5"), None, None)


def test_a_dearer_alternative_gives_a_negative_saving() -> None:
    saving = potential_saving(D("1.00"), D("1.25"), quantity=D(10))
    assert saving is not None
    assert saving.total == D("-2.50")


def test_display_rounding_is_half_up_and_symmetric() -> None:
    assert for_display(D("2.345")) == D("2.35")
    assert for_display(D("-2.345")) == D("-2.35")
    assert for_display(D("2.344")) == D("2.34")


prices = st.decimals(min_value=D("0.0001"), max_value=D("100000"), places=4)
quantities = st.decimals(min_value=D("1"), max_value=D("10000"), places=0)


@given(prices, prices, st.none() | quantities, st.none() | quantities)
def test_saving_from_a_to_b_is_minus_saving_from_b_to_a(
    a: Decimal, b: Decimal, pack_quantity: Decimal | None, quantity: Decimal | None
) -> None:
    ab = potential_saving(a, b, pack_quantity=pack_quantity, quantity=quantity)
    ba = potential_saving(b, a, pack_quantity=pack_quantity, quantity=quantity)
    assert ab is not None
    assert ba is not None
    assert ab.per_unit == -ba.per_unit
    assert ab.per_pack == (None if ba.per_pack is None else -ba.per_pack)
    assert ab.total == (None if ba.total is None else -ba.total)
    if ab.total is not None and ba.total is not None:
        assert for_display(ab.total) == -for_display(ba.total)


@given(prices, quantities)
def test_unit_price_times_quantity_is_within_half_a_ten_thousandth_per_unit(
    price: Decimal, count: Decimal
) -> None:
    result = unit_price(price, Pack(count=count, count_unit=PackUnit.TABLET), PackUnit.TABLET)
    assert result is not None
    assert abs(result * count - price) <= D("0.00005") * count
