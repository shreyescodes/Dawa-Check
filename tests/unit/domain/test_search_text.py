"""Unit & property tests for pure search text normalization and query parsing."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dawacheck.domain.forms import DosageForm, ReleaseType, Route
from dawacheck.domain.formulation import Component, Formulation
from dawacheck.domain.quantity import Strength, Unit
from dawacheck.domain.search import (
    build_formulation_search_text,
    build_product_search_text,
    normalize_search_text,
    parse_search_query,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Metformin 500mg", "metformin 500 mg"),
        ("dolo650", "dolo 650"),
        ("5-Fluorouracil", "5 fluorouracil"),
        ("Crème 0.5% w/w", "creme 0.5 w w"),
        ("Tab. Paracetamol  500", "tab paracetamol 500"),
        ("   ---  ", ""),
    ],
)
def test_normalize_search_text(raw: str, expected: str) -> None:
    assert normalize_search_text(raw) == expected


def test_parse_search_query_splits_trailing_strength_and_keeps_leading_digits() -> None:
    q1 = parse_search_query("metformin500mg")
    assert q1.normalized == "metformin 500 mg"
    assert q1.name_part == "metformin"
    assert q1.strength_tokens == ("500",)

    q2 = parse_search_query("5-Fluorouracil 250 mg")
    assert q2.name_part == "5 fluorouracil"
    assert q2.strength_tokens == ("250",)

    q3 = parse_search_query("5-Fluorouracil")
    assert q3.name_part == "5 fluorouracil"
    assert q3.strength_tokens == ()

    q4 = parse_search_query("   ")
    assert q4.normalized == ""
    assert q4.tokens == ()


def test_build_formulation_and_product_search_text() -> None:
    sr_form = Formulation(
        components=(Component("metformin", Strength(Decimal("500"), Unit.MG), salt_form="hcl"),),
        form=DosageForm.TABLET,
        route=Route.ORAL,
        release=ReleaseType.SR,
    )
    text = build_formulation_search_text(
        sr_form,
        display_names={"metformin": "Metformin"},
        synonyms=("glucophage",),
    )
    for token in (
        "metformin",
        "hcl",
        "500",
        "mg",
        "tablet",
        "sr",
        "sustained",
        "oral",
        "glucophage",
    ):
        assert token in text.split()

    ir_mdi = Formulation(
        components=(
            Component("budesonide", Strength(Decimal("200"), Unit.MCG, Decimal("1"), Unit.DOSE)),
        ),
        form=DosageForm.METERED_DOSE_INHALER,
        route=Route.INHALED,
        release=ReleaseType.IR,
    )
    mdi_text = build_formulation_search_text(ir_mdi)
    assert "mdi" in mdi_text.split()
    assert "inhaler" in mdi_text.split()

    prod_text = build_product_search_text("Dolo-650", "Micro Labs", "paracetamol 650 mg tablet")
    assert prod_text.startswith("dolo 650 micro labs paracetamol")
    prod_min = build_product_search_text("Dolo-650", None)
    assert prod_min == "dolo 650"


@given(st.text(max_size=80))
def test_normalize_search_text_is_idempotent(raw: str) -> None:
    once = normalize_search_text(raw)
    assert normalize_search_text(once) == once
