# ADR-015: Rebuild current NPPA ceiling prices from a manifest of Gazette notifications

- **Status:** Accepted (Phase 3, 2026-11-23)
- **Date:** 2026-11-23

## Context

Phase 0 (`docs/data-sources.md` S1) established three primary-source facts about NPPA ceiling prices:

1. No current consolidated ceiling-price file exists on `nppa.gov.in` (the newest "As On" consolidated PDF is dated 30 September 2020; the 2026 compendium links to an interactive IPDMS dashboard).
2. `https://www.nppa.gov.in/robots.txt` returns HTTP 403, so we do not crawl NPPA's listing pages automatically.
3. Current ceilings are defined legally by the annual WPI revision notifications (for 2026: S.O. 1575(E) with 767 NLEM 2022 rows, S.O. 1581(E) with 138 NLEM 2015 rows, and S.O. 1582(E) with 6 NLEM 2011 rows, all dated 25 March 2026 and effective 1 April 2026) plus any later individual S.O. notifications that revise specific formulations.

Furthermore, parsing plain extracted text from S.O. 1575(E) in Phase 2 revealed that without column boundaries, dosage-form modifiers (`Conventional/Effervescent/Dispersible/`, `Inhalation (`) leak into the medicine name column when text wraps across lines.

## Options

| Option | For | Against |
|---|---|---|
| A. Hand-maintained manifest (`data/sources/nppa.csv`) + polite conditional GET + PDF table-grid extraction + SCD2 replay | Never crawls `nppa.gov.in`; every notification URL and effective date is reviewed in git; PDF column borders cleanly separate all 7 columns with zero regex guessing; chronological replay models the legal supersession rule exactly | Adding a new amendment notification requires a one-line PR to `data/sources/nppa.csv` |
| B. Scrape NPPA's "Circulars / Orders" HTML table automatically | Discovers new S.O.s without manual intervention | Violates our conservative reading of `robots.txt` 403; brittle against HTML changes; risks ingesting non-ceiling circulars |
| C. Parse flat extracted text with regexes | Uses fewer PDF internals | Leaks wrapped dosage-form words into ingredient names; brittle on unusual units like `1000ml Glass` or `Combi pack` |

## Decision

Option A.

- `data/sources/nppa.csv` lists every notification (`series`, `notification_ref`, `notified_on`, `effective_from`, `url`, `fixture_path`, `expected_rows`, `nlem_ref`, `notes`). Entries are validated by Pydantic and processed in chronological order `(effective_from, notified_on)`.
- `Fetcher` (`src/dawacheck/ingest/http.py`) downloads only listed HTTPS URLs, identifies itself as `DawaCheck-pipeline/0.1.0 (+https://github.com/shreyescodes)` (the owner's public profile; the repository is private), enforces ≤ 1 request/second, forbids redirects, caps response size at 50 MB and sends `If-None-Match` / `If-Modified-Since`.
- `extract_nppa_pdf` (`src/dawacheck/ingest/nppa/extract.py`) reads each PDF's drawn column and row borders (`re` rectangles) plus positioned text spans to extract the exact 7 cells `(1)..(6b)`. Its schema contract requires the English table header, the expected `S.O.` reference, 8 column grid lines, contiguous serials `1..N` and the `Notes:` terminator; any drift raises `SchemaContractError`.
- Regulatory ratio notes (S.O. 1575(E) notes (h) Enoxaparin, (i) Paclitaxel, (j) Budesonide) are expressed in a cited curation file (`data/curation/ceiling_ratio_rules.csv`) rather than hardcoded in Python.
- Unreadable or pack-specific rows are routed to `match_review_queue` with their exact extracted columns and reason; none are dropped.

## Consequences

- Adding a new NPPA amendment order is a small, reviewable git diff to `data/sources/nppa.csv`.
- A weekly scheduled workflow (`.github/workflows/pipeline.yml`) still fetches the listed URLs politely and alerts via a GitHub issue if a document changes, disappears or breaks the schema contract.
- If a future single-drug amendment notification uses a different PDF table layout from the 7-column annual WPI template, the schema contract will fail loudly and a dedicated extractor variant (with its own fixture) will be added rather than silently misparsing rows.

## Evidence

- All three 2026 annual WPI notifications (767 + 138 + 6 = 911 rows) extract with 100% exact contiguous serials `1..N`, zero incomplete rows and zero cross-file `(formulation_key, unit)` collisions (`tests/unit/ingest/test_nppa_extract_and_silver.py`).
- Grid extraction surfaced a real clinical and data bug from Phase 2: `MDI` and `DPI` inhalers had been merged into one `inhaler` form, causing Budesonide MDI (₹2.08/dose) and DPI (₹3.41/dose) to collide. Separating `metered_dose_inhaler` and `dry_powder_inhaler` in `domain/forms.py` resolved all four within-file collisions and improved patient safety.
