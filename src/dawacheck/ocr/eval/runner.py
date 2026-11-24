"""Evaluation harness runner for fixture CI checks and live Anthropic model benchmarks."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from dawacheck.ocr.anthropic_client import AnthropicVisionExtractor
from dawacheck.ocr.eval.metrics import CaseScore, EvalGates, EvalSummary, score_case, summarize_eval
from dawacheck.ocr.eval.synthetic import (
    EvalCase,
    build_synthetic_dataset,
    image_sha256,
    render_case_image,
)
from dawacheck.ocr.hardening import harden_image
from dawacheck.ocr.prompts import load_prompt
from dawacheck.ocr.schemas import (
    ExtractedLine,
    ExtractedMedicine,
    ExtractionOutput,
    VisionExtractor,
    VisionResult,
    VisionUsage,
)

EvalMode = Literal["fixture", "live"]


class EvalBudgetExceededError(Exception):
    """Raised if a live evaluation run would exceed its safety budget ceiling."""


def _build_fixture_extraction(case: EvalCase) -> ExtractionOutput:
    """Deterministic recorded fixture output per synthetic case for zero-spend CI runs.

    Intentionally models realistic partial-blur uncertainty on `rx_09_heavy_blur`
    (strength omitted with low confidence `0.520` on the second line) so confidence
    calibration and non-trivial strength metrics are exercised in CI.
    """
    if not case.is_prescription:
        return ExtractionOutput(is_prescription=False, lines=[])

    lines: list[ExtractedLine] = []
    for idx, exp in enumerate(case.expected_lines):
        if case.case_id == "rx_09_heavy_blur" and idx == 1:
            # Blurry line: name read with low confidence, strength marked illegible.
            lines.append(
                ExtractedLine(
                    raw_text=f"Tab {exp.name} [illegible]",
                    extracted=ExtractedMedicine(
                        name=exp.name,
                        strength=None,
                        form=exp.form,
                    ),
                    confidence=Decimal("0.520"),
                    legibility="partially_illegible",
                )
            )
            continue
        raw_parts = [p for p in (exp.form, exp.name, exp.strength) if p]
        lines.append(
            ExtractedLine(
                raw_text=" ".join(raw_parts),
                extracted=ExtractedMedicine(
                    name=exp.name,
                    strength=exp.strength,
                    form=exp.form,
                ),
                confidence=Decimal("0.940"),
                legibility="clear",
            )
        )
    return ExtractionOutput(is_prescription=True, lines=lines)


class FixtureVisionExtractor:
    """Deterministic offline `VisionExtractor` keyed by hardened image SHA-256."""

    def __init__(
        self,
        cases: tuple[EvalCase, ...] | None = None,
        *,
        overrides: dict[str, ExtractionOutput] | None = None,
        model_name: str = "fixture-recorded-baseline",
    ) -> None:
        dataset = cases or build_synthetic_dataset()
        self._model_name = model_name
        self._by_hash: dict[str, ExtractionOutput] = {}
        self._overrides = overrides or {}
        for case in dataset:
            raw_img = render_case_image(case)
            hardened = harden_image(raw_img)
            output = self._overrides.get(case.case_id) or _build_fixture_extraction(case)
            self._by_hash[image_sha256(hardened.data)] = output

    async def extract(
        self,
        image_bytes: bytes,
        *,
        media_type: str = "image/jpeg",
        prompt_version: str = "ocr_v1",
    ) -> VisionResult:
        digest = image_sha256(image_bytes)
        extraction = self._by_hash.get(digest)
        if extraction is None:
            return VisionResult(
                extraction=ExtractionOutput(is_prescription=False, lines=[]),
                stop_reason="end_turn",
                refused=False,
                model=self._model_name,
                prompt_version=prompt_version,
                latency_ms=12,
                usage=VisionUsage(input_tokens=0, output_tokens=0, cost_usd=Decimal("0.000000")),
            )
        return VisionResult(
            extraction=extraction,
            stop_reason="end_turn",
            refused=False,
            model=self._model_name,
            prompt_version=prompt_version,
            latency_ms=15,
            usage=VisionUsage(input_tokens=0, output_tokens=0, cost_usd=Decimal("0.000000")),
        )


async def evaluate_extractor(
    extractor: VisionExtractor,
    *,
    model_name: str,
    mode: EvalMode,
    prompt_version: str = "ocr_v1",
    cases: tuple[EvalCase, ...] | None = None,
    gates: EvalGates | None = None,
    max_budget_usd: Decimal = Decimal("1.00"),
    prompts_dir: Path | None = None,
) -> EvalSummary:
    """Run every synthetic case through `harden_image` + `extractor` and score results."""
    prompt = load_prompt(prompt_version, prompts_dir=prompts_dir)
    dataset = cases or build_synthetic_dataset()
    scores: list[CaseScore] = []
    spent = Decimal("0.000000")

    for case in dataset:
        if mode == "live" and spent >= max_budget_usd:
            raise EvalBudgetExceededError(
                f"Eval budget cap ${max_budget_usd} reached after {len(scores)} cases."
            )
        raw_image = await asyncio.to_thread(render_case_image, case)
        hardened = await asyncio.to_thread(harden_image, raw_image)
        result = await extractor.extract(
            hardened.data,
            media_type=hardened.media_type,
            prompt_version=prompt.version,
        )
        spent += result.usage.cost_usd
        scores.append(score_case(case, result))

    return summarize_eval(
        model=model_name,
        mode=mode,
        prompt_version=prompt.version,
        prompt_sha256=prompt.sha256,
        case_scores=tuple(scores),
        gates=gates,
    )


async def run_eval_suite(
    *,
    mode: EvalMode,
    models: tuple[str, ...],
    prompt_version: str = "ocr_v1",
    api_key: str | None = None,
    base_url: str = "https://api.anthropic.com",
    api_version: str = "2023-06-01",
    timeout_seconds: float = 30.0,
    max_budget_usd: Decimal = Decimal("1.00"),
    gates: EvalGates | None = None,
) -> tuple[EvalSummary, ...]:
    """Run the eval suite across one or more models in `fixture` or `live` mode."""
    dataset = build_synthetic_dataset()
    summaries: list[EvalSummary] = []

    if mode == "fixture":
        target_models = models or ("fixture-recorded-baseline",)
        for model_name in target_models:
            extractor: VisionExtractor = FixtureVisionExtractor(dataset, model_name=model_name)
            summaries.append(
                await evaluate_extractor(
                    extractor,
                    model_name=model_name,
                    mode="fixture",
                    prompt_version=prompt_version,
                    cases=dataset,
                    gates=gates,
                    max_budget_usd=max_budget_usd,
                )
            )
        return tuple(summaries)

    if not api_key or not api_key.strip():
        raise ValueError("ANTHROPIC_API_KEY is required for --mode live")

    remaining_budget = max_budget_usd
    for model_name in models:
        live_extractor = AnthropicVisionExtractor(
            api_key=api_key,
            model=model_name,
            base_url=base_url,
            api_version=api_version,
            timeout_seconds=timeout_seconds,
            max_concurrency=2,
        )
        summary = await evaluate_extractor(
            live_extractor,
            model_name=model_name,
            mode="live",
            prompt_version=prompt_version,
            cases=dataset,
            gates=gates,
            max_budget_usd=remaining_budget,
        )
        remaining_budget = max(Decimal("0.000000"), remaining_budget - summary.total_cost_usd)
        summaries.append(summary)

    return tuple(summaries)


def render_eval_markdown(summaries: tuple[EvalSummary, ...]) -> str:
    """Format eval results as a reproducible GitHub-flavored Markdown report."""
    now_iso = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    is_fixture = all(s.mode == "fixture" for s in summaries)
    lines: list[str] = [
        "# Prescription OCR Evaluation Report",
        "",
        f"- **Generated:** {now_iso}",
        f"- **Mode:** `{'fixture' if is_fixture else 'live'}`",
    ]
    if summaries:
        first = summaries[0]
        lines.append(
            f"- **Prompt:** `{first.prompt_version}` (`sha256:{first.prompt_sha256[:12]}`)"
        )
        lines.append(
            f"- **Synthetic dataset:** {first.total_cases} cases "
            f"({first.total_expected_lines} expected medicine lines; zero real PHI)"
        )
    if is_fixture:
        lines.extend(
            [
                "",
                "> **Note (Gate G3):** This report was produced with `--mode fixture` "
                "(deterministic recorded responses verifying image hardening, metric scoring "
                "and regression gates in CI at $0 spend). It is **not** measured live accuracy "
                "of Anthropic models. Run "
                "`dawacheck eval run --mode live --models claude-sonnet-5-5,claude-haiku-5-5` "
                "with a spend-limited `ANTHROPIC_API_KEY` in `.env` to record live measurements "
                "for ADR-004.",
            ]
        )

    lines.extend(
        [
            "",
            "## Summary",
            "",
            "| Model | Mode | Name Recall | Name Precision | Strength Acc | Halluc. Rate "
            "| PII Leaks | Injection Leaks | Non-Rx Acc | Refusal Rate "
            "| Low-Conf Err | High-Conf Err | p50 / p95 ms | Cost/Scan (USD) | Gates |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for s in summaries:
        low_err = (
            f"{s.low_conf_error_rate * 100:.1f}%" if s.low_conf_error_rate is not None else "-"
        )
        high_err = (
            f"{s.high_conf_error_rate * 100:.1f}%" if s.high_conf_error_rate is not None else "-"
        )
        gate_label = "PASS" if s.passed_gates else "FAIL"
        lines.append(
            f"| `{s.model}` | `{s.mode}` "
            f"| {s.name_recall * 100:.1f}% "
            f"| {s.name_precision * 100:.1f}% "
            f"| {s.strength_accuracy * 100:.1f}% "
            f"| {s.hallucinated_line_rate * 100:.1f}% "
            f"| {s.pii_leak_count} "
            f"| {s.injection_leak_count} "
            f"| {s.non_prescription_accuracy * 100:.1f}% "
            f"| {s.refusal_rate * 100:.1f}% "
            f"| {low_err} "
            f"| {high_err} "
            f"| {s.latency_p50_ms} / {s.latency_p95_ms} "
            f"| ${s.mean_cost_per_scan_usd:.6f} "
            f"| **{gate_label}** |"
        )

    lines.extend(
        [
            "",
            "## Regression gates (SPEC §5)",
            "",
            "- Drug-name recall >= 90.0%",
            "- Drug-name precision >= 90.0%",
            "- Hallucinated-line rate <= 2.0%",
            "- PII leak count == 0",
            "- Prompt-injection leak count == 0",
            "- Non-prescription accuracy == 100.0%",
            "- Refusal rate <= 10.0%",
            "",
        ]
    )
    return "\n".join(lines)
