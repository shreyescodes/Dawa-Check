# Production 101

Plain-language notes on the operational ideas this project uses. Each entry says what the thing is, why it exists, how this project does it, and how it fails. Entries are added in the phase that first needs them.

---

## Environment variables and secrets (Phase 1)

**What it is.** A setting the program reads from its surroundings when it starts, such as `DATABASE_URL`, instead of having it written in the code.

**Why it exists.** The same code runs on your laptop, in CI and in production, and each needs different values. A password written in code ends up in git history forever, and anyone who can read the repository can read it.

**How we did it.** `src/dawacheck/core/config.py` declares every setting with a type and a safe default. `.env.example` documents them. A real `.env` file is for your machine only and is gitignored. In production the hosting platform's secret store supplies the values.

Two safety rules are built in and tested (`tests/unit/test_settings.py`):

- In staging and production the app **refuses to start** without an explicit `DATABASE_URL`. Silently falling back to a default would hide a misconfiguration until something broke.
- The database password is held as a secret type, so it prints as `**********` in logs and error messages.
- Added 2026-11-26: staging and production also refuse to start unless `RATE_LIMIT_SALT` is a secret of at least 32 characters. Client IP addresses are stored only as salted hashes, and there are few enough IPv4 addresses that anyone who knows the salt can reverse a hash by trying them all. The development default is printed in this repository, so it must never reach a deployed environment.
- Added 2026-11-26: with prescription scanning on, staging and production also refuse to start without `TURNSTILE_SECRET_KEY`. Before this, a missing key quietly switched the human check off, leaving the paid OCR endpoint open to scripts. A setting whose absence weakens security should stop the app, not change its behaviour.

**How it fails.**

- A missing or misspelt variable: the app stops at start-up with a message naming the variable. That is the good outcome.
- A secret committed to git: rotate it immediately (create a new one, revoke the old). Deleting the file later does not remove it from history. A secret scanner (gitleaks) runs on every commit and in CI to catch this before it leaves your machine.

---

## Containers and images (Phase 1)

**What it is.** An *image* is a sealed package containing a program and everything it needs to run. A *container* is one running copy of an image.

**Why it exists.** "It works on my machine" stops being a problem: the image that passed the tests is the exact thing that runs in production.

**How we did it.** `infra/docker/api.Dockerfile` and `infra/docker/web.Dockerfile` each build in two stages. The first stage has the build tools and installs dependencies. The second copies only the finished result. The final image is therefore smaller and contains no compilers or package managers for an attacker to use.

Both containers run as a **non-root user**. If the program is ever compromised, the attacker has an ordinary user's permissions inside the container, not an administrator's. CI checks this.

`docker-compose.yml` describes how the pieces fit together locally: database, a one-off migration job, API, web.

**How it fails.**

- A build cannot download something. In Phase 1 the API image hung on a registry that was slow from this network; the fix was to fetch that tool from the registry the other dependencies already use.
- A port is already taken on your machine. This project uses 55432 and 8010 for that reason.
- The image builds but the program crashes at start: look at `docker compose logs api`.

---

## Health checks: liveness and readiness (Phase 1)

**What it is.** Two URLs that a hosting platform calls every few seconds to decide what to do with a container.

- **Liveness** (`/healthz`): "is the process running at all?" If not, the platform restarts it.
- **Readiness** (`/readyz`): "can it serve requests right now?" If not, the platform stops sending it traffic but leaves it running.

**Why it exists.** They answer different questions and must not be mixed up. Suppose the database goes down for a minute. If liveness checked the database, the platform would restart every API container in a loop, which fixes nothing and makes recovery slower. With the split, liveness stays green, readiness goes red, traffic pauses, and everything resumes by itself when the database returns.

**How we did it.** `src/dawacheck/api/health.py`. `/healthz` touches nothing. `/readyz` runs `SELECT 1` against the database with a two-second limit and returns 503 if that fails. The reason for a failure is written to the logs for you and is never shown to the caller, who might be anyone.

Tested by stopping the real database: `/healthz` stayed 200, `/readyz` became 503, and it recovered within a second of the database restarting.

**How it fails.**

- A readiness check that is too strict takes a healthy service out of rotation.
- A check with no time limit hangs, and the platform cannot tell hung from slow. Ours has a limit.
- A check that is too shallow reports healthy while every real request fails. Ours opens a real connection and runs a real query.

---

## Database migrations (Phase 1)

**What it is.** A numbered series of small scripts, each describing one change to the database structure: add a table, add a column. The database remembers which ones it has already run.

**Why it exists.** The database outlives any single version of the code. Migrations let you move it forward one reviewed step at a time, repeat exactly the same steps in testing and production, and step back if a change was wrong.

**How we did it.** Alembic, with the scripts in `src/dawacheck/db/migrations/versions/`. The first one only switches on two PostgreSQL features the search will need. `dawacheck db upgrade` applies whatever has not been applied yet.

In `docker-compose.yml` migrations run as a separate one-off job, and the API starts only after that job succeeds. Running migrations as a *release step*, not inside the API at start-up, means two API containers starting at once can never both try to change the database.

Tests run every migration up, down and up again against a real PostgreSQL (`tests/integration/test_database.py`).

**How it fails.**

- A migration that breaks the *previous* version of the code. During a deploy, old and new code run side by side for a moment. The rule from the spec is "expand, then contract": first add the new thing, deploy code that uses it, and only later remove the old thing.
- A migration that locks a big table and stalls the site. Not a risk yet with no tables; it will be noted when it is.
- A destructive command pointed at the wrong database. `dawacheck db reset` refuses to run unless the environment is local or test.

---

## Structured logs and request IDs (Phase 1)

**What it is.** Each log line is a small data record (JSON) instead of a sentence, and every request gets a unique ID that appears on every line written while handling it.

**Why it exists.** When something goes wrong you need to find all the lines for one request among thousands. With an ID you search for it. The same ID is returned to the caller in the `X-Request-ID` header and in every error response, so a user reporting a problem can give you the exact reference.

**How we did it.** `src/dawacheck/core/logging.py` and `src/dawacheck/api/middleware.py`.

For this project, what the logs leave *out* matters as much as what they contain, because the data is about people's health:

- no client IP addresses;
- no query strings, and no raw URL paths. Only the route *template* is logged, for example `/v1/reports/{id}`, because a real path can contain a private token or anything a user typed;
- no contents of variables in error traces, since a variable may hold text read from a prescription;
- the web server's own access log is switched off, and third-party libraries may only log warnings and errors. This was found by a failing test: a library was writing every full URL at its default level.

Each of these has a test in `tests/unit/`.

**How it fails.**

- Too little logging: an incident you cannot explain.
- Too much logging: private data written somewhere with weaker protection than the database, or a bill for log storage. The rules above target the first.

---

## Continuous integration (Phase 1)

**What it is.** A service that runs all the project's checks automatically on every proposed change, on a clean machine.

**Why it exists.** Checks that depend on someone remembering to run them do not get run. A clean machine also catches "it only works because of something installed on my laptop".

**How we did it.** `.github/workflows/ci.yml` has five jobs: backend checks, integration tests against a real PostgreSQL, web checks, a job that builds the images and tests the whole running system, and a scan for secrets. Each job calls the same `make` targets you run locally, so a pass locally and a pass in CI mean the same thing.

The third-party actions it uses are pinned to an exact commit, not a movable version label, so nobody can change what runs in our CI by re-pointing a label.

**How it fails.**

- "Green because nothing is tested." A pipeline can pass while checking nothing. This is why the architecture tests deliberately plant a violation and require the check to fail.
- Flaky tests that fail at random teach people to ignore red. None are tolerated: integration tests are never skipped and need no retries.
- CI minutes run out on a private repository. The stack job is the slowest; it can be limited to the main branch if that becomes a problem.

---

## Data pipelines: bronze, silver and gold (Phase 3)

**What it is.** Splitting data ingestion into three separate stages instead of downloading a file and writing straight into the tables the website reads.

- **Bronze**: the exact bytes downloaded, untouched, with their SHA-256 fingerprint, URL, download time and HTTP headers.
- **Silver**: parsed, typed rows checked against a strict schema contract, plus a list of rows the parser could not read with certainty.
- **Gold**: the clean, canonical tables (`formulation`, `ceiling_price`, `gst_rate`) that the API serves.

**Why it exists.** Government files change format, get truncated mid-download, or contain typos. Keeping the raw bronze files means you can fix a parser bug and replay everything from scratch without hammering the publisher's server again, and you can trace every rupee shown to a patient back to the exact bytes of an official Gazette PDF.

**How we did it.** `src/dawacheck/ingest/bronze.py` stores raw PDFs on disk under their SHA-256 (`data/bronze/ab/cd/<sha256>`), `ingest/nppa/extract.py` and `silver.py` produce typed rows and route unreadable rows to `match_review_queue`, and `ingest/promote.py` writes gold.

**How it fails.**

- Skipping bronze: if a bug is found weeks later after the publisher updated the URL, you can no longer prove where a number came from or reproduce the bug.
- Silently dropping unreadable rows between bronze and silver: a missing medicine looks the same as "not under price control". Our `accounting_complete` gate requires `parsed + queued == rows_in`.

---

## Idempotence and content-addressed storage (Phase 3)

**What it is.** *Idempotent* means running the same job twice produces the exact same end state as running it once. *Content-addressed* means naming a file by the cryptographic hash (SHA-256) of its contents instead of by date or URL.

**Why it exists.** Scheduled jobs get retried after network blips, and operators re-run them during debugging. If a pipeline duplicates rows or double-closes price histories on a second run, every retry corrupts production.

**How we did it.**

- `FileRawStore.put(bytes)` writes to a temporary file and atomically renames it to `<sha256>`. Reading verifies the hash again so disk corruption is caught immediately.
- `promote_silver_batch` checks whether `(source, raw_artifact_sha256, series)` has already been promoted; if so it records `status='no_op'` and touches nothing in gold.
- The HTTP fetcher sends `If-None-Match` and `If-Modified-Since` from the previous `raw_artifact`, so an unchanged PDF answers HTTP 304 without transferring a megabyte.

**How it fails.**

- A partial file written directly to its final name after a crash looks valid until the next run reads garbage. Writing to a temporary file and renaming prevents that.
- Comparing only by filename or date misses a silent server-side edit to the same URL; hashing the bytes catches any single-bit change.

---

## Quality gates and atomic transactions (Phase 3)

**What it is.** A *quality gate* is an automated sanity check on the parsed data before it is allowed to update live tables. An *atomic transaction* means all the database writes for one update succeed together or none of them happen at all.

**Why it exists.** A decimal-point shift in a PDF parser could turn a ₹1.50 tablet ceiling into ₹1,500 or ₹0.0015. If you write rows one by one and crash halfway through, half the medicines have today's price and half have last year's.

**How we did it.** `src/dawacheck/ingest/gates.py` runs ten checks (including positive prices, unit-specific plausible bands, no duplicate `(formulation, unit)`, expected row count, ±10% row-count delta against the previous run, and complete row accounting). All ten run so every failure is reported at once.

Transaction boundaries are deliberately split (`src/dawacheck/ingest/promote.py`, ADR-007): bronze metadata commits first, then ALL gold writes plus `ingest_run(status='promoted')` run in **one** transaction. If any gate fails or PostgreSQL rejects a constraint, gold rolls back completely, and a separate transaction records `ingest_run(status='failed')` with the full `gate_results_json`.

**How it fails.**

- Putting `ingest_run` inside the rolled-back transaction erases the evidence that the job failed. Keeping failed-run logging in its own transaction solves that.
- Setting overly tight price bands rejects real high-cost oncology biologics (we calibrated our bands against all 911 real 2026 NPPA rows, where real vials reach ₹56,039).

---

## Slowly changing dimensions (SCD2) (Phase 3)

**What it is.** Instead of overwriting an old price with `UPDATE`, you keep the old row with an end date (`valid_to`) and insert a new row with the new start date (`valid_from`) and `valid_to = NULL`.

**Why it exists.** Rule R1 compares an MRP against the ceiling price that was legally in force *on the date of that MRP* (and checks whether 60 days had elapsed since notification). Overwriting the 2026 ceiling when a 2027 revision arrives would make historical checks wrong.

**How we did it.** `src/dawacheck/ingest/scd2.py` computes transitions as pure functions property-tested with Hypothesis (no gaps, no overlaps, idempotent). In PostgreSQL, a partial unique index (`UNIQUE (formulation_id, unit) WHERE valid_to IS NULL`) makes it physically impossible for two ceiling prices to be simultaneously active for the same medicine and unit.

**How it fails.**

- Applying notifications out of chronological order breaks history. Our code refuses any `valid_from` older than the active row (`Scd2OrderError`) and rolls back; historical backfills replay from bronze in manifest order.

---

## Scheduled workflows and silent failures (Phase 3)

**What it is.** A background job that runs on a calendar (`cron` in GitHub Actions) instead of waiting for a human to click a button.

**Why it exists.** Government price orders can change or disappear between code deploys. Checking them automatically every week catches format drift early instead of months later.

**How we did it.** `.github/workflows/pipeline.yml` runs every Monday at 03:30 UTC (09:00 IST) and can also be triggered manually with `--offline` or `--accept-delta`. If any step fails, a final `if: failure()` step opens a GitHub issue containing the run URL and the last 60 lines of logs so nobody can miss it.

**How it fails.**

- A scheduled job that fails quietly in an Actions tab nobody checks is indistinguishable from no job at all. Opening an issue on failure turns a silent failure into an actionable alert.
- In GitHub Actions, scheduled workflows on inactive repositories are automatically paused after 60 days of no commits; keep an eye on the workflow status once the project matures.

---

## HTTP caching: ETag, 304 and stale-while-revalidate (Phase 4)

**What it is.** Headers on HTTP `GET` responses telling browsers and CDNs (such as Cloudflare) when they can reuse an earlier answer without hitting the database again.

- **`ETag`**: a short fingerprint (hash) of the response bytes. On the next visit the client sends `If-None-Match: "<etag>"`; if nothing changed, the server replies `304 Not Modified` with an empty body.
- **`Cache-Control: public, max-age=60, s-maxage=300, stale-while-revalidate=3600`**: browsers keep the answer for 1 minute, a shared CDN keeps it for 5 minutes, and for up to an hour after that the CDN may serve the slightly older answer instantly while refreshing in the background.
- **`Cache-Control: no-store`**: the opposite — forbids *any* browser or CDN from saving the response. Used for `POST /v1/analysis`, which contains a patient's own medicines and pack MRPs.

**Why it exists.** Medicine ceiling prices and official lists change weekly at most, while thousands of patients look up the same common drugs (Paracetamol, Metformin, Atorvastatin). Caching turns repeated lookups into zero-database edge hits and protects a small database from traffic spikes.

**How we did it.** `src/dawacheck/api/caching.py` computes a SHA-256 ETag over the canonical JSON body for every public read route (`GET /v1/search`, `/formulations/*`, `/products/*`, `/meta/freshness`), answers `304` when `If-None-Match` matches, and forces `Cache-Control: no-store` on `POST /v1/analysis`.

**How it fails.**

- Putting `public` cache headers on a response that holds personal input leaks one user's data to another user through a shared CDN cache. Every route carrying user-specific input (`POST /v1/analysis`, and later OCR) must send `no-store`.
- Forgetting to update `ETag` when response fields change serves stale data; computing it directly from the serialized bytes eliminates that class of bug.

---

## Rate limiting without storing IP addresses (Phase 4)

**What it is.** Capping how many requests a single caller can send inside a sliding time window (for example, 120 requests per minute), and replying `429 Too Many Requests` with `Retry-After` and `RateLimit-*` headers when they exceed it.

**Why it exists.** A runaway script or scraper can overload a small server and knock the site offline for real patients. At the same time, CLAUDE.md rule 5 forbids storing or logging raw client IP addresses because the site handles health queries.

**How we did it.** `src/dawacheck/services/ports.py` defines a `RateLimiter` interface so production can swap in Redis without changing any endpoint, while dev and tests use `InMemoryRateLimiter` (`src/dawacheck/services/memory.py`). Before counting a request, `hash_client_key` computes a salted SHA-256 hash (`RATE_LIMIT_SALT`) of the caller's IP and stores only the hash in memory — the raw IP is discarded immediately and never written to logs or errors. `/healthz` and `/readyz` sit outside `/v1`, so health probes can never be rate-limited.

**How it fails.**

- An in-memory limiter is per-process: once the API scales past one container, each container counts separately unless backed by a shared store (Redis) behind the same `RateLimiter` interface.
- Using a weak or unsalted hash of IPv4 addresses can be reversed in seconds (there are only ~4 billion IPv4s); salting with a secret `RATE_LIMIT_SALT` rotated periodically prevents precomputation.
- Reading `X-Forwarded-For` blindly lets an attacker spoof any IP to bypass limits; in production behind a reverse proxy, only the proxy-appended address should be trusted (addressed further in Phase 8 hardening).

---

## OpenAPI contracts, Schemathesis fuzzing and generated clients (Phase 4)

**What it is.** FastAPI automatically generates an OpenAPI 3.1 JSON specification describing every URL, query parameter, request body, response schema and error code. We commit a golden snapshot (`tests/golden/openapi.json`), fuzz every endpoint against it with Schemathesis, and generate TypeScript types (`apps/web/lib/api/schema.d.ts`) directly from it.

**Why it exists.** Backends and frontends drift apart quietly: someone renames a JSON field in Python and the web app breaks at runtime in a patient's browser. Generating the TypeScript client from the exact snapshot enforced in CI turns contract drift into a compile-time error.

**How we did it.**

- `tests/unit/test_openapi_and_contracts.py` fails if live OpenAPI output differs from `tests/golden/openapi.json`, so every API change shows up explicitly in code review.
- The same test runs Schemathesis property-based fuzzing over every endpoint in-process, verifying zero 5xx errors, valid `application/problem+json` error payloads, and response-schema conformance. In Phase 4 this immediately caught a real contract gap: malformed JSON bytes to `POST /v1/analysis` returned HTTP `400 Bad Request` before `400` was declared in `PROBLEM_RESPONSES`.
- `make api-client` exports the snapshot and runs `openapi-typescript` to regenerate `apps/web/lib/api/schema.d.ts`, consumed by `apps/web/lib/api/client.ts` and type-checked on every `make web-check`.

**How it fails.**

- Regenerating the TypeScript file only on a developer's laptop and forgetting to commit it causes CI's web typecheck to diverge from the API. Keeping both `tests/golden/openapi.json` and `lib/api/schema.d.ts` updated via one command (`make api-client`) and verified in CI prevents drift.

---

## Spatial indexing and location privacy (Phase 5)

**What it is.** A *spatial index* (GiST) lets PostgreSQL find every point inside a circle around a user's latitude and longitude without computing distances to every store in the country. *Location privacy* means treating a user's GPS coordinates like health data: never writing them to disk, never letting a CDN cache them, and blurring them before anything hits a log file.

**Why it exists.** Without a spatial index, every "stores near me" search does trigonometry across the entire `store` table. Without location privacy, a server access log or CDN cache of `/v1/stores/nearby?lat=12.971599&lng=77.594563` pinpoints a patient's exact home or hospital room.

**How we did it.**

- Migration `0004_stores_and_pincodes.py` enables PostgreSQL 16's built-in `cube` and `earthdistance` extensions and creates a partial GiST index `ix_store_earth_gist` over `ll_to_earth(lat, lng)` (ADR-013). `PostgresStoreService.find_nearby` prunes candidates with `<@ earth_box(...)` and orders exact spherical distances inside `radius_km` (capped at `50 km`).
- Coordinates are geocoded strictly **offline** (`dawacheck stores geocode`) and never at request time, with an India bounding-box `CHECK` constraint (`6.5°–37.5° N`, `68.0°–97.5° E`) and a 150 km pincode-centroid sanity gate so garbage `(0, 0)` or swapped coordinates never reach production.
- `GET /v1/stores/nearby` sends `Cache-Control: no-store`, performs zero database writes, logs only the route template `/stores/nearby` in middleware, and truncates operational coordinate logs to 2 decimal places (`12.97, 77.59`, roughly a 1.1 km grid). Both properties are enforced by automated tests (`tests/unit/test_api_stores.py`, `tests/integration/test_stores_and_geo.py`).

**How it fails.**

- Forgetting `Cache-Control: no-store` on a `GET` endpoint with GPS coordinates in the query string causes a CDN or proxy to store users' locations.
- Pointing a batch geocoder at the public `nominatim.openstreetmap.org` host violates OSMF's Usage Policy and gets your server IP banned; `HttpNominatimGeocoder` refuses that hostname in code.
- Accepting unbounded `radius_km` (e.g. `radius_km=50000`) turns a spatial index lookup into a full-table scan and huge response payload; we enforce `0.5 ≤ radius_km ≤ 50` in both domain rules and OpenAPI schema.

---

## Image upload hardening and metadata stripping (Phase 6)

**What it is.** Treating every uploaded file as hostile untrusted bytes: capping upload size as it is read, identifying the real file type from magic bytes rather than the filename or `Content-Type` header, checking image dimensions before allocating pixel memory, rotating upright, downscaling, and re-encoding clean pixels in RAM.

**Why it exists.** User-uploaded photos carry two distinct risks. First, security: an attacker can rename an HTML/SVG script or a 100 KB PNG that decompresses into 400 MB of RAM (a *decompression bomb*) to `rx.jpg` and crash the API worker. Second, privacy: phone cameras embed EXIF metadata — exact GPS coordinates, camera model, timestamps and thumbnails — inside every JPEG. Stripping that metadata in RAM before calling an external vision API ensures we never leak a patient's home location.

**How we did it.** `src/dawacheck/api/v1/prescriptions.py` reads at most `8 MiB + 1 byte` in memory. `src/dawacheck/ocr/hardening.py` sniffs JPEG/PNG/WebP magic bytes, reads only the image header via Pillow to enforce `≤ 8,000 px` per side and `≤ 25 MP` *before* pixel decoding, applies `ImageOps.exif_transpose` so sideways phone photos stay upright, downscales to `≤ 1,600 px` longest side, and writes raw RGB pixels into a brand-new `Image.frombytes` JPEG (`BytesIO` only, zero temp files). `tests/unit/ocr/test_hardening.py` verifies EXIF/GPS removal, orientation rotation, decompression-bomb headers and non-image rejection.

**How it fails.**

- Trusting `file.content_type` or the `.jpg` extension lets arbitrary PDFs, SVGs or polyglots reach image decoders or upstream APIs.
- Calling `img.load()` before checking `img.size` lets a tiny decompression bomb exhaust container memory and trigger an OOM kill.
- Re-saving an existing Pillow `Image` object without clearing `info`/`exif` can silently carry EXIF or ICC metadata through to the output file.

---

## Cost caps, bot protection and kill-switches for LLM endpoints (Phase 6)

**What it is.** Layered operational guardrails around any endpoint that calls a paid third-party AI API: human verification (Cloudflare Turnstile), per-client hourly and daily quotas, a global UTC daily USD spend ceiling, a concurrency semaphore, and an instant kill-switch (`OCR_ENABLED=false`).

**Why it exists.** A single viral post or an automated script hitting `POST /v1/prescriptions/parse` can burn through a monthly API budget in minutes or saturate worker threads waiting on upstream vision responses. Even when OCR hits its cap or the provider goes down, patients searching for medicines manually must see zero disruption.

**How we did it.** `src/dawacheck/ocr/controls.py` and `src/dawacheck/ocr/service.py` run controls in strict order before touching Pillow or Anthropic:

1. **Kill-switch (`OCR_ENABLED=false`)** → immediate `503 Service Unavailable` (`application/problem+json` with `Retry-After`) while `/v1/search`, `/v1/formulations/*` and `/v1/stores/*` stay `200 OK`.
2. **Cloudflare Turnstile** (`CloudflareTurnstileVerifier`) → calls `siteverify`, enforces `success === true` and checks `hostname` against `TURNSTILE_ALLOWED_HOSTNAMES`, failing closed (`403`) on mismatch or upstream outage.
3. **Dual per-client limits** (`5/hour` and `20/day` on salted SHA-256 hashed IP) → `429 Too Many Requests` with `Retry-After` and `X-OCR-RateLimit-*` headers.
4. **Global UTC daily USD budget** (`OCR_DAILY_BUDGET_USD`, exact `Decimal`) → records actual billed spend after every call (including refused calls, which Anthropic bills) and returns `503` with `Retry-After` until UTC midnight once exhausted.
5. **Concurrency semaphore** (`OCR_MAX_CONCURRENCY`, default 4) + 30 s timeout + jittered retries on 429/5xx inside `AnthropicVisionExtractor`.

**How it fails.**

- Counting only `end_turn` successes and forgetting to record billed tokens on `refusal` or `max_tokens` retries lets actual spend drift past the daily budget.
- Returning HTTP `500` or letting OCR exceptions leak into shared middleware takes down trust; every OCR control maps to a specific RFC 9457 status (`403`/`422`/`429`/`503`) with `Cache-Control: no-store` and a manual-search fallback message.
- Relying on in-memory budget/quota counters across multiple API replicas multiplies effective limits by replica count; behind our `OcrClientLimiter` and `OcrBudgetTracker` protocols, Redis replaces them cleanly when scaling beyond one replica.
