# Phase 6 report — Prescription OCR & Eval Harness

Date: 2026-11-24. Branch: `phase-6-ocr`.

Phase 6 builds the complete prescription OCR pipeline, memory-only image hardening, deterministic PostgreSQL grounding with abstention thresholds, layered abuse & cost controls (kill-switch, Cloudflare Turnstile, dual per-client quotas, UTC daily USD budget, concurrency semaphore), `POST /v1/prescriptions/parse` with OpenAPI/Schemathesis contracts and generated TypeScript client, versioned prompts (`prompts/ocr_v1.txt`), and the 16-case synthetic prescription eval harness (`make eval` / `dawacheck eval run`).

**Honest status on Gate G3 (`ANTHROPIC_API_KEY`):** No `.env` or live Anthropic API key is present yet, so every wire-level Anthropic contract detail (`output_config.format`, prompt caching, `stop_reason` branching, retries, cost accounting) is verified via `httpx2.MockTransport` and the eval harness runs offline in zero-spend `--mode fixture` (`docs/eval/baseline-fixture.md`). **ADR-004 remains Proposed** until a spend-limited key runs `dawacheck eval run --mode live --models claude-sonnet-5-5,claude-haiku-5-5` to record measured accuracy, latency and cost. **Gate G8** is closed: all 7 verified `docs/SPEC.md` §5 updates were approved and applied.

## Acceptance criteria

From the Phase 6 row of `docs/PLAN.md` and `docs/SPEC.md` §5 & §6.

| Criterion | Status | Evidence |
|---|---|---|
| `VisionExtractor` protocol and Anthropic implementation | ✅ | `src/dawacheck/ocr/{schemas,anthropic_client}.py` (`output_config.format` JSON schema, `cache_control: ephemeral`, zero sampling params, 30 s timeout, concurrency semaphore, jittered 429/5xx retries, `max_tokens` single retry, `refusal` never retried, exact `Decimal` USD cost, post-call Pydantic length caps); verified in `tests/unit/ocr/test_anthropic_client.py` |
| In-memory image hardening | ✅ | `src/dawacheck/ocr/hardening.py` (8 MB cap, JPEG/PNG/WebP magic-byte sniff, header-first decompression-bomb check `≤ 25 MP` & `≤ 8000 px` + `DecompressionBombWarning` guard, `exif_transpose`, ≤ 1600 px resize, fresh `Image.frombytes` JPEG stripping all EXIF/GPS/XMP in RAM); verified in `tests/unit/ocr/test_hardening.py` |
| Deterministic DB grounding with abstention thresholds | ✅ | `src/dawacheck/ocr/grounding.py` (`CandidateSearchProtocol` keeping `ocr`/`services` sibling isolation, Rx prefix stripping, search + token + edit + phonetic consonant-skeleton + strength/form scoring, `tau = 0.720`, `delta = 0.120`, `legibility == "clear"`, `confidence >= 0.750`, `requires_confirmation = True` always); verified against real 738 NPPA formulations in PostgreSQL 16 (`tests/integration/test_ocr_grounding.py`) |
| Turnstile, per-client limits, daily budget & kill-switch (each tested) | ✅ | `src/dawacheck/ocr/{controls,service}.py` (`CloudflareTurnstileVerifier` with hostname allowlist, `InMemoryOcrClientLimiter` 5/hr & 20/day on salted hashed IP, `InMemoryOcrBudgetTracker` UTC daily `Decimal` cap recording spend even on refusals, `OCR_ENABLED=false` 503 degradation keeping `/v1/search` and `/healthz` at 200); verified in `tests/unit/ocr/test_controls.py`, `tests/unit/test_api_prescriptions.py` & `tests/integration/test_ocr_grounding.py` |
| `POST /v1/prescriptions/parse` + OpenAPI/Schemathesis + TS client | ✅ | `src/dawacheck/api/v1/prescriptions.py`, `Cache-Control: no-store`, zero DB writes, log-scrubbing proofs, `tests/golden/openapi.json`, `tests/unit/test_openapi_and_contracts.py`, `apps/web/lib/api/{schema.d.ts,client.ts}::parsePrescription`, `make web-check` green |
| Synthetic generator, versioned prompts & eval harness (`docs/eval/`) | ✅ | `prompts/ocr_v1.txt`, `prompts/CHANGELOG.md`, `src/dawacheck/ocr/eval/{synthetic,metrics,runner}.py`, CLI `dawacheck eval run` (`make eval`), 16 synthetic cases (38 expected medicine lines, zero real PHI) covering printed, handwriting-style, rotated, blurred, cropped, stamped, abbreviations, misspellings, romanised Hindi, inhaler/NTI, 2 non-prescriptions and prompt injection; fixture report in `docs/eval/baseline-fixture.md` |
| ADR-004 accepted | 🟡 (awaiting Gate G3) | Updated `docs/adr/004-ocr-provider-and-model.md` with verified API contract and exact live benchmark command; honestly kept **Proposed** until a live key measures `claude-sonnet-5-5` vs `claude-haiku-5-5` |

## Built

| Module / file | What it does |
|---|---|
| `prompts/ocr_v1.txt` & `prompts/CHANGELOG.md` | Static, cache-eligible system prompt implementing SPEC §5 verbatim transcription, `[illegible]` marking, PII omission, non-prescription detection and prompt-injection defence |
| `src/dawacheck/core/config.py` & `.env.example` | OCR kill-switch, model, prompt version, timeout, concurrency, daily USD cap (`Decimal`), hourly/daily per-client quotas, Anthropic and Turnstile settings |
| `src/dawacheck/ocr/prompts.py` & `schemas.py` | Safe versioned prompt loader with SHA-256 hashing; Anthropic-compatible `EXTRACTION_JSON_SCHEMA`; post-call Pydantic length/range validation; `VisionExtractor` protocol and safe RFC 9457 error types |
| `src/dawacheck/ocr/hardening.py` | RAM-only Pillow hardening (magic-byte sniffing, bomb guard, EXIF transpose, downscale ≤ 1600 px, zero-EXIF JPEG re-encode) |
| `src/dawacheck/ocr/anthropic_client.py` | Async `httpx2` Anthropic `/v1/messages` client (`output_config.format`, prompt caching, semaphore, retries, explicit `stop_reason` handling, exact `Decimal` cost logging with zero PHI) |
| `src/dawacheck/ocr/grounding.py` | Deterministic top-5 catalogue candidate scoring & abstention behind `CandidateSearchProtocol` |
| `src/dawacheck/ocr/controls.py` & `service.py` | Cloudflare Turnstile `siteverify` client, dual 5/hr & 20/day hashed-IP limiter, UTC daily USD budget tracker, and stateless `OcrService` orchestrator |
| `src/dawacheck/ocr/eval/{synthetic,metrics,runner}.py` | 16-case Pillow prescription generator (zero real PHI), recall/precision/strength/hallucination/PII/injection/non-Rx/refusal/calibration metrics, SPEC §5 regression gates, fixture & live runners |
| `src/dawacheck/cli/main.py` | `dawacheck eval run` (`--mode fixture|live`, `--models`, `--prompt-version`, `--max-budget-usd`, `--out`) powering `make eval` |
| `src/dawacheck/api/v1/{prescriptions,schemas,mappers}.py`, `api/{app,problem}.py` | `POST /v1/prescriptions/parse` multipart endpoint (`Cache-Control: no-store`, forward-compatible `status: "completed"`, privacy notice, disclaimer) and clean 403/422/429/503 `problem+json` handlers |
| `apps/web/lib/api/{schema.d.ts,client.ts}` | Regenerated OpenAPI TypeScript types and `parsePrescription(image, turnstileToken)` client method |
| `tests/unit/ocr/*`, `tests/unit/test_api_prescriptions.py`, `tests/integration/test_ocr_grounding.py` | Unit tests for every OCR layer, Schemathesis contract coverage for multipart uploads, and real PostgreSQL 16 grounding + zero-DB-write + log-scrubbing integration tests |

## Decided

| # | Decision | Why |
|---|---|---|
| 1 | Direct Anthropic Messages API calls over existing `httpx2` instead of adding the `anthropic` SDK | Avoids a heavy dependency tree, gives explicit wire control over `output_config.format`, prompt caching and retries, and enables deterministic zero-network testing with `httpx2.MockTransport` |
| 2 | `CandidateSearchProtocol` in `ocr/grounding.py` wired to `SearchProvider` in `api/app.py` | Preserves `import-linter` sibling isolation between `dawacheck.ocr` and `dawacheck.services` while reusing `PostgresSearchProvider` directly without duplication; added `PIL` to `dawacheck.domain` forbidden modules |
| 3 | Header-first Pillow bomb check + `warnings.catch_warnings()` turning `DecompressionBombWarning` into an error | Prevents 89–178 MP images from leaking warnings or allocating memory while enforcing our stricter `≤ 25 MP` and `≤ 8,000 px` caps cleanly across concurrent threads without mutating global Pillow state |
| 4 | Keep ADR-004 Proposed until Gate G3 provides a live key | Never fabricate or extrapolate model accuracy from synthetic fixtures; the exact `--mode live` command is ready to benchmark `claude-sonnet-5-5` vs `claude-haiku-5-5` in one run |

## Verified

**`make check`** (lint, format, `mypy --strict`, import-linter, unit + arch + Schemathesis tests, domain branch coverage ≥ 90%):

```
All checks passed!
187 files already formatted
Success: no issues found in 146 source files
Contracts: 3 kept, 0 broken.
================ 491 passed, 25 deselected in 81.62s (0:01:21) =================
src/dawacheck/domain/ ... TOTAL   958   6   270   7   99%
```

**`make eval`** (16 synthetic cases rendered in RAM → `harden_image` → `FixtureVisionExtractor` → SPEC §5 gates):

```
[PASS] model=fixture-recorded-baseline mode=fixture prompt=ocr_v1 cases=16 recall=1.000 precision=1.000 strength=0.974 halluc=0.000 pii_leaks=0 inj_leaks=0 non_rx=1.000 refusal=0.000 p50=15ms p95=15ms cost=$0.000000
```

**`make test-all`** (all unit, architecture and PostgreSQL 16 integration tests including `tests/integration/test_ocr_grounding.py`, 80% coverage floor):

```
Required test coverage of 80% reached. Total coverage: 92.06%
======================= 516 passed in 192.26s (0:03:12) ========================
```

**`make web-check`** (ESLint, `next typegen && tsc --noEmit`, `next build`):

```
eslint: passed
next typegen && tsc --noEmit: passed
next build: ✓ Compiled successfully in 446ms · Finished TypeScript in 1070ms
```

## Cross-check on 2026-11-26

Phases 2 to 6 were checked against the specification and the standing orders before this pull request was opened. Findings and what was done:

| Finding | Action |
|---|---|
| CI on `main` red since pull request #9; every Dependabot pull request failing | Test-order bug: a migration test assumed a database already at the latest migration. Fixed in pull request #11 with a fixture that starts every integration test there; merged into this branch |
| Staging and production would start with the public development salt for IP hashing | Pull request #11: deployed environments now require a secret salt of at least 32 characters |
| With OCR on and no `TURNSTILE_SECRET_KEY`, the app silently accepted every request | This branch: staging and production refuse to start in that state (`OCR_ENABLED=false` remains possible) |
| Tests could pick up OCR and Turnstile variables from the developer's shell | This branch: those variables are cleared for every test |
| The pipeline's contact link pointed at the private repository | Pull request #11: it now points to the owner's public GitHub profile |
| Dependabot proposed Python 3.15 and major TypeScript and ESLint upgrades | Pull request #11 limits it to minor and patch releases; #3 and #4 closed with an explanation |
| Phase 6 had never run in CI | This pull request |

Verified on this branch after the fixes, from an empty test database:

```
make check      500 passed, 25 deselected; lint, mypy --strict and contracts clean
make test-all   525 passed; Required test coverage of 80% reached. Total coverage: 92.07%
make web-check  lint, types and production build passed
make eval       [PASS] fixture mode, 16 cases (harness check, not a model measurement)
```

## Known gaps

- **Live model evaluation & ADR-004 acceptance (Gate G3):** requires a spend-limited `ANTHROPIC_API_KEY` in `.env` to run `uv run dawacheck eval run --mode live --models claude-sonnet-5-5,claude-haiku-5-5 --out docs/eval/live-baseline.md` and benchmark real accuracy, latency and cost per scan.
- **Consented de-identified real prescriptions:** remain a human task kept outside the repository (SPEC §5); synthetic font-rendered handwriting is an upper bound on real clinical handwriting.
- **Multi-replica shared state:** `InMemoryOcrClientLimiter` and `InMemoryOcrBudgetTracker` are per-process; when scaling beyond one API container, swap Redis implementations behind the `OcrClientLimiter` and `OcrBudgetTracker` protocols (zero caller changes).
