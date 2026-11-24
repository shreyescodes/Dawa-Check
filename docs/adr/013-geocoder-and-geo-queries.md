# ADR-013: Offline-only two-tier geocoding and PostgreSQL `earthdistance` GiST queries

- **Status:** Accepted (Phase 5, 2026-11-24).
- **Date:** 2026-11-24

## Context

Phase 5 needs two geographic capabilities (SPEC §8):

1. **Geocoding** Jan Aushadhi Kendra addresses that lack latitude/longitude coordinates, without ever geocoding at HTTP request time or violating third-party usage policies.
2. **Nearest-store queries** (`/v1/stores/nearby` and `/v1/stores/by-pincode/{pin}`) bounded to ≤ 50 km, indexed for fast lookups on a corpus of ~10,000–15,000 stores across India, while running identically in local Docker (Apple Silicon ARM64), GitHub Actions CI (`ubuntu-24.04` AMD64) and managed Postgres (ADR-003).

Primary-source facts verified on 2026-11-24:

- **OSMF Nominatim Usage Policy** (`https://operations.osmfoundation.org/policies/nominatim/`): explicitly discourages/prohibits systematic bulk automated geocoding of large address lists against the shared public `nominatim.openstreetmap.org` endpoint (strict ≤ 1 req/s ceiling, donated hardware for map search, recommends self-hosting or commercial OSM providers for batch jobs).
- **Official `postgis/postgis` Docker image:** builds primarily for `linux/amd64`, triggering slow Rosetta emulation on Apple Silicon ARM64 unless replaced by a third-party community image (`imresamu/postgis`) or custom local builds. By contrast, official `postgres:16` ships built-in contrib extensions `cube` and `earthdistance` natively on both `linux/arm64` and `linux/amd64`, and both are standard extensions on managed Postgres hosts (Neon, Supabase, RDS).

## Options

### Geocoding (offline batch only)

| Option | For | Against |
|---|---|---|
| A. Public `nominatim.openstreetmap.org` batch script | Free, zero setup | Violates OSMF Nominatim Usage Policy for bulk runs; risks IP ban |
| B. Commercial API at request time (Google / HERE / Mapbox) | High precision | Per-request cost, latency on critical path, violates SPEC §8 ("never geocode at request time") and leaks queries externally |
| C. **Two-tier offline batch behind `Geocoder` protocol:** deterministic `PincodeCentroidGeocoder` (`confidence=0.500`) + optional `HttpNominatimGeocoder` for self-hosted/commercial endpoints only (hard-blocking `nominatim.openstreetmap.org`) + 150 km pincode-centroid sanity gate | Zero external calls by default; 100% policy-compliant; every store with a valid Indian pincode is searchable offline; high-precision upgrade plugs in without changing callers | Pincode-centroid precision is ~1–5 km until refined by source coordinates or a self-hosted/licensed geocoder |

### Spatial indexing in PostgreSQL

| Option | For | Against |
|---|---|---|
| A. PostGIS `geography(Point, 4326)` + GiST | Exact WGS84 ellipsoid maths; supports arbitrary polygons | Requires changing `docker-compose.yml` & CI to a non-official ARM64 PostGIS image or Rosetta emulation, plus `GeoAlchemy2`/`shapely` C dependencies; overkill for point-radius store search |
| B. **PostgreSQL contrib `cube` + `earthdistance` + GiST index (`ll_to_earth`)** (SPEC §8 sanctioned fallback) | Native in official `postgres:16` on ARM64 and AMD64; zero new Python/Docker dependencies; GiST-indexed bounding-box pruning (`<@ earth_box(...)`) + spherical `earth_distance(...)` (< 0.3% error vs WGS84, i.e. < 30 m at 10 km); plain `NUMERIC(9, 6)` columns keep coordinates exact | Spherical point-to-point distance only (no polygon containment) |

## Decision

1. **Accept Option C for geocoding** (`src/dawacheck/ingest/stores/geocode.py`):
   - All geocoding runs offline via `dawacheck stores geocode` behind the `Geocoder` protocol — never inside an HTTP request handler.
   - Coordinates supplied by an official source inside India's bounding box (`6.5°–37.5° N`, `68.0°–97.5° E`) receive `geocode_source='source_provided'`, `geocode_confidence=1.000`.
   - Stores lacking coordinates default to `PincodeCentroidGeocoder` (`geocode_source='pincode_centroid'`, `geocode_confidence=0.500`), zero network calls.
   - `HttpNominatimGeocoder` supports self-hosted or commercial Nominatim-compatible HTTPS endpoints only, and raises `BlockedGeocoderHostError` if pointed at `nominatim.openstreetmap.org`.
   - Every offline geocode passes `passes_geo_sanity_gate`: must fall inside India's bounding box AND within `150 km` of the store's own pincode centroid when known.

2. **Accept Option B (`cube` + `earthdistance` with GiST)** (`src/dawacheck/db/migrations/versions/0004_stores_and_pincodes.py`, `src/dawacheck/services/stores.py`):
   - `store.lat` and `store.lng` are `NUMERIC(9, 6)` with India bounding-box `CHECK` constraints and a partial GiST expression index `ix_store_earth_gist` on `ll_to_earth(lat::double precision, lng::double precision) WHERE lat IS NOT NULL AND lng IS NOT NULL`.
   - Nearby and pincode-radius queries prune via `<@ earth_box(...)` (GiST index) and sort by `earth_distance(...) ASC`.
   - If v2 ever requires polygon queries (e.g. ward/district boundaries), PostGIS `geography(Point, 4326)` can be added in an additive migration without changing `/v1/stores/*` schemas.

## Consequences

- `docker-compose.yml` and `.github/workflows/ci.yml` stay on official multi-arch `postgres:16` with zero extra Python packages.
- Every store response exposes `geocode_confidence` and `geocode_source` honestly so the UI can distinguish exact locations (`1.000`) from pincode-centroid approximations (`0.500`), alongside `"Hours unknown — call before visiting."` and a key-free maps directions URL (never linking to `janaushadhi.gov.in` while gate G1 is open).
- User GPS coordinates sent to `GET /v1/stores/nearby` are never stored in PostgreSQL, never cached (`Cache-Control: no-store`), and truncated to 2 decimal places (`~1.1 km` grid) in structured logs.

## Evidence (Phase 5, 2026-11-24)

- `tests/unit/test_stores_ingest_and_geocode.py` verifies `BlockedGeocoderHostError` on `nominatim.openstreetmap.org`, `PincodeCentroidGeocoder` `0.500` confidence, and `passes_geo_sanity_gate` rejection of `(0, 0)`, London `(51.5, -0.1)` and Bengaluru-vs-Delhi `> 150 km` drift.
- `tests/integration/test_stores_and_geo.py` runs against real PostgreSQL 16 and verifies `EXPLAIN (ANALYZE)` uses `ix_store_earth_gist`, distance ordering on Bengaluru/Delhi/Mumbai fixtures, zero SQL writes on `/v1/stores/nearby`, and 2-decimal coordinate truncation in logs.
