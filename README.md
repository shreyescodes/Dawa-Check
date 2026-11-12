# DawaCheck

> **Status: early development.** "DawaCheck" is a working name. The project skeleton runs end to end, but **there are no product features yet**. Nothing here should be used to make a decision about a medicine.

An open-source, ad-free companion to the Indian government's own medicine-price tools. The goal is to read a prescription, show the exact same-formulation Jan Aushadhi option and the official NPPA ceiling price where one exists, and give the patient a card to show the pharmacist, in English or Hindi. It sells nothing: no cart, no ads, no affiliate links.

This is not a first of its kind. NPPA's [Pharma Sahi Daam](https://nppaipdms.gov.in/NPPA/PharmaSahiDaam/searchMedicine) already shows ceiling prices, and other tools read prescriptions. What no tool we found does is combine a strict same-formulation match, the official ceiling price and a pharmacist card in one neutral place. The evidence is in [docs/phase-0/competitive-check.md](docs/phase-0/competitive-check.md).

**Informational only. Not medical advice.** Talk to your doctor or pharmacist before changing any medicine.

## What exists today

| Piece | State |
|---|---|
| API | Health endpoints only: `/healthz` (process is up) and `/readyz` (database answers) |
| Database | PostgreSQL 16 with a migration baseline; no tables yet |
| Web | One page that shows whether the API and database are ready |
| Data | One official NPPA ceiling-price notification, kept as a test fixture |
| Checks | Lint, strict types, architecture contracts, unit and integration tests, CI |

The plan, phase by phase, is in [docs/PLAN.md](docs/PLAN.md).

## What it will and will not do

| Will | Will not |
|---|---|
| Show same-formulation alternatives: same ingredient, strength, dosage form and release type | Suggest a different medicine for the same condition |
| Show the NPPA ceiling price for scheduled medicines, with its source | Say or imply that anyone overcharged |
| Read a prescription photo, then ask you to confirm every line | Store your prescription, or keep an account for you |
| Locate Jan Aushadhi Kendras | Sell, advertise or earn commission |
| Explain every number and rule on a public methodology page | Give dosing or interaction advice |

## Run it locally

You need [Docker](https://docs.docker.com/get-docker/), [uv](https://docs.astral.sh/uv/), [pnpm](https://pnpm.io/installation) and Make.

```bash
make setup      # install Python and web dependencies and the git hooks
make dev        # start everything: web on http://localhost:3000, API on http://localhost:8010
```

Other commands:

```bash
make check      # lint, format check, strict types, architecture contracts, unit tests
make test-int   # integration tests against a real PostgreSQL
make web-check  # web lint, type check and production build
make db-reset   # drop and rebuild the local database schema
make help       # the full list
```

The local database listens on port 55432 and the API on 8010, so they do not collide with a PostgreSQL or another project already on your machine. Copy `.env.example` to `.env` only if you want to change a default.

## How it is built

```mermaid
flowchart LR
  WEB["Next.js web app"] -->|HTTP, OpenAPI| API
  subgraph Backend [One Python package]
    API["api / cli"] --> SVC["services / ingest / ocr"]
    SVC --> DOM["domain<br/>pure rules, no I/O"]
  end
  API --> PG[("PostgreSQL 16")]
```

- **The rules are pure.** Everything that decides equivalence, prices or savings lives in `domain`, which may not import a database, HTTP or logging library. Automated contracts fail the build if it does ([ADR-001](docs/adr/001-modular-monolith.md)).
- **The language model only reads.** It transcribes a prescription image. Deterministic code decides everything else, and the user confirms each line.
- **Privacy by default.** Logs never contain client addresses, query strings, raw URL paths or the contents of variables. Tests enforce each of these.

## Documents

| Document | What it covers |
|---|---|
| [docs/SPEC.md](docs/SPEC.md) | Product and technical specification |
| [docs/PLAN.md](docs/PLAN.md) | Phases, gates and current status |
| [docs/data-sources.md](docs/data-sources.md) | Every data source: where it is, its terms, and whether we may reuse it |
| [docs/adr/](docs/adr/README.md) | Architecture decisions and their evidence |
| [docs/risks.md](docs/risks.md) | Risk register |
| [docs/phase-0-report.md](docs/phase-0-report.md), [docs/phase-1-report.md](docs/phase-1-report.md) | What each phase built, decided and verified |
| [docs/learning/production-101.md](docs/learning/production-101.md) | Plain-language notes on running software in production |

## Data and licence

- **Code:** [Apache-2.0](LICENSE).
- **NPPA material** is reproduced with attribution under NPPA's copyright policy; see [NOTICE](NOTICE) and [docs/data-sources.md](docs/data-sources.md).
- **Jan Aushadhi data is not in this repository.** Its publisher requires written permission before reproduction, and that permission has not yet been obtained.
- The licence for data this project authors is not yet decided ([ADR-005](docs/adr/005-licences.md)).
