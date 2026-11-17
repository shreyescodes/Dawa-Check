"""Rule R1, condition by condition, at every boundary."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dawacheck.domain.ceiling import (
    CeilingCheck,
    CeilingPrice,
    CeilingReason,
    CeilingStatus,
    MrpObservation,
    MrpSource,
    check_ceiling,
)
from dawacheck.domain.forms import DosageForm, Route
from dawacheck.domain.formulation import Component, Formulation
from dawacheck.domain.gst import GstRate, GstTable
from dawacheck.domain.pack import PackUnit
from dawacheck.domain.quantity import Strength, Unit

D = Decimal
GST = GstTable(
    [
        GstRate(D("0.12"), date(2017, 7, 1), date(2025, 9, 21), "test"),
        GstRate(D("0.05"), date(2025, 9, 22), None, "test"),
    ]
)
ABACAVIR = Formulation(
    (Component("abacavir", Strength(D("300"), Unit.MG)),), DosageForm.TABLET, Route.ORAL
)
NOTIFIED = date(2026, 3, 25)
CEILING = CeilingPrice(
    formulation_key=ABACAVIR.key,
    unit_price_ex_gst=D("49.76"),
    unit=PackUnit.TABLET,
    notified_on=NOTIFIED,
    valid_from=date(2026, 4, 1),
    valid_to=None,
    notification_ref="S.O. 1575(E)",
)
# 49.76 x 1.05 x 1.01 = 52.77048
LIMIT = D("52.77048")
MRP_DAY = date(2026, 6, 1)


def mrp(
    price: str, *, on: date | None = MRP_DAY, source: MrpSource = MrpSource.OFFICIAL
) -> MrpObservation:
    return MrpObservation(D(price), PackUnit.TABLET, on, source)


def check(
    observation: MrpObservation,
    *,
    formulation: Formulation = ABACAVIR,
    scheduled: bool = True,
    separately_priced: bool = False,
    ceiling: CeilingPrice | None = CEILING,
    today: date = date(2026, 6, 1),
) -> CeilingCheck:
    return check_ceiling(
        formulation=formulation,
        scheduled=scheduled,
        separately_priced=separately_priced,
        ceiling=ceiling,
        mrp=observation,
        gst=GST,
        today=today,
    )


def test_the_allowed_price_is_ceiling_plus_gst_plus_one_percent() -> None:
    result = check(mrp("50.00"))
    assert result == CeilingCheck(CeilingStatus.WITHIN, CeilingReason.COMPARED, LIMIT, D("0.05"))


def test_exactly_at_the_limit_is_not_above() -> None:
    assert check(mrp(str(LIMIT))).status == CeilingStatus.WITHIN


def test_just_above_the_limit_is_above() -> None:
    assert check(mrp("52.7705")).status == CeilingStatus.ABOVE


def test_a_typed_price_gets_the_softer_result() -> None:
    assert (
        check(mrp("60", source=MrpSource.USER_ENTERED)).status == CeilingStatus.ABOVE_USER_ENTERED
    )


def test_day_59_after_notification_is_a_transition_and_day_60_is_not() -> None:
    day_59 = NOTIFIED + timedelta(days=59)
    day_60 = NOTIFIED + timedelta(days=60)
    assert check(mrp("60", on=day_59), today=day_59).reason == CeilingReason.TRANSITION_PERIOD
    assert check(mrp("60", on=day_60), today=day_60).status == CeilingStatus.ABOVE


def test_gst_follows_the_mrp_date() -> None:
    old = replace(CEILING, notified_on=date(2025, 1, 1), valid_from=date(2025, 1, 1))
    before = check(mrp("60", on=date(2025, 9, 21)), ceiling=old, today=date(2025, 10, 1))
    after = check(mrp("60", on=date(2025, 9, 22)), ceiling=old, today=date(2025, 10, 1))
    assert before.gst_rate == D("0.12")
    assert after.gst_rate == D("0.05")
    # 49.76 x 1.12 x 1.01 = 56.288512, so the same 55.00 is within on the old rate only.
    assert check(mrp("55", on=date(2025, 9, 21)), ceiling=old, today=date(2025, 10, 1)).status == (
        CeilingStatus.WITHIN
    )
    assert check(mrp("55", on=date(2025, 9, 22)), ceiling=old, today=date(2025, 10, 1)).status == (
        CeilingStatus.ABOVE
    )


def test_an_mrp_a_year_old_is_too_old() -> None:
    on = date(2026, 6, 1)
    assert check(mrp("60", on=on), today=date(2027, 5, 31)).status == CeilingStatus.ABOVE
    assert check(mrp("60", on=on), today=date(2027, 6, 1)).reason == CeilingReason.MRP_TOO_OLD


def test_a_leap_day_mrp_ages_by_the_calendar() -> None:
    leap = replace(CEILING, notified_on=date(2027, 1, 1), valid_from=date(2027, 1, 1))
    on = date(2028, 2, 29)
    assert (
        check(mrp("60", on=on), ceiling=leap, today=date(2029, 2, 27)).status == CeilingStatus.ABOVE
    )
    assert check(mrp("60", on=on), ceiling=leap, today=date(2029, 2, 28)).reason == (
        CeilingReason.MRP_TOO_OLD
    )


NOT_APPLICABLE_CASES: list[tuple[Callable[[], CeilingCheck], CeilingReason]] = [
    (lambda: check(mrp("60"), scheduled=False), CeilingReason.NOT_SCHEDULED),
    (
        lambda: check(
            mrp("60"),
            formulation=replace(ABACAVIR, form=DosageForm.INJECTION, route=Route.PARENTERAL),
        ),
        CeilingReason.ROUTE_EXCLUDED,
    ),
    (
        lambda: check(
            mrp("60"), formulation=replace(ABACAVIR, form=DosageForm.INHALER, route=Route.INHALED)
        ),
        CeilingReason.ROUTE_EXCLUDED,
    ),
    (lambda: check(mrp("60"), separately_priced=True), CeilingReason.SEPARATELY_PRICED),
    (lambda: check(mrp("60"), ceiling=None), CeilingReason.NO_CEILING),
    (
        lambda: check(
            mrp("60"), ceiling=replace(CEILING, formulation_key="abacavir|600mg|tablet|ir|oral")
        ),
        CeilingReason.FORMULATION_MISMATCH,
    ),
    (
        lambda: check(MrpObservation(D("60"), PackUnit.ML, MRP_DAY, MrpSource.OFFICIAL)),
        CeilingReason.UNIT_MISMATCH,
    ),
    (lambda: check(mrp("60", on=None)), CeilingReason.MRP_DATE_UNKNOWN),
    (lambda: check(mrp("60", on=date(2026, 6, 2))), CeilingReason.MRP_DATE_IN_FUTURE),
    (lambda: check(mrp("60", on=date(2026, 3, 31))), CeilingReason.CEILING_NOT_IN_FORCE),
    (
        lambda: check(mrp("60"), ceiling=replace(CEILING, valid_to=date(2026, 5, 31))),
        CeilingReason.CEILING_NOT_IN_FORCE,
    ),
]


@pytest.mark.parametrize(
    ("run", "reason"), NOT_APPLICABLE_CASES, ids=[str(r) for _, r in NOT_APPLICABLE_CASES]
)
def test_each_condition_alone_prevents_a_flag(
    run: Callable[[], CeilingCheck], reason: CeilingReason
) -> None:
    result = run()
    assert result.status == CeilingStatus.NOT_APPLICABLE
    assert result.reason == reason
    assert result.allowed_unit_price is None


@given(st.decimals(min_value=D("0.01"), max_value=D("1000"), places=4))
def test_a_flag_means_the_price_really_exceeds_the_limit(price: Decimal) -> None:
    result = check(MrpObservation(price, PackUnit.TABLET, MRP_DAY, MrpSource.OFFICIAL))
    assert (result.status == CeilingStatus.ABOVE) == (price > LIMIT)
