# Build plan

Last updated 2026-11-26: Phase 6 built (awaiting its first CI run and the owner's merge) and Phases 2 to 6 cross-checked. This file is the status board: update it at the end of every phase.

## Decision: conditional go (approved by the owner, 2026-11-12)

**Go** for Phase 1 (foundation), Phase 2 (domain core) and the NPPA half of Phase 3. None of them depends on anything that is blocked, and official ceiling-price data is confirmed usable.

**Not yet** for anything that shows or republishes Jan Aushadhi data. PMBI's site requires written permission before its material is reproduced, and the product's central promise depends on that list. The permission request should go out now, in parallel with Phases 1 and 2.

Evidence is in `docs/phase-0-report.md` and `docs/data-sources.md`.

## Gates

A gate is something outside the code that must be true before a phase can finish. Each has an owner and a fallback.

| Gate | Blocks | Owner | Fallback if it fails |
|---|---|---|---|
| **G1** Written permission from PMBI to reproduce the product list and Kendra list with attribution, and to link to the site | Phase 3 (Jan Aushadhi part), Phase 5, Phase 7 launch, any data release containing PMBI data | Human | Counsel's view on display-with-attribution. If negative: ship ceiling prices and the pharmacist card only, and say so in the README |
| **G2** NRCeS `License.txt` read, and a decision on brand coverage (ADR-014) | Phase 3 brand mapping, Phase 4 brand search | Human reads; ADR decides | Search by ingredient, plus a curated top-N brand file |
| **G3** A dedicated Anthropic API key with a spend limit, in `.env` | Phase 6; the pending Phase 0 OCR run | Human | Phase 6 cannot start |
| **G4** data.gov.in API key, to check pincode and Kendra datasets properly | Phase 5 | Human | GeoNames postal data, licence to be verified |
| **G5** Pharmacist or doctor review of the Tier A rules and the caution list | Launch | Human | No "cheaper option" call to action; information only |
| ~~**G6** Developer tooling installed~~ | — | — | **Closed 2026-11-12:** uv 0.13.7, Python 3.12.16, pnpm 12.18.0 and Node 26.13.1 installed in the home folder with the owner's approval; `gh` was already present |
| ~~**G7** Owner's decision on the proposed SPEC edits~~ | — | — | **Closed 2026-11-12:** all nine edits approved and applied to `docs/SPEC.md` |
| ~~**G8** Owner's decision on the OCR corrections to SPEC §5 (`docs/phase-0/ocr-feasibility.md` §2)~~ | — | — | **Closed 2026-11-24:** all seven verified Anthropic API & privacy edits approved and applied to `docs/SPEC.md` §5 |

## What changes from the original plan

1. **The savings figure uses a price the user enters.** No official bulk source of brand MRPs exists. The flow becomes: confirm the medicine → see the Jan Aushadhi equivalent and the ceiling price → optionally type the MRP and quantity from your own pack to see the potential saving. **Approved by the owner on 2026-11-12** and written into SPEC §2 R3 and §3.
2. **Ceiling prices are rebuilt from notifications.** There is no current consolidated list, so the pipeline ingests the annual notification plus later orders (ADR-015).
3. **Every Jan Aushadhi mapping is human-approved.** The list has no structured composition. Budget real curation time in Phase 3.
4. **Hosting is Singapore, not India**, and costs about ₹2,700–3,300 a month from launch (ADR-003).
5. **OCR uses JSON-schema output with no temperature setting**, and must handle a refusal stop reason (ADR-004).

## Phases

Status: ✅ done · 🟡 partly done · ⬜ not started · ⛔ blocked by a gate.

| Phase | Goal | Acceptance criteria | Gates | Status |
|---|---|---|---|---|
| **0 Discovery** | Facts instead of assumptions | Data-source survey; OCR feasibility result; hosting cost model; competitive re-check; claims review; ADR-001…005 proposed; this plan; risk register; go/no-go memo approved by the owner | G3 for the OCR run | ✅ Approved and merged (pull request #1). One item carried forward: the OCR accuracy run, pending a key |
| **1 Foundation** | Walking skeleton | Repo layout per CLAUDE.md; `make setup`, `dev`, `check`, `test-int`, `db-reset` work; `docker compose up` serves `/healthz` and `/readyz`; Alembic baseline; structlog with request IDs; import-linter contracts fail on a planted violation; pre-commit with ruff, mypy and gitleaks; CI green on a PR; ADR-001 accepted | G6 (closed) | ✅ Built and verified; CI green on pull request #2 (run 43285709942). Report: `docs/phase-1-report.md`. Merged (pull request #2) |
| **2 Domain core** | Pure rules, no I/O | Strength, pack, form and release parsers; formulation key; Tier A/B matcher; unit-price and savings maths in `Decimal`; R1 as approved; caution resolver; Hypothesis tests for every §3 invariant; branch coverage ≥ 90% on `domain`; `docs/methodology.md` generated from the code with each rule linked to a test; the 767-row NPPA fixture parses with every unparsed row listed, none dropped silently | — (G7 closed) | ✅ Built and verified on `phase-2-domain-core`: 319 tests, domain branch coverage 99%, 672 of 767 NPPA rows read. Report: `docs/phase-2-report.md`. Merged into `main` with Phase 3 (pull request #6); it had no pull request of its own |
| **3 Pipeline** | Trustworthy data | Bronze, silver and gold for NPPA notifications (ADR-015); quality gates with a test proving a corrupted file changes nothing; SCD2 ceiling prices; review queue; curation-CSV loader with validation; freshness data; scheduled workflow; a full raw-to-gold run in CI. Jan Aushadhi ingest and the open-data release follow G1 | G1, G2 | 🟡 NPPA half built and verified on `phase-3-pipeline`: 399 tests, 738 active ceilings across all 3 March 2026 notifications (911 rows in, 179 queued, 6 ratio-derived), ADR-007 and ADR-015 accepted. Report: `docs/phase-3-report.md`. Jan Aushadhi ingest and open-data release await G1. Merged (pull request #6) |
| **4 API** | Public read API | Search with golden relevance tests; benchmark on a 10× synthetic corpus and ADR-002 accepted or replaced; formulations, products, alternatives, analysis and meta endpoints; problem+json; ETag and Cache-Control; rate-limiter interface; OpenAPI snapshot test; schemathesis green; generated TypeScript client compiles | G2 for brand search | ✅ Built and verified on `phase-4-api`: 7 `/v1` endpoints, 26/26 golden search queries, 10× benchmark p95 40.57 ms at 50 rps (ADR-002 accepted), Schemathesis + OpenAPI snapshot green, typed web client compiles. Report: `docs/phase-4-report.md`. Live brand/Jan Aushadhi rows still await G1/G2. Merged (pull request #8) |
| **5 Stores** | Kendra locator | Store and pincode ingest; offline geocoding with confidence (ADR-013); geo queries correct on fixtures; bounding-box gate; a test that coordinates are never stored and are truncated in logs | G1, G4 | 🟡 Engineering stack built and verified on `phase-5-stores`: Alembic `0004` (`store`, `pincode`, `cube` + `earthdistance` GiST), CSV ingest + geo gates, offline `Geocoder` (ADR-013 accepted), `/v1/stores/{nearby,by-pincode,search}`, coordinate privacy tests, OpenAPI/Schemathesis + TS client green. Report: `docs/phase-5-report.md`. Live PMBI Kendra and `data.gov.in` pincode loads still await G1 and G4. Merged (pull request #9), although its CI was red; the cause, a test-order bug, was fixed on 2026-11-26 |
| **6 OCR** | Prescription scan | `VisionExtractor` and the Anthropic implementation; image hardening; JSON-schema extraction; grounding with abstention thresholds; Turnstile, per-client limits, daily budget and kill-switch, each with a test; synthetic generator and eval harness; results table in `docs/eval/`; ADR-004 accepted | G3 (G8 closed) | 🟡 Engineering stack & fixture eval built and verified on `phase-6-ocr`: `AnthropicVisionExtractor` (`output_config.format`), in-memory Pillow EXIF/bomb hardening, deterministic DB grounding (`tau=0.72`/`delta=0.12`), Turnstile + 5/hr & 20/day hashed-IP limits + UTC daily USD cap + kill-switch, `POST /v1/prescriptions/parse` + OpenAPI/Schemathesis + TS client, 16-case synthetic eval harness (`make eval` green, `docs/eval/baseline-fixture.md`). Report: `docs/phase-6-report.md`. Live Sonnet/Haiku benchmark and ADR-004 acceptance await G3 (`ANTHROPIC_API_KEY`) |
| **7 Web** | The product | Every page and flow in SPEC §10; English and Hindi; PWA shell; Playwright end-to-end green; axe and Lighthouse budgets met; Tier B never presented as a substitute | G1 for Jan Aushadhi screens | ⬜ |
| **8 Hardening** | Ready for strangers | Threat model with abuse tests; headers and CSP; log-scrubbing tests; scans clean; k6 thresholds met; restore drill done; runbook; draft privacy, terms and disclaimer | — | ⬜ |
| **9 Deploy** | Production | Staging then production; latency measured from India; alerts tested; rollback under 5 minutes demonstrated; ADR-003 accepted | Vendor accounts | ⬜ |
| **10 Launch assets** | Story and proof | README, press kit, reproducible shadow-prescription analysis, demo script, seeded issues, data release v0.1, launch checklist signed | G1, G5 | ⬜ |

## Suggested order from here

1. Owner: read the go/no-go memo, decide the items in its "Decisions needed" list, send the PMBI e-mail, install the tooling.
2. Phase 1, then Phase 2. Both are unblocked and Phase 2 is the interview-grade core.
3. Phase 3 for NPPA while G1 and G2 are pending.
4. Run the OCR kit as soon as a key exists (10 minutes, under $0.50).
5. Re-plan at the end of Phase 3 with the gates' outcomes known.

## Backlog (out of the current phase; one line each)

- Branch protection on `main` (require a pull request and all five CI checks): GitHub refuses it for a private repository on the free plan (checked 2026-11-26). Turn it on when the repository goes public at launch, or with GitHub Pro. Until then, merge only with green checks.
- Ingest the separately notified ceiling prices (stents, IV fluids and similar): needed before R1 can cover injections.
- Ingest NPPA's revised anti-cancer MRP lists: the only official brand-level MRPs found.
- Ingest retail-price notifications for new drugs: official manufacturer-level prices.
- Formal bulk-data request to NPPA: the long-term answer to brand MRPs.
- Verify Devanagari rendering for synthetic prescriptions: the Phase 0 kit could not shape it.
- DPDP Act status and timelines: marked VERIFY in SPEC §11, not examined in Phase 0.

## Open `TODO(verify)` items

Each document lists its own. The ones that could change a decision:

| Item | Where | Could change |
|---|---|---|
| NRCeS licence | data-sources | Brand coverage (ADR-014) |
| Whether a GODL-licensed copy of Jan Aushadhi data exists on data.gov.in | data-sources S3–S5 | G1 |
| Any Chapter 30 GST rate above 12% before Sep 2025 | data-sources S7 | R1 for old price lists |
| Cloudflare Free plan limits; Singapore latency from India | hosting-cost-model | ADR-003 |
| 13th DPCO amendment (30.06.2026) | data-sources S6 | R1, R2 |
