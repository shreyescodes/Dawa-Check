# ADR-003: Where the system runs

- **Status:** Proposed (Phase 0). Accepted in Phase 9, after a latency test from India.
- **Date:** 2026-11-12

## Context

Three things need hosting: a Next.js web app, one FastAPI container and PostgreSQL 16 with `pg_trgm`, `unaccent` and PostGIS. Users are in India. The owner is new to operations and has ₹2,000 a month (about $21) before launch. A press mention could multiply traffic by 100 for a few days.

Vendor facts, prices, assumptions and arithmetic are in `docs/phase-0/hosting-cost-model.md`. Monthly totals there are estimates; nothing has been deployed.

## Options

| Option | Idle | 10× | 100× | Operations burden | Learning value |
|---|---|---|---|---|---|
| **H1** Vercel + Fly.io (Singapore) + Neon (Singapore) + Cloudflare | $5–8 | $70–100 | about $430 | low | medium |
| **H2** One VM in Bangalore (web + API + Caddy) + Neon | $12–15 | $35–65 | $130–180 | high | high |
| **H3** Everything on Render (Singapore) | about $20 | $70–95 | $210 plus bandwidth | lowest | low |

Findings that narrow the choice:

- No managed container platform checked (Fly.io, Render, Railway) has an Indian region. All have Singapore.
- Neon offers PostgreSQL 16 with every required extension, built-in pooling and a 7-day restore window on its pay-as-you-go plan, in Singapore.
- Supabase has a Mumbai region but lists PostgreSQL 15 and 17 only, and charges about $100 a month for point-in-time recovery.
- Vercel's free plan stops serving when its allowance is used up, and baseline launch traffic is already near that allowance.

## Decision (proposed)

**H1 with Neon**: Vercel for the web app, one Fly.io machine in Singapore for the API, Neon in Singapore for the database, Cloudflare Free in front of the API with Turnstile.

- Before launch: Vercel Hobby, Neon Free or Launch with scale-to-zero. About $5–8 a month.
- From launch: Vercel Pro and Neon Launch with scale-to-zero disabled. About $28–35 a month, which exceeds the ₹2,000 pre-launch figure and needs the owner's approval.

**Exit if the web tier becomes the main cost:** move the web app onto the API's VM or onto Cloudflare, keeping the API and database where they are. H2 stays the post-launch learning stretch from SPEC §12.

## Consequences

- API and database sit in Singapore, so uncached requests cross to another country. Read pages are cached at Cloudflare's edge in India; search and analysis are not. The 150 ms search target must be tested from India in Phase 9 before this ADR is accepted.
- Alembic migrations use Neon's direct connection; the application uses the pooled one.
- Four vendor accounts to create and secure. All are human tasks.
- Prescription images already leave India for OCR; this decision does not add a new cross-border flow for them, but the privacy notice must name the hosting region.

## Open items

- `TODO(verify)`: Cloudflare Free plan limits for WAF and rate-limiting rules; Fly.io 512 MB price in Singapore; whether Vercel Hobby may use the Mumbai region; written confirmation that the project is non-commercial under Vercel's terms.
- Measure Singapore latency from an Indian network.
