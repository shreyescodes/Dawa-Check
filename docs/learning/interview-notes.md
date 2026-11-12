# Interview notes

Design questions this project answers, with short answers grounded in files in this repository. Three to five entries are added at the end of each phase.

## Phase 0 — Discovery

### 1. "Why did you spend a phase writing documents before any code?"

Because the product's value depends on data I did not control, and checking was cheap. Phase 0 found that the Jan Aushadhi price list, the centre of the product, cannot be republished without written permission from its publisher, and that no official bulk source of brand prices exists at all. Had I built the pipeline and UI first, both would have been designed around data I could not use. See `docs/phase-0-report.md` (go/no-go memo) and `docs/data-sources.md` (S2, S3).

### 2. "How do you decide whether a data source is usable?"

Four checks per source, recorded with URL and date: does the site's robots.txt allow an automated client, what do its terms say about reuse (quoted verbatim), is the data structured, and can one sample be parsed. For NPPA ceiling prices the answer was a text PDF with a table where 749 of 767 rows parsed with one naive pattern, under a policy that allows reproduction with attribution. For data.gov.in the robots file was `Disallow: /`, so I fetched nothing and recorded that the documented API with a key is the legitimate route. See `docs/data-sources.md`.

### 3. "Your tool can say a price exceeds the legal ceiling. How do you avoid a false accusation?"

By reading the rule itself. The Drugs (Prices Control) Order 2013 gives manufacturers 45 days to bring stock already in the market in line with a new ceiling, lets a product hold its own specifically approved price, and defines MRP as ceiling price plus taxes, where the tax rate changed from 12% to 5% in September 2025. Each of those is a way a naive comparison produces a false flag. The review proposes a 60-day quiet period after any notification, suppression for categories with separate price orders, a dated tax table, and softer wording when the price was typed by the user. See `docs/phase-0/claims-safety-review.md` §2.

### 4. "The model call in your spec used temperature 0. Why did you remove it?"

The current models reject non-default sampling parameters, and the default model also rejects forced tool choice, so both assumptions in the spec were out of date. Structured output now comes from a JSON schema on the response format. I also stopped treating a sampling setting as a source of determinism: the model only transcribes, every line is matched against the database by deterministic code, and the user confirms each line. See `docs/phase-0/ocr-feasibility.md` §2 and ADR-004.

### 5. "What did you find that you were not looking for?"

A government publication called Common Drug Codes for India, which maps 93,911 branded medicines to generic medicines. The spec assumed no official brand-to-composition database existed. I found it through a search for scraped datasets I intended to rule out. I have not read its licence, so it is recorded as a lead with a named next step, not as a solution. See `docs/data-sources.md` ("New") and gate G2 in `docs/PLAN.md`.

## Phase 1 — Foundation

### 1. "What is the difference between a liveness check and a readiness check, and why does it matter?"

Liveness asks whether the process is running. Readiness asks whether it can serve requests right now. If liveness checked the database, a one-minute database outage would make the platform restart every API container: that fixes nothing and slows recovery. Here `/healthz` touches nothing, and `/readyz` runs `SELECT 1` with a two-second limit (`src/dawacheck/api/health.py`). I tested it by stopping the real database: `/healthz` stayed 200, `/readyz` turned into a 503, and it recovered within a second of the database coming back.

### 2. "How do you know your layering rules are actually enforced?"

Three import-linter contracts in `pyproject.toml` run in `make check` and in CI. But a check that can never fail proves nothing. So `tests/arch/test_import_contracts.py` copies the code, plants one forbidden import at a time (five cases, such as `import sqlalchemy` inside `domain`) and requires the matching contract to report it broken. ADR-001 records the rules.

### 3. "This app handles health data. How do you keep it out of your logs?"

By deciding what a log line may contain, and testing each rule (`tests/unit/test_logging.py`, `tests/unit/test_api_request_context.py`). The request log records the route template, such as `/v1/reports/{id}`, never the real path or query string. No client IP address is logged. Tracebacks never include local variables, which could hold text read from a prescription. The web server's own access log is off. One rule came from a failing test: the HTTP client library was logging every full URL, so third-party loggers are now limited to warnings, apart from two that only report start-up and migrations.

### 4. "Why do your migrations run as a separate step instead of when the API starts?"

If every API container migrated on start-up, two containers starting together could both try to change the schema at once. In `docker-compose.yml` a one-shot `migrate` service runs `dawacheck db upgrade`, and the API waits for it to finish successfully. The same release-step pattern carries over to deployment in Phase 9. Every migration is tested up, down and up again against a real PostgreSQL (`tests/integration/test_database.py`).

### 5. "Your Docker build hung. How did you find the cause?"

The build output was piped through `tail`, which prints nothing until the command ends, so a hang looked like silence. I re-ran it writing the full log to a file and read the file while it ran. Every layer was cached except one: a helper image from GitHub's container registry, stuck at 0 of 18 MB. Rather than depend on a second registry, the API image now installs that tool from PyPI, where every other Python dependency already comes from. The lesson: make a slow step observable before guessing at its cause.
