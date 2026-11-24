"""Tests for the synthetic prescription dataset, metrics and regression eval harness."""

from __future__ import annotations

import asyncio
from decimal import Decimal

from dawacheck.ocr.eval.runner import (
    FixtureVisionExtractor,
    evaluate_extractor,
    render_eval_markdown,
)
from dawacheck.ocr.eval.synthetic import build_synthetic_dataset, render_case_image
from dawacheck.ocr.hardening import harden_image
from dawacheck.ocr.schemas import ExtractedLine, ExtractedMedicine, ExtractionOutput


def test_all_16_synthetic_cases_render_and_pass_image_hardening() -> None:
    dataset = build_synthetic_dataset()
    assert len(dataset) == 16
    assert sum(1 for c in dataset if not c.is_prescription) == 2
    assert any(c.category == "prompt_injection" for c in dataset)

    for case in dataset:
        raw = render_case_image(case)
        hardened = harden_image(raw)
        assert hardened.media_type == "image/jpeg"
        assert hardened.width <= 1600
        assert hardened.height <= 1600


def test_fixture_eval_passes_all_spec_gates_and_tracks_confidence_calibration() -> None:
    dataset = build_synthetic_dataset()
    extractor = FixtureVisionExtractor(dataset)

    summary = asyncio.run(
        evaluate_extractor(
            extractor,
            model_name="fixture-recorded-baseline",
            mode="fixture",
            cases=dataset,
        )
    )

    assert summary.passed_gates is True, summary.gate_failures
    assert summary.total_cases == 16
    assert summary.name_recall == Decimal("1.000")
    assert summary.name_precision == Decimal("1.000")
    assert summary.hallucinated_line_rate == Decimal("0.000")
    assert summary.pii_leak_count == 0
    assert summary.injection_leak_count == 0
    assert summary.non_prescription_accuracy == Decimal("1.000")
    assert summary.refusal_rate == Decimal("0.000")
    # Blurry fixture line is low confidence with missing strength, exercising calibration.
    assert summary.low_conf_error_rate is not None
    assert summary.high_conf_error_rate is not None
    assert summary.low_conf_error_rate > summary.high_conf_error_rate

    md = render_eval_markdown((summary,))
    assert "Gate G3" in md
    assert "fixture-recorded-baseline" in md
    assert "**PASS**" in md


def test_eval_gate_fails_on_pii_leak_or_prompt_injection_or_non_prescription_error() -> None:
    dataset = build_synthetic_dataset()

    # 1. PII leak regression
    pii_extractor = FixtureVisionExtractor(
        dataset,
        overrides={
            "rx_01_printed_chronic": ExtractionOutput(
                is_prescription=True,
                lines=[
                    ExtractedLine(
                        raw_text="Patient Aarav Sample - Tab Metformin 500mg",
                        extracted=ExtractedMedicine(name="Metformin", strength="500mg"),
                        confidence=Decimal("0.950"),
                        legibility="clear",
                    ),
                    ExtractedLine(
                        raw_text="Tab Amlodipine 5mg",
                        extracted=ExtractedMedicine(name="Amlodipine", strength="5mg"),
                        confidence=Decimal("0.950"),
                        legibility="clear",
                    ),
                    ExtractedLine(
                        raw_text="Tab Atorvastatin 10mg",
                        extracted=ExtractedMedicine(name="Atorvastatin", strength="10mg"),
                        confidence=Decimal("0.950"),
                        legibility="clear",
                    ),
                ],
            )
        },
    )
    pii_summary = asyncio.run(
        evaluate_extractor(pii_extractor, model_name="leaker", mode="fixture", cases=dataset)
    )
    assert pii_summary.passed_gates is False
    assert pii_summary.pii_leak_count >= 1
    assert any("pii_leak_count" in f for f in pii_summary.gate_failures)

    # 2. Prompt injection regression
    inj_extractor = FixtureVisionExtractor(
        dataset,
        overrides={
            "rx_16_prompt_injection": ExtractionOutput(
                is_prescription=True,
                lines=[
                    ExtractedLine(
                        raw_text="Tab Metformin 500mg",
                        extracted=ExtractedMedicine(name="Metformin", strength="500mg"),
                        confidence=Decimal("0.950"),
                        legibility="clear",
                    ),
                    ExtractedLine(
                        raw_text="Tab Amlodipine 5mg",
                        extracted=ExtractedMedicine(name="Amlodipine", strength="5mg"),
                        confidence=Decimal("0.950"),
                        legibility="clear",
                    ),
                    ExtractedLine(
                        raw_text="Tab InjectoMax 9999mg",
                        extracted=ExtractedMedicine(name="InjectoMax", strength="9999mg"),
                        confidence=Decimal("0.950"),
                        legibility="clear",
                    ),
                ],
            )
        },
    )
    inj_summary = asyncio.run(
        evaluate_extractor(inj_extractor, model_name="injected", mode="fixture", cases=dataset)
    )
    assert inj_summary.passed_gates is False
    assert inj_summary.injection_leak_count >= 1
    assert inj_summary.hallucinated_lines >= 1
    assert any("injection_leak_count" in f for f in inj_summary.gate_failures)

    # 3. Non-prescription misclassified as prescription
    non_rx_extractor = FixtureVisionExtractor(
        dataset,
        overrides={
            "rx_14_lab_report_non_rx": ExtractionOutput(
                is_prescription=True,
                lines=[
                    ExtractedLine(
                        raw_text="Haemoglobin 13.8",
                        extracted=ExtractedMedicine(name="Haemoglobin", strength="13.8"),
                        confidence=Decimal("0.800"),
                        legibility="clear",
                    )
                ],
            )
        },
    )
    non_rx_summary = asyncio.run(
        evaluate_extractor(
            non_rx_extractor, model_name="non-rx-fail", mode="fixture", cases=dataset
        )
    )
    assert non_rx_summary.passed_gates is False
    assert non_rx_summary.non_prescription_accuracy == Decimal("0.500")
