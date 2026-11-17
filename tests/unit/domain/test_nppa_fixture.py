"""The domain parsers against real data: all 767 rows of NPPA S.O. 1575(E).

Each row's dosage form, strength and unit is run through the parsers. Rows that
do not parse are written to `tests/golden/nppa_s01575e_unparsed.txt` with the
reason, so nothing is dropped silently and any change in coverage shows up in
review. To regenerate the file after a deliberate parser change, run:

    UPDATE_GOLDEN=1 uv run pytest tests/unit/domain/test_nppa_fixture.py

Splitting a row into name, form, strength and unit is done here, in the test,
with a simple rule (the form is the earliest known form phrase; the strength
starts at the first digit after it). The pipeline's own splitter is Phase 3.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfReader

from dawacheck.domain.forms import form_phrases, parse_dosage_form
from dawacheck.domain.pack import parse_pack
from dawacheck.domain.quantity import parse_strengths
from dawacheck.domain.results import NotRecognised

REPO = Path(__file__).resolve().parents[3]
FIXTURE = REPO / "data/fixtures/nppa/so-1575e-2026-03-25-ceiling-prices-nlem2022.pdf"
GOLDEN = REPO / "tests/golden/nppa_s01575e_unparsed.txt"
EXPECTED_ROWS = 767

_ROW_END = re.compile(r"\d+\(E\)\s+\d{2}-\d{2}-\d{4}")
_ROW = re.compile(
    r"^(?P<serial>\d{1,3})\s+(?P<body>.*?)\s+"
    r"(?P<unit>(?:1|Each)\s+[A-Za-z][A-Za-z ]*?"
    r"(?:\s+of\s+[\d.]+\s*[A-Za-z]+)?(?:\s*\([^)]*\))?)\s+"
    r"(?P<price>\d+(?:\.\d+)?)\s+\d+\(E\)\s+\d{2}-\d{2}-\d{4}$"
)
_PHRASES = sorted(form_phrases(), key=len, reverse=True)


@dataclass(frozen=True)
class Outcome:
    serial: int
    problems: tuple[str, ...]
    text: str


def english_rows() -> list[tuple[int, str, bool]]:
    """(serial, row text, serial found) for each row of the English table, in order.

    Every row ends with the existing S.O. number and date, so the table is cut
    at those endings. A long name can wrap so that part of it is extracted
    before the serial number; the serial is therefore located inside each piece
    and the text either side of it is kept.
    """
    text = "\n".join(page.extract_text() or "" for page in PdfReader(FIXTURE).pages)
    english = text[text.index("S.O. 1575(E)") :]
    table = english[english.index("(6a) (6b)") + len("(6a) (6b)") : english.index("Notes:")]
    kept = [
        line.strip()
        for line in table.splitlines()
        if line.strip()
        and "GAZETTE OF INDIA" not in line
        and not re.search(r"[\u0900-\u097F]", line)
    ]
    flat = " ".join(kept)
    rows: list[tuple[int, str, bool]] = []
    previous = 0
    for serial, ending in enumerate(_ROW_END.finditer(flat), start=1):
        piece = flat[previous : ending.end()].strip()
        previous = ending.end()
        found = re.search(rf"(?<!\S){serial}(?!\S)", piece)
        if found is None:
            rows.append((serial, piece, False))
            continue
        rest = f"{piece[: found.start()]} {piece[found.end() :]}"
        rows.append((serial, f"{serial} {' '.join(rest.split())}", True))
    return rows


def split_body(body: str) -> tuple[str, str] | None:
    """(form text, strength text) from "name form strength", or None if no form is found."""
    best: tuple[int, int] | None = None
    for phrase in _PHRASES:
        match = re.search(rf"(?<![A-Za-z]){re.escape(phrase)}(?![A-Za-z])", body, re.IGNORECASE)
        if match and (best is None or match.start() < best[0]):
            best = (match.start(), match.end())
    if best is None:
        return None
    rest = body[best[0] :]
    digit = re.search(r"\d", rest)
    if digit is None:
        return rest.strip(), ""
    return rest[: digit.start()].strip(), rest[digit.start() :].strip()


def examine(serial: int, row: str, serial_found: bool) -> Outcome:
    if not serial_found:
        return Outcome(serial, ("row: serial number not found",), row)
    match = _ROW.match(row)
    if match is None:
        return Outcome(serial, ("row: unit or price not found",), row)
    problems: list[str] = []
    parts = split_body(match["body"])
    if parts is None:
        problems.append("form: no known form phrase")
    else:
        form_text, strength_text = parts
        if isinstance(form := parse_dosage_form(form_text), NotRecognised):
            problems.append(f"form: {form.reason}: {form_text!r}")
        if not strength_text:
            problems.append("strength: none in the row")
        elif isinstance(strength := parse_strengths(strength_text), NotRecognised):
            problems.append(f"strength: {strength.reason}: {strength_text!r}")
    if isinstance(pack := parse_pack(match["unit"]), NotRecognised):
        problems.append(f"unit: {pack.reason}: {match['unit']!r}")
    Decimal(match["price"])  # a malformed price would raise here
    return Outcome(serial, tuple(problems), row)


@pytest.fixture(scope="module")
def outcomes() -> list[Outcome]:
    return [examine(*row) for row in english_rows()]


def render(outcomes: list[Outcome]) -> str:
    failed = [o for o in outcomes if o.problems]
    parsed = len(outcomes) - len(failed)
    lines = [
        "# Rows of NPPA S.O. 1575(E) (25 Mar 2026) that the domain parsers do not read.",
        "# Generated by tests/unit/domain/test_nppa_fixture.py. Do not edit by hand.",
        f"# {parsed} of {len(outcomes)} rows parsed; {len(failed)} listed below.",
        "",
    ]
    for outcome in failed:
        lines.append(f"{outcome.serial}\t{' | '.join(outcome.problems)}")
        lines.append(f"\t{outcome.text}")
    return "\n".join(lines) + "\n"


def test_every_row_is_accounted_for(outcomes: list[Outcome]) -> None:
    assert [o.serial for o in outcomes] == list(range(1, EXPECTED_ROWS + 1))


def test_unparsed_rows_match_the_committed_list(outcomes: list[Outcome]) -> None:
    rendered = render(outcomes)
    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN.write_text(rendered, encoding="utf-8")
    assert GOLDEN.read_text(encoding="utf-8") == rendered
