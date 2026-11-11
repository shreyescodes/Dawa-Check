# ADR-001: One Python package, layered, instead of several services

- **Status:** Proposed (Phase 0). Accepted or changed in Phase 1.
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

## Evidence

No measurement is involved; this follows from the team size and budget in SPEC §12 and §17. The decision is revisited if two people work on the backend at once or if OCR needs its own scaling.
