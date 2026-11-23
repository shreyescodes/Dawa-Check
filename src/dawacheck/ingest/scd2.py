"""Slowly Changing Dimension Type 2 (SCD2) interval transitions for ceiling prices.

Pure date and Decimal logic, with no database access, so Hypothesis can verify
that ceiling intervals never overlap, leave no gaps, and stay idempotent when
re-applied.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal


class Scd2Error(ValueError):
    """A ceiling-price history update violates SCD2 invariants."""


class Scd2OrderError(Scd2Error):
    """Attempted to apply a notification older than the currently active ceiling."""


class Scd2ConflictError(Scd2Error):
    """Two different ceiling prices share the same effective start date."""


@dataclass(frozen=True, slots=True)
class Scd2Record:
    valid_from: date
    valid_to: date | None
    unit_price_ex_gst: Decimal
    notification_ref: str
    notified_on: date
    derived_from_note: str | None = None

    def __post_init__(self) -> None:
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise Scd2Error("valid_to cannot precede valid_from")
        if not self.unit_price_ex_gst.is_finite() or self.unit_price_ex_gst <= 0:
            raise Scd2Error("unit_price_ex_gst must be a positive finite Decimal")


@dataclass(frozen=True, slots=True)
class Scd2Update:
    valid_from: date
    unit_price_ex_gst: Decimal
    notification_ref: str
    notified_on: date
    derived_from_note: str | None = None

    def __post_init__(self) -> None:
        if not self.unit_price_ex_gst.is_finite() or self.unit_price_ex_gst <= 0:
            raise Scd2Error("unit_price_ex_gst must be a positive finite Decimal")


@dataclass(frozen=True, slots=True)
class Scd2Action:
    """What the database promoter must do for one (formulation, unit)."""

    close_previous_valid_to: date | None = None
    insert_new: Scd2Record | None = None

    @property
    def is_noop(self) -> bool:
        return self.close_previous_valid_to is None and self.insert_new is None


def plan_scd2_transition(current: Scd2Record | None, update: Scd2Update) -> Scd2Action:
    """Decide how to transition the currently active SCD2 row to `update`."""
    new_record = Scd2Record(
        valid_from=update.valid_from,
        valid_to=None,
        unit_price_ex_gst=update.unit_price_ex_gst,
        notification_ref=update.notification_ref,
        notified_on=update.notified_on,
        derived_from_note=update.derived_from_note,
    )
    if current is None:
        return Scd2Action(close_previous_valid_to=None, insert_new=new_record)
    if current.valid_to is not None:
        raise Scd2Error("current row must be open (valid_to is None)")
    if update.valid_from < current.valid_from:
        raise Scd2OrderError(
            f"cannot apply {update.notification_ref} (effective {update.valid_from}) "
            f"before active {current.notification_ref} (effective {current.valid_from})"
        )
    if update.valid_from == current.valid_from:
        if (
            update.unit_price_ex_gst == current.unit_price_ex_gst
            and update.notification_ref == current.notification_ref
            and update.notified_on == current.notified_on
            and update.derived_from_note == current.derived_from_note
        ):
            return Scd2Action()
        raise Scd2ConflictError(
            f"conflicting ceiling on {update.valid_from}: "
            f"{current.notification_ref}={current.unit_price_ex_gst} vs "
            f"{update.notification_ref}={update.unit_price_ex_gst}"
        )
    if (
        update.unit_price_ex_gst == current.unit_price_ex_gst
        and update.notification_ref == current.notification_ref
    ):
        return Scd2Action()
    return Scd2Action(
        close_previous_valid_to=update.valid_from - timedelta(days=1),
        insert_new=new_record,
    )


def apply_scd2_update(
    history: tuple[Scd2Record, ...], update: Scd2Update
) -> tuple[Scd2Record, ...]:
    """Pure state transition on an in-memory history, used in property tests."""
    if not history:
        action = plan_scd2_transition(None, update)
        return (action.insert_new,) if action.insert_new is not None else ()
    closed, current = history[:-1], history[-1]
    action = plan_scd2_transition(current, update)
    if action.is_noop:
        return history
    updated_current = (
        Scd2Record(
            valid_from=current.valid_from,
            valid_to=action.close_previous_valid_to,
            unit_price_ex_gst=current.unit_price_ex_gst,
            notification_ref=current.notification_ref,
            notified_on=current.notified_on,
            derived_from_note=current.derived_from_note,
        )
        if action.close_previous_valid_to is not None
        else current
    )
    if action.insert_new is None:
        return (*closed, updated_current)
    return (*closed, updated_current, action.insert_new)
