# ADR-007: Single-transaction gold promotion with SCD2, plus content-addressed bronze

- **Status:** Accepted (Phase 3, 2026-11-23)
- **Date:** 2026-11-23

## Context

Each pipeline run reads an official NPPA Gazette PDF (currently 6 to 767 rows per notification), validates it against a schema contract and ten quality gates, and writes canonical formulations, ceiling prices, curation reference tables and review-queue items to PostgreSQL. Two invariants matter most:

1. A corrupted file or a failing quality gate must leave gold tables completely unchanged while still recording the failure for operators and alerts.
2. Historical ceiling prices must remain queryable by effective date so Rule R1 (`ceiling.py`) can compare an MRP against the ceiling that was in force on that MRP's date, not merely today's ceiling.

## Options

| Option | For | Against |
|---|---|---|
| A. Single-transaction promotion + SCD2 `ceiling_price` rows (`valid_from`, `valid_to`), with bronze and `ingest_run` in separate transactions | Atomic rollback on any failure; natural history queries; partial unique index (`WHERE valid_to IS NULL`) enforces one active price in Postgres itself; zero schema indirection for Phase 4 queries | Not suited to multi-million-row full reloads without batching |
| B. Versioned release tables + pointer flip (`current_release_id`) | Instant rollback to an entire prior release; easy to stage billions of rows | Duplicates unchanged formulations on every single amendment order; adds a `release_id` filter to every API query; overkill at ~1,000 rows |
| C. In-place `UPDATE` on `ceiling_price` | Simplest schema | Destroys history; breaks R1's 60-day transition check and historical MRP comparisons |

## Decision

Option A.

- **Bronze** lives behind the `RawStore` protocol (`src/dawacheck/ingest/bronze.py`), with a content-addressed filesystem implementation (`FileRawStore`, keyed by SHA-256) for local runs and CI, and an object-store implementation deferred to Phase 9. Bronze metadata (`source`, `raw_artifact`) commits in its own transaction so even rejected files remain auditable by SHA-256.
- **Quality gates** (`src/dawacheck/ingest/gates.py`) run before any write to gold. If any gate fails, gold is never touched and `ingest_run(status='failed')` is recorded with the full `gate_results_json` in a separate transaction.
- **Gold promotion** (`src/dawacheck/ingest/promote.py`) runs in one PostgreSQL transaction: upsert ingredients, formulations and components; apply SCD2 transitions (`src/dawacheck/ingest/scd2.py`) closing superseded rows at `new_valid_from - 1 day`; insert new review-queue items; sync curated reference CSVs; insert `ingest_run(status='promoted')`; commit. If any constraint or SCD2 invariant fails, PostgreSQL rolls back the entire transaction and a separate transaction logs `ingest_run(status='failed')`.
- **Idempotence** is enforced at two levels: an artifact SHA-256 already promoted for a series short-circuits to `status='no_op'`, and SCD2 transitions on identical effective dates and prices are themselves no-ops.

## Consequences

- Phase 4 API queries stay clean: "active ceiling" is `valid_to IS NULL`, and "ceiling on date D" is `valid_from <= D AND (valid_to IS NULL OR D <= valid_to)`.
- PostgreSQL itself enforces at most one active ceiling per `(formulation_id, unit)` via the partial unique index `uq_ceiling_price_active`.
- Rebuilding gold from scratch is always possible by replaying bronze files in manifest order.
- Out-of-order historical backfills (an older `valid_from` after a newer one is already active) are refused loudly (`Scd2OrderError`) rather than silently corrupting intervals; backfills replay from bronze in chronological order.

## Evidence

- Hypothesis property tests (`tests/unit/ingest/test_scd2.py`) verify no gaps, no overlaps and strict idempotence across random date/price histories.
- Integration tests against real PostgreSQL 16 (`tests/integration/test_pipeline.py`) verify that a truncated PDF and a gate-failing batch leave every gold table byte-for-byte identical, that repeat runs are no-ops, and that an amendment closes the prior SCD2 interval the day before its effective date.
