# Phase 0 — OCR feasibility

**Status: not run. There is no `.env` and no API key, so no image has been sent to a vision model.** Accuracy is therefore unknown. What exists is a verified set of API facts, a cost estimate from arithmetic, and a test kit that runs with one command once a key is present.

Retrieval date for every source below: 2026-11-11.

## 1. What is verified about the provider

| Fact | Value | Source |
|---|---|---|
| Spec default model `claude-sonnet-5-5` | Exists, accepts images, $2 / $10 per million input / output tokens | [pricing](https://platform.claude.com/docs/en/about-claude/pricing), [vision](https://platform.claude.com/docs/en/build-with-claude/vision) |
| Cheaper vision model | `claude-haiku-5-5`: $0.10 / $0.50 per million tokens for prompts up to 100,000 tokens (20× cheaper than Sonnet 5.5) | pricing |
| Image cost | `⌈width/28⌉ × ⌈height/28⌉` visual tokens; on these models images are only downscaled above 2,576 px long edge or 4,784 tokens | vision |
| Image limits | JPEG, PNG, GIF, WebP; 10 MB base64 per image; 8000×8000 px | vision |
| Metadata | "Claude does not parse or receive any metadata from images passed to it." | vision FAQ |
| Stated weakness | "Claude might hallucinate or make mistakes when interpreting low-quality, rotated, or very small images" | vision, Limitations |
| Structured output | `output_config.format` with `type: "json_schema"`; generally available, no beta header | [structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) |
| Schema limits | No `minLength`/`maxLength`, no numeric bounds, no recursion; at most 24 optional fields and 16 union-typed fields per request | structured outputs |
| When the schema guarantee does not hold | `stop_reason: "refusal"` and `stop_reason: "max_tokens"`: "the output might not match your schema" | structured outputs |
| Batch discount | 50% on input and output; results are asynchronous and batches are retained 29 days | pricing, [retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention) |
| Default retention | "we automatically delete inputs and outputs on our backend within 30 days of receipt or generation" | [commercial retention policy](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data) (updated 2026-07-01) |
| Flagged content | Inputs and outputs flagged by trust-and-safety systems may be kept up to 2 years, even under zero retention | retention page |
| Zero data retention (ZDR) | Not self-serve: "To request ZDR for your organization, contact the Anthropic sales team." Sonnet 5.5 and Haiku 5.5 are eligible models; structured outputs are eligible (only the schema is cached, up to 24 h) | retention page |
| Training | "Retained data is never used for model training without your express permission." | retention page |
| Where inference runs | `inference_geo` accepts `"global"` (default) or `"us"` (1.1× price). There is no India option | pricing, Data residency section |

Three further points come from Anthropic's bundled API reference (dated 2026-11-03), not from a live documentation page fetched today. `TODO(verify)` each against the live Messages API reference at the start of Phase 6:

- Sampling parameters: Sonnet 5.5 and Haiku 5.5 reject non-default `temperature`; on API version `2026-10-21` any `temperature`, `top_p` or `top_k` returns a 400.
- Forced tool choice (`tool_choice: any` / `tool`) returns a 400 on Sonnet 5.5.
- Thinking cannot be fully disabled on Sonnet 5.5; `output_config.effort` is the control, and thinking tokens are billed as output.

## 2. What this changes in SPEC §5

| SPEC §5 says | Reality | Proposed edit |
|---|---|---|
| "temperature 0" | Not accepted by the current models | Remove. Determinism comes from the deterministic grounding step and the forced confirm step, not from sampling settings |
| "structured output (tool-use / JSON schema — VERIFY the current mechanism)" | JSON schema via `output_config.format`; forced tool use is rejected on the default model | Name `output_config.format` as the mechanism |
| "free-text fields are length-limited" | The schema cannot express length limits | Enforce lengths in Pydantic after the call; state that the schema alone does not |
| "one schema-repair retry" | Still needed, but for a different reason: output is schema-valid except after a refusal or a `max_tokens` stop | Reword: retry once on `max_tokens`; on `refusal` do not retry, fall back to "type the medicine instead" |
| (not mentioned) | A model can decline a request with `stop_reason: "refusal"` (HTTP 200, billed) | Add refusal handling to the extraction contract and to the eval metrics |
| "VERIFY the provider's retention and zero-retention options; use the most protective setting available" | Default is deletion within 30 days; ZDR needs a sales arrangement; flagged content can be kept up to 2 years; processing is outside India | The privacy notice must say: processed by Anthropic outside India, deleted by the provider within 30 days unless flagged. "Nothing is stored on our side" stays true. Whether to request ZDR is a human decision |
| Default `claude-sonnet-5-5`, "benchmark other vision models, including cheaper ones" | Haiku 5.5 is 20× cheaper per token | The Phase 6 eval must include `claude-haiku-5-5`; ADR-004 picks on measured accuracy |

## 3. Cost per scan (arithmetic, not measurement)

The 20 test images are 1,200×1,600 px or smaller, matching the SPEC's "longest side ≈ 1600 px" upload rule. They cost 1,798 to 2,668 visual tokens each (median 2,494).

| Model | Estimated cost per scan | Whole 20-image run |
|---|---|---|
| `claude-sonnet-5-5` | $0.009 – $0.022 | at most $0.43 |
| `claude-haiku-5-5` | $0.0005 – $0.0011 | at most $0.02 |

Assumptions: about 600 prompt tokens of instructions and schema, and 300 to 1,500 output tokens (the JSON plus thinking). Output tokens dominate the Sonnet figure and are the least certain number here; the real run replaces these with measured usage.

For scale: a $1 daily budget buys roughly 45–110 Sonnet 5.5 scans or 900–2,000 Haiku 5.5 scans.

## 4. The test kit

It lives in `.local/phase0/ocr/` on the owner's machine. That directory is gitignored: the scripts are throwaway and are not product code.

- `gen.py` renders 20 synthetic prescriptions with 65 medicine lines and a `truth.json`. Six are printed, seven use handwriting-style fonts, and seven are special cases: rotated 90°, heavy blur, cropped edge, misspelt names, mixed Hindi and English, a lab report that is not a prescription, and a page containing text that tells the model to ignore its instructions. Every page carries an invented clinic, doctor, patient and phone number so that identifier leakage can be counted.
- `run.py` sends each image with a JSON schema and reports name recall and precision, strength accuracy, unmatched lines, identifier leaks, refusals, latency and measured cost per scan.

To run it:

```bash
# 1. Create a dedicated API key in its own workspace with a low spend limit.
# 2. Put it in a file named .env at the repo root:   ANTHROPIC_API_KEY=...
cd .local/phase0/ocr
venv/bin/python run.py --models claude-sonnet-5-5,claude-haiku-5-5
```

Checked today without a key: `gen.py` produced the 20 images, `run.py --dry-run` produced the estimates above, and `run.py` without a key stops with a message and makes no API call.

## 5. Limits of this method

- Font-rendered "handwriting" is far more legible than a real doctor's handwriting. Whatever this kit measures is an upper bound, not a prediction for real prescriptions.
- Twenty images cannot support a percentage claim. The SPEC targets (line recall ≥ 90%, hallucinated lines ≤ 2%) need the Phase 6 golden set.
- The mixed-script page uses romanised Hindi. The local Pillow build lacks complex-text shaping, so Devanagari would have rendered incorrectly.
- No real prescription was used, by design. Consented, de-identified real samples remain a human task.

## 6. What Phase 0 can and cannot conclude

- The integration path is clear and cheap enough: even the dearer model fits a small daily budget.
- Whether accuracy is good enough is **not established**. The product does not depend on it for safety, because every extracted line is grounded against the database and confirmed by the user, and manual search works without OCR.
- Recommendation: treat OCR accuracy as an open risk carried into Phase 6, and run the kit as soon as a key exists so ADR-004 starts from a measured baseline.
