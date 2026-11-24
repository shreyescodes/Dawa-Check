# Phase 5 report — Stores (Jan Aushadhi Kendra locator)

Date: 2026-11-24. Branch: `phase-5-stores`.

Phase 5 builds the store and pincode ingestion pipelines with geo sanity gates, offline-only two-tier geocoding behind the `Geocoder` protocol (**ADR-013**), PostgreSQL `cube` + `earthdistance` GiST spatial indexing, `/v1/stores/{nearby,by-pincode,search}` endpoints with coordinate privacy controls, updated OpenAPI + Schemathesis contracts, and the generated TypeScript API client.

Live PMBI Kendra directory ingestion and `data.gov.in` pincode downloads remain gated pending PMBI written permission (gate **G1**) and a `data.gov.in` API key (gate **G4**). All ingestion, geocoding, spatial-index and API paths are verified end-to-end against PostgreSQL 16 using synthetic fixtures in `tests/fixtures/stores/` and `--file <csv>` CLI commands.

## Acceptance criteria

From the Phase 5 row of `docs/PLAN.md` and `docs/SPEC.md` §6 & §8.

| Criterion | Status | Evidence |
|---|---|---|
| Store and pincode ingest | ✅ (on fixtures; G1/G4 gated for live pulls) | `ingest/stores/{pincodes,kendras}.py`, CLI `dawacheck stores ingest-{pincodes,kendras}` (bronze → silver → geo quality gates → atomic gold + review queue; `--source pmbi` / `--source data_gov_in` exit 2 citing G1/G4) |
| Offline geocoding with confidence (ADR-013) | ✅ | `ingest/stores/geocode.py` (`Geocoder` protocol, `PincodeCentroidGeocoder` at `0.500` confidence, `HttpNominatimGeocoder` hard-blocking public `nominatim.openstreetmap.org`), CLI `dawacheck stores geocode`, **ADR-013 accepted** |
| Geo queries correct on fixtures | ✅ | `services/stores.py`, `api/v1/stores.py`, migration `0004_stores_and_pincodes.py` (`ix_store_earth_gist` GiST index verified via `EXPLAIN ANALYZE` in `tests/integration/test_stores_and_geo.py`; exact Bengaluru/Delhi/Mumbai distance ordering, radius filtering, exact-first pincode lookup and typo-tolerant city search) |
| Bounding-box gate | ✅ | Pure `domain/geo.py` (`6.5°–37.5° N`, `68.0°–97.5° E`), CSV gates + `match_review_queue` routing, PostgreSQL `CHECK` constraints, and 150 km pincode-centroid drift gate (`passes_geo_sanity_gate`) |
| Test that coordinates are never stored and are truncated in logs | ✅ | `tests/unit/test_api_stores.py` and `tests/integration/test_stores_and_geo.py` prove zero SQL `INSERT`/`UPDATE`/`DELETE` statements on `/v1/stores/nearby`, `Cache-Control: no-store`, raw 6-decimal coordinates absent from structured logs, and 2-decimal truncated `lat_approx`/`lng_approx` logged |
| OpenAPI, Schemathesis and TypeScript client green | ✅ | `tests/golden/openapi.json`, `tests/unit/test_openapi_and_contracts.py` (all 12 API routes including `/v1/stores/*`), `apps/web/lib/api/{schema.d.ts,client.ts}`, `make web-check` green |

## Built

| Module / file | What it does |
|---|---|
| `src/dawacheck/domain/geo.py` | Pure `Decimal`-only India bounding box, 6-digit Indian pincode validator, bounded search radius (`0.5..50 km`), 2-decimal `ROUND_DOWN` log truncation, key-free Google Maps directions URL (zero links to `janaushadhi.gov.in`), and store/pincode search-text builders |
| `src/dawacheck/db/models.py` & `0004_stores_and_pincodes.py` | Enables `cube` + `earthdistance`; adds `pincode` and `store` tables with India bounding-box `CHECK` constraints, `pg_trgm` + `tsvector` GIN indexes, and partial GiST index `ix_store_earth_gist` over `ll_to_earth(lat, lng)` |
| `src/dawacheck/ingest/stores/{pincodes,kendras}.py` | Bronze → silver → quality gates → atomic gold CSV pipelines with schema contracts, duplicate checks, 80% valid-ratio gate, ±10% row-count delta gate, idempotent SHA-256 no-op detection, and `match_review_queue` routing for bad coordinates/pincodes |
| `src/dawacheck/ingest/stores/geocode.py` | Offline `Geocoder` protocol, `PincodeCentroidGeocoder`, `HttpNominatimGeocoder` (refuses `nominatim.openstreetmap.org`), `haversine_km`, `passes_geo_sanity_gate` (India bbox + ≤ 150 km pincode-centroid drift), and `run_offline_geocoding` batch runner |
| `src/dawacheck/cli/main.py` | `dawacheck stores ingest-pincodes`, `ingest-kendras`, and `geocode` subcommands |
| `src/dawacheck/services/stores.py` & `catalog.py` | `StoreServiceProtocol`, `PostgresStoreService` (GiST `earth_box`/`earth_distance` nearby & pincode queries, `pg_trgm` city/store search, 2-decimal truncated structured log on `/nearby`), and `total_stores` / `total_pincodes` on freshness |
| `src/dawacheck/api/v1/{stores,schemas,mappers}.py` & `app.py` | `/v1/stores/nearby` (`Cache-Control: no-store`, bounded `lat`/`lng`/`radius_km`), `/v1/stores/by-pincode/{pin}` (`ETag`/304), `/v1/stores/search` (`ETag`/304), `"Hours unknown — call before visiting."`, directions URL, provenance and disclaimer |
| `apps/web/lib/api/{schema.d.ts,client.ts}` | Regenerated OpenAPI TypeScript types + `findNearbyStores`, `findStoresByPincode`, `searchStores` client methods |
| `tests/fixtures/stores/` | Synthetic Bengaluru/Delhi/Mumbai/Chennai pincode & Kendra test fixtures (zero unpermitted PMBI or data.gov.in data) |
| `docs/adr/013-geocoder-and-geo-queries.md` | Accepted ADR-013 for offline two-tier geocoding and PostgreSQL `earthdistance` GiST |

## Decided

| # | Decision | Why |
|---|---|---|
| 1 | Two-tier offline geocoding behind `Geocoder`, hard-blocking `nominatim.openstreetmap.org` (ADR-013) | Verified OSMF Nominatim Usage Policy prohibits bulk automated geocoding on the public host. `PincodeCentroidGeocoder` (`0.500` confidence) works offline at zero cost, while `HttpNominatimGeocoder` supports self-hosted or licensed endpoints |
| 2 | PostgreSQL built-in `cube` + `earthdistance` with GiST index over PostGIS (ADR-013) | Official `postgis/postgis` images build primarily for `amd64` (Rosetta penalty on Apple Silicon); `cube` + `earthdistance` is native in official `postgres:16` on ARM64 + AMD64 with zero new Docker or Python C dependencies, < 30 m spherical error at 10 km, and sanctioned by SPEC §8 & CLAUDE.md |
| 3 | `Cache-Control: no-store` on `/v1/stores/nearby`, public `ETag`/`s-maxage` on `/by-pincode/{pin}` and `/search` | GPS coordinates in query strings must never enter shared CDN caches, while pincode and city queries are non-personal and cacheable |
| 4 | Pure `Decimal` in `domain/geo.py`; `float` bounds only on HTTP query parameters | Keeps `domain/` 100% float-free (`test_no_float_in_domain.py`), lets OpenAPI emit exact `minimum`/`maximum` bounds so Schemathesis and `navigator.geolocation` interoperate cleanly, and serializes every coordinate/distance in JSON responses as exact strings |

## Verified

**`make check`** (lint, format, `mypy --strict`, import-linter, unit + arch + Schemathesis tests, domain branch coverage ≥ 90%):

```
All checks passed!
164 files already formatted
Success: no issues found in 126 source files
Contracts: 3 kept, 0 broken.
================ 446 passed, 22 deselected in 72.90s (0:01:12) =================
src/dawacheck/domain/ ... TOTAL   958   6   270   7   99%  (geo.py: 100%)
```

**`make test-all`** (all unit, architecture and PostgreSQL 16 integration tests, 80% coverage floor):

```
Required test coverage of 80% reached. Total coverage: 93.05%
======================= 468 passed in 149.17s (0:02:29) ========================
```

**`make web-check`** (ESLint, `next typegen && tsc --noEmit`, `next build`):

```
eslint: passed
next typegen && tsc --noEmit: passed
next build: ✓ Compiled successfully in 426ms · Finished TypeScript in 885ms
```

## Known gaps

- **Live Jan Aushadhi Kendra directory (S4) and hyperlinks to `janaushadhi.gov.in`** await PMBI written permission (gate **G1**).
- **Live India Post pincode directory (S5)** awaits a `data.gov.in` API key (gate **G4**); once obtained, `--file` (or a wired S5 fetcher) loads into the exact schema and gates verified here.
- **Map tile provider (ADR-012)** is deferred to Phase 7 (Web UI) when the `/stores` map screen is built.
