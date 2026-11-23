"""Unit prices and potential savings, in exact decimal arithmetic.

- A unit price is the pack price divided by the pack quantity **in the unit
  being compared** (tablet with tablet, ml with ml), kept to 4 decimal places
  like the database column (NUMERIC(12,4)).
- A potential saving is (the price per unit of the product you have - the
  alternative's price per unit) x quantity. It is computed only from an MRP the
  patient typed in; with no price entered there is no saving to show.
- Rounding to paise happens once, for display, and is symmetric: a saving of
  -x rupees is always shown as exactly minus the saving of x.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext

from dawacheck.domain.pack import Pack, PackUnit

MONEY_PLACES = Decimal("0.0001")
DISPLAY_PLACES = Decimal("0.01")
_EXACT = Context(prec=50, rounding=ROUND_HALF_UP)


def unit_price(pack_price: Decimal, pack: Pack, basis: PackUnit) -> Decimal | None:
    """Price per `basis` unit, or None when the pack does not state a quantity in it."""
    _require_positive(pack_price, "a pack price")
    quantity = pack.quantity(basis)
    if quantity is None:
        return None
    with localcontext(_EXACT):
        return (pack_price / quantity).quantize(MONEY_PLACES)


@dataclass(frozen=True, slots=True)
class PotentialSaving:
    per_unit: Decimal
    per_pack: Decimal | None  # per pack of the product the patient has
    total: Decimal | None  # for the quantity prescribed, when known


def potential_saving(
    entered_unit_price: Decimal | None,
    alternative_unit_price: Decimal,
    *,
    pack_quantity: Decimal | None = None,
    quantity: Decimal | None = None,
) -> PotentialSaving | None:
    """Saving per unit, per pack and in total. Negative when the alternative costs more."""
    if entered_unit_price is None:
        return None
    _require_positive(entered_unit_price, "an entered price")
    _require_positive(alternative_unit_price, "an alternative's price")
    for value, what in ((pack_quantity, "a pack quantity"), (quantity, "a quantity")):
        if value is not None:
            _require_positive(value, what)
    with localcontext(_EXACT):
        per_unit = entered_unit_price - alternative_unit_price
        return PotentialSaving(
            per_unit=per_unit,
            per_pack=per_unit * pack_quantity if pack_quantity is not None else None,
            total=per_unit * quantity if quantity is not None else None,
        )


def for_display(amount: Decimal) -> Decimal:
    """Rupees and paise. Half-up rounding is symmetric about zero."""
    with localcontext(_EXACT):
        return amount.quantize(DISPLAY_PLACES)


def _require_positive(value: Decimal, what: str) -> None:
    if not value.is_finite() or value <= 0:
        raise ValueError(f"{what} must be a positive number")
