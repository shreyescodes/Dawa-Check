# ADR-001: One Python package, layered, instead of several services

- **Status:** Accepted (Phase 1, 2026-11-12). The contracts below are in `pyproject.toml` and run in `make check` and CI.
- **Date:** 2026-11-11

## Context

The backend has four jobs: pure matching and pricing rules, a data pipeline, a read API, and prescription OCR. One part-time maintainer builds and runs it on a budget of ₹2,000 a month. The matching rules are the part a wrong answer hurts most, so they must be testable without a database or a network.

## Options

| Option | For | Against |
|---|---|---|
| A. One package with enforced layers (`domain` ← `ingest` / `services` ← `api`), one container for the API, the pipeline run as a CLI from the same image | One deploy, one version of the rules shared by pipeline and API, cheap to host, simple local setup | Layer boundaries exist only if a tool enforces them |
| B. Separate services for API, pipeline and OCR | Independent scaling and deploys | Three deploys and a shared-library versioning problem for one person; the rules could drift between pipeline and API |
| C. One package with no enforced structure | Fastest start | Database and HTTP calls leak into the rules; the rules stop being unit-testable |

## Decision

Option A. `domain` contains no I/O and imports nothing from the other layers. `import-linter` contracts in CI fail the build when that is violated. The pipeline is a Typer CLI in the same package, scheduled by GitHub Actions. The web front end is a separate Next.js app that talks to the API only through the generated OpenAPI client.

## Consequences

- The equivalence and savings rules can be property-tested as pure functions.
- Pipeline and API cannot disagree about a rule, because they import the same code.
- OCR load cannot be scaled separately from read traffic. This is acceptable in v1 because OCR is capped by a concurrency limit and a daily budget; ADR-011 revisits it if OCR moves to a queue.
- A layer violation is a CI failure, not a review comment.

## As built in Phase 1

The package has the six layers CLAUDE.md lists plus two infrastructure packages that CLAUDE.md did not name: `core` (settings, logging) and `db` (engine, migrations). They sit beside the layers: `api`, `cli`, `services` and `ingest` may use them, `domain` may not, and they may not import upwards.

Three import-linter contracts enforce this:

| Contract | Rule |
|---|---|
| Layers | `api`, `cli` → `services`, `ingest`, `ocr` → `domain`. Imports only point downwards |
| Domain is pure | `domain` imports no database, HTTP, logging or CLI library, and neither `core` nor `db` |
| Infrastructure does not reach upwards | `core` and `db` import nothing from `api`, `cli`, `services`, `ingest` or `ocr` |

A contract that cannot fail proves nothing. `tests/arch/test_import_contracts.py` copies the code, plants one violation at a time (five cases) and asserts that the matching contract reports `BROKEN`.

## Evidence

No measurement is involved; this follows from the team size and budget in SPEC §12 and §17. The decision is revisited if two people work on the backend at once or if OCR needs its own scaling.

Phase 1 output of `uv run lint-imports`: "Analyzed 46 files, 70 dependencies ... Contracts: 3 kept, 0 broken."
