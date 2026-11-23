"""Tests for curation-CSV validation loaders."""

from __future__ import annotations

import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from dawacheck.ingest.curation import CurationError, load_curation

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def curation_copy(tmp_path: Path) -> Path:
    dest = tmp_path / "curation"
    shutil.copytree(REPO / "data/curation", dest)
    return dest


def test_committed_curation_files_load_cleanly() -> None:
    bundle = load_curation(REPO / "data/curation")

    assert len(bundle.gst_rates) == 2
    assert bundle.salt_equivalences == ()
    assert len(bundle.ceiling_notes) == 4
    assert len(bundle.ratio_rules) == 6
    enox = next(r for r in bundle.ratio_rules if r.note == "h")
    assert enox.price_multiplier == Decimal("10")
    assert enox.formulation.key == "enoxaparin|100mg/ml|injection|ir|parenteral"


def test_missing_file_or_wrong_columns_fails(curation_copy: Path) -> None:
    (curation_copy / "gst_rates.csv").unlink()
    with pytest.raises(CurationError, match="not found"):
        load_curation(curation_copy)


def test_overlapping_gst_rates_fail(curation_copy: Path) -> None:
    (curation_copy / "gst_rates.csv").write_text(
        "rate,valid_from,valid_to,source,notes\n"
        "0.12,2017-07-01,2025-10-01,Notification A,\n"
        "0.05,2025-09-22,,Notification B,\n",
        encoding="utf-8",
    )
    with pytest.raises(CurationError, match="overlap"):
        load_curation(curation_copy)


def test_gst_rate_out_of_range_or_missing_source_fails(curation_copy: Path) -> None:
    (curation_copy / "gst_rates.csv").write_text(
        "rate,valid_from,valid_to,source,notes\n1.20,2017-07-01,,Notification A,\n",
        encoding="utf-8",
    )
    with pytest.raises(CurationError, match="fraction between 0 and 1"):
        load_curation(curation_copy)

    (curation_copy / "gst_rates.csv").write_text(
        "rate,valid_from,valid_to,source,notes\n0.05,2025-09-22,,,\n",
        encoding="utf-8",
    )
    with pytest.raises(CurationError, match="source"):
        load_curation(curation_copy)


def test_salt_equivalence_requires_reviewer_distinct_salts_and_no_duplicates(
    curation_copy: Path,
) -> None:
    salt_file = curation_copy / "salt_form_equivalence.csv"

    salt_file.write_text(
        "ingredient,salt_form_a,salt_form_b,source,reviewed_by\n"
        "amlodipine,besylate,mesylate,CDSCO ref,\n",
        encoding="utf-8",
    )
    with pytest.raises(CurationError, match="reviewed_by"):
        load_curation(curation_copy)

    salt_file.write_text(
        "ingredient,salt_form_a,salt_form_b,source,reviewed_by\n"
        "amlodipine,besylate,besylate,CDSCO ref,Dr. A\n",
        encoding="utf-8",
    )
    with pytest.raises(CurationError, match="match"):
        load_curation(curation_copy)

    salt_file.write_text(
        "ingredient,salt_form_a,salt_form_b,source,reviewed_by\n"
        "amlodipine,besylate,mesylate,CDSCO ref,Dr. A\n"
        "amlodipine,mesylate,besylate,CDSCO ref,Dr. A\n",
        encoding="utf-8",
    )
    with pytest.raises(CurationError, match="duplicate"):
        load_curation(curation_copy)

    salt_file.write_text(
        "ingredient,salt_form_a,salt_form_b,source,reviewed_by\n"
        "Amlodipine,Besylate,Mesylate,CDSCO ref,Dr. A\n",
        encoding="utf-8",
    )
    bundle = load_curation(curation_copy)
    assert len(bundle.salt_equivalences) == 1
    assert bundle.salt_equivalences[0].ingredient == "amlodipine"


def test_ceiling_notes_reject_unknown_kind_and_duplicates(curation_copy: Path) -> None:
    notes_file = curation_copy / "ceiling_notes.csv"
    notes_file.write_text(
        "note,kind,ingredient,detail,source\nx,invented_kind,metformin,some detail,S.O. 1\n",
        encoding="utf-8",
    )
    with pytest.raises(CurationError, match="unknown note kind"):
        load_curation(curation_copy)


@pytest.mark.parametrize(
    ("row", "match"),
    [
        ("z,S.O. 1575(E),287,Enoxaparin,Injection,100 mg/ml,ml,10,ref", "ceiling_notes"),
        ("h,S.O. 1575(E),0,Enoxaparin,Injection,100 mg/ml,ml,10,ref", "positive"),
        ("h,S.O. 1575(E),287,Enoxaparin,MysteryForm,100 mg/ml,ml,10,ref", "dosage_form"),
        ("h,S.O. 1575(E),287,Enoxaparin,Injection,notastrength,ml,10,ref", "strength"),
        ("h,S.O. 1575(E),287,Enoxaparin,Injection,100 mg/ml,barrel,10,ref", "unknown unit"),
        ("h,S.O. 1575(E),287,Enoxaparin,Injection,100 mg/ml,ml,0,ref", "price_multiplier"),
        ("h,S.O. 1575(E),287,Enoxaparin,Injection,100 mg/ml,ml,10,", "source"),
    ],
)
def test_ratio_rules_reject_invalid_rows(curation_copy: Path, row: str, match: str) -> None:
    header = (
        "note,source_notification_ref,source_serial,ingredient,"
        "dosage_form,strength,unit,price_multiplier,source\n"
    )
    (curation_copy / "ceiling_ratio_rules.csv").write_text(header + row + "\n", encoding="utf-8")
    with pytest.raises(CurationError, match=match):
        load_curation(curation_copy)
