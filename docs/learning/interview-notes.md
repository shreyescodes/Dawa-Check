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

## Phase 2 — Domain core

### 1. "How do you make sure the app never suggests a dangerous substitute?"

Substitution is a strict equivalence relation on five attributes: ingredients, strength per unit, dosage form, release type and a stated route. Property-based tests check that it really is reflexive, symmetric and transitive, that a product is never its own alternative, and that every alternative has exactly the same ingredients, so a therapeutic-class swap is impossible by construction. Only formulations from an official list or a reviewed curation file take part at all. Where the spec was silent I chose the safer reading and wrote it down for a pharmacist: release labels are never merged, an unstated route is never matched (`src/dawacheck/domain/matching.py`, `docs/methodology.md`).

### 2. "Why exact fractions and Decimal instead of floats?"

Because 30 mg in 5 ml must equal 6 mg per ml exactly, and 10 mg in 3 ml must have one canonical key even though it never terminates as a decimal. Strengths are compared as exact fractions, money is `Decimal` kept to 4 places like the database, and display rounding is symmetric so a saving of −x always shows as minus the saving of x. A test walks the domain's syntax tree and fails on any float, and is proven against planted examples (`tests/arch/test_no_float_in_domain.py`).

### 3. "How do you avoid falsely saying a price breaks the law?"

The rule only fires when every condition from the price-control order holds: scheduled formulation, exact unit match, the ceiling in force on that date and notified at least 60 days earlier (the law allows 45), no injections or separately priced products, an MRP under a year old, and a price strictly above ceiling × (1 + GST on that date) × 1.01. Each condition has a test showing that it alone prevents a flag, plus tests at day 59 and 60, at the exact limit, and on both sides of the September 2025 GST change (`tests/unit/domain/test_ceiling.py`).

### 4. "How did you test a parser on messy real data without overstating coverage?"

I ran it over all 767 rows of a real NPPA notification. A test requires every serial number from 1 to 767 to be accounted for, and the 95 rows it cannot read are written to a committed file with the reason, so any change shows up in review. That test caught a bug in my own test harness, not the parser: wrapped names put text before the row number. I only added vocabulary that reads text exactly as written, never anything that would make two products match.

### 5. "How do you keep documentation from drifting away from the code?"

Each rule has an ID and a plain statement in `src/dawacheck/domain/rules.py`. The methodology page repeats each statement word for word and cites the tests that prove it. A test fails if a rule is missing or reworded, or if a cited test does not exist. I checked that it fails by deleting a rule from the page.

## Phase 3 — Data pipeline

### 1. "How do you stop a corrupted government PDF from breaking live ceiling prices?"

With three layers of defence (`src/dawacheck/ingest/nppa/extract.py`, `gates.py`, `promote.py`, ADR-007). First, the PDF extractor enforces a schema contract: expected `S.O.` number, 7-column header `(1)..(6b)`, 8 drawn column grid lines, contiguous serials `1..N`, and the `Notes:` terminator — a truncated PDF fails before silver parsing even starts. Second, ten quality gates run before any write to gold (positive prices, unit-calibrated price bands, no duplicate `(formulation, unit)`, complete row accounting `parsed + queued == rows_in`, and a ±10% row-count delta check against the previous promoted run). Third, gold promotion happens in one PostgreSQL transaction while bronze and failed `ingest_run` rows commit in separate transactions, so a failure rolls back gold cleanly without erasing the audit log. An integration test (`tests/integration/test_pipeline.py`) snapshots every gold table before running a truncated PDF and an outlier-price batch and asserts gold is byte-for-byte identical afterwards.

### 2. "Why read PDF drawing rectangles instead of running regexes on extracted text?"

In Phase 2, flat text extraction had no column delimiter between `Medicines` and `Dosage form and strength`. When rows wrapped across lines, dosage-form modifiers (`Conventional/Effervescent/Dispersible/`, `Inhalation (`) leaked into the medicine name. Inspecting the PDF content streams revealed that all three 2026 NPPA Gazette PDFs draw exact rectangular borders (`re` operators) for all 7 columns. Extracting text inside those cell bounding boxes parsed all 911 rows (767 + 138 + 6) with 100% contiguous serials and zero column leakage — and immediately surfaced a real Phase 2 domain bug: `MDI` and `DPI` inhalers had been merged into one `inhaler` form, causing Budesonide MDI (₹2.08/dose) and DPI (₹3.41/dose) to collide. Separating them in `domain/forms.py` eliminated every duplicate and prevented an unsafe MDI↔DPI substitution.

### 3. "Why SCD2 rows inside one transaction instead of a versioned release pointer?"

Rule R1 requires comparing an MRP against the ceiling price valid *on that MRP's date* and verifying a 60-day transition window since notification (`domain/ceiling.py`), so overwriting prices in place would break legal accuracy. A versioned release pointer would duplicate unchanged rows on every single-drug amendment and add a release filter to every API query for a corpus of ~1,000 scheduled formulations. SCD2 keeps history natural, a PostgreSQL partial unique index (`WHERE valid_to IS NULL`) enforces one active ceiling at the database level, and Hypothesis property tests (`tests/unit/ingest/test_scd2.py`) prove the transition logic never creates gaps or overlaps and is strictly idempotent. See ADR-007.

### 4. "Why use a hand-maintained notification manifest instead of scraping NPPA's circulars page?"

NPPA's `robots.txt` returns HTTP 403, so our politeness rule (CLAUDE.md rule 7) treats the site as document-level fetches only, never automated crawling. Listing each Gazette notification in `data/sources/nppa.csv` with its URL, S.O. number, notification date and effective date means every new order is human-reviewed in git, conditional GET (`If-None-Match` / `If-Modified-Since`) avoids re-downloading unchanged PDFs, and a weekly GitHub Actions workflow (`.github/workflows/pipeline.yml`) checks the listed documents for drift and opens an issue if anything breaks. See ADR-015.

## Phase 4 — Public read API

### 1. "Why keep search in PostgreSQL instead of adding Elasticsearch, Meilisearch or Typesense?"

Because the benchmark said PostgreSQL is more than fast enough, and avoiding a second stateful service removes a sync pipeline, a failure mode and a hosting bill (`docs/adr/002-search-engine.md`). We kept search behind a `SearchProvider` protocol (`src/dawacheck/services/ports.py`) and built `analysis/bench_search.py` to seed a 10× synthetic corpus (7,500 formulations and 15,000 products). Every one of our 26 golden queries (typos like `paracetmol 500`, joined words like `dolo650`, combinations, MDI/DPI inhalers) hits the top 3, and sustained 50 rps load measures **p50 10.05 ms / p95 40.57 ms** against a 150 ms budget. `EXPLAIN ANALYZE` also paid off directly: disabling `pg_trgm` `%>` for ≤ 4-character tokens (where 5 trigrams caused wide fan-out) cut `dolo650` from 50.06 ms to 0.20 ms.

### 2. "How do you prove your API has no N+1 query bugs?"

By batching every lookup with `IN` clauses in `src/dawacheck/services/catalog.py` (fetching candidate formulations with identical ingredient sets in one `GROUP BY / HAVING` query, then bulk-loading their components, trusted products, active prices and salt equivalences) and **testing the SQL query count directly**. In `tests/integration/test_api_and_search.py`, a SQLAlchemy `before_cursor_execute` listener counts queries for `/v1/products/{id}/alternatives` and `/v1/analysis`, inserts 15 more products on the same formulation, and asserts the SQL query count stays identically constant.

### 3. "How do you stop your API contract, server implementation and TypeScript frontend from drifting apart?"

Three automated checks tie them together. First, `tests/unit/test_openapi_and_contracts.py` asserts live OpenAPI JSON matches the committed golden snapshot `tests/golden/openapi.json`. Second, Schemathesis fuzzes every operation in-process against that schema (using a custom `dawacheck-cursor` Hypothesis strategy so pagination cursors are genuinely exercised) — during Phase 4 it immediately caught a real gap where sending malformed JSON bytes to `POST /v1/analysis` returned HTTP `400` before `400` was documented in `PROBLEM_RESPONSES`. Third, `make api-client` generates `apps/web/lib/api/schema.d.ts` via `openapi-typescript`, wrapped by `apps/web/lib/api/client.ts`, and CI's `web` job runs both a zero-diff check on `schema.d.ts` and `tsc --noEmit`.

### 4. "How does `POST /v1/analysis` compute savings and ceiling checks without storing or leaking health data?"

It is strictly stateless (`src/dawacheck/services/analysis.py` + `src/dawacheck/api/v1/analysis.py`): the user's pack MRP, quantity and dates live only for the request, never touch a database write, and the response sends `Cache-Control: no-store` so CDNs and browsers never cache it. All ceiling checks pass `MrpSource.USER_ENTERED` to the pure domain rule R1 so user-typed prices always get the softer "re-check your pack" notice (and only show the Pharma Jan Samadhan helpline when `pack_confirmed=True`). Request logs still record only route templates (`/analysis`), error responses strip Pydantic's `input`/`ctx` fields so user strings are never echoed, and rate limiting hashes client IPs with a secret salt (`RATE_LIMIT_SALT`) in memory before counting (`src/dawacheck/api/rate_limit.py`).

### 5. "Why serialize every rupee amount as a JSON string instead of a JSON number?"

Because JavaScript `number` is IEEE-754 double-precision float, and a price read from PostgreSQL `NUMERIC(12, 4)` through Python `Decimal` loses exactness the moment JSON decodes it into a float in the browser (`0.1 + 0.2 !== 0.3`). Every monetary field in `src/dawacheck/api/v1/schemas.py` uses `MoneyStr` (`pattern=r"^-?\d+(?:\.\d{1,4})?$"`, e.g. `"8.1100"` or display `"126.00"`), so `openapi-typescript` generates `string` types in `apps/web/lib/api/schema.d.ts` and neither side ever introduces float rounding error.

## Phase 5 — Stores (Kendra locator)

### 1. "Why did you choose PostgreSQL `earthdistance` over PostGIS, and when would you switch?"

Because our v1 query is strictly point-radius nearest-neighbour search over ~10,000–15,000 stores, and official `postgis/postgis` Docker images still build primarily for `amd64` (requiring Rosetta emulation or third-party images on Apple Silicon), whereas official `postgres:16` includes `cube` + `earthdistance` natively on both ARM64 and AMD64 with zero extra Python/C dependencies (`docs/adr/013-geocoder-and-geo-queries.md`). A GiST index on `ll_to_earth(lat, lng)` accelerates `earth_box(...)` bounding-box pruning (`EXPLAIN ANALYZE` verified in `tests/integration/test_stores_and_geo.py`), and spherical error vs WGS84 is under 30 m at 10 km. If v2 ever needs polygon queries (district/ward containment), an additive PostGIS `geography(Point, 4326)` column drops in without changing `/v1/stores/*`.

### 2. "Why prohibit calling Nominatim at request time — or even in batch against the public server?"

Two reasons: reliability/privacy and policy. Geocoding at request time adds third-party latency, a failure mode and a per-request cost to user searches, and OSMF's Nominatim Usage Policy explicitly forbids bulk automated geocoding against `nominatim.openstreetmap.org`. Our `Geocoder` protocol (`src/dawacheck/ingest/stores/geocode.py`) runs strictly offline via `dawacheck stores geocode`: stores default to zero-network `PincodeCentroidGeocoder` (`confidence=0.500`), `HttpNominatimGeocoder` hard-blocks `nominatim.openstreetmap.org` (`BlockedGeocoderHostError`) so only self-hosted or licensed endpoints can run batch refinement, and every result must pass both India's bounding box and a 150 km pincode-centroid drift check before touching gold.

### 3. "How do you prove user GPS coordinates are never stored and never leaked in logs?"

Three tested controls (`tests/unit/test_api_stores.py`, `tests/integration/test_stores_and_geo.py`). First, `GET /v1/stores/nearby` sends `Cache-Control: no-store` so CDNs never cache coordinate query strings. Second, the integration test attaches a SQLAlchemy `before_cursor_execute` listener and asserts zero `INSERT`/`UPDATE`/`DELETE` SQL statements execute during `/nearby` requests. Third, `RequestContextMiddleware` logs only the route template (`/stores/nearby`), `problem+json` validation errors drop Pydantic's `input`/`ctx` fields, and `PostgresStoreService.find_nearby` passes coordinates through `truncate_coords_for_log` (`ROUND_DOWN` to 2 decimal places, ~1.1 km grid) — tested with both Hypothesis property tests and exact log assertions proving `"12.971599"` never appears while `"12.97"` does.

### 4. "How do you keep dirty coordinates in government CSVs from breaking the locator?"

With defence in depth at parse, gate, database and geocode time. `parse_kendras_csv` and `parse_pincodes_csv` validate every row against India's bounding box (`6.5°–37.5° N`, `68.0°–97.5° E`) and the Indian 6-digit pincode regex (`^[1-9][0-9]{5}$`), routing `(0, 0)` placeholders, swapped `(lng, lat)` or missing fields to `match_review_queue`. Quality gates abort the entire promotion if valid rows drop below 80% or jump by >10%, PostgreSQL `CHECK` constraints reject any out-of-India insert at the table level, and offline geocoding rejects any result >150 km from the store's own pincode centroid.

## Phase 6 — Prescription OCR & Eval Harness

### 1. "How do you keep an LLM from hallucinating dangerous medicine advice or substitutions?"

By confining the LLM strictly to transcription behind `VisionExtractor` (`src/dawacheck/ocr/schemas.py`). The model never computes equivalence, prices, savings or caution flags. Every extracted line passes through deterministic database grounding (`src/dawacheck/ocr/grounding.py`, `PrescriptionGrounder`), which queries PostgreSQL via `CandidateSearchProtocol` (structurally satisfied by `SearchProvider` without violating `import-linter` sibling isolation between `ocr` and `services`), scores top-5 candidates on search rank, token overlap, edit distance, phonetic consonant skeleton and exact strength match (penalizing strength conflicts like `500mg` vs `1000mg`), and abstains whenever top score `< 0.720` (`tau`), margin over #2 `< 0.120` (`delta`), `legibility != "clear"`, or OCR confidence `< 0.750`. Every single line returns `requires_confirmation = True` so no substitution or analysis ever runs until the user confirms the medicine.

### 2. "How do you protect a paid vision-LLM endpoint from abuse or a front-page traffic spike?"

Six independent layers in `src/dawacheck/ocr/controls.py` and `service.py` — plus a separate provider workspace spend limit. Before touching Pillow or Anthropic, `POST /v1/prescriptions/parse` checks: (1) the `OCR_ENABLED` kill-switch (`503` with `Retry-After`), (2) Cloudflare Turnstile `siteverify` including a `hostname` allowlist check (`403`), (3) dual per-client sliding-window limits (`5/hour` and `20/day`) keyed on salted SHA-256 hashed IPs (`429`), (4) a global UTC daily USD cap tracked in exact `Decimal` (`503` with `Retry-After` until midnight, recording spend even on refused calls because Anthropic bills them), and (5) an `asyncio.Semaphore` concurrency cap and 30 s timeout inside `AnthropicVisionExtractor`. Both unit (`tests/unit/test_api_prescriptions.py`) and PostgreSQL integration tests (`tests/integration/test_ocr_grounding.py`) prove that tripping the kill-switch or exhausting the daily budget degrades OCR cleanly while `/v1/search` and `/healthz` keep answering `200 OK`.

### 3. "What stops malicious image uploads or phone GPS metadata from becoming a security or privacy incident?"

`src/dawacheck/api/v1/prescriptions.py` caps reads at `8 MiB + 1 byte`, and `src/dawacheck/ocr/hardening.py` validates real magic bytes (JPEG/PNG/WebP only — rejecting PDFs, SVGs, HTML and polyglots), inspects header dimensions before decoding pixels (`≤ 8,000 px` side and `≤ 25 MP` to block decompression bombs), applies EXIF orientation, downscales to `≤ 1,600 px`, and copies raw RGB pixels into a brand-new `Image.frombytes` JPEG entirely in RAM so zero EXIF, GPS, XMP or ICC metadata survives. The endpoint returns `Cache-Control: no-store`, performs zero database writes (verified via a SQLAlchemy `before_cursor_execute` listener in `tests/integration/test_ocr_grounding.py`), and logs only model, prompt version, token counts, exact USD cost, latency and `stop_reason` — verified by log-scrubbing tests asserting filenames, EXIF strings, image bytes and extracted drug names never appear in logs or `problem+json` errors.

### 4. "How do you handle Anthropic structured outputs, model refusals and output truncation?"

Verified against Anthropic's live Messages API documentation (Gate G8, `docs/SPEC.md` §5): `AnthropicVisionExtractor` uses `output_config.format` (`type: "json_schema"`) with `cache_control: {"type": "ephemeral"}` on the static versioned system prompt (`prompts/ocr_v1.txt`) and sends **no** `temperature`, `top_p`, `top_k` or `tool_choice`. Because Anthropic's constrained decoding cannot enforce `maxLength` or numeric bounds and does not guarantee schema compliance when `stop_reason` is `refusal` or `max_tokens`, the client checks `stop_reason` *before* parsing JSON: `refusal` is never retried and degrades cleanly to `fallback_to_manual: true`, `max_tokens` retries once with a larger token ceiling (accumulating billed usage across both calls), and Pydantic enforces all length and range caps immediately after decoding.

### 5. "How do you run an LLM eval harness in CI without spending money or committing patient PHI?"

`src/dawacheck/ocr/eval/synthetic.py` programmatically renders 16 deterministic Indian prescriptions (38 medicine lines across printed, slanted handwriting-style, rubber-stamped, 90°-rotated, heavily blurred, cropped, misspelt, romanised Hindi, inhaler/NTI, 2 non-prescription lab/receipt pages, and a prompt-injection attack) using strictly invented synthetic names and phone numbers so PII leakage and injection resistance are measured with zero real PHI. `make eval` (`dawacheck eval run`) runs all 16 rendered images through real `harden_image` and `FixtureVisionExtractor` at $0 in CI, checking all SPEC §5 regression gates (`recall ≥ 90%`, `precision ≥ 90%`, `hallucinated ≤ 2%`, `pii_leaks == 0`, `injection_leaks == 0`, `non_rx_acc == 100%`, `refusal ≤ 10%`) and confidence-calibration error rates. Switching to `--mode live --models claude-sonnet-5-5,claude-haiku-5-5` runs the exact same pipeline against Anthropic with a `--max-budget-usd` ceiling so ADR-004 stays honestly Proposed until real live measurements are recorded.
