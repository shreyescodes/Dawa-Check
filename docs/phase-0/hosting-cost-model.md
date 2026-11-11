# Phase 0 — Hosting cost model

Vendor facts were read on vendor pages on 2026-11-11 and 2026-11-12. **Every monthly total below is my estimate**, built from those unit prices and the traffic assumptions in section 2. Nothing has been deployed, so nothing here is a measured bill.

**Markers.** **[V]** vendor page. **[E]** estimate or arithmetic. `TODO(verify)` not confirmed.

Exchange rate used: **₹95 per US dollar**. The RBI reference rate was reported as 95.2492 on 6 Nov 2026 by a secondary listing (`TODO(verify)` on the day of any decision). The pre-launch budget of ₹2,000 a month is therefore about **$21**.

## 1. Vendor facts that constrain the choice

| Need | Finding | Source |
|---|---|---|
| A region in India for the API | **Fly.io, Render and Railway have none.** Each has Singapore | [V] docs.fly.io/reference/regions, render.com/docs/regions, docs.railway.com/reference/regions |
| A region in India for Postgres | **Neon has none** (Singapore). **Supabase has Mumbai** | [V] neon.com/docs/introduction/regions, supabase.com/docs/guides/platform/regions |
| PostgreSQL 16 | Neon: yes. **Supabase lists 15 and 17 only** | [V] neon.com/docs/extensions/pg-extensions; Supabase image repository (`TODO(verify)` in its new-project dialog) |
| `postgis`, `pg_trgm`, `unaccent`, `earthdistance` | Available on Neon, Supabase and Render Postgres | [V] each vendor's extensions page |
| Connection pooling | Neon: built-in PgBouncer. Supabase: shared pooler on all plans. Render: on paid databases | [V] |
| Point-in-time recovery | Neon Launch: up to 7 days, $0.20 per GB-month of history. Render paid: 3 days. **Supabase: add-on at about $100 a month** | [V] |
| Functions in Mumbai for the web app | Vercel: yes (`bom1`); the default region is in the US and must be changed | [V] vercel.com/docs/regions |
| Free web hosting for this project | Vercel Hobby is "restricted to non-commercial personal use only"; ads and paid work make a project commercial; donations do not | [V] vercel.com/docs/limits/fair-use-guidelines |
| Turnstile | Free: "Unlimited challenges", up to 20 widgets, 10 hostnames per widget | [V] developers.cloudflare.com/turnstile/plans |
| Cloudflare Free plan details (CDN, WAF rules, rate-limiting rules) | Not confirmed: the plans page fetched did not describe them | `TODO(verify)` |

Unit prices used:

| Item | Price | Source |
|---|---|---|
| Fly.io machine, Singapore, shared-cpu-1x 256 MB / 1 GB | $2.78 / $8.50 a month | [V] |
| Fly.io machine, Singapore, 512 MB | about $4.68 a month | [E] interpolated; not listed |
| Fly.io | No free tier; bills under $5 are waived for a personal organisation | [V] |
| Neon Launch | $0.106 per compute-unit-hour (smallest size 0.25 units = 1 GB RAM); storage $0.35 per GB-month; scale-to-zero can be disabled on paid plans | [V] |
| Neon Free | 100 compute-unit-hours and 1 GB storage per project; scale-to-zero cannot be disabled | [V] |
| Vercel Pro | $20 a month, with 1M CDN requests and 1 TB included; next tiers $20 (10M requests), $100 (50M), $300 (150M) | [V] vercel.com/docs/pricing/flat-rate-cdn. The pricing page showed a different allowance; the docs figure, which is the worse case, is used |
| Vercel Hobby | $0; 1M CDN requests and 100 GB transfer a month; when exceeded the feature stops until the period resets | [V] |
| Render web service | Starter $7 (512 MB), Standard $25 (2 GB), Pro $85 (4 GB); free instances sleep after 15 minutes | [V] |
| Render Postgres | $6 (256 MB), $19 (1 GB), $40 (2 GB), plus storage at $0.30 per GB | [V] |
| Render bandwidth | 5 GB included on Hobby, then $0.15 per GB | [V] |
| DigitalOcean droplet | 1 GB $6, 2 GB $12 a month, with 1,000 / 2,000 GiB transfer | [V] digitalocean.com/pricing/droplets. Bangalore exists; a Bangalore-specific price was not shown (`TODO(verify)`) |

## 2. Traffic assumptions [E]

| | Visits a day | Web requests a month | API requests reaching the origin a month |
|---|---|---|---|
| Idle (pre-launch) | about 0 | negligible | negligible |
| Baseline | 1,000 | 0.75 million | 30,000 |
| 10× | 10,000 | 7.5 million | 300,000 |
| 100× | 100,000 | 75 million | 3 million |

Assumed: 25 web requests per visit (pages plus assets), 5 API reads per visit with 80% served from CDN cache, database under 2 GB. OCR spend is excluded; it has its own cap (`docs/phase-0/ocr-feasibility.md`).

## 3. Estimated monthly cost [E]

| Option | Idle | 10× | 100× |
|---|---|---|---|
| **H1** Vercel + Fly.io (Singapore) + Neon (Singapore) + Cloudflare | **$5–8** (₹475–760) | **$70–100** (₹6,600–9,500) | **about $430** (₹41,000) |
| **H2** One DigitalOcean VM (web + API + Caddy) + Neon | **$12–15** (₹1,150–1,450) | **$35–65** (₹3,300–6,200) | **$130–180** (₹12,000–17,000) |
| **H3** Everything on Render (Singapore) | **about $20** (₹1,900) | **about $70–95** (₹6,600–9,000) | **$210 plus bandwidth** (₹20,000+) |

Arithmetic:

- **H1 idle:** Vercel Hobby $0 + Fly 512 MB $4.68 + Neon $0 on Free while the database is under 1 GB, or about $3 on Launch with scale-to-zero + Cloudflare $0.
- **H1 at 10×:** Vercel Pro $20 + the 10M-request CDN tier $20 + Fly 1 GB $8.50 (two machines $17) + Neon Launch always-on at 0.25–0.5 units (0.25 × 730 h × $0.106 = $19.35, or $38.70) + storage $0.70.
- **H1 at 100×:** Vercel Pro $20 + the 150M-request tier $300 + two 2 GB Fly machines (about $34) + Neon at 1 unit always-on (730 × $0.106 = $77).
- **H2:** one 2 GB droplet $12 at idle; one or two of them at 10×; plus Neon as above. At 100× I assumed $50–100 of droplets: prices for sizes above 2 GB were not fetched, so that figure is the weakest in the table. Cloudflare caching carries most of the read traffic.
- **H3 idle:** two Starter services $14 + Postgres $6. At 10×: two Standard services $50 + Postgres $19 or $40. At 100×: two Pro services $170 + Postgres $40. Bandwidth beyond 5 GB costs $0.15 per GB unless Cloudflare absorbs it.

All three fit the ₹2,000 pre-launch budget at idle. H3 only just fits.

## 4. What the numbers hide

- **The Vercel line dominates H1 at scale.** At 100× it is about 70% of the bill, because every page asset counts as a CDN request. Baseline traffic (0.75M requests) is already close to the Hobby allowance of 1M, and Hobby does not bill overage: it stops. So H1 needs Vercel Pro ($20) from launch day, which alone uses the whole ₹2,000.
- **A press spike is days, not a month.** The 100× column is a sustained month. A three-day spike costs far less in usage, but a CDN tier change applies for the whole billing cycle.
- **Singapore, not India.** No option gives an Indian region for both API and database except Supabase (Mumbai), which costs more for point-in-time recovery and does not list PostgreSQL 16. Added latency from Singapore is not measured (`TODO(verify)` with a real test in Phase 9); read pages are cached at Cloudflare's edge in India either way.
- **Neon Free cannot stay awake.** The first request after five idle minutes waits for the database to resume ("a few hundred milliseconds" per Neon). Acceptable pre-launch, not for the 150 ms search target, so launch needs the paid plan.

## 5. Scores

| Option | Operations burden (1 = least) | Learning value (5 = most) | Why |
|---|---|---|---|
| H1 | 2 | 3 | Four vendors to configure, but none needs a server administered. Teaches deploys, environment config, CDN and managed Postgres |
| H2 | 4 | 5 | The owner patches the VM, runs TLS and handles restarts. Teaches the most, and is the easiest to get wrong alone |
| H3 | 1 | 2 | One dashboard. Least to learn and least control over cost at scale |

## 6. Recommendation

**H1, with Neon rather than Supabase**, for launch: Vercel + one Fly.io machine in Singapore + Neon Launch in Singapore + Cloudflare Free with Turnstile. It keeps PostgreSQL 16 as the stack requires, has every extension, includes pooling and a 7-day restore window, and costs $5–8 a month before launch.

Two caveats the owner should decide on:

1. **Budget at launch.** Running the public site on Vercel Hobby is risky at even baseline traffic. Plan for about $28–35 a month (₹2,700–3,300) from launch, which is above the ₹2,000 pre-launch figure.
2. **The web tier is the expensive part at scale.** If the Vercel CDN tiers become the main cost, the fallback is to serve the web app from the same VM or from Cloudflare. ADR-003 records this as the exit.

H2 remains the post-launch learning stretch the SPEC describes.

## 7. Not verified

- Cloudflare Free plan contents other than Turnstile.
- Whether Vercel Hobby may select the Mumbai region.
- Fly.io 512 MB price in Singapore (interpolated).
- DigitalOcean Bangalore price parity; AWS Mumbai and Lightsail prices (not fetched).
- Railway backup retention; Render Postgres 16 availability and minimum storage.
- Supabase's PostgreSQL versions, in its project-creation dialog.
- Sentry and uptime-monitor free tiers (not fetched).
- Written confirmation from Vercel that this project counts as non-commercial.
