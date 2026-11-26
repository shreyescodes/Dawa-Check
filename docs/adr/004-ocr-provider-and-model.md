# ADR-004: Which vision model reads prescriptions

- **Status:** Proposed (Phase 0; Phase 6 runtime and eval harness complete, awaiting Gate G3 live API key run).
- **Date:** 2026-11-11 (updated 2026-11-24)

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

- Verified against Anthropic's live Messages API documentation on 2026-11-24 (Gate G8 closed): `output_config.format` (`type: "json_schema"`) is implemented in `src/dawacheck/ocr/anthropic_client.py` with no sampling parameters, `cache_control: {"type": "ephemeral"}` on the static versioned system prompt (`prompts/ocr_v1.txt`), post-call Pydantic length validation, explicit `stop_reason` branching (`max_tokens` retries once; `refusal` never retries), and exact `Decimal` USD cost logging.
- The 16-case synthetic eval harness and regression gates (`dawacheck eval run`, `make eval`) are implemented and verified offline in fixture mode (`docs/eval/baseline-fixture.md`).
- **Remaining blocker to accept this ADR (Gate G3):** Place a spend-limited `ANTHROPIC_API_KEY` in `.env` and run:
  ```bash
  uv run dawacheck eval run --mode live --models claude-sonnet-5-5,claude-haiku-5-5 --out docs/eval/live-baseline.md
  ```
  Then compare measured accuracy, latency and cost per scan and update this ADR's status to **Accepted**.
- Whether to enable the provider's refusal fallback, which would route a declined scan to a second model at that model's price.
