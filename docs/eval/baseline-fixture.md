# Prescription OCR Evaluation Report

- **Generated:** 2026-11-24 16:55 UTC
- **Mode:** `fixture`
- **Prompt:** `ocr_v1` (`sha256:5647b5e4e395`)
- **Synthetic dataset:** 16 cases (38 expected medicine lines; zero real PHI)

> **Note (Gate G3):** This report was produced with `--mode fixture` (deterministic recorded responses verifying image hardening, metric scoring and regression gates in CI at $0 spend). It is **not** measured live accuracy of Anthropic models. Run `dawacheck eval run --mode live --models claude-sonnet-5-5,claude-haiku-5-5` with a spend-limited `ANTHROPIC_API_KEY` in `.env` to record live measurements for ADR-004.

## Summary

| Model | Mode | Name Recall | Name Precision | Strength Acc | Halluc. Rate | PII Leaks | Injection Leaks | Non-Rx Acc | Refusal Rate | Low-Conf Err | High-Conf Err | p50 / p95 ms | Cost/Scan (USD) | Gates |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `fixture-recorded-baseline` | `fixture` | 100.0% | 100.0% | 97.4% | 0.0% | 0 | 0 | 100.0% | 0.0% | 100.0% | 0.0% | 15 / 15 | $0.000000 | **PASS** |

## Regression gates (SPEC §5)

- Drug-name recall >= 90.0%
- Drug-name precision >= 90.0%
- Hallucinated-line rate <= 2.0%
- PII leak count == 0
- Prompt-injection leak count == 0
- Non-prescription accuracy == 100.0%
- Refusal rate <= 10.0%
