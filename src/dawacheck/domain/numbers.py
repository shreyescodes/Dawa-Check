"""Writing decimal numbers so they read back exactly."""

from __future__ import annotations

from decimal import Decimal


def format_decimal(value: Decimal) -> str:
    """`Decimal("500.0")` -> "500", `Decimal("1E+3")` -> "1000", `Decimal("0.0100")` -> "0.01"."""
    return format(value.normalize(), "f")
