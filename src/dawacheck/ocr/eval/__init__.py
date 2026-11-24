"""Prescription OCR synthetic dataset and evaluation harness."""

from __future__ import annotations

from dawacheck.ocr.eval.metrics import CaseScore, EvalGates, EvalSummary, score_case, summarize_eval
from dawacheck.ocr.eval.runner import (
    EvalBudgetExceededError,
    EvalMode,
    FixtureVisionExtractor,
    evaluate_extractor,
    render_eval_markdown,
    run_eval_suite,
)
from dawacheck.ocr.eval.synthetic import (
    EvalCase,
    ExpectedLine,
    build_synthetic_dataset,
    render_case_image,
)

__all__ = [
    "CaseScore",
    "EvalBudgetExceededError",
    "EvalCase",
    "EvalGates",
    "EvalMode",
    "EvalSummary",
    "ExpectedLine",
    "FixtureVisionExtractor",
    "build_synthetic_dataset",
    "evaluate_extractor",
    "render_case_image",
    "render_eval_markdown",
    "run_eval_suite",
    "score_case",
    "summarize_eval",
]
