"""Rule R1 (SPEC §2): may the product say an MRP appears to exceed the NPPA ceiling?

The answer is "yes" only when every condition holds. Each "no" carries the
reason, so the methodology page and the tests can show why nothing was said.

1. The formulation is scheduled, and this ceiling is for exactly this formulation.
2. It is not an injection or inhalation product, and has no separately notified
   or pack-specific price (DPCO 2013 para 11(3) allows such approvals).
3. The MRP's unit matches the ceiling's unit (tablet with tablet, ml with ml).
4. The MRP's date is known, the ceiling was in force on it, and the ceiling was
   notified at least 60 days before it. DPCO 2013 paras 13(1) and 16(4) allow
   45 days for stock already in the market; 60 adds a margin.
5. The MRP is less than 12 months old.
6. MRP per unit > ceiling x (1 + GST on that date) x 1.01. Equal is not above.

A price the patient typed gets its own result, so the interface can use softer
wording and ask them to re-check the pack before saying anything more.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from enum import StrEnum

from dawacheck.domain.forms import Route
from dawacheck.domain.formulation import Formulation
from dawacheck.domain.gst import GstTable
from dawacheck.domain.pack import PackUnit

QUIET_DAYS_AFTER_NOTIFICATION = 60
TOLERANCE = Decimal("0.01")
EXCLUDED_ROUTES = frozenset({Route.PARENTERAL, Route.INHALED})
_EXACT = Context(prec=50, rounding=ROUND_HALF_UP)


class MrpSource(StrEnum):
    OFFICIAL = "official"  # published in an official price list
    USER_ENTERED = "user_entered"  # typed by the patient from their own pack


@dataclass(frozen=True, slots=True)
class CeilingPrice:
    formulation_key: str
    unit_price_ex_gst: Decimal
    unit: PackUnit
    notified_on: date
    valid_from: date
    valid_to: date | None  # inclusive; None means still in force
    notification_ref: str


@dataclass(frozen=True, slots=True)
class MrpObservation:
    unit_price: Decimal
    unit: PackUnit
    on: date | None
    source: MrpSource


class CeilingStatus(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    WITHIN = "within"
    ABOVE = "above"
    ABOVE_USER_ENTERED = "above_user_entered"


class CeilingReason(StrEnum):
    NOT_SCHEDULED = "not_scheduled"
    ROUTE_EXCLUDED = "route_excluded"
    SEPARATELY_PRICED = "separately_priced"
    NO_CEILING = "no_ceiling"
    FORMULATION_MISMATCH = "formulation_mismatch"
    UNIT_MISMATCH = "unit_mismatch"
    MRP_DATE_UNKNOWN = "mrp_date_unknown"
    MRP_DATE_IN_FUTURE = "mrp_date_in_future"
    CEILING_NOT_IN_FORCE = "ceiling_not_in_force"
    TRANSITION_PERIOD = "transition_period"
    MRP_TOO_OLD = "mrp_too_old"
    COMPARED = "compared"


@dataclass(frozen=True, slots=True)
class CeilingCheck:
    status: CeilingStatus
    reason: CeilingReason
    allowed_unit_price: Decimal | None = None  # ceiling x (1 + GST) x (1 + tolerance)
    gst_rate: Decimal | None = None


def check_ceiling(
    *,
    formulation: Formulation,
    scheduled: bool,
    separately_priced: bool,
    ceiling: CeilingPrice | None,
    mrp: MrpObservation,
    gst: GstTable,
    today: date,
) -> CeilingCheck:
    reason = _not_applicable_reason(formulation, scheduled, separately_priced, ceiling, mrp, today)
    if reason is not None or ceiling is None or mrp.on is None:
        return CeilingCheck(CeilingStatus.NOT_APPLICABLE, reason or CeilingReason.NO_CEILING)
    rate = gst.rate_on(mrp.on)
    with localcontext(_EXACT):
        allowed = ceiling.unit_price_ex_gst * (1 + rate) * (1 + TOLERANCE)
    if mrp.unit_price <= allowed:
        status = CeilingStatus.WITHIN
    elif mrp.source is MrpSource.USER_ENTERED:
        status = CeilingStatus.ABOVE_USER_ENTERED
    else:
        status = CeilingStatus.ABOVE
    return CeilingCheck(status, CeilingReason.COMPARED, allowed, rate)


def _not_applicable_reason(
    formulation: Formulation,
    scheduled: bool,
    separately_priced: bool,
    ceiling: CeilingPrice | None,
    mrp: MrpObservation,
    today: date,
) -> CeilingReason | None:
    if not scheduled:
        return CeilingReason.NOT_SCHEDULED
    if formulation.route in EXCLUDED_ROUTES:
        return CeilingReason.ROUTE_EXCLUDED
    if separately_priced:
        return CeilingReason.SEPARATELY_PRICED
    if ceiling is None:
        return CeilingReason.NO_CEILING
    if ceiling.formulation_key != formulation.key:
        return CeilingReason.FORMULATION_MISMATCH
    if mrp.unit != ceiling.unit:
        return CeilingReason.UNIT_MISMATCH
    if mrp.on is None:
        return CeilingReason.MRP_DATE_UNKNOWN
    if mrp.on > today:
        return CeilingReason.MRP_DATE_IN_FUTURE
    if mrp.on < ceiling.valid_from or (ceiling.valid_to is not None and mrp.on > ceiling.valid_to):
        return CeilingReason.CEILING_NOT_IN_FORCE
    if (mrp.on - ceiling.notified_on).days < QUIET_DAYS_AFTER_NOTIFICATION:
        return CeilingReason.TRANSITION_PERIOD
    if today >= _one_year_after(mrp.on):
        return CeilingReason.MRP_TOO_OLD
    return None


def _one_year_after(day: date) -> date:
    try:
        return day.replace(year=day.year + 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year + 1, day=28)
