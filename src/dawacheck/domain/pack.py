"""Pack sizes: how much of a product one pack holds.

A pack is described by a count ("10 tablets", "1 vial"), a measured amount
("100 ml", "15 g") or both ("1 vial of 2 ml"). Unit prices are only computed in
a unit the pack actually states: a 2 ml vial has a price per vial and per ml,
never per tablet.

Kits and co-packs are excluded: their contents cannot be priced per unit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from dawacheck.domain.forms import DosageForm
from dawacheck.domain.numbers import format_decimal
from dawacheck.domain.results import NotRecognised, Parsed


class PackUnit(StrEnum):
    TABLET = "tablet"
    CAPSULE = "capsule"
    VIAL = "vial"
    AMPOULE = "ampoule"
    SACHET = "sachet"
    SUPPOSITORY = "suppository"
    PESSARY = "pessary"
    LOZENGE = "lozenge"
    PASTILLE = "pastille"
    GUM = "gum"
    TUBE = "tube"
    BOTTLE = "bottle"
    DOSE = "dose"
    ML = "ml"
    G = "g"


MEASURED = frozenset({PackUnit.ML, PackUnit.G})
COUNTABLE = frozenset(PackUnit) - MEASURED
# Countable units that can hold a measured amount.
CONTAINERS = frozenset(
    {PackUnit.VIAL, PackUnit.AMPOULE, PackUnit.SACHET, PackUnit.TUBE, PackUnit.BOTTLE}
)

_WORDS: dict[str, PackUnit] = {
    **dict.fromkeys(["tablet", "tablets", "tab", "tabs"], PackUnit.TABLET),
    # "capusle" is NPPA's own spelling in S.O. 1575(E); listed explicitly, not inferred.
    **dict.fromkeys(["capsule", "capsules", "cap", "caps", "capusle"], PackUnit.CAPSULE),
    **dict.fromkeys(["vial", "vials"], PackUnit.VIAL),
    **dict.fromkeys(["ampoule", "ampoules", "ampule", "ampules"], PackUnit.AMPOULE),
    **dict.fromkeys(["sachet", "sachets"], PackUnit.SACHET),
    **dict.fromkeys(["suppository", "suppositories"], PackUnit.SUPPOSITORY),
    **dict.fromkeys(["pessary", "pessaries"], PackUnit.PESSARY),
    **dict.fromkeys(["lozenge", "lozenges"], PackUnit.LOZENGE),
    **dict.fromkeys(["pastille", "pastilles"], PackUnit.PASTILLE),
    **dict.fromkeys(["gum", "gums"], PackUnit.GUM),
    **dict.fromkeys(["tube", "tubes"], PackUnit.TUBE),
    **dict.fromkeys(["bottle", "bottles"], PackUnit.BOTTLE),
    **dict.fromkeys(["dose", "doses", "metered dose", "metered doses"], PackUnit.DOSE),
    "ml": PackUnit.ML,
    **dict.fromkeys(["g", "gm", "gram", "grams"], PackUnit.G),
}

# What a strip or blister holds, when the product's dosage form says so.
_STRIP_CONTENTS: dict[DosageForm, PackUnit] = {
    DosageForm.TABLET: PackUnit.TABLET,
    DosageForm.DISPERSIBLE_TABLET: PackUnit.TABLET,
    DosageForm.CHEWABLE_TABLET: PackUnit.TABLET,
    DosageForm.ORALLY_DISINTEGRATING_TABLET: PackUnit.TABLET,
    DosageForm.SUBLINGUAL_TABLET: PackUnit.TABLET,
    DosageForm.EFFERVESCENT_TABLET: PackUnit.TABLET,
    DosageForm.VAGINAL_TABLET: PackUnit.TABLET,
    DosageForm.CAPSULE: PackUnit.CAPSULE,
    DosageForm.LOZENGE: PackUnit.LOZENGE,
    DosageForm.SUPPOSITORY: PackUnit.SUPPOSITORY,
    DosageForm.PESSARY: PackUnit.PESSARY,
}

_NUM = r"\d+(?:\.\d+)?"
_WORD = r"[a-z]+(?: [a-z]+)?"
_MEASURE_WORD = r"ml|g|gm|grams?"
_KIT = re.compile(r"\b(?:kit|combi|co-?pack|combipack)\b|\+")
_COUNT = re.compile(rf"(?P<n>\d+)\s*(?P<unit>{_WORD})")
_MEASURE = re.compile(
    rf"(?P<amount>{_NUM})\s*(?P<unit>{_MEASURE_WORD})(?:\s+(?P<container>[a-z]+))?"
)
_CONTAINERS_OF = re.compile(
    rf"(?P<n>\d+)\s+(?P<container>[a-z]+)\s+of\s+(?P<amount>{_NUM})\s*(?P<unit>{_MEASURE_WORD})"
)
# Accepts "x", "*" or the multiplication sign, as in "3 × 10 tablets".
_CONTAINER_HOLDING = re.compile(
    rf"(?P<n>\d+)\s+(?P<container>[a-z]+)\s*\(\s*(?P<amount>{_NUM})\s*(?P<unit>{_MEASURE_WORD})\s*\)"
)
_MULTIPLIED = re.compile(rf"(?P<a>\d+)\s*[x×*]\s*(?P<b>\d+)(?:\s*(?P<unit>{_WORD}))?")
_STRIPS_OF = re.compile(
    rf"(?P<a>\d+)\s+(?:strips?|blisters?)\s+of\s+(?P<b>\d+)(?:\s+(?P<unit>{_WORD}))?"
)
_STRIP_OF = re.compile(rf"(?:strip|blister|pack)\s+of\s+(?P<b>\d+)(?:\s+(?P<unit>{_WORD}))?")


@dataclass(frozen=True, slots=True)
class Pack:
    count: Decimal | None = None
    count_unit: PackUnit | None = None
    measure: Decimal | None = None  # total ml or g in the pack
    measure_unit: PackUnit | None = None

    def __post_init__(self) -> None:
        if (self.count is None) != (self.count_unit is None):
            raise ValueError("give both a count and what is counted, or neither")
        if (self.measure is None) != (self.measure_unit is None):
            raise ValueError("give both a measured amount and its unit, or neither")
        if self.count is None and self.measure is None:
            raise ValueError("a pack must hold something; nothing was given")
        if self.count is not None:
            if not (
                self.count.is_finite()
                and self.count > 0
                and self.count == self.count.to_integral_value()
            ):
                raise ValueError("a count must be a positive whole number")
            if self.count_unit not in COUNTABLE:
                raise ValueError(f"{self.count_unit} cannot be counted")
        if self.measure is not None:
            if self.measure_unit not in MEASURED:
                raise ValueError("a measured amount must be in ml or g")
            if not (self.measure.is_finite() and self.measure > 0):
                raise ValueError("a measured amount must be positive")
        if (
            self.count is not None
            and self.measure is not None
            and self.count_unit not in CONTAINERS
        ):
            raise ValueError(
                "only a container (vial, ampoule, sachet, tube, bottle) holds a measure"
            )

    def quantity(self, unit: PackUnit) -> Decimal | None:
        """How many of `unit` the pack holds, or None if the pack does not state it."""
        if unit == self.count_unit:
            return self.count
        if unit == self.measure_unit:
            return self.measure
        return None


def parse_pack(text: str, form: DosageForm | None = None) -> Parsed[Pack]:
    """Read a pack description. `form` lets "strip of 15" say what the strip holds."""
    normal = " ".join(text.lower().split())
    if _KIT.search(normal):
        return NotRecognised(text, "kits and co-packs are excluded")
    try:
        pack = _read(normal, form)
    except ValueError as error:
        return NotRecognised(text, str(error))
    return pack if pack is not None else NotRecognised(text, "not a recognised pack description")


def format_pack(pack: Pack) -> str:
    """Write a pack so that `parse_pack` reads back exactly the same value."""
    if pack.count is not None and pack.count_unit is not None:
        counted = f"{format_decimal(pack.count)} {pack.count_unit.value}"
        if pack.measure is None or pack.measure_unit is None:
            return counted
        each = format_decimal(pack.measure / pack.count)
        return f"{counted} of {each} {pack.measure_unit.value}"
    if pack.measure is None or pack.measure_unit is None:  # excluded by Pack's own checks
        raise AssertionError("a pack with no count must have a measure")
    return f"{format_decimal(pack.measure)} {pack.measure_unit.value}"


def _read(text: str, form: DosageForm | None) -> Pack | None:
    if match := _CONTAINERS_OF.fullmatch(text):
        container = _container(match["container"])
        count = Decimal(match["n"])
        return Pack(count, container, count * Decimal(match["amount"]), _WORDS[match["unit"]])
    if match := _CONTAINER_HOLDING.fullmatch(text):  # "1 vial (0.5 ml)"
        container = _container(match["container"])
        count = Decimal(match["n"])
        return Pack(count, container, count * Decimal(match["amount"]), _WORDS[match["unit"]])
    if match := _MEASURE.fullmatch(text):
        unit = _WORDS[match["unit"]]
        if match["container"] is None:
            return Pack(measure=Decimal(match["amount"]), measure_unit=unit)
        return Pack(Decimal(1), _container(match["container"]), Decimal(match["amount"]), unit)
    if match := _COUNT.fullmatch(text):
        unit = _word(match["unit"])
        if unit in MEASURED:
            return Pack(measure=Decimal(match["n"]), measure_unit=unit)
        return Pack(count=Decimal(match["n"]), count_unit=unit)
    for pattern in (_MULTIPLIED, _STRIPS_OF):
        if match := pattern.fullmatch(text):
            unit = _counted(match["unit"], form)
            return Pack(count=Decimal(match["a"]) * Decimal(match["b"]), count_unit=unit)
    if match := _STRIP_OF.fullmatch(text):
        return Pack(count=Decimal(match["b"]), count_unit=_counted(match["unit"], form))
    return None


def _word(word: str) -> PackUnit:
    if word not in _WORDS:
        raise ValueError(f"unknown pack unit: {word}")
    return _WORDS[word]


def _container(word: str) -> PackUnit:
    unit = _word(word)
    if unit not in CONTAINERS:
        raise ValueError(f"{word} is not a container")
    return unit


def _counted(word: str | None, form: DosageForm | None) -> PackUnit:
    if word is not None:
        return _word(word)
    if form is not None and form in _STRIP_CONTENTS:
        return _STRIP_CONTENTS[form]
    raise ValueError("the pack does not say what it holds")
