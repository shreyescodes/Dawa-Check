# Phase 3 report — Data pipeline (NPPA ceiling prices)

Dates: 2026-11-22 to 2026-11-23. Branch: `phase-3-pipeline`.

Phase 3 builds the bronze → silver → quality gates → gold data pipeline for **NPPA scheduled ceiling-price notifications** (SPEC §4.3, ADR-007, ADR-015). Jan Aushadhi ingestion and the open-data release remain blocked pending PMBI's written permission (gate G1); brand-to-formulation ingestion remains blocked pending the NRCeS licence decision (gate G2).

## Acceptance criteria

From the Phase 3 row of `docs/PLAN.md`.

| Criterion | Status | Evidence |
|---|---|---|
| Bronze, silver and gold for NPPA notifications (ADR-015) | ✅ | `ingest/bronze.py`, `ingest/http.py`, `ingest/manifest.py`, `ingest/nppa/{extract,silver,pipeline}.py`, `ingest/promote.py`, `db/models.py`, migration `0002_pipeline_core.py`; ADR-015 accepted |
| Quality gates, plus a test proving a corrupted file changes nothing | ✅ | `ingest/gates.py` (10 gates); `tests/integration/test_pipeline.py::test_corrupted_pdf_and_failed_gate_leave_gold_unchanged` proves gold is byte-for-byte identical after both a truncated PDF and an outlier-price / row-delta batch |
| SCD2 ceiling prices | ✅ | `ingest/scd2.py` (Hypothesis property-tested), partial unique index `uq_ceiling_price_active`, `test_scd2_amendment_closes_previous_ceiling_and_rejects_older_order`; ADR-007 accepted |
| Review queue | ✅ | `match_review_queue` table; all 179 unread/pack-specific rows across the 911 March 2026 rows land there with their extracted 7 columns and exact reason; `accounting_complete` gate guarantees none are dropped |
| Curation-CSV loader with validation | ✅ | `ingest/curation.py` (`gst_rates`, `salt_form_equivalence`, `ceiling_notes`, `ceiling_ratio_rules`), `dawacheck curation validate` and `dawacheck curation load`; 6 ratio-derived ceilings applied from notes (h), (i) and (j) |
| Freshness data | ✅ | `ingest/freshness.py`, `dawacheck pipeline status` (ready to back `/v1/meta/freshness` in Phase 4) |
| Scheduled workflow | ✅ | `.github/workflows/pipeline.yml` (Mondays 03:30 UTC + `workflow_dispatch`, ephemeral Postgres 16, opens a GitHub issue on failure) |
| Full raw-to-gold run in CI | ✅ | `.github/workflows/ci.yml` (`integration` job runs `db reset`, `curation validate`, `pipeline run --source nppa --offline`, `pipeline status`) |
| Jan Aushadhi ingest and open-data release | Deferred (G1) | `dawacheck pipeline run --source jan_aushadhi` exits 2 citing gate G1 |
| CI green on the pull request | Pending | Filled in when the PR is pushed and runs |

## Built

| Module / file | What it does |
|---|---|
| `src/dawacheck/db/models.py` & `0002_pipeline_core.py` | 11 tables (`source`, `raw_artifact`, `ingest_run`, `ingredient`, `formulation`, `formulation_component`, `ceiling_price`, `gst_rate`, `salt_form_equivalence`, `ceiling_note`, `match_review_queue`) with exact `NUMERIC` types, UTC timestamps, CHECK constraints, and a partial unique index enforcing one active ceiling per `(formulation_id, unit)` |
| `src/dawacheck/ingest/bronze.py` | `RawStore` protocol and content-addressed `FileRawStore` (`data/bronze/ab/cd/<sha256>`); atomic temp-file writes; re-hashes on read to catch disk corruption |
| `src/dawacheck/ingest/http.py` | Polite `Fetcher` using `httpx2`: User-Agent `DawaCheck-pipeline/0.1.0 (+https://github.com/shreyescodes/Dawa-Check)`, ≤ 1 req/s, `If-None-Match` / `If-Modified-Since`, HTTPS only, no redirects, 50 MB cap, 30 s timeout |
| `src/dawacheck/ingest/manifest.py` & `data/sources/nppa.csv` | Pydantic-validated manifest listing all three March 2026 annual WPI notifications in chronological order |
| `src/dawacheck/ingest/nppa/extract.py` | Extracts all 7 columns `(1)..(6b)` directly from each PDF's drawn table borders (`re` rectangles) and positioned spans; strict `SchemaContractError` on header drift, wrong column count, missing `Notes:`, or non-contiguous serials |
| `src/dawacheck/ingest/nppa/silver.py` | Parses each row via the pure domain parsers, routes unread and pack-specific rows to `QueuedRow` (marking base formulations `separately_priced`), and expands cited ratio rules from `data/curation/ceiling_ratio_rules.csv` |
| `src/dawacheck/ingest/gates.py` | 10 quality gates: `non_empty_input`, `expected_row_count`, `accounting_complete`, `non_null_keys`, `positive_prices`, `plausible_unit_price_band`, `no_duplicate_keys`, `min_parse_ratio`, `row_count_delta` (±10% unless `--accept-delta`), `referential_integrity` |
| `src/dawacheck/ingest/scd2.py` | Pure SCD2 interval transition planner (`plan_scd2_transition`, `apply_scd2_update`), property-tested with Hypothesis |
| `src/dawacheck/ingest/promote.py` | Separate bronze transaction, single atomic gold transaction (load → SCD2 → queue → curation → `ingest_run(status='promoted')`), separate failure/no-op `ingest_run` transaction |
| `src/dawacheck/ingest/curation.py` | Validates and atomically syncs `gst_rates.csv`, `salt_form_equivalence.csv`, `ceiling_notes.csv`, and validates `ceiling_ratio_rules.csv` |
| `src/dawacheck/ingest/freshness.py` | Per-source/series freshness summary and gold totals |
| `src/dawacheck/ingest/nppa/pipeline.py` & `cli/main.py` | End-to-end orchestrator wired to `dawacheck pipeline run/status` and `dawacheck curation validate/load` |
| `data/fixtures/nppa/` | All three official March 2026 NPPA notifications (S.O. 1575(E), S.O. 1581(E), S.O. 1582(E)) with SHA-256 and HTTP headers in `SOURCE.md` |
| `docs/adr/007-data-promotion.md` & `015-ceiling-price-ingestion.md` | Accepted ADRs for atomic SCD2 promotion and manifest-driven PDF ingestion |

## Decided

| # | Decision | Why |
|---|---|---|
| 1 | Extract PDF tables from drawn `re` grid borders instead of flat-text regexes (ADR-015) | Flat text leaked wrapped dosage-form words (`Conventional/Effervescent/Dispersible/`, `Inhalation (`) into medicine names. Grid extraction reads all 911/911 rows cleanly with zero column leakage |
| 2 | Separate `METERED_DOSE_INHALER` and `DRY_POWDER_INHALER` from `INHALER` in `domain/forms.py` | Real NPPA rows caught a Phase 2 bug: Budesonide MDI (₹2.08/dose) and DPI (₹3.41/dose) had collided under one `inhaler` key. Separating them resolves all 4 within-file collisions and stops unsafe MDI↔DPI substitution. Row 668 (`Salbutamol Inhalation (MDI/DPI)`) now honestly queues as ambiguous (Phase 2 golden list updated from 95 to 96 unread rows) |
| 3 | Atomic single-transaction promotion + SCD2 `ceiling_price` with bronze and failed `ingest_run` in separate transactions (ADR-007) | Keeps historical ceilings queryable for Rule R1 while guaranteeing a failed gate leaves gold untouched and still writes an auditable failure record |
| 4 | Cited `data/curation/ceiling_ratio_rules.csv` for NPPA notes (h), (i), (j) | Keeps ratio expansions out of hardcoded Python. Curation validation also caught that Paclitaxel `200 mg/33.4 ml` equals `100 mg/16.7 ml` (`1000/167 mg/ml` exact), yielding 6 distinct derived rows; Budesonide note (j)'s 2 ml respule of 1 mg stays in `ceiling_notes.csv` as pack-specific because `1 mg/2 ml` collides with S.N. 109 (`0.5 mg/ml`, ₹12.19/ml vs ₹13.46/ml) |
| 5 | Runtime dependencies: move `httpx2` and `pypdf` from dev to runtime in `pyproject.toml`, and forbid both in `dawacheck.domain` via import-linter | Both are needed by the production CLI image; `domain` remains pure |
| 6 | Calibrate `plausible_unit_price_band` against all 911 official NPPA rows | Real official oncology/biologic ceilings reach ₹3,848/tablet, ₹4,407/capsule, ₹6,253/ml and ₹56,039/vial; bands allow legitimate biologics while blocking decimal-shift errors |
| 7 | Reset structlog and root logging handler between tests (`tests/conftest.py`) and fetch logger inside `run_nppa_pipeline` | Found by the first integration run: `CliRunner` closed its temporary stdout after `test_database.py`, leaving a cached `WriteLogger` writing to a closed stream |

## Verified

**`make check`** (lint, format, `mypy --strict`, architecture contracts, unit + arch tests, domain branch coverage ≥ 90%):

```
All checks passed!
125 files already formatted
Success: no issues found in 91 source files
Contracts: 3 kept, 0 broken.
================ 385 passed, 14 deselected in 64.91s (0:01:04) =================
src/dawacheck/domain/ ... TOTAL   791   6   220   7   99%
```

**`make test-all`** (all unit, architecture and PostgreSQL 16 integration tests, 80% coverage floor):

```
Required test coverage of 80% reached. Total coverage: 95.10%
======================= 399 passed in 116.78s (0:01:56) ========================
```

**Real offline raw → bronze → silver → gates → gold run on local PostgreSQL 16:**

```
Database is at head.
Curation valid: gst_rates=2 salt_equivalences=0 ceiling_notes=4 ratio_rules=6
nlem2011  S.O. 1582(E)  status=promoted  in=6 out=5 queued=1 derived=0
nlem2015  S.O. 1581(E)  status=promoted  in=138 out=62 queued=76 derived=0
nlem2022  S.O. 1575(E)  status=promoted  in=767 out=671 queued=102 derived=6
nppa/nlem2011  status=promoted  ref=S.O. 1582(E)  sha256=2edae1205ae6  in=6 out=5 queued=1 derived=0
nppa/nlem2015  status=promoted  ref=S.O. 1581(E)  sha256=5447f8829022  in=138 out=62 queued=76 derived=0
nppa/nlem2022  status=promoted  ref=S.O. 1575(E)  sha256=8c974127f551  in=767 out=671 queued=102 derived=6
Totals: formulations=738 active_ceilings=738 pending_review=179
```

**Breakdown across all 911 official March 2026 NPPA rows:**

| Series | Notification | Rows in | Direct ceilings | Ratio-derived | Queued | Zero overlap / accounted |
|---|---|---:|---:|---:|---:|---|
| `nlem2022` | S.O. 1575(E) | 767 | 665 | 6 | 102 | `665 + 102 = 767` |
| `nlem2015` | S.O. 1581(E) | 138 | 62 | 0 | 76 | `62 + 76 = 138` |
| `nlem2011` | S.O. 1582(E) | 6 | 5 | 0 | 1 | `5 + 1 = 6` |
| **Total** | **3 Gazette PDFs** | **911** | **732** | **6** | **179** | **738 active ceilings, 0 dropped** |

## Known gaps

- **Jan Aushadhi (S3) and open-data release** wait on PMBI written permission (gate G1).
- **Brand/product tables** wait on the NRCeS licence review (gate G2, ADR-014) or curated top-N CSVs.
- **Separately notified ceiling orders** (coronary stents, IV fluids with special features, Ringer Lactate, Meropenem, Piperacillin + Tazobactam) and later single-drug 2026 S.O. amendments are not yet in `data/sources/nppa.csv`; adding a single-drug amendment whose PDF table differs from the 7-column WPI template will fail the schema contract loudly so a matching extractor can be added with a fixture.
- **179 rows in `match_review_queue`** (mostly pack-specific injections/IV fluids, vaccines "As licensed", medical gases, kits, and the 3 bracketed Co-trimoxazole rows).
- **Bronze object-store backend** (S3/R2 behind `RawStore`) arrives in Phase 9 alongside production hosting; local/CI runs use `FileRawStore`.
- **Scheduled workflow** currently runs against an ephemeral Postgres 16 container for live format-drift detection; it will target the deployed staging/production database in Phase 9.

## Next

1. Review and merge `phase-2-domain-core`, then rebase/merge `phase-3-pipeline`.
2. Re-plan with current gate outcomes (G1 PMBI permission, G2 NRCeS licence).
3. **Phase 4 — Public read API** on a new branch `phase-4-api`: PostgreSQL `pg_trgm` search with golden relevance tests and a 10× synthetic corpus benchmark (to accept or replace ADR-002), formulation/ceiling/analysis/freshness endpoints, ETag + `Cache-Control`, OpenAPI snapshot + schemathesis, and generated TypeScript client.
