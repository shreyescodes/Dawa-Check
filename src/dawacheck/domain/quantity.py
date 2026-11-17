"""Strengths of medicines: reading, writing and comparing them.

A strength is an amount of an active ingredient, optionally "per" an amount of
the product: `500 mg` (per tablet), `30 mg/5 ml` (per 5 ml of syrup), `2%`.

Two strengths are the same when they are equal **per unit** after converting
within one kind of measure: 500 mg = 0.5 g and 30 mg/5 ml = 6 mg/ml. Different
kinds of measure are never converted into each other: mass, International
Units, other "units", millimoles and each kind of percentage stay apart.

A strength may also be "per" a counted unit: `50 mg/vial`, `200 mcg/dose`,
`1.25 mg/actuation`. These are kept as written. "Per dose" is not assumed to
mean the same as "per actuation" (for an inhaler the metered and the delivered
dose can differ), and neither is assumed to equal a plain `200 mcg`.

Indian number formats are read exactly: `15,00,000 IU` and `6 lac units`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from enum import StrEnum
from fractions import Fraction

from dawacheck.domain.numbers import format_decimal
from dawacheck.domain.results import NotRecognised, Parsed


class Dimension(StrEnum):
    MASS = "mass"
    VOLUME = "volume"
    IU = "iu"
    UNITS = "units"
    MMOL = "mmol"
    MEQ = "meq"
    PERCENT = "percent"
    PERCENT_WW = "percent_ww"
    PERCENT_WV = "percent_wv"
    PERCENT_VV = "percent_vv"
    PER_VIAL = "per_vial"
    PER_DOSE = "per_dose"
    PER_ACTUATION = "per_actuation"


class Unit(StrEnum):
    MCG = "mcg"
    MG = "mg"
    G = "g"
    IU = "IU"
    UNITS = "units"
    MMOL = "mmol"
    MEQ = "mEq"
    ML = "ml"
    L = "l"
    PERCENT = "%"
    PERCENT_WW = "% w/w"
    PERCENT_WV = "% w/v"
    PERCENT_VV = "% v/v"
    VIAL = "vial"
    DOSE = "dose"
    ACTUATION = "actuation"

    @property
    def dimension(self) -> Dimension:
        return _DIMENSION_AND_FACTOR[self][0]

    @property
    def factor(self) -> Fraction:
        """How many base units (mg for mass, ml for volume) one of this unit is."""
        return _DIMENSION_AND_FACTOR[self][1]

    @property
    def is_percentage(self) -> bool:
        return self.dimension in _PERCENTAGES

    @property
    def is_per_count(self) -> bool:
        """A counted unit that can only follow the slash, as in 50 mg/vial."""
        return self.dimension in _PER_COUNT


_DIMENSION_AND_FACTOR: dict[Unit, tuple[Dimension, Fraction]] = {
    Unit.MCG: (Dimension.MASS, Fraction(1, 1000)),
    Unit.MG: (Dimension.MASS, Fraction(1)),
    Unit.G: (Dimension.MASS, Fraction(1000)),
    Unit.IU: (Dimension.IU, Fraction(1)),
    Unit.UNITS: (Dimension.UNITS, Fraction(1)),
    Unit.MMOL: (Dimension.MMOL, Fraction(1)),
    Unit.MEQ: (Dimension.MEQ, Fraction(1)),
    Unit.ML: (Dimension.VOLUME, Fraction(1)),
    Unit.L: (Dimension.VOLUME, Fraction(1000)),
    Unit.PERCENT: (Dimension.PERCENT, Fraction(1)),
    Unit.PERCENT_WW: (Dimension.PERCENT_WW, Fraction(1)),
    Unit.PERCENT_WV: (Dimension.PERCENT_WV, Fraction(1)),
    Unit.PERCENT_VV: (Dimension.PERCENT_VV, Fraction(1)),
    Unit.VIAL: (Dimension.PER_VIAL, Fraction(1)),
    Unit.DOSE: (Dimension.PER_DOSE, Fraction(1)),
    Unit.ACTUATION: (Dimension.PER_ACTUATION, Fraction(1)),
}

_PERCENTAGES = frozenset(
    {Dimension.PERCENT, Dimension.PERCENT_WW, Dimension.PERCENT_WV, Dimension.PERCENT_VV}
)
_PER_COUNT = frozenset({Dimension.PER_VIAL, Dimension.PER_DOSE, Dimension.PER_ACTUATION})

# The symbol each dimension is reported in by `strength_key`.
_BASE_SYMBOL: dict[Dimension, str] = {
    Dimension.MASS: "mg",
    Dimension.VOLUME: "ml",
    Dimension.IU: "IU",
    Dimension.UNITS: "units",
    Dimension.MMOL: "mmol",
    Dimension.MEQ: "mEq",
    Dimension.PERCENT: "%",
    Dimension.PERCENT_WW: "%w/w",
    Dimension.PERCENT_WV: "%w/v",
    Dimension.PERCENT_VV: "%v/v",
    Dimension.PER_VIAL: "vial",
    Dimension.PER_DOSE: "dose",
    Dimension.PER_ACTUATION: "actuation",
}

# Every spelling accepted for a unit, lower-cased with spaces removed.
_ALIASES: dict[str, Unit] = {
    "mcg": Unit.MCG,
    "µg": Unit.MCG,
    "μg": Unit.MCG,
    "ug": Unit.MCG,
    "mg": Unit.MG,
    "g": Unit.G,
    "gm": Unit.G,
    "iu": Unit.IU,
    "i.u.": Unit.IU,
    "unit": Unit.UNITS,
    "units": Unit.UNITS,
    "mmol": Unit.MMOL,
    "meq": Unit.MEQ,
    "ml": Unit.ML,
    "l": Unit.L,
    "%": Unit.PERCENT,
    "%w/w": Unit.PERCENT_WW,
    "%w/v": Unit.PERCENT_WV,
    "%v/v": Unit.PERCENT_VV,
    "vial": Unit.VIAL,
    "vials": Unit.VIAL,
    "dose": Unit.DOSE,
    "doses": Unit.DOSE,
    "actuation": Unit.ACTUATION,
    "actuations": Unit.ACTUATION,
}
_LAKH = Decimal(100_000)

# Plain digits, Western grouping (1,500,000) or Indian grouping (15,00,000).
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3}|\d+)(?:\.\d+)?|\.\d+"
# Longer spellings first, so "% w/w" is not read as "%" followed by a ratio.
_UNIT = r"%\s*w/w|%\s*w/v|%\s*v/v|%|mcg|µg|μg|ug|mg|gm|g|i\.u\.|iu|units?|mmol|meq|ml|l"
_PER_UNIT = rf"{_UNIT}|vials?|doses?|actuations?"
_STRENGTH = re.compile(
    rf"^\s*(?P<amount>{_NUMBER})\s*(?P<lakh>lakhs?|lacs?)?\s*(?P<unit>{_UNIT})"
    rf"(?:\s*/\s*(?P<per_amount>{_NUMBER})?\s*(?P<per_unit>{_PER_UNIT}))?\s*$",
    re.IGNORECASE,
)
# Ingredient labels such as "(A)" or "(B)" in combination strengths.
_LABEL = re.compile(r"\(\s*[A-Za-z]\s*\)")


@dataclass(frozen=True, slots=True)
class Strength:
    amount: Decimal
    unit: Unit
    per_amount: Decimal | None = None
    per_unit: Unit | None = None

    def __post_init__(self) -> None:
        for value in (self.amount, self.per_amount):
            if value is not None and not value.is_finite():
                raise ValueError("a strength must be a finite number")
            if value is not None and value <= 0:
                raise ValueError("a strength and its per amount must be positive")
        if self.unit.is_per_count:
            raise ValueError("vial, dose and actuation can only come after the slash")
        if (self.per_amount is None) != (self.per_unit is None):
            raise ValueError("give both a per amount and a per unit, or neither")
        if self.per_unit is not None and (self.unit.is_percentage or self.per_unit.is_percentage):
            raise ValueError("a percentage is already a ratio and cannot have a per amount")

    def normalised(self) -> tuple[Dimension, Dimension | None, Fraction]:
        """The amount per one base unit of the "per" measure, in exact arithmetic."""
        value = Fraction(self.amount) * self.unit.factor
        if self.per_amount is None or self.per_unit is None:
            return self.unit.dimension, None, value
        per = Fraction(self.per_amount) * self.per_unit.factor
        return self.unit.dimension, self.per_unit.dimension, value / per

    def same_as(self, other: Strength) -> bool:
        return self.normalised() == other.normalised()


def parse_strength(text: str) -> Parsed[Strength]:
    """Read one strength such as `500 mg`, `30 mg/5 ml` or `1% w/w`. Nothing else."""
    match = _STRENGTH.fullmatch(text)
    if match is None:
        return NotRecognised(text, "not a strength: expected a number and a unit, like 500 mg")
    per_unit = match["per_unit"]
    try:
        return Strength(
            amount=_number(match["amount"]) * (_LAKH if match["lakh"] else 1),
            unit=_unit(match["unit"]),
            per_amount=_number(match["per_amount"] or "1") if per_unit else None,
            per_unit=_unit(per_unit) if per_unit else None,
        )
    except (ValueError, InvalidOperation) as error:
        return NotRecognised(text, str(error))


def parse_strengths(text: str) -> Parsed[tuple[Strength, ...]]:
    """Read a single or combination strength, such as `200 mg (A) + 28.5 mg (B)/5 ml`.

    In a combination, a "per" amount written only after the last part applies to
    every part, which is how NPPA writes them.
    """
    parts = [part.strip() for part in _LABEL.sub(" ", text).split("+")]
    parsed: list[Strength] = []
    for position, part in enumerate(parts, start=1):
        result = parse_strength(part)
        if isinstance(result, NotRecognised):
            return NotRecognised(text, f"part {position} of the strength is not readable")
        parsed.append(result)
    last = parsed[-1]
    if (
        len(parsed) > 1
        and last.per_unit is not None
        and all(p.per_unit is None for p in parsed[:-1])
    ):
        parsed = [
            Strength(p.amount, p.unit, last.per_amount, last.per_unit) for p in parsed[:-1]
        ] + [last]
    return tuple(parsed)


def format_strength(strength: Strength) -> str:
    """Write a strength so that `parse_strength` reads back exactly the same value."""
    text = f"{format_decimal(strength.amount)}{strength.unit.value}"
    if strength.per_amount is not None and strength.per_unit is not None:
        text += f"/{format_decimal(strength.per_amount)}{strength.per_unit.value}"
    return text


def strength_key(strength: Strength) -> str:
    """A canonical text for the strength per unit: equal keys exactly when `same_as` holds."""
    dimension, per_dimension, value = strength.normalised()
    key = f"{_format_fraction(value)}{_BASE_SYMBOL[dimension]}"
    if per_dimension is not None:
        key += f"/{_BASE_SYMBOL[per_dimension]}"
    return key


def _number(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def _unit(text: str) -> Unit:
    return _ALIASES[re.sub(r"\s+", "", text).lower()]


def _format_fraction(value: Fraction) -> str:
    denominator = value.denominator
    for prime in (2, 5):
        while denominator % prime == 0:
            denominator //= prime
    if denominator != 1:
        return f"{value.numerator}/{value.denominator}"
    with localcontext() as context:
        context.prec = 60  # a terminating fraction converts exactly at this precision
        return format_decimal(Decimal(value.numerator) / Decimal(value.denominator))
