"""Extract table rows from NPPA Gazette ceiling-price PDFs using PDF grid geometry.

NPPA publishes annual WPI ceiling-price orders as bilingual text PDFs whose
English table has seven columns separated by drawn vertical borders:
`(1) Sl. No.`, `(2) Medicines`, `(3) Dosage form and strength`, `(4) Unit`,
`(5) Ceiling price (in Rs.)`, `(6a) Existing S.O. No.`, `(6b) Date`.

Reading the PDF's own column and row rectangles avoids guessing where a
medicine name ends and its dosage form begins. Any drift from that contract
(missing header, wrong column count, missing Notes terminator, non-contiguous
serial numbers, or malformed prices/dates) fails loudly with
`SchemaContractError` before anything touches gold tables.
"""

from __future__ import annotations

import io
import itertools
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
from pypdf.errors import PdfReadError

_EXPECTED_COLUMNS = 7
_EXPECTED_VLINES = _EXPECTED_COLUMNS + 1
_EXISTING_SO = re.compile(r"^\d+\(E\)$")
_EXISTING_DATE = re.compile(r"^\d{2}-\d{2}-\d{4}$")
_REQUIRED_HEADER_MARKERS = ("(1)", "(2)", "(3)", "(4)", "(5)", "(6a)", "(6b)")


class SchemaContractError(ValueError):
    """The PDF no longer matches the NPPA Gazette table layout contract."""


class RawNppaRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    serial: int = Field(gt=0)
    medicine: str = Field(min_length=1)
    dosage_form_and_strength: str
    unit: str = Field(min_length=1)
    ceiling_price: Decimal = Field(gt=0)
    existing_so_no: str = Field(min_length=1)
    existing_so_date: str = Field(min_length=1)
    page_number: int = Field(gt=0)

    @property
    def raw_text(self) -> str:
        parts = [
            str(self.serial),
            self.medicine,
            self.dosage_form_and_strength,
            self.unit,
            str(self.ceiling_price),
            self.existing_so_no,
            self.existing_so_date,
        ]
        return " ".join(part for part in parts if part)

    @property
    def raw_fields(self) -> dict[str, str]:
        return {
            "serial": str(self.serial),
            "medicine": self.medicine,
            "dosage_form_and_strength": self.dosage_form_and_strength,
            "unit": self.unit,
            "ceiling_price": str(self.ceiling_price),
            "existing_so_no": self.existing_so_no,
            "existing_so_date": self.existing_so_date,
            "page_number": str(self.page_number),
        }


def extract_nppa_pdf(
    pdf_bytes: bytes, *, expected_so_ref: str | None = None
) -> tuple[RawNppaRow, ...]:
    """Read and schema-validate every row of the English table in an NPPA PDF."""
    if not pdf_bytes:
        raise SchemaContractError("PDF payload is empty")
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        pages = list(reader.pages)
    except (PdfReadError, ValueError, KeyError, IndexError, TypeError) as error:
        raise SchemaContractError(f"cannot read PDF: {error}") from error
    if not pages:
        raise SchemaContractError("PDF contains zero pages")

    started = False
    compact_expected_so = "".join(expected_so_ref.split()) if expected_so_ref is not None else None
    saw_expected_so = compact_expected_so is None
    saw_notes = False
    raw_rows: list[RawNppaRow] = []

    for page_index, page in enumerate(pages, start=1):
        spans = _extract_spans(page)
        joined = " ".join(text.strip() for _, _, text in spans if text.strip())
        if compact_expected_so is not None and compact_expected_so in "".join(joined.split()):
            saw_expected_so = True

        if not started:
            if not all(marker in joined for marker in _REQUIRED_HEADER_MARKERS):
                continue
            if "Medicines" not in joined or "Unit" not in joined:
                continue
            started = True
            header_y = min(y for _, y, text in spans if "(6b)" in text)
        else:
            header_y = 9999.0

        notes_ys = [
            y for _, y, text in spans if "Notes:" in text or text.strip().startswith("Notes")
        ]
        stop_y = max(notes_ys) if notes_ys else -9999.0
        if notes_ys:
            saw_notes = True

        page_rows = _extract_page_rows(
            page, spans, header_y=header_y, stop_y=stop_y, page_no=page_index
        )
        raw_rows.extend(page_rows)
        if saw_notes:
            break

    if not started:
        raise SchemaContractError("English ceiling-price table header (1)..(6b) not found")
    if not saw_expected_so:
        raise SchemaContractError(f"expected notification reference {expected_so_ref!r} not found")
    if not saw_notes:
        raise SchemaContractError("table terminator 'Notes:' not found; PDF may be truncated")
    if not raw_rows:
        raise SchemaContractError("English ceiling-price table contained zero rows")

    expected_serials = list(range(1, len(raw_rows) + 1))
    actual_serials = [row.serial for row in raw_rows]
    if actual_serials != expected_serials:
        raise SchemaContractError(
            f"serial numbers are not contiguous 1..{len(raw_rows)} "
            f"(first mismatch at index {_first_mismatch(expected_serials, actual_serials)})"
        )
    return tuple(raw_rows)


def _extract_spans(page: Any) -> list[tuple[float, float, str]]:
    spans: list[tuple[float, float, str]] = []

    def visitor(text: str, _cm: Any, tm: Any, _font_dict: Any, _font_size: float) -> None:
        if text:
            spans.append((round(float(tm[4]), 2), round(float(tm[5]), 2), text))

    page.extract_text(visitor_text=visitor)
    return spans


def _extract_page_rows(
    page: Any,
    spans: list[tuple[float, float, str]],
    *,
    header_y: float,
    stop_y: float,
    page_no: int,
) -> list[RawNppaRow]:
    contents = page.get_contents()
    if contents is None:
        return []
    rects = [
        (float(operands[0]), float(operands[1]), float(operands[2]), float(operands[3]))
        for operands, operator in contents.operations
        if operator == b"re" and len(operands) == 4
    ]
    vrects = [
        (x, min(y, y + h), max(y, y + h))
        for x, y, w, h in rects
        if abs(w) < 3.0
        and abs(h) > 5.0
        and min(y, y + h) < header_y + 10.0
        and max(y, y + h) > stop_y - 10.0
    ]
    if not vrects:
        return []

    cols = _merge_coords(sorted({round(x, 1) for x, _, _ in vrects}), tolerance=5.0)
    if len(cols) != _EXPECTED_VLINES:
        raise SchemaContractError(
            f"page {page_no}: expected {_EXPECTED_VLINES} column grid lines "
            f"({_EXPECTED_COLUMNS} columns), found {len(cols)} at {cols}"
        )

    v_top = max(y_top for _, _, y_top in vrects if y_top <= header_y + 5.0)
    v_bot = min(y_bot for _, y_bot, _ in vrects if y_bot >= stop_y - 5.0)

    h_by_y: dict[float, float] = defaultdict(float)
    for _x, y, w, h in rects:
        if abs(h) < 3.0 and abs(w) > 10.0 and v_bot - 2.0 <= y <= min(header_y, v_top) + 2.0:
            h_by_y[round(y, 1)] += abs(w)

    table_width = cols[-1] - cols[0]
    raw_hys = [y for y, width in h_by_y.items() if width >= table_width * 0.6]
    raw_hys.extend([round(v_top, 1), round(v_bot, 1)])
    hys = _merge_coords(sorted(raw_hys, reverse=True), tolerance=3.0, descending=True)

    rows: list[RawNppaRow] = []
    for y_top, y_bot in itertools.pairwise(hys):
        if y_top > header_y:
            continue
        cells = _collect_cells(spans, cols, y_top=y_top, y_bot=y_bot)
        if not any(cells):
            continue
        if cells[0] == "(1)" or "Sl." in cells[0]:
            continue
        rows.append(_parse_raw_row(cells, page_no=page_no))
    return rows


def _merge_coords(
    values: list[float], *, tolerance: float, descending: bool = False
) -> list[float]:
    merged: list[float] = []
    for value in values:
        if not merged:
            merged.append(value)
            continue
        gap = (merged[-1] - value) if descending else (value - merged[-1])
        if gap > tolerance:
            merged.append(value)
    return merged


def _collect_cells(
    spans: list[tuple[float, float, str]],
    cols: list[float],
    *,
    y_top: float,
    y_bot: float,
) -> tuple[str, ...]:
    buckets: list[list[tuple[float, float, str]]] = [[] for _ in range(_EXPECTED_COLUMNS)]
    for x, y, text in spans:
        if not (y_bot - 1.0 <= y <= y_top + 1.0 and cols[0] - 2.0 <= x <= cols[-1] + 2.0):
            continue
        for idx in range(_EXPECTED_COLUMNS):
            if cols[idx] - 2.0 <= x < cols[idx + 1] - 1.0:
                buckets[idx].append((round(-y, 1), x, text))
                break

    rendered: list[str] = []
    for bucket in buckets:
        bucket.sort()
        lines: list[str] = []
        current_y: float | None = None
        parts: list[str] = []
        for neg_y, _x, text in bucket:
            if current_y is None or abs(neg_y - current_y) > 2.5:
                if parts:
                    lines.append("".join(parts).strip())
                current_y = neg_y
                parts = [text]
            else:
                parts.append(text)
        if parts:
            lines.append("".join(parts).strip())
        rendered.append(" ".join(" ".join(line.split()) for line in lines if line))
    return tuple(rendered)


def _parse_raw_row(cells: tuple[str, ...], *, page_no: int) -> RawNppaRow:
    serial_s, medicine, form_strength, unit, price_s, prev_so, prev_date = cells
    if not serial_s.isdigit():
        raise SchemaContractError(
            f"page {page_no}: non-integer serial {serial_s!r} in row {cells!r}"
        )
    try:
        price = Decimal(price_s)
    except InvalidOperation as error:
        raise SchemaContractError(
            f"page {page_no} serial {serial_s}: invalid ceiling price {price_s!r}"
        ) from error
    if not price.is_finite() or price <= 0:
        raise SchemaContractError(
            f"page {page_no} serial {serial_s}: non-positive ceiling price {price_s!r}"
        )
    if not _EXISTING_SO.fullmatch(prev_so):
        raise SchemaContractError(
            f"page {page_no} serial {serial_s}: unexpected existing S.O. {prev_so!r}"
        )
    if not _EXISTING_DATE.fullmatch(prev_date):
        raise SchemaContractError(
            f"page {page_no} serial {serial_s}: unexpected existing S.O. date {prev_date!r}"
        )
    if not medicine or not unit:
        raise SchemaContractError(
            f"page {page_no} serial {serial_s}: missing medicine or unit in {cells!r}"
        )
    return RawNppaRow(
        serial=int(serial_s),
        medicine=medicine,
        dosage_form_and_strength=form_strength,
        unit=unit,
        ceiling_price=price,
        existing_so_no=prev_so,
        existing_so_date=prev_date,
        page_number=page_no,
    )


def _first_mismatch(expected: list[int], actual: list[int]) -> int:
    for idx, (exp, act) in enumerate(zip(expected, actual, strict=False)):
        if exp != act:
            return idx + 1
    return min(len(expected), len(actual)) + 1
