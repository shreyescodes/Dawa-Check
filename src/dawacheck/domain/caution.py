"""When to say "Talk to your doctor before switching" instead of pointing to a cheaper option.

Two cautions follow from the formulation itself:
- every modified-release product (anything but immediate release), until a
  pharmacist has reviewed which release types may stand in for each other;
- every inhalation product, because the device matters as much as the medicine.

Every other caution (narrow therapeutic index, biologics, controlled drugs,
antimicrobials) comes only from curated flags, each with a source. That list
starts empty and is filled only after professional review (SPEC §3).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from dawacheck.domain.forms import ReleaseType, Route
from dawacheck.domain.formulation import Formulation, normalise_name


class CautionKind(StrEnum):
    NARROW_THERAPEUTIC_INDEX = "nti"
    BIOLOGIC = "biologic"
    DEVICE = "device"
    CONTROLLED = "controlled"
    ANTIMICROBIAL = "antimicrobial"
    MODIFIED_RELEASE = "modified_release"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class CautionFlag:
    """A curated caution for one ingredient, or for one exact formulation key."""

    kind: CautionKind
    source: str
    ingredient: str | None = None
    formulation_key: str | None = None

    def __post_init__(self) -> None:
        if (self.ingredient is None) == (self.formulation_key is None):
            raise ValueError("a caution applies to an ingredient or a formulation, not both")
        if not self.source.strip():
            raise ValueError("every caution needs a source")
        if self.ingredient is not None:
            object.__setattr__(self, "ingredient", normalise_name(self.ingredient))

    def applies_to(self, formulation: Formulation) -> bool:
        if self.ingredient is not None:
            return self.ingredient in formulation.ingredients
        return self.formulation_key == formulation.key


def resolve_cautions(
    formulation: Formulation, flags: Iterable[CautionFlag]
) -> frozenset[CautionKind]:
    kinds = {flag.kind for flag in flags if flag.applies_to(formulation)}
    if formulation.release != ReleaseType.IR:
        kinds.add(CautionKind.MODIFIED_RELEASE)
    if formulation.route == Route.INHALED:
        kinds.add(CautionKind.DEVICE)
    return frozenset(kinds)


def suppress_cheaper_prompt(cautions: frozenset[CautionKind]) -> bool:
    """With any caution, prices are still shown, but no "switch to save" prompt."""
    return bool(cautions)
