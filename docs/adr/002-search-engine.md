# ADR-002: Search in PostgreSQL first; add a search engine only if a benchmark says so

- **Status:** Accepted (Phase 4, 2026-11-23).
- **Date:** 2026-11-11 (Proposed); 2026-11-23 (Accepted)

## Context

Users type brand or ingredient names with typos, missing spaces and trailing strengths ("dolo650", "metformin 500"). The corpus is small: Phase 0 sizing is recorded in `docs/data-sources.md` and is in the low thousands of products for the official-only scope. The target in SPEC §7 is p95 under 150 ms at 50 requests per second on the smallest production instance.

## Options

| Option | For | Against |
|---|---|---|
| A. PostgreSQL only: `pg_trgm` GIN indexes on normalised names, prefix matching, a synonyms table, ranking exact > prefix > trigram | No extra service to run, pay for or keep in sync; data and search are transactionally consistent | Typo tolerance and ranking are hand-built; may slow down on a much larger corpus |
| B. Typesense or Meilisearch behind the `SearchProvider` interface | Typo tolerance and ranking out of the box | A second stateful service, a sync job after every data promotion, more cost and one more thing to fail |
| C. Hosted search (Algolia and similar) | No operations | Recurring cost, third-party dependency, medicine queries leave our infrastructure |

## Decision

**Accept Option A** (`PostgresSearchProvider` in `src/dawacheck/services/search.py`), kept behind the `SearchProvider` protocol (`src/dawacheck/services/ports.py`) so Option B can still replace it without touching API callers if corpus size grows orders of magnitude beyond official lists.

Normalisation (`src/dawacheck/domain/search.py`) runs identically at ingest time (`formulation.search_text`, `product.search_text`) and query time: NFKD accent folding, lowercasing, splitting letter/digit boundaries (`dolo650` → `dolo 650`), preserving leading digits (`5-fluorouracil` → `5 fluorouracil`), and peeling trailing strength tokens (`metformin 500 mg` → name `metformin`, strength `500`). Candidate retrieval combines `to_tsvector('simple', search_text)` prefix queries (`ix_formulation_search_tsv`, `ix_product_search_tsv`) with `pg_trgm` GIN indexes (`ix_ingredient_inn_trgm`, `ix_formulation_search_trgm`, `ix_product_search_trgm`) for 5+ character tokens.

## Consequences

- Phase 4 owns both `tests/golden/search_queries.json` (26 golden queries enforced in CI) and `analysis/bench_search.py` (`make bench-search`).
- No second search service, sync job, or extra monthly hosting line item in v1.
- Devanagari input is not handled in v1 (SPEC §7 defers transliteration).
- Managed Postgres must offer `pg_trgm`; this constrains ADR-003.
- Local Docker hardware is faster than the smallest managed Postgres instance; Phase 9 deployment must re-run `make bench-search` (or equivalent k6 read-search load) against staging Postgres and verify p95 stays below 150 ms from India.

## Evidence (Phase 4, 2026-11-23)

Reproducible command: `make bench-search` (`analysis/bench_search.py`).

- **Environment:** macOS arm64 (Apple Silicon), Docker `postgres:16`, Python 3.12.16, async SQLAlchemy pool.
- **10× synthetic corpus:** 738 real NPPA March 2026 formulations + 6,762 synthetic multi-strength formulations = **7,500 formulations** and **15,000 trusted products**, `VACUUM ANALYZE`d before measurement.
- **Golden relevance (`tests/golden/search_queries.json`):** **26 / 26** queries returned the expected formulation or product in the top 3 on both the live 738-formulation NPPA corpus and the 10× synthetic corpus (covering exact strengths, joined words `metformin500`/`dolo650`, 1–2 char misspellings `paracetmol 500`/`metfromin 500`/`amoxicilin 500`/`atorvastain 10`/`amlodpine 5`/`azithromicin 500`/`levothyroxin`, leading digits `5-fluorouracil`, multi-ingredient combinations `amoxicillin clavulanic`/`budesonide formoterol`, and MDI vs DPI inhaler acronyms).
- **Index tuning caught by `EXPLAIN (ANALYZE, BUFFERS)`:** enabling `pg_trgm` `%>` (`word_similarity_threshold = 0.40`) on 4-character tokens like `"dolo"` matched too many unrelated synthetic strings (only 5 trigrams total), making `dolo650` take `50.06 ms` and pushing p95 to `52.45 ms`. Restricting trigram candidate retrieval to 5+ character name cores while letting prefix `tsvector` handle ≤ 4-character tokens cut `dolo650` from `50.06 ms` to **`0.20 ms`** (250× faster) and lowered overall p95 from `52.45 ms` to **`40.57 ms`** with 26/26 golden queries still passing.

**`EXPLAIN (ANALYZE, BUFFERS)` after tuning (10× corpus):**

| Query | Execution time | GIN indexes used |
|---|---:|---|
| `metformin 500` | 3.06 ms | `ix_formulation_search_tsv`, `ix_formulation_search_trgm`, `ix_product_search_tsv`, `ix_product_search_trgm` |
| `paracetmol 500` | 2.90 ms | `ix_formulation_search_tsv`, `ix_formulation_search_trgm`, `ix_product_search_tsv`, `ix_product_search_trgm` |
| `dolo650` | 0.20 ms | `ix_formulation_search_tsv`, `ix_product_search_tsv` |
| `amoxicillin clavulanic` | 3.61 ms | `ix_formulation_search_tsv`, `ix_formulation_search_trgm`, `ix_product_search_tsv`, `ix_product_search_trgm` |

**Sustained 50 rps × 10 s load (500 searches rotating all 26 golden queries, 10× corpus):**

| Metric | Measured | SPEC §7 target |
|---|---:|---:|
| Achieved throughput | 50.0 rps (500 / 9.99 s) | 50 rps |
| Mean | 15.68 ms | — |
| p50 | 10.05 ms | — |
| **p95** | **40.57 ms** | **< 150 ms** |
| p99 | 132.50 ms | — |
| Max | 137.03 ms | — |
| Golden relevance (top 3) | 26 / 26 | 100% |
