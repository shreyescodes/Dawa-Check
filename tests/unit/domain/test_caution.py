"""Which products get "talk to your doctor before switching"."""

from __future__ import annotations

from decimal import Decimal

import pytest

from dawacheck.domain.caution import (
    CautionFlag,
    CautionKind,
    resolve_cautions,
    suppress_cheaper_prompt,
)
from dawacheck.domain.forms import DosageForm, ReleaseType, Route
from dawacheck.domain.formulation import Component, Formulation
from dawacheck.domain.quantity import Strength, Unit


def formulation(
    *,
    release: ReleaseType = ReleaseType.IR,
    form: DosageForm = DosageForm.TABLET,
    route: Route = Route.ORAL,
) -> Formulation:
    return Formulation(
        (Component("levothyroxine", Strength(Decimal("50"), Unit.MCG)),), form, route, release
    )


def test_a_plain_tablet_with_no_curated_flag_has_no_caution() -> None:
    cautions = resolve_cautions(formulation(), [])
    assert cautions == frozenset()
    assert not suppress_cheaper_prompt(cautions)


@pytest.mark.parametrize("release", [r for r in ReleaseType if r != ReleaseType.IR])
def test_every_modified_release_product_gets_a_caution(release: ReleaseType) -> None:
    cautions = resolve_cautions(formulation(release=release), [])
    assert CautionKind.MODIFIED_RELEASE in cautions
    assert suppress_cheaper_prompt(cautions)


def test_inhalation_products_get_the_device_caution() -> None:
    inhaler = formulation(form=DosageForm.INHALER, route=Route.INHALED)
    assert resolve_cautions(inhaler, []) == frozenset({CautionKind.DEVICE})


def test_a_curated_flag_applies_by_ingredient_or_exact_formulation() -> None:
    by_ingredient = CautionFlag(
        CautionKind.NARROW_THERAPEUTIC_INDEX, "example source", ingredient="Levothyroxine"
    )
    by_key = CautionFlag(CautionKind.OTHER, "example source", formulation_key=formulation().key)
    unrelated = CautionFlag(CautionKind.BIOLOGIC, "example source", ingredient="insulin")
    assert resolve_cautions(formulation(), [by_ingredient, by_key, unrelated]) == frozenset(
        {CautionKind.NARROW_THERAPEUTIC_INDEX, CautionKind.OTHER}
    )


def test_a_flag_needs_a_source_and_exactly_one_target() -> None:
    with pytest.raises(ValueError, match="source"):
        CautionFlag(CautionKind.OTHER, " ", ingredient="x")
    with pytest.raises(ValueError, match="not both"):
        CautionFlag(CautionKind.OTHER, "s", ingredient="x", formulation_key="y")
    with pytest.raises(ValueError, match="not both"):
        CautionFlag(CautionKind.OTHER, "s")
