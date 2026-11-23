"""The methodology page and the code state the same rules, and every cited test exists."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from dawacheck.domain.rules import RULES

REPO = Path(__file__).resolve().parents[3]
METHODOLOGY = REPO / "docs" / "methodology.md"
_ROW = re.compile(r"^\| (?P<id>[A-Z]+-\d+) \| (?P<statement>.+?) \| (?P<tests>.+) \|$")
_TEST = re.compile(r"`(?P<file>tests/[^`]+?\.py)::(?P<name>\w+)`")


def documented() -> dict[str, tuple[str, list[tuple[str, str]]]]:
    rows: dict[str, tuple[str, list[tuple[str, str]]]] = {}
    for line in METHODOLOGY.read_text(encoding="utf-8").splitlines():
        if match := _ROW.match(line):
            assert match["id"] not in rows, f"{match['id']} is listed twice"
            tests = [(t["file"], t["name"]) for t in _TEST.finditer(match["tests"])]
            rows[match["id"]] = (match["statement"], tests)
    return rows


def test_every_rule_in_the_code_is_documented_word_for_word() -> None:
    rows = documented()
    assert [rule.id for rule in RULES] == list(rows), "rules missing, extra or out of order"
    for rule in RULES:
        assert rows[rule.id][0] == rule.statement, rule.id


def test_every_rule_cites_at_least_one_test_and_each_test_exists() -> None:
    for rule_id, (_, tests) in documented().items():
        assert tests, f"{rule_id} cites no test"
        for file, name in tests:
            source = REPO / file
            assert source.is_file(), f"{rule_id}: {file} does not exist"
            functions = {
                node.name
                for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
                if isinstance(node, ast.FunctionDef)
            }
            assert name in functions, f"{rule_id}: {file}::{name} does not exist"


def test_rule_ids_are_unique() -> None:
    ids = [rule.id for rule in RULES]
    assert len(ids) == len(set(ids))
