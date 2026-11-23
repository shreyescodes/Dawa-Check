"""A formulation: which ingredients, how strong, in what form, released how, taken how.

Its key is a canonical text such as `metformin|500mg|tablet|ir|oral`. Two
formulations with equal keys are the same as written; whether two *products*
may substitute for each other is decided in `matching`.
"""

from __future__ import annotations

from dataclasses import dataclass

from dawacheck.domain.forms import DosageForm, ReleaseType, Route
from dawacheck.domain.quantity import Strength, strength_key

_RESERVED = frozenset("|+[]")


def normalise_name(name: str) -> str:
    """Lower-case with single spaces, so "Metformin  HCl" and "metformin hcl" agree."""
    normal = " ".join(name.casefold().split())
    if not normal:
        raise ValueError("a name cannot be empty")
    if _RESERVED & set(normal):
        raise ValueError(f"a name cannot contain any of {''.join(sorted(_RESERVED))}")
    return normal


@dataclass(frozen=True, slots=True)
class Component:
    """One active ingredient. `salt_form` is None when the source does not state one."""

    ingredient: str
    strength: Strength
    salt_form: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ingredient", normalise_name(self.ingredient))
        if self.salt_form is not None:
            object.__setattr__(self, "salt_form", normalise_name(self.salt_form))

    @property
    def label(self) -> str:
        return self.ingredient if self.salt_form is None else f"{self.ingredient}[{self.salt_form}]"


@dataclass(frozen=True, slots=True)
class Formulation:
    components: tuple[Component, ...]
    form: DosageForm
    route: Route
    release: ReleaseType = ReleaseType.IR

    def __post_init__(self) -> None:
        if not self.components:
            raise ValueError("a formulation needs at least one ingredient")
        ordered = tuple(sorted(self.components, key=lambda c: (c.ingredient, c.salt_form or "")))
        if len({c.ingredient for c in ordered}) != len(ordered):
            raise ValueError("an ingredient appears twice")
        object.__setattr__(self, "components", ordered)

    @property
    def ingredients(self) -> frozenset[str]:
        return frozenset(c.ingredient for c in self.components)

    @property
    def key(self) -> str:
        names = "+".join(c.label for c in self.components)
        strengths = "+".join(strength_key(c.strength) for c in self.components)
        return f"{names}|{strengths}|{self.form.value}|{self.release.value}|{self.route.value}"
