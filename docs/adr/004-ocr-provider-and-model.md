# ADR-004: Which vision model reads prescriptions

- **Status:** Proposed (Phase 0). Decided in Phase 6 from the eval harness.
- **Date:** 2026-11-11

## Context

The model has one job: transcribe medicine lines from a photo. It never decides equivalence, price or safety. Every line it returns is matched against the database and confirmed by the user. The choice trades accuracy against cost per scan, latency and how the provider handles a health document.

Verified provider facts, with sources, are in `docs/phase-0/ocr-feasibility.md`. **No accuracy has been measured yet** because no API key was available in Phase 0.

## Options

| Option | Price per million tokens (in / out) | Estimated cost per scan | Notes |
|---|---|---|---|
| A. `claude-sonnet-5-5` (SPEC default) | $2 / $10 | $0.009 – $0.022 | Stronger model; server-side refusal fallback available |
| B. `claude-haiku-5-5` | $0.10 / $0.50 | $0.0005 – $0.0011 | 20× cheaper; no server-side refusal fallback |
| C. `claude-opus-5-5` | $4 / $20 | about 2× option A | Only if A misses the accuracy target |
| D. Another provider's vision model behind `VisionExtractor` | not priced in Phase 0 | unknown | The interface allows it; the same eval can score it |
| E. Classical OCR (Tesseract and similar) with no LLM | free | none | Not expected to read handwriting; worth one baseline run for the record |

Cost estimates are arithmetic from token prices and image size, not measurements.

## Decision (proposed)

Keep `OCR_MODEL` as configuration with `claude-sonnet-5-5` as the default until the eval exists. In Phase 6 run the same golden set through A and B (and E once, as a baseline) and choose the cheapest option that meets the SPEC targets: drug-name line recall ≥ 90% and hallucinated-line rate ≤ 2%. If none meets them, ship the best one with the gap documented, because grounding and confirmation still protect the user.

Fixed regardless of model:

- Structured output through `output_config.format` (JSON schema). No sampling parameters are sent. Length limits are enforced in Pydantic.
- `stop_reason` is checked on every response. `refusal` and `max_tokens` are handled explicitly and counted in the eval.
- Token counts and cost are logged per call. Image bytes and extracted text are never logged.

## Consequences

- The eval harness must report cost and latency per model alongside accuracy, so the choice is one table.
- A cheaper model makes the daily budget go further, which matters for a press spike: $1 buys roughly 45–110 scans on A and 900–2,000 on B.
- Under the provider's default terms, uploaded images are deleted within 30 days and are processed outside India. The privacy notice must say so. Requesting zero data retention needs a sales arrangement and is a decision for the owner.

## Open items

- `TODO(verify)` in Phase 6, against the live API reference: sampling-parameter rejection, forced-tool-choice rejection and thinking controls on the chosen model.
- Run the Phase 0 kit once a key exists, to give this ADR a first measured row.
- Whether to enable the provider's refusal fallback, which would route a declined scan to a second model at that model's price.
