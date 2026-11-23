"""Hypothesis strategies for formulations and products, shared by the domain tests."""

from __future__ import annotations

from decimal import Decimal

from hypothesis import strategies as st

from dawacheck.domain.forms import DosageForm, ReleaseType, Route
from dawacheck.domain.formulation import Component, Formulation
from dawacheck.domain.matching import MappingSource, Product
from dawacheck.domain.quantity import Strength, Unit

# A small vocabulary, so that generated formulations often coincide or nearly coincide.
INGREDIENTS = ("metformin", "amlodipine", "paracetamol")
SALTS = (None, "hydrochloride", "besylate", "maleate")
STATED_ROUTES = [r for r in Route if r != Route.UNSPECIFIED]

strengths = st.sampled_from(
    [
        Strength(Decimal("500"), Unit.MG),
        Strength(Decimal("0.5"), Unit.G),
        Strength(Decimal("250"), Unit.MG),
        Strength(Decimal("5"), Unit.MG),
        Strength(Decimal("30"), Unit.MG, Decimal("5"), Unit.ML),
        Strength(Decimal("6"), Unit.MG, Decimal("1"), Unit.ML),
    ]
)


@st.composite
def formulations(draw: st.DrawFn, *, stated_route: bool = True) -> Formulation:
    names = draw(st.sets(st.sampled_from(INGREDIENTS), min_size=1, max_size=2))
    components = tuple(
        Component(name, draw(strengths), draw(st.sampled_from(SALTS))) for name in sorted(names)
    )
    routes = STATED_ROUTES if stated_route else list(Route)
    return Formulation(
        components,
        form=draw(st.sampled_from([DosageForm.TABLET, DosageForm.CAPSULE, DosageForm.SYRUP])),
        route=draw(st.sampled_from(routes)),
        release=draw(st.sampled_from([ReleaseType.IR, ReleaseType.SR, ReleaseType.ER])),
    )


@st.composite
def products(draw: st.DrawFn, *, trusted: bool = True) -> Product:
    sources = (
        [MappingSource.OFFICIAL_LIST, MappingSource.CURATED_CSV] if trusted else list(MappingSource)
    )
    return Product(
        id=draw(st.text(alphabet="abcdef", min_size=1, max_size=4)),
        formulation=draw(formulations()),
        mapping_source=draw(st.sampled_from(sources)),
    )
