"""Unit tests for the NPPA PDF extractor (schema contract) and silver parser on real PDFs."""

from __future__ import annotations

import io
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from dawacheck.ingest.curation import load_curation
from dawacheck.ingest.gates import evaluate_gates
from dawacheck.ingest.manifest import load_nppa_manifest
from dawacheck.ingest.nppa.extract import SchemaContractError, extract_nppa_pdf
from dawacheck.ingest.nppa.silver import build_silver_batch

REPO = Path(__file__).resolve().parents[3]
PDF_1575 = REPO / "data/fixtures/nppa/so-1575e-2026-03-25-ceiling-prices-nlem2022.pdf"


@pytest.mark.parametrize(
    ("series", "expected_rows"),
    [
        ("nlem2022", 767),
        ("nlem2015", 138),
        ("nlem2011", 6),
    ],
)
def test_real_nppa_fixtures_extract_parse_and_pass_every_gate(
    series: str, expected_rows: int
) -> None:
    manifest = {e.series: e for e in load_nppa_manifest(REPO / "data/sources/nppa.csv")}
    entry = manifest[series]
    assert entry.fixture_path is not None
    curation = load_curation(REPO / "data/curation")

    raw_rows = extract_nppa_pdf(
        (REPO / entry.fixture_path).read_bytes(),
        expected_so_ref=entry.notification_ref,
    )
    assert len(raw_rows) == expected_rows
    assert [r.serial for r in raw_rows] == list(range(1, expected_rows + 1))

    batch = build_silver_batch(raw_rows, entry, curation.ratio_rules)
    assert batch.rows_in == expected_rows
    assert len(batch.direct_ceilings) + len(batch.queued) == expected_rows

    report = evaluate_gates(batch, expected_rows=entry.expected_rows)
    assert report.passed, report.failures


def test_so_1575e_mdi_dpi_ratio_rules_and_pack_specific() -> None:
    manifest = {e.series: e for e in load_nppa_manifest(REPO / "data/sources/nppa.csv")}
    entry = manifest["nlem2022"]
    curation = load_curation(REPO / "data/curation")

    raw_rows = extract_nppa_pdf(PDF_1575.read_bytes(), expected_so_ref="S.O. 1575(E)")
    batch = build_silver_batch(raw_rows, entry, curation.ratio_rules)

    by_key = {(c.formulation.key, c.unit.value): c for c in batch.all_ceilings}
    mdi = by_key[("budesonide|0.2mg/dose|metered_dose_inhaler|ir|inhaled", "dose")]
    dpi = by_key[("budesonide|0.2mg/dose|dry_powder_inhaler|ir|inhaled", "dose")]
    assert mdi.unit_price_ex_gst == Decimal("2.0800")
    assert dpi.unit_price_ex_gst == Decimal("3.4100")

    # Derived ratio rules (notes h, i, j)
    assert len(batch.derived_ceilings) == 6
    enox = by_key[("enoxaparin|100mg/ml|injection|ir|parenteral", "ml")]
    assert enox.unit_price_ex_gst == Decimal("1146.8000")
    assert enox.derived_from_note == "h"

    pacli = by_key[("paclitaxel|6mg/ml|injection|ir|parenteral", "ml")]
    assert pacli.unit_price_ex_gst == Decimal("220.6100")
    assert pacli.derived_from_note == "i"

    bude_2ml = by_key[("budesonide|0.25mg/ml|inhalation_solution|ir|inhaled", "ml")]
    assert bude_2ml.unit_price_ex_gst == Decimal("12.1900")
    assert bude_2ml.derived_from_note == "j"

    # Pack-specific row (serial 243: Dexamethasone Injection 4mg/mL (Pack of 10ML))
    queued_by_ref = {q.row_ref: q for q in batch.queued}
    assert "pack-specific" in queued_by_ref["serial:243"].reason
    assert (
        queued_by_ref["serial:243"].separately_priced_formulation_key
        == "dexamethasone|4mg/ml|injection|ir|parenteral"
    )
    # Salbutamol MDI/DPI is honestly queued rather than merged.
    assert "more than one dosage form" in queued_by_ref["serial:668"].reason


def test_schema_contract_fails_on_corrupted_truncated_or_mismatched_pdfs() -> None:
    with pytest.raises(SchemaContractError, match="empty"):
        extract_nppa_pdf(b"")

    with pytest.raises(SchemaContractError, match="cannot read PDF"):
        extract_nppa_pdf(b"not a pdf at all")

    # Wrong S.O. number expected
    with pytest.raises(SchemaContractError, match="expected notification reference"):
        extract_nppa_pdf(PDF_1575.read_bytes(), expected_so_ref="S.O. 9999(E)")

    # Truncated PDF: copy only pages 30..34 (starts the English table, cuts off before Notes:)
    reader = PdfReader(PDF_1575)
    truncated = PdfWriter()
    for page in reader.pages[29:34]:
        truncated.add_page(page)
    buf = io.BytesIO()
    truncated.write(buf)
    with pytest.raises(SchemaContractError, match="Notes:"):
        extract_nppa_pdf(buf.getvalue(), expected_so_ref="S.O. 1575(E)")

    # Missing table header (only Hindi pages 0..4)
    hindi_only = PdfWriter()
    for page in reader.pages[:5]:
        hindi_only.add_page(page)
    buf2 = io.BytesIO()
    hindi_only.write(buf2)
    with pytest.raises(SchemaContractError, match="table header"):
        extract_nppa_pdf(buf2.getvalue())

    # Gap in serial numbers (skip page 32 so serial numbers jump!)
    gapped = PdfWriter()
    for idx, page in enumerate(reader.pages):
        if idx == 31:  # drop the second page of the English table
            continue
        gapped.add_page(page)
    buf3 = io.BytesIO()
    gapped.write(buf3)
    with pytest.raises(SchemaContractError, match="contiguous"):
        extract_nppa_pdf(buf3.getvalue(), expected_so_ref="S.O. 1575(E)")
