"""Unit and Hypothesis property tests for SCD2 ceiling-price transitions."""

from __future__ import annotations

import itertools
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dawacheck.ingest.scd2 import (
    Scd2ConflictError,
    Scd2Error,
    Scd2OrderError,
    Scd2Record,
    Scd2Update,
    apply_scd2_update,
    plan_scd2_transition,
)


def test_first_insert_creates_open_record() -> None:
    update = Scd2Update(date(2026, 4, 1), Decimal("1.5000"), "S.O. 1575(E)", date(2026, 3, 25))
    action = plan_scd2_transition(None, update)

    assert action.close_previous_valid_to is None
    assert action.insert_new == Scd2Record(
        date(2026, 4, 1), None, Decimal("1.5000"), "S.O. 1575(E)", date(2026, 3, 25)
    )


def test_newer_effective_date_closes_previous_the_day_before() -> None:
    current = Scd2Record(
        date(2026, 4, 1), None, Decimal("1.5000"), "S.O. 1575(E)", date(2026, 3, 25)
    )
    update = Scd2Update(date(2026, 9, 3), Decimal("1.4200"), "S.O. 4001(E)", date(2026, 9, 1))

    action = plan_scd2_transition(current, update)

    assert action.close_previous_valid_to == date(2026, 9, 2)
    assert action.insert_new is not None
    assert action.insert_new.valid_from == date(2026, 9, 3)
    assert action.insert_new.valid_to is None


def test_reapplying_identical_update_is_noop() -> None:
    current = Scd2Record(
        date(2026, 4, 1), None, Decimal("1.5000"), "S.O. 1575(E)", date(2026, 3, 25)
    )
    same = Scd2Update(date(2026, 4, 1), Decimal("1.5000"), "S.O. 1575(E)", date(2026, 3, 25))

    assert plan_scd2_transition(current, same).is_noop


def test_out_of_order_and_conflicting_updates_raise() -> None:
    current = Scd2Record(
        date(2026, 4, 1), None, Decimal("1.5000"), "S.O. 1575(E)", date(2026, 3, 25)
    )
    older = Scd2Update(date(2026, 1, 1), Decimal("1.4000"), "S.O. 100(E)", date(2025, 12, 20))
    with pytest.raises(Scd2OrderError):
        plan_scd2_transition(current, older)

    conflict = Scd2Update(date(2026, 4, 1), Decimal("1.6000"), "S.O. 9999(E)", date(2026, 3, 28))
    with pytest.raises(Scd2ConflictError):
        plan_scd2_transition(current, conflict)

    closed = Scd2Record(
        date(2026, 4, 1), date(2026, 8, 31), Decimal("1.5000"), "S.O. 1575(E)", date(2026, 3, 25)
    )
    with pytest.raises(Scd2Error, match="open"):
        plan_scd2_transition(closed, older)


_PRICES = st.decimals(min_value=Decimal("0.01"), max_value=Decimal("50000"), places=4)
_DATES = st.dates(min_value=date(2020, 1, 1), max_value=date(2030, 12, 31))


@given(
    st.lists(
        st.tuples(_DATES, _PRICES),
        min_size=1,
        max_size=12,
        unique_by=lambda pair: pair[0],
    )
)
def test_scd2_history_has_no_gaps_no_overlaps_and_is_idempotent(
    points: list[tuple[date, Decimal]],
) -> None:
    ordered = sorted(points, key=lambda pair: pair[0])
    history: tuple[Scd2Record, ...] = ()
    last_update: Scd2Update | None = None
    for idx, (effective, price) in enumerate(ordered, start=1):
        update = Scd2Update(
            valid_from=effective,
            unit_price_ex_gst=price,
            notification_ref=f"S.O. {1000 + idx}(E)",
            notified_on=effective - timedelta(days=5),
        )
        history = apply_scd2_update(history, update)
        last_update = update

    # Exactly one open interval, at the end.
    assert history[-1].valid_to is None
    assert all(rec.valid_to is not None for rec in history[:-1])

    # Every adjacent pair meets cleanly with zero overlap and zero gap.
    for earlier, later in itertools.pairwise(history):
        assert earlier.valid_to is not None
        assert earlier.valid_from <= earlier.valid_to
        assert earlier.valid_to + timedelta(days=1) == later.valid_from

    # Re-applying the latest update is a strict no-op.
    assert last_update is not None
    assert apply_scd2_update(history, last_update) == history
