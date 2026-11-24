# Phase 4 report — Public read API

Date: 2026-11-23. Branch: `phase-4-api`.

Phase 4 builds the public `/v1` read and stateless analysis API, PostgreSQL `pg_trgm` + `tsvector` search behind a `SearchProvider` interface, a 10× synthetic corpus benchmark deciding ADR-002, HTTP caching (`ETag` / `304` / `Cache-Control`), hashed-IP rate limiting, OpenAPI + Schemathesis contract verification, and the generated TypeScript API client in `apps/web`.

Live brand and Jan Aushadhi product rows still await gates G1 (PMBI permission) and G2 (NRCeS licence / ADR-014); all product, alternative and analysis endpoints are built and verified end-to-end against PostgreSQL 16 with synthetic fixture products alongside the 738 live NPPA ceiling formulations.

## Acceptance criteria

From the Phase 4 row of `docs/PLAN.md` and `docs/SPEC.md` §6–7.

| Criterion | Status | Evidence |
|---|---|---|
| Search with golden relevance tests | ✅ | `domain/search.py`, `services/search.py`, `api/v1/search.py`; `tests/golden/search_queries.json` (26/26 top-3 hits on live NPPA formulations + fixture products in `tests/integration/test_api_and_search.py`) |
| Benchmark on 10× synthetic corpus; ADR-002 accepted or replaced | ✅ | `analysis/bench_search.py` (`make bench-search`): 7,500 formulations + 15,000 products, 26/26 golden top-3, sustained 50 rps p50 **10.05 ms** / p95 **40.57 ms** (< 150 ms budget); **ADR-002 accepted** |
| Formulations, products, alternatives, analysis and meta endpoints | ✅ | `api/v1/{search,formulations,products,analysis,meta}.py`, `services/{catalog,analysis}.py`, DTOs with zero ORM leaks and constant batched SQL query count (`test_alternatives_and_analysis_have_constant_query_count_no_n_plus_1`) |
| RFC 9457 `application/problem+json` on all errors | ✅ | `api/problem.py` handles 400, 404, 422, 429 and 500 without echoing user input or internal details; verified in unit and Schemathesis tests |
| `ETag` (`If-None-Match` → `304`) and `Cache-Control` | ✅ | `api/caching.py`: SHA-256 ETag, `public, max-age=60, s-maxage=300, stale-while-revalidate=3600` on GETs, `no-store` on `POST /v1/analysis` |
| `Cache` and `RateLimiter` interfaces + in-memory dev/test impls | ✅ | `services/ports.py`, `services/memory.py`, `api/rate_limit.py`: salted SHA-256 IP hashing (`RATE_LIMIT_SALT`), `RateLimit-*` and `Retry-After` headers, `/healthz` & `/readyz` exempt |
| OpenAPI snapshot test and Schemathesis green | ✅ | `tests/golden/openapi.json`, `api/openapi.py`, `tests/unit/test_openapi_and_contracts.py` (all 9 routes + valid-analysis Hypothesis suite passing) |
| Generated TypeScript client compiles | ✅ | `make api-client` → `apps/web/lib/api/schema.d.ts` + typed wrapper `apps/web/lib/api/client.ts`; `make web-check` (lint, `tsc --noEmit`, `next build`) and CI drift check green |

## Built

| Module / file | What it does |
|---|---|
| `src/dawacheck/domain/search.py` | Pure search normalization (NFKD accent folding, letter/digit split for `dolo650`/`metformin500`, leading-digit preservation for `5-fluorouracil`, trailing strength peeling, inhaler/release aliases); 100% branch coverage, zero float |
| `src/dawacheck/db/models.py` & `0003_products_and_search.py` | Adds `formulation.search_text` (with SQL backfill), `product`, SCD2 `price` (partial unique index `uq_price_active`), `caution_flag`, and 6 GIN indexes (`pg_trgm` + `to_tsvector('simple', ...)`) |
| `src/dawacheck/services/ports.py`, `memory.py`, `cursor.py` | `SearchProvider`, `Cache`, `RateLimiter` protocols; `InMemoryCache`, `InMemoryRateLimiter` with salted SHA-256 IP hashing; opaque base64url pagination cursors |
| `src/dawacheck/services/search.py` | `PostgresSearchProvider`: single parameterized CTE query across formulations and trusted products (`official_list`, `curated_csv`), deterministic ranking (exact > prefix > `tsvector` > `pg_trgm` + strength + scheduled boosts) |
| `src/dawacheck/services/catalog.py` | `CatalogProtocol` + `PostgresCatalogService`: immutable DTOs, batched `IN` queries (constant query count, zero N+1), strict `mapping_source` trust boundary, auto-resolved modified-release and inhalation-device cautions |
| `src/dawacheck/services/analysis.py` | Stateless analysis service: unit pricing, Rule R1 ceiling check with `MrpSource.USER_ENTERED` (softer notice; Pharma Jan Samadhan helpline only when `pack_confirmed=True`), Tier A/B savings, caution suppression; never stores or logs user MRP |
| `src/dawacheck/api/{caching,rate_limit,openapi,problem,middleware,app}.py` | ETag/304 + `Cache-Control`, rate-limit router dependency + response header propagation, deterministic OpenAPI exporter, RFC 9457 error handlers, DI app factory |
| `src/dawacheck/api/v1/{schemas,mappers,search,formulations,products,analysis,meta}.py` | All 7 `/v1` endpoints with exact decimal-string money serialization (`MoneyStr`), bounded int32 IDs, `1 ≤ limit ≤ 50`, `dawacheck-cursor` OpenAPI format, and mandatory provenance + disclaimer |
| `apps/web/lib/api/{schema.d.ts,client.ts}` | OpenAPI-generated TypeScript types (`openapi-typescript`) and strict `fetch` client wrapper |
| `analysis/bench_search.py` & `tests/golden/search_queries.json` | Reproducible 10× corpus benchmark (`make bench-search`) and 26-query golden relevance suite |
| `docs/adr/002-search-engine.md` | Accepted ADR-002 with full `EXPLAIN ANALYZE` and 50 rps latency evidence |

## Decided

| # | Decision | Why |
|---|---|---|
| 1 | Accept PostgreSQL `pg_trgm` + `tsvector` GIN search behind `SearchProvider` (ADR-002) | 26/26 golden queries hit top 3 and 10× corpus (7,500 formulations / 15,000 products) sustains 50 rps at p95 **40.57 ms** (< 150 ms budget) without adding a second stateful service |
| 2 | Restrict `pg_trgm` `%>` candidate retrieval to 5+ character name cores (`services/search.py`) | `EXPLAIN (ANALYZE, BUFFERS)` showed 4-char tokens like `"dolo"` (only 5 trigrams) fanned out at `0.40` similarity (`50.06 ms`); letting prefix `tsvector` carry ≤ 4-char queries cut `dolo650` to **0.20 ms** (250× faster) and lowered p95 from 52.45 ms to 40.57 ms |
| 3 | Put pure search normalization in `domain/search.py` and OpenAPI export in `api/openapi.py` | Keeps import-linter sibling-layer isolation intact (`ingest/promote.py` and `services/search.py` share `domain/search.py` without cross-importing; `cli` never imports `api`) |
| 4 | Serialize all monetary and quantity fields as decimal strings (`MoneyStr`) | Prevents IEEE-754 float precision loss in JavaScript/TypeScript clients; matches `NUMERIC(12, 4)` in PostgreSQL and `Decimal` in Python |
| 5 | Document HTTP `400` in `PROBLEM_RESPONSES` and register a custom `dawacheck-cursor` OpenAPI format | Schemathesis fuzzing caught FastAPI returning an undocumented `400` on malformed JSON bytes to `POST /v1/analysis`; registering `dawacheck-cursor` lets positive fuzzing exercise real pagination cursors |
| 6 | Disable structlog `cache_logger_on_first_use` only when `APP_ENV=test` (`core/logging.py`) | Running `test_asgi.py` (with `capsys`) before Schemathesis previously froze a `WriteLogger` onto pytest's closed stdout stream; production and staging retain cached loggers |

## Verified

**`make check`** (lint, format, `mypy --strict`, architecture contracts, unit + arch + Schemathesis tests, domain branch coverage ≥ 90%):

```
All checks passed!
150 files already formatted
Success: no issues found in 114 source files
Contracts: 3 kept, 0 broken.
================ 415 passed, 18 deselected in 71.18s (0:01:11) =================
src/dawacheck/domain/ ... TOTAL   876   6   250   7   99%  (search.py: 100%)
```

**`make test-all`** (all unit, architecture and PostgreSQL 16 integration tests, 80% coverage floor):

```
Required test coverage of 80% reached. Total coverage: 93.33%
======================= 433 passed in 143.55s (0:02:23) ========================
```

**Live upgrade & search smoke check on existing Phase 3 local PostgreSQL (`0002_pipeline_core` → `0003_products_and_search` backfill, 738 real NPPA ceilings):**

```
paracetmol 500 -> [('Paracetamol 500mg', 'paracetamol|500mg|tablet|ir|oral', '0.9300'), ('Paracetamol 650mg', 'paracetamol|650mg|tablet|ir|oral', '2.0500')]
metformin500   -> [('Metformin 500mg', 'metformin|500mg|tablet|ir|oral', '2.0700'), ('Metformin 1000mg', 'metformin|1000mg|tablet|ir|oral', '3.5700')]
budesonide mdi -> [('Budesonide 0.1mg/dose', 'budesonide|0.1mg/dose|metered_dose_inhaler|ir|inhaled', '1.4400'), ('Budesonide 0.2mg/dose', 'budesonide|0.2mg/dose|metered_dose_inhaler|ir|inhaled', '2.0800')]
5-fluorouracil -> [('5-Fluorouracil 50mg/ml', '5-fluorouracil|50mg/ml|injection|ir|parenteral', '2.0900')]
/v1/meta/freshness -> 738 formulations, 738 active ceilings, 179 pending review
```

**`make web-check`** + OpenAPI→TypeScript drift check:

```
✨ openapi-typescript 7.13.0 → lib/api/schema.d.ts [45.6ms] (git diff empty)
eslint: passed
next typegen && tsc --noEmit: passed
next build: ✓ Compiled successfully in 289ms · Finished TypeScript in 822ms
```

**`make bench-search`** (10× synthetic corpus: 7,500 formulations, 15,000 products, PostgreSQL 16):

```
Seeded 7500 formulations and 15000 products in 9.55s
  query='metformin 500'            Execution Time: 3.061 ms  indexes=['ix_formulation_search_tsv', 'ix_formulation_search_trgm', 'ix_product_search_tsv', 'ix_product_search_trgm']
  query='paracetmol 500'           Execution Time: 2.899 ms  indexes=['ix_formulation_search_tsv', 'ix_formulation_search_trgm', 'ix_product_search_tsv', 'ix_product_search_trgm']
  query='dolo650'                  Execution Time: 0.200 ms  indexes=['ix_formulation_search_tsv', 'ix_product_search_tsv']
  query='amoxicillin clavulanic'   Execution Time: 3.605 ms  indexes=['ix_formulation_search_tsv', 'ix_formulation_search_trgm', 'ix_product_search_tsv', 'ix_product_search_trgm']
Sustained 50 rps x 10s (500 requests): achieved=50.0 rps · mean=15.68 ms · p50=10.05 ms · p95=40.57 ms · p99=132.50 ms · golden=26/26 · passes_budget=true
```

## Known gaps

- **Live brand & Jan Aushadhi product rows** wait on gates G1 (PMBI written permission) and G2 (NRCeS licence / ADR-014); the database schema, trust filter (`official_list`/`curated_csv`), and API contracts are verified end-to-end on fixtures.
- **Distributed `RateLimiter` / `Cache` backend (Redis):** both sit behind protocols in `services/ports.py`; the in-memory implementations serve single-container dev/test and launch scale, and a Redis implementation can be dropped in before horizontal scaling (Phase 8/9).
- **Production Postgres search re-benchmark:** local Docker on Apple Silicon is faster than the smallest managed Postgres instance; Phase 9 must re-verify p95 < 150 ms against staging Postgres from India (noted in ADR-002).
- **Deferred endpoints (by design):** `/v1/stores/*` (Phase 5, blocked by G1/G4), `/v1/prescriptions/parse` (Phase 6, blocked by G3/G8), and `/v1/reports*` (Phase 7 + ADR-006).
