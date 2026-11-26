# DawaCheck — standing orders for Claude Code

> "DawaCheck" is a working name. Read this file fully at the start of every session, then read `docs/SPEC.md` and `docs/PLAN.md` before any non-trivial work. If this file and SPEC.md disagree, SPEC.md wins — and tell the human about the conflict.

## Mission
An open-source, neutral tool for Indian patients: search a medicine or scan a prescription → see same-formulation alternatives (including Jan Aushadhi generics), official NPPA ceiling prices where they exist, and the nearest Jan Aushadhi Kendra. No ads, no cart, no checkout, no seller incentives. Tone: informative and non-adversarial towards doctors, pharmacies and manufacturers.

Secondary goal: this is the owner's public engineering portfolio. Every decision is written down (ADRs), every number is traceable, every claim is tested. Optimise for "a hiring manager can verify the quality in 10 minutes".

## Non-negotiables (violating one is a bug, not a trade-off)
1. **LLM at the edges, deterministic core.** The LLM may only read text from a prescription image (and, offline, assist human-reviewed data curation). It never decides equivalence, prices, savings or safety flags at request time.
2. **Strict equivalence.** Two products are "substitutable" only if ingredient set, strength per unit, dosage form and release type all match (Tier A, SPEC §3). Anything weaker is labelled "different — ask your doctor" or omitted. Therapeutic-class alternatives are never shown.
3. **Traceable numbers.** Every price shown carries source, retrieved_at and effective date, and links to /methodology. No number without provenance.
4. **Truthful, conservative claims.** Say "price spread" / "potential saving". Never say "overcharge" or accuse a named manufacturer or pharmacy. Flag "above NPPA ceiling" only under the rule in SPEC §2. We cannot know what a pharmacy actually charged; never imply we do.
5. **Privacy by default.** Prescription images live in memory only — never written to disk, DB, logs or caches. Strip EXIF. Do not extract or store patient/doctor/clinic identifiers. No accounts in v1. Analytics are cookieless and contain no medicine names. Logs never contain image bytes, extracted text or raw IPs.
6. **Medical safety.** Informational only. No dosing advice. NTI / biologic / device drugs get "talk to your doctor before switching" treatment. Every results view shows the disclaimer.
7. **Polite data acquisition.** Honour robots.txt and each source's terms; identify with a User-Agent + contact URL; ≤1 request/second; conditional GET + caching; store raw snapshots with SHA-256. Never reverse-engineer private mobile-app APIs. Never scrape commercial pharmacy catalogues.
8. **Cost safety.** The OCR endpoint is protected by Turnstile, per-client limits, a global daily USD budget and a kill-switch. Budget exhaustion degrades to manual search; it never takes the site down.
9. **No secrets in git.** `.env.example` only; gitleaks in CI and pre-commit.

## Decided stack (change only via an ADR)
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.0 async, Alembic, Pydantic v2, pydantic-settings, structlog. Tooling: uv, ruff, mypy --strict, pytest (+ hypothesis, schemathesis), import-linter.
- **Data:** PostgreSQL 16 with `pg_trgm`, `unaccent`, PostGIS (fallback: `earthdistance`). Redis only behind `Cache` / `RateLimiter` interfaces, with in-memory implementations for dev and tests.
- **Frontend:** Next.js (App Router), TypeScript strict, Tailwind, next-intl (en + hi), React Query, Playwright, axe, Lighthouse CI. Package manager: pnpm.
- **Pipeline:** Python CLI (Typer) inside the same package as the API (modular monolith). Scheduled by GitHub Actions. No Airflow, no Celery in v1.
- **Infra:** Docker (multi-stage, non-root), docker-compose for local. Hosting is decided by ADR-003 (default: Vercel + managed container host + managed Postgres + Cloudflare).

## Architecture rules
- Modular monolith. Layers: `domain` (pure, no I/O) ← `ingest` / `services` ← `api`. `domain` imports nothing from the other project layers. Enforced by import-linter contracts in CI.
- Money and quantities use `Decimal`, never float. Prices are stored per pack AND per unit.
- All times UTC. All external I/O sits behind an interface (`VisionExtractor`, `SearchProvider`, `Cache`, `RateLimiter`, `Geocoder`) so tests use fakes.
- HTTP errors are RFC 9457 problem+json. API is versioned under `/v1`. OpenAPI is the contract; the TypeScript client is generated from it.
- Only mappings with `mapping_source` in {official_list, curated_csv} may drive Tier A substitutions. Parser-inferred mappings go to the review queue.

## Repo layout
`apps/web` · `src/dawacheck/{domain,ingest,services,api,ocr,cli}` plus infrastructure `src/dawacheck/{core,db}` (settings, logging, engine, migrations; see ADR-001) · `tests/{unit,arch,integration}` · `data/{fixtures,curation}` · `docs/{SPEC.md,PLAN.md,adr/,eval/,runbook.md,methodology.md,data-sources.md,threat-model.md,learning/}` · `infra/` · `.github/workflows/` · `prompts/` (versioned LLM prompts) · `analysis/` (reproducible published statistics)

## Commands (keep this section true — update it whenever a command changes)
All commands run from the repository root. `make help` prints this list from the Makefile.

| Command | What it does |
|---|---|
| `make setup` | `uv sync`, `pnpm install` for the web app, install the pre-commit hooks |
| `make dev` | Whole stack in Docker: db → migrate → api (http://localhost:8010) → web (http://localhost:3000) |
| `make down` | Stop the stack; the database volume is kept |
| `make check` | ruff check, ruff format check, `mypy --strict`, import-linter contracts, unit + architecture tests, domain branch coverage ≥ 90% |
| `make fmt` | Auto-fix lint findings and format |
| `make db-up` | Start only PostgreSQL (localhost:55432) and create the `dawacheck_test` database |
| `make test-int` | Integration tests against that PostgreSQL. Never skipped: they fail if it is unreachable |
| `make test-all` | Every test with the 80% coverage floor. This is what CI's integration job runs |
| `make db-reset` | Drop and rebuild the local schema. Refuses outside `APP_ENV=local\|test` |
| `make web-check` | Web lint, type check (`next typegen && tsc`) and production build |
| `make eval` | Run the 16-case synthetic OCR evaluation harness in offline fixture mode (`dawacheck eval run --mode live` benchmarks Anthropic models once `ANTHROPIC_API_KEY` is set) |
| `make pipeline SOURCE=…` | Run the data pipeline for one source (e.g. `make pipeline SOURCE=nppa PIPELINE_FLAGS=--offline`). Jan Aushadhi exits 2 until gate G1 clears |
| `make api-client` | Export `tests/golden/openapi.json` and regenerate `apps/web/lib/api/schema.d.ts` via `openapi-typescript` |
| `make bench-search` | Run the 10× synthetic corpus PostgreSQL search benchmark (`analysis/bench_search.py`, ADR-002) |

Direct tools: `uv run dawacheck --help` (CLI), `uv run dawacheck pipeline status` (freshness and counts), `uv run dawacheck curation validate` (validate `data/curation/*.csv`), `uv run dawacheck curation load` (sync curation CSVs to PostgreSQL), `uv run dawacheck stores ingest-pincodes --file <csv>` / `ingest-kendras --file <csv>` / `geocode` (offline store ingestion & geocoding), `uv run python -m dawacheck.api.openapi --out tests/golden/openapi.json` (export OpenAPI snapshot), `uv run pytest tests/unit/test_x.py -k name` (one test), `uv run pre-commit run --all-files` (all hooks). After a deliberate parser change, `UPDATE_GOLDEN=1 uv run pytest tests/unit/domain/test_nppa_fixture.py` regenerates the list of NPPA rows the parsers cannot read; review its diff.

Local ports are deliberately non-default (db 55432, api 8010) so they do not clash with other projects or a system PostgreSQL; override with `DAWACHECK_DB_PORT`, `DAWACHECK_API_PORT`, `DAWACHECK_WEB_PORT`.

## How to work
- **Plan before editing** anything that touches more than one file: restate scope → list files → list tests → implement → run `make check` → report.
- **Never claim "done" without running the verification commands** and showing their real output. A failing or skipped test is not done. No `# type: ignore`, `xfail` or `skip` without a comment explaining why plus a linked TODO.
- **Real-world facts are verified, not recalled.** Data-source formats and URLs, legal/regulatory rules, GST rates, prices, model names and API features: fetch the primary source, record it in `docs/data-sources.md` or the relevant ADR, and mark anything unverified `TODO(verify)`. If you cannot verify, say so plainly and surface it to the human.
- **Decide, record, move on.** Any choice with trade-offs gets an ADR (context, options, decision, consequences) in `docs/adr/`. Ask the human only for: secrets/accounts, spend, legal or medical judgement calls, and irreversible actions.
- **Small commits**, conventional commit messages, one logical change each. Never rewrite pushed history.
- **Tests first for the domain core.** Property-based tests for parsers and the matcher; golden tests for savings maths.
- **Context hygiene.** Keep this file under ~200 lines; detail belongs in `docs/`. At the end of each phase: update `docs/PLAN.md` status, write `docs/phase-N-report.md` (built, decided, verified, known gaps) and add 3–5 entries to `docs/learning/interview-notes.md` (design questions the phase answers, with crisp answers).
- **The owner is new to production operations.** When you implement anything operational (deployment, TLS, env/secrets, migrations, backups, monitoring), add a short plain-language explainer to `docs/learning/production-101.md`: what it is, why it exists, how we did it, how it fails.

## Definition of done (every phase)
Work on a branch with green CI · tests added at the right level · docs and ADRs updated · `make check` output shown · no `TODO(verify)` left silently · phase report written.
