"""Strengths: reading, writing and comparing them per unit."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dawacheck.domain.quantity import (
    Strength,
    Unit,
    format_strength,
    parse_strength,
    parse_strengths,
    strength_key,
)
from dawacheck.domain.results import NotRecognised

D = Decimal


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("500 mg", Strength(D("500"), Unit.MG)),
        ("500mg", Strength(D("500"), Unit.MG)),
        ("500 MG", Strength(D("500"), Unit.MG)),
        ("12.5mcg", Strength(D("12.5"), Unit.MCG)),
        ("12.5 µg", Strength(D("12.5"), Unit.MCG)),
        ("1 g", Strength(D("1"), Unit.G)),
        ("1 gm", Strength(D("1"), Unit.G)),
        ("40,000 IU", Strength(D("40000"), Unit.IU)),
        ("0.05%", Strength(D("0.05"), Unit.PERCENT)),
        ("2 %", Strength(D("2"), Unit.PERCENT)),
        ("1% w/w", Strength(D("1"), Unit.PERCENT_WW)),
        ("10 mg/ml", Strength(D("10"), Unit.MG, D("1"), Unit.ML)),
        ("25mg/mL", Strength(D("25"), Unit.MG, D("1"), Unit.ML)),
        ("30 mg/5 ml", Strength(D("30"), Unit.MG, D("5"), Unit.ML)),
        ("40mg/0.4ml", Strength(D("40"), Unit.MG, D("0.4"), Unit.ML)),
        (".5 mg", Strength(D("0.5"), Unit.MG)),
        ("15,00,000IU", Strength(D("1500000"), Unit.IU)),  # Indian digit grouping
        ("1,500,000 IU", Strength(D("1500000"), Unit.IU)),
        ("6 lac units", Strength(D("600000"), Unit.UNITS)),
        ("12 lakh IU", Strength(D("1200000"), Unit.IU)),
        ("50mg/ vial", Strength(D("50"), Unit.MG, D("1"), Unit.VIAL)),
        ("200 mcg/dose", Strength(D("200"), Unit.MCG, D("1"), Unit.DOSE)),
        ("1.25mg/ actuation", Strength(D("1.25"), Unit.MG, D("1"), Unit.ACTUATION)),
    ],
)
def test_strengths_are_read(text: str, expected: Strength) -> None:
    assert parse_strength(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "mg",
        "500",
        "five hundred mg",
        "500 mg tablet",  # a form word is not part of a strength
        "500 lakh",
        "0 mg",  # a strength of nothing is not a strength
        "500 mg/0 ml",
        "10 mg/5",  # a "per" amount needs a unit
        "2%/ml",  # a percentage is already a ratio
        "500 mg 250 mg",
        "1 vial",  # a count is not a strength
        "1,00 mg",  # not a valid digit grouping
    ],
)
def test_text_that_is_not_exactly_a_strength_is_refused(text: str) -> None:
    result = parse_strength(text)
    assert isinstance(result, NotRecognised)
    assert result.text == text


def test_units_is_not_treated_as_iu() -> None:
    """International Units and other "units" (for example heparin) are not interchangeable."""
    assert parse_strength("5000 units") == Strength(D("5000"), Unit.UNITS)
    assert not Strength(D("5000"), Unit.UNITS).same_as(Strength(D("5000"), Unit.IU))


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("500 mg", "0.5 g"),
        ("1000 mcg", "1 mg"),
        ("30 mg/5 ml", "6 mg/ml"),
        ("40mg/0.4ml", "100 mg/ml"),
        ("1 g/1 l", "1 mg/ml"),
    ],
)
def test_strengths_are_compared_per_unit(a: str, b: str) -> None:
    sa, sb = parse_strength(a), parse_strength(b)
    assert isinstance(sa, Strength)
    assert isinstance(sb, Strength)
    assert sa.same_as(sb)
    assert strength_key(sa) == strength_key(sb)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("500 mg", "250 mg"),
        ("5 mg", "5 mg/ml"),  # a tablet strength is not a concentration
        ("1%", "1% w/w"),  # an unspecified percentage is not assumed to be w/w
        ("1% w/w", "1% w/v"),
        ("1 mg", "1 IU"),  # mass and activity are never converted
        ("10 mg/ml", "10 mg/g"),
        ("200 mcg/dose", "200 mcg"),  # per dose is not assumed to mean per unit
        ("200 mcg/dose", "200 mcg/actuation"),  # metered and delivered dose can differ
        ("50 mg/vial", "50 mg"),
    ],
)
def test_different_strengths_are_different(a: str, b: str) -> None:
    sa, sb = parse_strength(a), parse_strength(b)
    assert isinstance(sa, Strength)
    assert isinstance(sb, Strength)
    assert not sa.same_as(sb)
    assert strength_key(sa) != strength_key(sb)


def test_strength_key_is_readable() -> None:
    assert strength_key(Strength(D("500"), Unit.MG)) == "500mg"
    assert strength_key(Strength(D("30"), Unit.MG, D("5"), Unit.ML)) == "6mg/ml"
    assert strength_key(Strength(D("12.5"), Unit.MCG)) == "0.0125mg"
    assert strength_key(Strength(D("10"), Unit.MG, D("3"), Unit.ML)) == "10/3mg/ml"


def test_combination_strengths_share_a_trailing_per() -> None:
    """NPPA writes combinations with labels and one shared volume."""
    assert parse_strengths("200 mg (A) + 28.5mg(B)/5 mL(p)") == (
        Strength(D("200"), Unit.MG, D("5"), Unit.ML),
        Strength(D("28.5"), Unit.MG, D("5"), Unit.ML),
    )
    assert parse_strengths("0.4mg(A)+0.1mg(B)") == (
        Strength(D("0.4"), Unit.MG),
        Strength(D("0.1"), Unit.MG),
    )
    assert parse_strengths("500 mg") == (Strength(D("500"), Unit.MG),)


def test_a_combination_with_a_part_that_is_not_a_strength_is_refused() -> None:
    assert isinstance(parse_strengths("500 mg + some"), NotRecognised)
    assert isinstance(parse_strengths("+ 500 mg"), NotRecognised)


def test_strengths_cannot_be_built_invalid() -> None:
    with pytest.raises(ValueError, match="positive"):
        Strength(D("0"), Unit.MG)
    with pytest.raises(ValueError, match="both"):
        Strength(D("1"), Unit.MG, D("5"), None)
    with pytest.raises(ValueError, match="ratio"):
        Strength(D("1"), Unit.PERCENT, D("1"), Unit.ML)
    with pytest.raises(ValueError, match="finite"):
        Strength(D("NaN"), Unit.MG)
    with pytest.raises(ValueError, match="after the slash"):
        Strength(D("1"), Unit.DOSE)


# --- properties --------------------------------------------------------------

amounts = st.decimals(
    min_value=D("0.001"), max_value=D("100000"), places=3, allow_nan=False, allow_infinity=False
)
amount_units = [u for u in Unit if not u.is_per_count]
plain_units = st.sampled_from([u for u in amount_units if not u.is_percentage])
per_units = st.sampled_from([Unit.ML, Unit.G, Unit.L, Unit.VIAL, Unit.DOSE, Unit.ACTUATION])


@st.composite
def strengths(draw: st.DrawFn) -> Strength:
    unit = draw(st.sampled_from(amount_units))
    amount = draw(amounts)
    if unit.is_percentage or draw(st.booleans()):
        return Strength(amount, unit)
    return Strength(amount, unit, draw(amounts), draw(per_units))


@given(strengths())
def test_format_then_parse_gives_back_the_same_strength(s: Strength) -> None:
    assert parse_strength(format_strength(s)) == s


@given(strengths(), strengths(), strengths())
def test_same_as_is_an_equivalence_relation(a: Strength, b: Strength, c: Strength) -> None:
    assert a.same_as(a)
    assert a.same_as(b) == b.same_as(a)
    if a.same_as(b) and b.same_as(c):
        assert a.same_as(c)


@given(strengths(), strengths())
def test_strength_key_agrees_with_same_as(a: Strength, b: Strength) -> None:
    assert (strength_key(a) == strength_key(b)) == a.same_as(b)


@given(amounts, plain_units)
def test_scaling_amount_and_per_together_keeps_the_strength(amount: Decimal, unit: Unit) -> None:
    single = Strength(amount, unit, D("1"), Unit.ML)
    scaled = Strength(amount * 5, unit, D("5"), Unit.ML)
    assert single.same_as(scaled)
