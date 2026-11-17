"""The strict equivalence engine: Tier A only when everything that matters matches."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dawacheck.domain.forms import DosageForm, ReleaseType, Route
from dawacheck.domain.formulation import Component, Formulation
from dawacheck.domain.matching import (
    NO_SALT_EQUIVALENCES,
    Channel,
    Comparison,
    Difference,
    MappingSource,
    Product,
    Relation,
    SaltEquivalences,
    alternatives,
    compare,
    differences,
    same_formulation,
)
from dawacheck.domain.quantity import Strength, Unit
from tests.unit.domain.strategies import formulations, products

D = Decimal
OFFICIAL = MappingSource.OFFICIAL_LIST


def tablet(
    mg: str = "500",
    *,
    ingredient: str = "metformin",
    salt: str | None = "hydrochloride",
    form: DosageForm = DosageForm.TABLET,
    release: ReleaseType = ReleaseType.IR,
    route: Route = Route.ORAL,
) -> Formulation:
    return Formulation(
        (Component(ingredient, Strength(D(mg), Unit.MG), salt),), form, route, release
    )


def product(pid: str, f: Formulation, source: MappingSource = OFFICIAL) -> Product:
    return Product(pid, f, source)


# --- examples ----------------------------------------------------------------


def test_key_matches_the_spec_example() -> None:
    assert tablet(salt=None).key == "metformin|500mg|tablet|ir|oral"
    assert tablet().key == "metformin[hydrochloride]|500mg|tablet|ir|oral"


def test_names_are_normalised_and_combinations_sorted() -> None:
    a = Formulation(
        (
            Component("Paracetamol", Strength(D("325"), Unit.MG)),
            Component("  Ibuprofen ", Strength(D("400"), Unit.MG)),
        ),
        DosageForm.TABLET,
        Route.ORAL,
    )
    assert a.key == "ibuprofen+paracetamol|400mg+325mg|tablet|ir|oral"


def test_identical_formulations_from_trusted_sources_are_tier_a() -> None:
    result = compare(product("a", tablet()), product("b", tablet()), NO_SALT_EQUIVALENCES)
    assert result.relation == Relation.TIER_A
    assert result.differences == ()


def test_the_same_strength_written_differently_is_tier_a() -> None:
    grams = Formulation(
        (Component("metformin", Strength(D("0.5"), Unit.G), "hydrochloride"),),
        DosageForm.TABLET,
        Route.ORAL,
    )
    assert same_formulation(tablet(), grams, NO_SALT_EQUIVALENCES)


@pytest.mark.parametrize(
    ("other", "difference"),
    [
        (tablet("1000"), Difference.STRENGTH),
        (tablet(form=DosageForm.DISPERSIBLE_TABLET), Difference.DOSAGE_FORM),
        (tablet(release=ReleaseType.SR), Difference.RELEASE),
        (tablet(salt=None), Difference.SALT_FORM),
        (tablet(salt="maleate"), Difference.SALT_FORM),
        (tablet(route=Route.SUBLINGUAL), Difference.ROUTE),
        (tablet(route=Route.UNSPECIFIED), Difference.ROUTE_NOT_STATED),
    ],
)
def test_any_single_difference_makes_it_tier_b(other: Formulation, difference: Difference) -> None:
    result = compare(product("a", tablet()), product("b", other), NO_SALT_EQUIVALENCES)
    assert result == Comparison(Relation.TIER_B, (difference,))


def test_sr_and_er_are_not_interchangeable() -> None:
    sr = tablet(release=ReleaseType.SR)
    er = tablet(release=ReleaseType.ER)
    assert not same_formulation(sr, er, NO_SALT_EQUIVALENCES)


def test_a_route_that_is_not_stated_is_never_a_substitute_even_for_itself() -> None:
    drops = tablet(form=DosageForm.DROPS, route=Route.UNSPECIFIED)
    assert not same_formulation(drops, drops, NO_SALT_EQUIVALENCES)


def test_curated_salt_equivalence_allows_tier_a() -> None:
    salts = SaltEquivalences([("metformin", "hydrochloride", "maleate")])
    assert same_formulation(tablet(), tablet(salt="maleate"), salts)
    # An unstated salt is never assumed to be a declared one.
    assert not same_formulation(tablet(), tablet(salt=None), salts)


def test_salt_equivalences_are_transitive() -> None:
    salts = SaltEquivalences(
        [("metformin", "hydrochloride", "maleate"), ("metformin", "maleate", "besylate")]
    )
    assert same_formulation(tablet(), tablet(salt="besylate"), salts)
    # Declared for one ingredient only.
    assert not salts.equivalent("amlodipine", "hydrochloride", "maleate")


def test_different_ingredients_are_unrelated_never_an_alternative() -> None:
    other = tablet(ingredient="glimepiride")
    assert (
        compare(product("a", tablet()), product("b", other), NO_SALT_EQUIVALENCES).relation
        == Relation.UNRELATED
    )


@pytest.mark.parametrize("side", ["product", "candidate"])
def test_a_parser_inferred_mapping_on_either_side_is_never_compared(side: str) -> None:
    trusted = product("a", tablet())
    inferred = product("b", tablet(), MappingSource.PARSER_INFERRED)
    pair = (inferred, trusted) if side == "product" else (trusted, inferred)
    assert compare(*pair, NO_SALT_EQUIVALENCES).relation == Relation.MAPPING_NOT_VERIFIED


def test_alternatives_rank_tier_a_first_then_by_unit_price() -> None:
    mine = product("mine", tablet())
    candidates = [
        mine,
        product("b-dear", tablet()),
        product("c-cheap", tablet()),
        Product("d-ja", tablet(), MappingSource.CURATED_CSV, Channel.JAN_AUSHADHI),
        product("e-tier-b-cheapest", tablet("1000")),
        product("f-unpriced", tablet()),
        product("g-unrelated", tablet(ingredient="glimepiride")),
        product("h-inferred", tablet(), MappingSource.PARSER_INFERRED),
    ]
    prices = {
        "b-dear": D("5.00"),
        "c-cheap": D("1.20"),
        "d-ja": D("0.80"),
        "e-tier-b-cheapest": D("0.10"),
        "g-unrelated": D("0.01"),
        "h-inferred": D("0.01"),
    }

    ranked = alternatives(mine, candidates, NO_SALT_EQUIVALENCES, prices)

    assert [a.product.id for a in ranked] == [
        "d-ja",
        "c-cheap",
        "b-dear",
        "f-unpriced",
        "e-tier-b-cheapest",
    ]
    assert ranked[-1].differences == (Difference.STRENGTH,)


# --- properties --------------------------------------------------------------


@given(formulations())
def test_tier_a_is_reflexive(f: Formulation) -> None:
    assert same_formulation(f, f, NO_SALT_EQUIVALENCES)


@given(formulations(stated_route=False), formulations(stated_route=False))
def test_tier_a_is_symmetric(a: Formulation, b: Formulation) -> None:
    assert same_formulation(a, b, NO_SALT_EQUIVALENCES) == same_formulation(
        b, a, NO_SALT_EQUIVALENCES
    )


@given(formulations(), formulations(), formulations())
def test_tier_a_is_transitive(a: Formulation, b: Formulation, c: Formulation) -> None:
    salts = SaltEquivalences([("metformin", "hydrochloride", "maleate")])
    if same_formulation(a, b, salts) and same_formulation(b, c, salts):
        assert same_formulation(a, c, salts)


@given(products(), st.lists(products(trusted=False), max_size=8))
def test_a_product_is_never_its_own_alternative(p: Product, others: list[Product]) -> None:
    ranked = alternatives(p, [p, *others], NO_SALT_EQUIVALENCES, {})
    assert p.id not in {a.product.id for a in ranked}


@given(products(), st.lists(products(trusted=False), max_size=8))
def test_alternatives_only_share_the_products_ingredients(
    p: Product, others: list[Product]
) -> None:
    """No therapeutic-class alternative can appear: every result has the same ingredients."""
    for alternative in alternatives(p, others, NO_SALT_EQUIVALENCES, {}):
        assert alternative.product.formulation.ingredients == p.formulation.ingredients
        assert alternative.product.mapping_source in (
            MappingSource.OFFICIAL_LIST,
            MappingSource.CURATED_CSV,
        )


@given(st.data())
def test_ranking_does_not_depend_on_input_order(data: st.DataObject) -> None:
    p = data.draw(products())
    others = data.draw(st.lists(products(), max_size=8, unique_by=lambda o: o.id))
    shuffled = data.draw(st.permutations(others))
    prices = {o.id: D(len(o.id)) for o in others}
    first = alternatives(p, others, NO_SALT_EQUIVALENCES, prices)
    second = alternatives(p, shuffled, NO_SALT_EQUIVALENCES, prices)
    assert first == second


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: Component("  ", Strength(D("5"), Unit.MG)), "empty"),
        (lambda: Component("a|b", Strength(D("5"), Unit.MG)), "cannot contain"),
        (lambda: Component("a", Strength(D("5"), Unit.MG), "salt+x"), "cannot contain"),
        (lambda: Formulation((), DosageForm.TABLET, Route.ORAL), "at least one"),
        (
            lambda: Formulation(
                (
                    Component("metformin", Strength(D("5"), Unit.MG)),
                    Component("Metformin", Strength(D("10"), Unit.MG)),
                ),
                DosageForm.TABLET,
                Route.ORAL,
            ),
            "twice",
        ),
    ],
)
def test_invalid_formulations_cannot_be_built(build: Callable[[], object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        build()


def test_differences_are_only_listed_for_the_same_ingredients() -> None:
    with pytest.raises(ValueError, match="same ingredients"):
        differences(tablet(), tablet(ingredient="glimepiride"), NO_SALT_EQUIVALENCES)
