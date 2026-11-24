# Architecture decision records

Each record states the context, the options considered, the decision and its consequences. A record starts as **Proposed** and becomes **Accepted** when the evidence it names exists.

| # | Decision | Status | Decided in |
|---|---|---|---|
| [001](001-modular-monolith.md) | One Python package with enforced layers | **Accepted** | Phase 1 |
| [002](002-search-engine.md) | Search in PostgreSQL first; switch only on a benchmark | **Accepted** | Phase 4 |
| [003](003-hosting.md) | Vercel + Fly.io + Neon + Cloudflare | Proposed | Phase 9 |
| [004](004-ocr-provider-and-model.md) | Vision model chosen by the eval harness | Proposed | Phase 6 |
| [005](005-licences.md) | Apache-2.0 for code; CC BY 4.0 for data we author | Code: Accepted. Data: Proposed | Owner (code, 2026-11-12); legal review (data) |
| [007](007-data-promotion.md) | Single-transaction gold promotion with SCD2 + content-addressed bronze | **Accepted** | Phase 3 |
| [008](008-monorepo-tooling.md) | uv + pnpm behind one Makefile; no monorepo tool | **Accepted** | Phase 1 |
| [013](013-geocoder-and-geo-queries.md) | Offline-only two-tier geocoding + PostgreSQL `earthdistance` GiST | **Accepted** | Phase 5 |
| [015](015-ceiling-price-ingestion.md) | Rebuild NPPA ceilings from a manifest of Gazette notifications via PDF grid geometry | **Accepted** | Phase 3 |

Backlog (SPEC §19): 006 shared-report storage · 009 i18n scope · 010 analytics · 011 OCR sync or async · 012 map tiles · 014 brand coverage (NRCeS licence).
