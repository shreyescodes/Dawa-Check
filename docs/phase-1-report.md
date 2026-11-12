# Phase 1 report — Foundation

Dates: 2026-11-12 to 2026-11-13. Branch: `phase-1-foundation`, pull request #2.

Phase 1 builds the walking skeleton: the project's structure, tooling, health endpoints, database migrations, tests and CI, proven to work end to end. **It contains no product features**, by design.

## Acceptance criteria

From the Phase 1 row of `docs/PLAN.md`.

| Criterion | Status | Evidence |
|---|---|---|
| Repo layout per the standing orders | ✅ | `src/dawacheck/{domain,ingest,services,api,ocr,cli}` plus `core` and `db` (see Decided, item 1) |
| `make setup`, `dev`, `check`, `test-int`, `db-reset` work | ✅ | Verified section; `make setup` and `make check` also on a fresh clone |
| `docker compose up` serves `/healthz` and `/readyz` | ✅ | Verified section |
| Alembic baseline | ✅ | `src/dawacheck/db/migrations/versions/0001_baseline.py`; tested up, down and up |
| structlog with request IDs | ✅ | `src/dawacheck/core/logging.py`, `src/dawacheck/api/middleware.py` |
| import-linter contracts fail on a planted violation | ✅ | `tests/arch/test_import_contracts.py`, five planted violations |
| pre-commit with ruff, mypy and gitleaks | ✅ | `.pre-commit-config.yaml`; all 11 hooks pass |
| CI green on a pull request | ✅ | Pull request #2, run 43285709942: all five jobs passed on the first run (Verified section) |
| ADR-001 accepted | ✅ | `docs/adr/001-modular-monolith.md` |

## Built

| Piece | Where | What it does |
|---|---|---|
| Settings | `src/dawacheck/core/config.py` | Reads the environment. Staging and production refuse to start without an explicit `DATABASE_URL`. The password never prints |
| Logging | `src/dawacheck/core/logging.py` | One JSON line per event, UTC. No traceback locals; third-party libraries limited to warnings; web server access log off |
| Request context | `src/dawacheck/api/middleware.py` | A request ID on every response and log line. Logs the route template, never the path, query string or client address |
| Errors | `src/dawacheck/api/problem.py` | RFC 9457 problem+json for 404, 405, 422, 500 and 503. Never a stack trace or an echo of user input |
| Health | `src/dawacheck/api/health.py` | `/healthz` touches nothing; `/readyz` runs `SELECT 1` with a 2-second limit |
| App factory | `src/dawacheck/api/app.py`, `asgi.py` | Dependencies are passed in, so tests use fakes. Interactive docs only in local development. `/v1` prefix reserved |
| Database | `src/dawacheck/db/` | Async engine with a 5-second statement timeout; Alembic baseline enabling `pg_trgm` and `unaccent` |
| CLI | `src/dawacheck/cli/main.py` | `dawacheck db upgrade / downgrade / reset`. `pipeline` and `eval` exist but exit with code 2 until Phases 3 and 6 |
| Architecture contracts | `pyproject.toml` | Three import-linter contracts (ADR-001) |
| Tests | `tests/unit`, `tests/arch`, `tests/integration` | 63 unit and architecture tests, 8 integration tests |
| Web | `apps/web` | Next.js 16 page that reports whether the API and database are ready. All strings in `app/copy.ts` |
| Containers | `infra/docker/`, `docker-compose.yml` | Multi-stage, non-root images. Compose runs db → migrate (one-shot) → api → web; Redis as an unused opt-in profile |
| CI | `.github/workflows/ci.yml` | Backend checks, integration tests with an 80% coverage floor, web checks, a full-stack smoke test, a gitleaks history scan. Actions pinned to commits |
| Repository hygiene | `.pre-commit-config.yaml`, `.github/dependabot.yml`, `.github/pull_request_template.md` | Hooks on every commit; weekly dependency updates; the review checklist |
| Documents | `README.md`, `NOTICE`, `LICENSE`, `docs/adr/008-monorepo-tooling.md`, `docs/learning/production-101.md` | Plus the command list in the standing orders and five interview notes |

Main versions: Python 3.12.16, FastAPI 0.162.5, SQLAlchemy 2.1.8, Alembic 1.20.1, Pydantic 2.14.3, structlog 26.1.0; Node 26.13.1, pnpm 12.18.0, Next.js 16.4.6, React 19.3.0, TypeScript 5.9.3; PostgreSQL 16. Exact versions are in `uv.lock` and `apps/web/pnpm-lock.yaml`.

## Decided

| # | Decision | Why |
|---|---|---|
| 1 | Two infrastructure packages, `core` and `db`, beside the six layers | Settings, logging and the engine need a home that `domain` may not import. A third contract stops them importing upwards. ADR-001 and the standing orders' layout line were updated |
| 2 | Local ports 55432 (database) and 8010 (API) instead of 5432 and 8000 | A PostgreSQL 18 installed on the owner's Mac holds 5432, and another local project holds 8000. Each port can be overridden |
| 3 | `httpx2` as the test client's HTTP library | Starlette 1.10 deprecates `httpx` in its test client, and the suite treats warnings as errors |
| 4 | Third-party loggers limited to warnings, except server start-up and migrations | Found by a failing test: the HTTP client library logged every full URL, query string included |
| 5 | The API image installs `uv` from PyPI | Copying it from GitHub's container registry stalled at 0 bytes from this network. One registry for all Python tooling is simpler anyway |
| 6 | PostGIS waits for Phase 5 | Nothing uses it until stores arrive |
| 7 | Integration tests are never skipped | A green run must mean the database path was exercised; an unreachable database is a failure |
| 8 | Coverage is measured by file path | Alembic loads migration files under its own module names, so measuring by package reported them as never run |
| 9 | ADR-008: uv and pnpm behind one Makefile, no monorepo tool | CI calls the same `make` targets as a developer, so a local pass and a CI pass mean the same thing |

Owner decisions from the Phase 0 review, applied at the start of this phase: the conditional go; savings computed from an MRP the patient types; the four safeguards on the above-ceiling rule; the five smaller spec edits; Apache-2.0 for code; CI on GitHub. See `docs/phase-0-report.md`.

**Tooling installed on the owner's Mac** (gate G6), with the owner's approval: uv 0.13.7 and Python 3.12.16 under the home folder; pnpm 12.18.0 and Node 26.13.1 under `~/Library/pnpm`; two PATH blocks appended to `~/.zshrc`, nothing removed; no administrator password used. The GitHub CLI was already present.

**Repository history** (2026-11-13, at the owner's request): every commit was rewritten to be authored by `shreyescodes` with the GitHub no-reply address, and co-author trailers were removed. File contents are unchanged: the tree hash of every branch tip is identical before and after. A backup of the old history is kept outside the repository on the owner's machine. GitHub still shows the original commits on the page of pull request #1, which it keeps for merged pull requests.

## Verified

Real output, run on the owner's Mac.

**`make check` on a fresh clone** of the branch:

```
All checks passed!
66 files already formatted
Success: no issues found in 41 source files
Contracts: 3 kept, 0 broken.
======================= 63 passed, 8 deselected in 6.90s =======================
```

**`make test-all`** (unit, architecture and integration, PostgreSQL 16):

```
Required test coverage of 80% reached. Total coverage: 96.69%
============================== 71 passed in 3.13s ==============================
```

**`make web-check`**: ESLint passed; `next typegen && tsc --noEmit` passed; `next build` compiled successfully and reported `/` as a partial prerender, with the status line streamed per request.

**`make db-reset`**: the migration log ran down and up, then printed `Database reset.`

**The running stack** (`docker compose up --detach --wait`):

```
HTTP/1.1 200 OK            GET /healthz   {"status":"ok"}   cache-control: no-store
HTTP/1.1 200 OK            GET /readyz    {"status":"ready"}
web page: "API and database are ready."
api uid: 10001  web uid: 1000
```

**Database stopped, then restarted**:

```
healthz: 200
HTTP/1.1 503 Service Unavailable   content-type: application/problem+json
{"type":"about:blank","title":"Service Unavailable","status":503,
 "detail":"A required dependency is not available.","request_id":"..."}
web page: "The API is running, but its database is not ready."
readyz: 200 (after 1 s)
```

**API logs after those tests**: 18 lines; 0 contain the query text that was sent; 0 contain an IP address.

**`pre-commit run --all-files`**: all 11 hooks passed.

**gitleaks over every branch**: `11 commits scanned ... no leaks found`.

**GitHub Actions**, pull request #2, [run 43285709942](https://github.com/shreyescodes/Dawa-Check/actions/runs/43285709942) on commit `3cf2314`. All five jobs passed on the first run:

| Job | Time | Key output from the log |
|---|---|---|
| Backend | 30 s | `All checks passed!` · `66 files already formatted` · `Success: no issues found in 41 source files` · `Contracts: 3 kept, 0 broken.` · `63 passed, 8 deselected` |
| Integration (PostgreSQL 16) | 34 s | `Required test coverage of 80% reached. Total coverage: 96.69%` · `71 passed` |
| Web | 52 s | `Types generated successfully` · `Compiled successfully` · `/` built as a partial prerender |
| Stack | 71 s | `dawacheck-api-1 Healthy` · `dawacheck-web-1 Healthy` · `{"status":"ok"}{"status":"ready"}` · page check and non-root checks passed |
| Secret scan | 11 s | `10 commits scanned` · `no leaks found` |

## Known gaps

- `make dev` rebuilds and runs containers. There is no hot-reload mode for day-to-day editing yet.
- Make is not available on Windows by default; Windows contributors need WSL. To be noted in `CONTRIBUTING.md`.
- The web image is 429 MB and has no health check of its own. Compose waits only until it is running, and the CI smoke test retries instead.
- `/v1` has no endpoints. The OpenAPI snapshot test and the generated TypeScript client arrive with the first endpoints in Phase 4.
- **Branch protection on `main` is not set.** SPEC §14 asks for it. It is a repository setting, so it needs the owner's go-ahead.
- Dependabot is configured but has not yet opened a pull request, so its configuration is unproven.
- The first commit after `make setup` is slow while the gitleaks hook builds itself.
- Docker Desktop must be running for `make dev`, `make test-int` and `make db-reset`.

Phase 0 items still open (gates G1–G5 and G8, the hosting budget, the data licence, zero data retention and the pipeline's contact URL) are unchanged; see `docs/PLAN.md`.

## Next

Phase 2, the domain core: the parsers, the same-formulation matcher, the savings arithmetic and the above-ceiling rule, all as pure functions with property-based tests. Nothing blocks it.
