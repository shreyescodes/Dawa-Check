"""Which products may stand in for which: the strict equivalence engine (SPEC §3).

- **Tier A (substitute):** same ingredients, same strength per unit, same dosage
  form, same release type, and the same route, which must be stated. Salt forms
  must be equal, or listed as equivalent in a sourced curation file.
- **Tier B (related):** same ingredients, but something differs. Always shown
  with what differs; never offered as a substitute.
- Anything else is unrelated. Therapeutic-class alternatives are never produced.

Only products whose formulation comes from an official list or a reviewed
curation file take part. A parser's best reading never drives a substitution.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from dawacheck.domain.forms import Route
from dawacheck.domain.formulation import Component, Formulation, normalise_name


class MappingSource(StrEnum):
    OFFICIAL_LIST = "official_list"
    CURATED_CSV = "curated_csv"
    PARSER_INFERRED = "parser_inferred"


TRUSTED_SOURCES = frozenset({MappingSource.OFFICIAL_LIST, MappingSource.CURATED_CSV})


class Channel(StrEnum):
    BRAND = "brand"
    JAN_AUSHADHI = "jan_aushadhi"
    GENERIC = "generic"


@dataclass(frozen=True, slots=True)
class Product:
    id: str
    formulation: Formulation
    mapping_source: MappingSource
    channel: Channel = Channel.BRAND


class Relation(StrEnum):
    TIER_A = "tier_a"
    TIER_B = "tier_b"
    SAME_PRODUCT = "same_product"
    UNRELATED = "unrelated"
    MAPPING_NOT_VERIFIED = "mapping_not_verified"


class Difference(StrEnum):
    STRENGTH = "strength"
    DOSAGE_FORM = "dosage_form"
    RELEASE = "release"
    ROUTE = "route"
    ROUTE_NOT_STATED = "route_not_stated"
    SALT_FORM = "salt_form"


@dataclass(frozen=True, slots=True)
class Comparison:
    relation: Relation
    differences: tuple[Difference, ...] = ()


class SaltEquivalences:
    """Salt forms of one ingredient declared equivalent in curation, with a source.

    Declared pairs are closed under transitivity (if a≡b and b≡c then a≡c), so
    the matcher stays a true equivalence relation. An unstated salt form is only
    ever equal to another unstated salt form.
    """

    def __init__(self, pairs: Iterable[tuple[str, str, str]] = ()) -> None:
        self._parent: dict[tuple[str, str], tuple[str, str]] = {}
        for ingredient, salt_a, salt_b in pairs:
            name = normalise_name(ingredient)
            self._union((name, normalise_name(salt_a)), (name, normalise_name(salt_b)))

    def equivalent(self, ingredient: str, a: str | None, b: str | None) -> bool:
        if a is None or b is None:
            return a is None and b is None
        return a == b or self._root((ingredient, a)) == self._root((ingredient, b))

    def _root(self, item: tuple[str, str]) -> tuple[str, str]:
        while self._parent.get(item, item) != item:
            item = self._parent[item]
        return item

    def _union(self, a: tuple[str, str], b: tuple[str, str]) -> None:
        root_a, root_b = self._root(a), self._root(b)
        if root_a != root_b:
            self._parent[max(root_a, root_b)] = min(root_a, root_b)


NO_SALT_EQUIVALENCES = SaltEquivalences()


def differences(a: Formulation, b: Formulation, salts: SaltEquivalences) -> tuple[Difference, ...]:
    """What differs between two formulations with the same ingredients."""
    if a.ingredients != b.ingredients:
        raise ValueError("only formulations with the same ingredients can be compared")
    found: list[Difference] = []
    pairs = list(zip(a.components, b.components, strict=True))  # both sorted by ingredient
    if not all(x.strength.same_as(y.strength) for x, y in pairs):
        found.append(Difference.STRENGTH)
    if not all(_same_salt(x, y, salts) for x, y in pairs):
        found.append(Difference.SALT_FORM)
    if a.form != b.form:
        found.append(Difference.DOSAGE_FORM)
    if a.release != b.release:
        found.append(Difference.RELEASE)
    if Route.UNSPECIFIED in (a.route, b.route):
        found.append(Difference.ROUTE_NOT_STATED)
    elif a.route != b.route:
        found.append(Difference.ROUTE)
    return tuple(found)


def same_formulation(a: Formulation, b: Formulation, salts: SaltEquivalences) -> bool:
    """The Tier A relation. A formulation whose route is not stated is outside it."""
    return a.ingredients == b.ingredients and not differences(a, b, salts)


def compare(product: Product, candidate: Product, salts: SaltEquivalences) -> Comparison:
    if product.id == candidate.id:
        return Comparison(Relation.SAME_PRODUCT)
    if (
        product.mapping_source not in TRUSTED_SOURCES
        or candidate.mapping_source not in TRUSTED_SOURCES
    ):
        return Comparison(Relation.MAPPING_NOT_VERIFIED)
    if product.formulation.ingredients != candidate.formulation.ingredients:
        return Comparison(Relation.UNRELATED)
    found = differences(product.formulation, candidate.formulation, salts)
    return Comparison(Relation.TIER_B if found else Relation.TIER_A, found)


@dataclass(frozen=True, slots=True)
class Alternative:
    product: Product
    relation: Relation
    differences: tuple[Difference, ...]
    unit_price: Decimal | None


def alternatives(
    product: Product,
    candidates: Iterable[Product],
    salts: SaltEquivalences,
    unit_prices: Mapping[str, Decimal | None],
) -> tuple[Alternative, ...]:
    """Tier A first, then Tier B; each by unit price, lowest first; unpriced last.

    Ties are broken by product id so the order never changes between runs.
    Nothing is ranked by brand, manufacturer or any notion of quality.
    """
    found: list[Alternative] = []
    for candidate in candidates:
        comparison = compare(product, candidate, salts)
        if comparison.relation in (Relation.TIER_A, Relation.TIER_B):
            price = unit_prices.get(candidate.id)
            found.append(Alternative(candidate, comparison.relation, comparison.differences, price))
    return tuple(sorted(found, key=_rank))


def _rank(alternative: Alternative) -> tuple[bool, bool, Decimal, str]:
    price = alternative.unit_price
    return (
        alternative.relation != Relation.TIER_A,
        price is None,
        price if price is not None else Decimal(0),
        alternative.product.id,
    )


def _same_salt(x: Component, y: Component, salts: SaltEquivalences) -> bool:
    return salts.equivalent(x.ingredient, x.salt_form, y.salt_form)
