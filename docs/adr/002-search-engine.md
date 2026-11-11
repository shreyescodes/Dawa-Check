# ADR-002: Search in PostgreSQL first; add a search engine only if a benchmark says so

- **Status:** Proposed (Phase 0). Accepted or rejected in Phase 4, on the benchmark below.
- **Date:** 2026-11-11

## Context

Users type brand or ingredient names with typos, missing spaces and trailing strengths ("dolo650", "metformin 500"). The corpus is small: Phase 0 sizing is recorded in `docs/data-sources.md` and is in the low thousands of products for the official-only scope. The target in SPEC §7 is p95 under 150 ms at 50 requests per second on the smallest production instance.

## Options

| Option | For | Against |
|---|---|---|
| A. PostgreSQL only: `pg_trgm` GIN indexes on normalised names, prefix matching, a synonyms table, ranking exact > prefix > trigram | No extra service to run, pay for or keep in sync; data and search are transactionally consistent | Typo tolerance and ranking are hand-built; may slow down on a much larger corpus |
| B. Typesense or Meilisearch behind the `SearchProvider` interface | Typo tolerance and ranking out of the box | A second stateful service, a sync job after every data promotion, more cost and one more thing to fail |
| C. Hosted search (Algolia and similar) | No operations | Recurring cost, third-party dependency, medicine queries leave our infrastructure |

## Decision

Start with A, behind the `SearchProvider` interface so B can replace it without touching callers. Phase 4 runs two tests and this ADR is then accepted or replaced:

1. **Relevance:** golden queries (query → expected top 3), including misspellings and joined words.
2. **Speed:** p95 latency at 50 requests per second against a synthetic corpus 10× the real one.

If A misses either target after reasonable index tuning, switch to B and record the numbers here.

## Consequences

- Phase 4 owns a search benchmark and a golden-query file; both are permanent CI assets.
- Devanagari input is not handled in v1 (SPEC §7 defers transliteration).
- Managed Postgres must offer `pg_trgm` and `unaccent`; this constrains ADR-003.

## Evidence

None yet: the decision is deliberately deferred to measurement. The only Phase 0 input is corpus size.
