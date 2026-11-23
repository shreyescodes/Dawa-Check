"""Money and quantities use Decimal or exact fractions, never binary floating point.

0.1 + 0.2 != 0.3 in floating point. A price or a strength computed that way can
be off by a fraction of a paisa, enough to flip an "above ceiling" result. This
test reads the domain's source and fails on any float annotation, call or
literal. It is proven to fail on a planted example.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

DOMAIN = Path(__file__).resolve().parents[2] / "src" / "dawacheck" / "domain"


def float_uses(source: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name) and node.id == "float":
            found.append(f"line {node.lineno}: the name float")
        elif isinstance(node, ast.Constant) and isinstance(node.value, float):
            found.append(f"line {node.lineno}: the float literal {node.value!r}")
    return found


def test_the_domain_never_uses_float() -> None:
    problems = {
        path.name: uses
        for path in sorted(DOMAIN.glob("*.py"))
        if (uses := float_uses(path.read_text(encoding="utf-8")))
    }
    assert problems == {}


@pytest.mark.parametrize(
    "planted",
    [
        "price: float = 0",
        "total = float(price)",
        "tolerance = 0.01",
        "def f(x: list[float]) -> None: ...",
    ],
)
def test_the_check_catches_a_planted_float(planted: str) -> None:
    assert float_uses(planted)


def test_the_check_ignores_decimals_written_as_text() -> None:
    assert float_uses('from decimal import Decimal\ntolerance = Decimal("0.01")') == []
