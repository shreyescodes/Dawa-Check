# DawaCheck — Product & Technical Specification (v1)

Written 11 Nov 2026. Audience: Claude Code and the human maintainer. "DawaCheck" is a working name.

**Legend.** **DECIDED** = follow it. **VERIFY** = the author believes this but has not confirmed it — check a primary source before relying on it. **ADR** = decide with evidence and record it in `docs/adr/`.

---

## 0. Context and honest positioning

**Problem.** Patients are usually handed a branded prescription and never learn that same-formulation alternatives — including government Jan Aushadhi generics — often cost a fraction. The information exists, but in fragments.

**This is not a first-mover play.** Re-checked in Phase 0 on 2026-11-11 (evidence in `docs/phase-0/competitive-check.md`):
- NPPA's *Pharma Sahi Daam* is a maintained web portal and app. It already shows brand prices, NPPA ceiling prices with their notification numbers, other available brands for a formulation, and a complaint flow (Pharma Jan Samadhan).
- *MediSaathi* already offers prescription upload with OCR, alternatives grouped by salt and strength, and price comparison across seven online pharmacies. It is ad-funded, closed source and English-only.
- Medkart's compare tool compares a medicine against Medkart's own prices; Medkart sells medicines.
- PMBI's *Jan Aushadhi Sugam* app and website already locate Kendras.
- Generic e-commerce players (Truemeds, Dava India, SayaCare, Medbuzz) were not re-checked.

**Positioning.** An open-source, ad-free companion to the government's own tools: read a prescription, show the exact same-formulation Jan Aushadhi option and the official ceiling price where one exists, and give the patient a card to show the pharmacist, in English or Hindi. No claim of "first" or "only".

**Differentiation (soft moats — be honest about it):**
1. Neutral: no checkout, no ads, no affiliate links.
2. Provenance: every number traces to an official source and is explained in a public methodology.
3. Open code, open data (monthly dataset release).
4. Prescription-first: scan → confirm → full analysis, with a human confirmation step.
5. "Pharmacist card": the exact salt + strength + form to ask for, in English and Hindi.
6. Jan Aushadhi store finder.

Phase 0 verdict on these six: 1 holds against commercial tools but is not unique (the NPPA tool is also neutral); 2 holds except for brand MRPs, which have no official bulk source; 3 holds for code, while open data depends on PMBI's permission; 4 is weaker than hoped, since MediSaathi also reads prescriptions; 5 holds; 6 is not a differentiator alone. The combination is what no product read offers.

The real moat is trust and community-curated data, not technology.

**Architecture at a glance**

```mermaid
flowchart LR
  subgraph Sources
    NPPA[NPPA price lists]
    PMBI[Jan Aushadhi lists]
    GEO[Store + pincode data]
  end
  NPPA --> ING
  PMBI --> ING
  GEO --> ING
  ING["Pipeline CLI<br/>bronze → silver → gold<br/>quality gates"] --> PG[("PostgreSQL<br/>pg_trgm + PostGIS")]
  PG --> API["FastAPI modular monolith<br/>domain · services · api"]
  API <--> VIS["Vision LLM<br/>reads text only"]
  API --> CDN["Cloudflare<br/>CDN · WAF · Turnstile"]
  CDN --> WEB["Next.js PWA<br/>en / hi"]
  WEB --> U((Patient))
```

---

## 1. Scope

**Jobs to be done:** (1) "I have a prescription — what are my cheaper same-formulation options?" (2) "What is the official price cap for this medicine?" (3) "Where is the nearest Jan Aushadhi Kendra?" (4) "What exactly do I ask the pharmacist for?"

**v1 flows**
- **F1 Search** — typo-tolerant search by brand or ingredient.
- **F2 Scan → Confirm → Analyse** — photo of a prescription, line-by-line confirmation, savings analysis.
- **F3 Pharmacist card** — salt + strength + form in large type, English/Hindi, shareable as an image.
- **F4 Store finder** — GPS or pincode.
- **F5 Share report** — opt-in, expires in 30 days, deletable.
- **F6 Methodology and data-freshness pages.**

**Non-goals (v1):** ordering/delivery/affiliate; doctor or clinic recommendations; therapeutic-class alternatives; dosing or interaction advice; user accounts; price crowdsourcing; native apps; non-India markets; languages beyond en/hi; any ML beyond OCR extraction. Any addition needs an ADR and human approval.

**Success metrics**
- Product: confirmed-prescription analyses per week; share rate; search→result click-through.
- Quality (initial targets, revise after the baseline eval): OCR drug-name line recall ≥ 90%, hallucinated-line rate ≤ 2% on the golden set; zero Tier-A false equivalences in a 50-item manual audit.
- Freshness: NPPA-derived data ≤ 7 days old.
- Reliability: 99.5% monthly availability on read paths.
- Cost: pre-launch infra ≤ ₹2,000/month; OCR spend hard-capped.

---

## 2. Truthful-claims policy (product, copy and press statistics)

**Terminology.**
- **MRP** — the legal *maximum* retail price per pack, taxes included (DPCO 2013 para 2(1)(r): "the ceiling price or the retail price plus local taxes and duties as applicable"). A pharmacy may sell below it. We do not know what anyone actually paid.
- **NPPA ceiling price** — the NPPA-notified maximum price per unit, excluding GST, for *scheduled* formulations under DPCO 2013; revised every year on 1 April in line with WPI, up or down (para 16). Verified in Phase 0: the 2026 revision is S.O. 1575(E), +0.64956%.
- **Same-formulation alternative**, **price spread**, **potential saving** — the only comparison vocabulary used in UI and press material.

**Rules**
- **R1 — `above_ceiling` flag.** (Revised 2026-11-12 after the Phase 0 claims review; owner-approved.) Show only if *all* hold:
  - the formulation is scheduled, with a ceiling price valid on the date of the MRP being compared;
  - that ceiling was notified **at least 60 days** before that date. DPCO 2013 paras 13(1) and 16(4) give manufacturers 45 days to bring stock already in the market in line; 60 adds a margin;
  - strength, dosage form and unit match exactly;
  - the product is **not** an injection, an inhalation product, or a formulation with a separately notified or pack-specific price. Such products may hold their own approved price (para 11(3));
  - the MRP is < 12 months old;
  - `mrp_unit > ceiling_unit × (1 + gst) × (1 + tol)`, where `gst` comes from the dated `gst_rate` table (5% from 22 Sep 2025, 12% before; if the date of the MRP is unknown use 12%, the highest rate that has applied) and `tol` defaults to 1%.

  Copy for an officially published MRP: "The listed MRP appears to exceed the NPPA ceiling price for this formulation. Some products have a separately approved price, and prices change — please verify on NPPA's Pharma Sahi Daam."

  **When the MRP was typed by the user, that wording is never shown.** Show the ceiling, the arithmetic, and: "The price you entered is higher than the NPPA ceiling price plus GST for this formulation. Please re-check the pack size and MRP, then verify on Pharma Sahi Daam." Only after the user confirms the pack details, add: "If the price on your pack still looks higher, NPPA takes reports through Pharma Jan Samadhan (helpline 1800 111 255)."

  Never shown for non-scheduled formulations. An MRP below ceiling × (1 + GST) is normal and is never described as a discount.
- **R2 — Non-scheduled formulations.** A manufacturer may not raise the MRP by more than ten percent in any twelve months (DPCO 2013 para 20). We show price spread only, never a violation flag.
- **R3 — Savings.** `(confirmed product unit price − alternative unit price) × quantity`. The confirmed product's price is the MRP the user reads off their own pack and types in, because no official bulk source of brand MRPs exists (decided 2026-11-12). It is used for the calculation only and is never stored or logged. If no MRP is entered, show the alternative's price and the ceiling price with no subtraction. If quantity is unknown, show per-unit and per-pack only. Always "potential". Show the formula behind an info icon and state: "Compares the MRP you entered with the listed Jan Aushadhi MRP. Pharmacies may charge less than MRP."
- **R4 — Language.** No "overcharge", "scam", "fraud", "loot". No naming-and-shaming of manufacturers or pharmacies. No quality claims about any product unless sourced to an official document that is linked.
- **R5 — Aggregate statistics** ("we analysed 10 prescriptions…") must be reproducible from `analysis/` (scripts + committed inputs), published with methodology, and reviewed against R4 before publishing.
- **R6 — Corrections.** `/data` has "Report an error". Acknowledge within 72 hours; fix or explain publicly in `CHANGELOG-data.md`.

---

## 3. Domain model and equivalence engine (the core of the product)

**Entities (DECIDED; types indicative)**
- `source`, `raw_artifact(url, retrieved_at, sha256, http_meta)`, `ingest_run(status, rows_in/out, gate_results)`.
- `ingredient(inn_name, synonyms[], atc_code?)`, `salt_form(ingredient_id, name)`.
- `formulation(key, dosage_form, release, route, is_scheduled, nlem_ref?)` + `formulation_component(ingredient_id, salt_form_id?, strength_value, strength_unit, per_value, per_unit)`. `key` is canonical, e.g. `metformin|500mg|tablet|ir|oral`; combination products have sorted components.
- `product(formulation_id?, brand_name, manufacturer?, channel{brand|jan_aushadhi|generic}, pack_qty, pack_unit, pack_desc, mapping_source{official_list|curated_csv|parser_inferred}, mapping_confidence, source_ref)`.
- `price(product_id, mrp_pack, mrp_unit, valid_from, valid_to, retrieved_at, raw_artifact_id)` — SCD2. Money columns are `NUMERIC(12,4)`. Holds officially published MRPs only (Jan Aushadhi, NPPA lists). A branded product's MRP is typed by the user at analysis time and never stored (§2 R3).
- `ceiling_price(formulation_id, unit_price_ex_gst, unit, notification_ref, valid_from, valid_to, raw_artifact_id)`; `gst_rate(scope, rate, valid_from, valid_to, source_ref)`.
- `caution_flag(formulation_id|ingredient_id, kind{nti|biologic|device|controlled|antimicrobial|other}, text_en, text_hi, source_ref)`.
- `store(kendra_code, name, address, state, district, pincode, geom, geocode_confidence, last_seen_at)`; `pincode(pincode, lat, lng, state, district)`.
- `shared_report(id [128-bit random], items_json, created_at, expires_at, delete_token_hash)` — the only user-content table.
- `match_review_queue` — low-confidence or unparsed rows awaiting human curation.

**Equivalence tiers (DECIDED)**
- **Tier A (substitute):** same base-ingredient set, same strength per unit, same dosage form, same release type, same route. Salt forms may differ only if listed with a source in `data/curation/salt_form_equivalence.csv`; otherwise the pair is Tier B. Equivalences stated by the regulator itself (for example note (g) of S.O. 1575(E) on Sodium Valproate) are entered there with the notification as their source.
- **Tier B (related):** same ingredient set but different strength, pack, form or salt form. Shown as "related — differs in X". Never a substitute, never a savings headline.
- **Tier C (therapeutic alternatives): out of scope. Never implement.**

**Normalisation rules (in `domain/`, property-tested)**
- Units: mg, mcg/µg, g, IU, %, ml, mg/5 ml, etc.; always compare strength *per unit*.
- Release types are distinct: IR (default), SR/ER/XR/CR/MR/DR/EC. ODT, dispersible and chewable are distinct dosage forms.
- Brand suffixes (SR, XL, DS, Forte, Plus) are **signals, not noise** — resolve through curation, never strip blindly.
- Pack parsing ("10 tabs", "strip of 15", "100 ml", "1 vial of 2 ml", "15 g tube"). Unparseable packs go to the review queue — never guess. Kits/co-packs are excluded.
- Unit price = pack price ÷ pack quantity. Units must match to compare (tablet↔tablet, ml↔ml).
- A ceiling price is matched on exact strength and dosage form. Nothing is extrapolated to other strengths by code. The only exceptions are the ratio rules the regulator states (S.O. 1575(E) notes (h) Enoxaparin, (i) Paclitaxel, (j) Budesonide respirator solution), kept in a cited curation file.
- The Jan Aushadhi list has no structured composition, only a free-text name. Every Jan Aushadhi mapping therefore starts as `parser_inferred` in the review queue and becomes `curated_csv` only when a person approves the row with its source line cited. No Jan Aushadhi product is shown as a substitute before that.

**Ranking:** within Tier A by unit price ascending; Jan Aushadhi items labelled. No ranking by "quality".

**Caution policy.** For narrow-therapeutic-index drugs (e.g. anticoagulants, antiepileptics, thyroid hormone, immunosuppressants, digoxin, lithium — curated with sources), biologics/biosimilars, inhalers/devices, controlled or Schedule H1/X drugs, and antimicrobials: show prices but suppress the "cheaper" call-to-action and show "Talk to your doctor before switching". Every entry needs a cited source and a pharmacist's or doctor's sign-off before launch. Until that review, all modified-release products (SR/ER/XR/CR/MR/DR) get the caution treatment, because the same release label does not guarantee the same release mechanism.

**Invariants to property-test:** Tier A is an equivalence relation (reflexive, symmetric, transitive); a product is never its own alternative; `savings(a→b) = −savings(b→a)`; pack/strength parse→format→parse round-trips; results are deterministic.

---

## 4. Data sources and ingestion

### 4.1 Candidate sources — all VERIFY; Phase 0 produces `docs/data-sources.md`
| ID | Source | Use | Find out |
|---|---|---|---|
| S1 | NPPA (nppa.gov.in) ceiling-price notifications, scheduled formulations (DPCO 2013 Schedule I) | ceiling price per formulation | format (PDF/XLS?), cadence, annual revision, terms, robots |
| S2 | NPPA brand/manufacturer-level price lists and whatever data feeds Pharma Sahi Daam | brand → formulation → MRP for scheduled formulations | is bulk data published or an official API offered? If only a private app API: **do not use**; ask NPPA formally |
| S3 | PMBI Jan Aushadhi product list (janaushadhi.gov.in) | generic names, strengths, packs, MRP | format, cadence, terms |
| S4 | Jan Aushadhi Kendra directory/locator; data.gov.in datasets | store directory | coordinates present? terms |
| S5 | India Post pincode directory (data.gov.in) | pincode → coordinates | coverage, licence |
| S6 | NLEM (National List of Essential Medicines) | scheduled-formulation reference | format |
| S7 | GST rate notifications for medicines | `gst_max`, history | current and historical rates |
| S8 | WHO ATC/INN or similar | ingredient canonicalisation | licence compatible with open data? |

### 4.2 The hard problem: brand → formulation coverage
There is no known clean, open, official database of all Indian brands with compositions and prices. Options:

| Option | Coverage | Trust | Legal / ethical | Decision |
|---|---|---|---|---|
| A. Official-only scope (scheduled formulations + Jan Aushadhi) | partial, high value | highest | clean | **DECIDED for MVP** |
| B. A + curated top-N brands via PR-reviewed CSVs with citations | grows slowly | high if cited | clean | **DECIDED** |
| C. Scrape commercial pharmacy catalogues | broad | medium | ToS/IP risk; destroys the neutrality story | **REJECTED** |
| D. License a commercial drug database | broad | high | cost; redistribution limits | out of scope; revisit |
| E. Formal bulk-data request to NPPA/PMBI (incl. RTI) | maybe large | highest | clean | human task, run in parallel |

**Phase-0 go/no-go:** if neither S1/S2 nor S3 yields structured, redistributable data, fall back to hand-curating ~300 formulations from the NLEM/ceiling-price documents (cited), say so in the README, and re-plan. Do not build UI on guesses.

### 4.3 Pipeline (DECIDED)
- **Bronze** — immutable raw snapshots (file + sha256 + URL + retrieved_at + headers). **Silver** — parsed, typed, schema-validated rows per source. **Gold** — canonical entities in Postgres. Every stage idempotent and re-runnable from stored raw data.
- One parser per source, each with a schema contract (expected columns/sheets) so format drift fails loudly.
- **Quality gates** (a failing gate aborts the run and changes nothing): non-null keys; price > 0; unit price inside a plausible band per dosage form; MRP-vs-ceiling sanity; duplicate (brand, pack) detection; row-count delta vs previous run within ±X% unless `--accept-delta`; referential integrity; every priced product has a formulation or sits in the review queue; stores inside India's bounding box.
- **Promotion** — one DB transaction: load → gates → commit, else roll back. Prices are SCD2 so history is queryable. Gate results are stored on `ingest_run`. ADR-007 compares this with pointer-flip releases.
- **Schedule** — GitHub Actions cron: S1/S2 weekly (+ manual trigger), stores monthly, reference data on demand. On failure open a GitHub issue with the log; never skip silently.
- **Open-data release** — monthly: CSV + Parquet + SQLite with README, schema, checksums and licence.
- **Politeness and licensing** — CLAUDE.md rule 7. Record each source's licence/attribution needs (VERIFY). Commit only small fixtures whose licence allows it.

---

## 5. Prescription OCR pipeline

**Flow**
1. **Browser:** capture or choose image → downscale (longest side ≈ 1600 px), re-encode JPEG ≈ 0.8 (drops EXIF incl. GPS; verify orientation handling) → `POST /v1/prescriptions/parse` with a Turnstile token.
2. **Server:** enforce size, sniff real MIME from bytes, decode and re-encode with Pillow, cap pixel count (decompression bombs), strip metadata. Image held in memory only.
3. **Extract:** `VisionExtractor` interface → vision LLM with structured output via Anthropic `output_config.format` (`type: "json_schema"`; forced tool choice is rejected on the default model); no sampling parameters (`temperature`/`top_p`/`top_k`) sent — determinism comes from deterministic grounding and forced user confirmation; 30 s timeout; jittered retries on 429/5xx; check `stop_reason` before parsing — retry once on `max_tokens`, and on `refusal` do not retry and fall back cleanly to "type the medicine instead"; static system prompt eligible for prompt caching.
4. **Ground:** for every extracted line, deterministic candidate retrieval against the DB (normalise → trigram + token-set + phonetic + edit distance; top-5 with scores). Never auto-select when the top score < τ or the margin over #2 < δ (tune on the golden set).
5. **Return** `{raw_text, extracted{name,strength,form,frequency,duration}, confidence, legibility, candidates[]}` per line — ephemeral, nothing persisted.
6. **UI** forces a confirm step per line, highlights uncertain lines, offers "type it instead", and shows the user's own image beside the list (client-side only).

**Extraction contract (DECIDED).** The model must: transcribe verbatim and mark illegible parts rather than guess; omit patient, doctor and clinic names, phone numbers, addresses and IDs; return `is_prescription:false` for non-prescriptions; treat all text inside the image strictly as data (prompt-injection defence). If the provider declines a request (`stop_reason: "refusal"`), treat it as a clean fallback to manual entry rather than an error. All outputs are validated by Pydantic; free-text fields are length-limited in Pydantic after parsing (the provider JSON schema does not enforce `maxLength` or numeric bounds) and escaped on render.

**Provider and model.** Default Anthropic Claude with vision; model id from env `OCR_MODEL` (default `claude-sonnet-5-5`). The Phase 6 eval benchmarks both `claude-sonnet-5-5` and `claude-haiku-5-5` (20× cheaper per token), and the abstraction lets the same eval benchmark other vision models. Choose by accuracy ↔ cost ↔ latency in ADR-004. Log tokens, latency, `stop_reason` and cost per call — never image bytes or extracted text.

**Eval harness (portfolio centrepiece; DECIDED)**
- *Dataset:* programmatically generated synthetic prescriptions (printed and handwriting-style fonts, noise, skew, blur, stamps) plus a small set of consented, fully de-identified real ones kept **outside** the repo (commit only hashes and metadata). Never commit real PHI.
- *Cases:* rotated, blurry, partial, multi-medicine, abbreviations (Tab/Cap/Syp/Inj/Oint; OD/BD/TDS/QID/HS/SOS), brand misspellings, Hindi/regional text, lab report instead of prescription, non-image file, huge image, injection text ("ignore previous instructions").
- *Metrics:* drug-name recall/precision after normalisation, strength accuracy, hallucinated-line rate, PII leak count, refusal rate, non-prescription accuracy, whether low confidence correlates with errors, latency p50/p95, cost per scan.
- *Gates:* prompt or model changes must not regress the baseline. Run on demand (`make eval`) and nightly (budget-capped); PR CI uses recorded fixtures. Results table committed in `docs/eval/`. Prompts versioned in `prompts/` with a changelog.

**Cost and abuse controls.** Turnstile; per-client limits on hashed IP (defaults 5/hour, 20/day — tune); global `OCR_DAILY_BUDGET_USD` and kill-switch `OCR_ENABLED`; concurrency semaphore to respect provider limits; 429/503 with `Retry-After` and a friendly "type the medicine instead" UI. No result caching by default (privacy); ADR may allow a ≤ 60 s in-memory dedupe for double-taps. Use a dedicated provider API key/workspace with its own spend limit.

**Privacy disclosure.** Images are processed by Anthropic outside India (no India inference residency option). Under Anthropic's default commercial retention terms, inputs and outputs are automatically deleted within 30 days of receipt (trust-and-safety flagged content may be retained up to 2 years); zero data retention requires a separate sales arrangement (human decision). Nothing is stored on our side. Show notice + consent before the first upload; state clearly that nothing is stored on our side.

---

## 6. API (v1, JSON, problem+json errors)

| Method | Path | Notes |
|---|---|---|
| GET | `/v1/search?q=&limit=` | typo-tolerant; brands + formulations; cacheable |
| GET | `/v1/formulations/{id}` | components, scheduled?, ceiling price + validity, caution flags |
| GET | `/v1/formulations/{id}/products` | brands + Jan Aushadhi with unit prices |
| GET | `/v1/products/{id}` | product + price history |
| GET | `/v1/products/{id}/alternatives` | Tier A and Tier B with reasons |
| POST | `/v1/prescriptions/parse` | multipart image; Turnstile; ephemeral |
| POST | `/v1/analysis` | confirmed items (+ optional qty/days) → per-item and total potential savings; stateless |
| POST | `/v1/reports` | opt-in persist; returns id + delete token; TTL 30 d; `Idempotency-Key` |
| GET/DELETE | `/v1/reports/{id}` | read / delete with token |
| GET | `/v1/stores/nearby?lat=&lng=&radius_km=` and `/v1/stores/by-pincode/{pin}` | |
| GET | `/v1/meta/freshness` | per-source last-updated, row counts, dataset release |
| GET | `/healthz`, `/readyz` | liveness / readiness (DB check) |

Conventions: cursor pagination; ETag + `Cache-Control` on GETs; rate-limit headers; request IDs; no PII in URLs; coordinates truncated in logs.

---

## 7. Search (DECIDED: Postgres-only to start)
- `pg_trgm` GIN on normalised brand and ingredient names + prefix `tsvector`; synonyms table; ranking exact > prefix > trigram similarity, boosted for scheduled formulations. Handle misspellings, missing spaces, trailing strengths ("500", "mg"), case and hyphens. Devanagari→Latin transliteration is v2.
- **Target:** p95 < 150 ms at 50 rps on the smallest production instance with the real corpus. Benchmark against a synthetic corpus 10× larger. If the target is missed → ADR to put Typesense or Meilisearch behind `SearchProvider`. Decide by measurement, not preference.
- Golden relevance tests: query → expected top-3.

## 8. Stores and geo
- Postgres + PostGIS `geography(Point)` with GiST (`ST_DWithin`, `ST_Distance`); fallback `earthdistance`. Support pincode and city search — many users decline GPS.
- Offline batch geocoding for stores lacking coordinates (check the Nominatim public-instance policy — bulk use may be disallowed; ADR-013), storing `geocode_confidence`. **Never geocode at request time.**
- GPS coordinates are used only within the request; never stored; logs truncate to 2 decimals. Show "hours unknown — call before visiting". Directions via a maps URL scheme (no API key). No direct links to janaushadhi.gov.in until PMBI gives permission: its hyperlink policy requires prior permission (decided 2026-11-12).

## 9. Backend architecture
- **Why two runtimes:** SEO, PWA and performance need Next.js SSR/ISR; pipeline, domain logic and OCR are Python-native; the contract between them is OpenAPI.
- Modular monolith; services own use-cases; repositories wrap SQL; ORM models never leak into API schemas. Async throughout; pool sized for PgBouncer/serverless Postgres; statement timeouts; public endpoints use a read-only DB role.
- Alembic migrations with expand/contract — never a breaking migration in a single deploy.
- Settings via environment (12-factor); structured JSON logs with request IDs; Sentry; optional `/metrics`.
- Background work is an out-of-process CLI. A queue is added only if OCR moves async (ADR-011).
- **OCR is synchronous in v1** (p95 target ≤ 12 s) with a concurrency cap; keep the API shape forward-compatible with `202 + job id`.

## 10. Frontend
- Next.js App Router; server components for SEO pages, client components for scan and analysis; React Query; generated OpenAPI client only.
- i18n from day one (en + hi): all strings externalised; Hindi reviewed by a native reader. PWA: installable, offline shell only.
- **Pages:** `/`, `/search`, `/m/[formulation-slug]` (SEO), `/brand/[slug]`, `/scan`, `/analysis`, `/r/[id]`, `/stores`, `/card`, `/methodology`, `/data`, `/about`, `/privacy`, `/terms`, `/disclaimer`.
- **Budgets (Lighthouse CI):** LCP ≤ 2.5 s and TBT ≤ 200 ms on a mid-range Android over throttled 4G; initial JS ≤ 150 KB gzipped on `/`; map and camera code lazy-loaded; Devanagari font subset.
- **Accessibility:** WCAG 2.2 AA; axe in CI; keyboard and screen-reader paths; ≥ 44 px targets; colour is never the only signal.
- **Map:** Leaflet + OSM-based tiles; check the tile-usage policy and pick a provider that survives a traffic spike (ADR-012).
- **SEO:** programmatic pages only for formulations passing minimum-data thresholds; canonical URLs; sitemap; schema.org `Drug` JSON-LD (VERIFY properties); OG images show savings only, never drug names; `noindex` on report pages.
- **Analytics:** cookieless, privacy-first; events never contain medicine names; no session replay.
- **Copy:** plain, short, calm. "Potential saving", never fear-based. Disclaimer visible but not alarming.
- **Outbound links:** no page links to janaushadhi.gov.in until PMBI gives permission (§8). Pharma Sahi Daam and NPPA pages may be linked; NPPA's policy allows direct links.

## 11. Security and privacy
- Maintain `docs/threat-model.md` (STRIDE-lite). Key threats: upload abuse (bombs, polyglots); cost abuse; prompt injection via image; API scraping; PHI leakage through logs/analytics/share links; supply chain; poisoned curation PRs; legal pressure.
- Controls: strict CSP, HSTS, `frame-ancestors 'none'`, Permissions-Policy (camera/geolocation self only), CORS allow-list, Turnstile, rate limits, size and pixel caps, dependency + secret scanning, least-privilege DB roles, secrets in platform stores only, 14-day log retention, IP hashing with a rotating salt.
- **DPDP Act 2023 alignment (VERIFY current rules and timelines; counsel review before launch):** notice and consent for image processing; purpose limitation; minimisation; retention (images: none; shared reports: 30 days, deletable); grievance contact; third-party processor and cross-border disclosure. Draft `privacy.md`, `terms.md`, `disclaimer.md` — mark DRAFT.
- Medical/regulatory posture: not a pharmacy, no sales, no advice. Do not assert legal rules (e.g. generic-prescribing mandates) unless verified and cited.

## 12. Infrastructure and deployment
The owner is new to production operations — implement and *explain* (see CLAUDE.md).
- **DECIDED:** 12-factor; Docker multi-stage non-root images; compose for local; environments local → staging → production; GitHub Actions deploys; migrations as a release step; health-gated rollouts; one-command rollback.
- **ADR-003 hosting options** (judge on idle cost, cost at 100× traffic, India latency, ops burden, learning value):
  - **H1 (default):** Vercel (web) + a managed container platform with an India/Singapore region (Fly.io, Railway or Render — VERIFY regions) for API + managed Postgres (Neon or Supabase — VERIFY PostGIS, `pg_trgm`, pooling, PITR) + Cloudflare in front of the API (DNS, CDN, WAF, Turnstile).
  - **H2 (post-launch learning stretch):** the same containers on one VM (AWS Mumbai / DigitalOcean Bangalore) with Caddy for TLS and compose/systemd, managed DB — more ops, more learning.
  - **H3:** everything on one PaaS — simplest, least flexible.
- **Cost:** ≤ ₹2,000/month pre-launch; alerts at 50/80/100% of a monthly cap; OCR capped separately at the provider.
- **Caching:** public GETs use `s-maxage` + `stale-while-revalidate`; Next.js ISR for SEO pages; purge after data promotion.
- **SLOs:** 99.5% read availability; search p95 < 150 ms server-side; analysis p95 < 300 ms excluding OCR; OCR p95 < 12 s. Uptime monitor + public status page; Sentry; alerts on error rate, latency, pipeline failure and OCR budget.
- **Backups:** automated + PITR; a restore drill is part of Phase 8.
- **Press-spike plan:** pre-warm caches, CDN absorbs reads, limits + kill-switch protect the expensive path, k6 load test at 100× expected baseline before launch, and a "we're on the front page" runbook.
- **`docs/runbook.md`:** deploy, rollback, data rollback, pipeline failure, OCR budget exhausted, provider outage, secret rotation, takedown/legal request, incident comms template.

## 13. Testing and quality
- **Unit:** domain ≥ 90% branch coverage; Hypothesis property tests for §3 invariants.
- **Integration:** API against real Postgres (compose/testcontainers); migrations up/down; search golden queries.
- **Contract:** schemathesis against OpenAPI; generated TS client must compile in CI.
- **Data:** quality tests on fixtures; gates on real runs.
- **E2E:** Playwright smoke — search → results → pharmacist card; scan with a stubbed extractor → confirm → analysis; store finder with mocked geolocation. axe and Lighthouse budgets.
- **LLM eval:** §5.
- **Architecture tests:** import-linter; a test that forbids `float` in money paths.
- **Security:** gitleaks, pip-audit, npm audit, CodeQL/Semgrep, Dependabot.
- **Load:** k6 scenarios (search-heavy, analysis, mixed) with thresholds, nightly or pre-release.
- Overall coverage floor 80%.

## 14. CI/CD
- **PR:** lint → types → unit → integration → arch → build → e2e smoke → security scans.
- **main:** build images → deploy staging → smoke → manual promote to production.
- **Tags:** release + open-data release. **Nightly:** eval, load smoke, dependency audit. **Scheduled:** data pipeline.
- Branch protection. PR template checklist: tests, docs, ADR, privacy impact, claims review (§2). Conventional commits.

## 15. Open source and portfolio signals
- Licence: code **Apache-2.0** (decided 2026-11-12, ADR-005); data under an attribution licence compatible with source terms (still open; ADR-005 proposes CC BY 4.0 for data we author).
- `CONTRIBUTING.md` (including the data-curation workflow: PR to `data/curation/*.csv` with a source citation, validated by CI), `CODE_OF_CONDUCT.md`, `SECURITY.md`, issue/PR templates, labels. `good first issue` ideas: add synonyms, fix a parser, translate strings, add a caution flag with a source.
- **README top fold, in order:** one-line pitch + live link → 30-second demo GIF → why it exists (5 lines) → what it does and doesn't do → architecture diagram → methodology link → data sources → quickstart → eval results table → roadmap → contributing.
- **Proof for reviewers:** live demo, CI badges, coverage, ADR index, eval table, load-test summary, SLOs, threat model, runbook, "limitations and what I'd do next", `docs/demo-script.md` (5 minutes), `docs/learning/interview-notes.md`.

## 16. Launch readiness
- **Checklist:** methodology and data-freshness pages live · legal drafts reviewed · disclaimer everywhere · OCR budget and kill-switch tested · backup restore drilled · load test passed · status page · alerts tested · privacy review · accessibility pass · Hindi review · pharmacist and doctor review of Tier A rules and caution list.
- **Press kit (`docs/press/`):** fact sheet, methodology one-pager, limitations, screenshots, founder story, Q&A for journalists, data downloads, corrections policy.
- **"Shadow prescription" analysis:** 10 common prescriptions; reproducible; wording per §2 R4/R5; every figure traceable.
- **Human-only tasks:** domain, X handle and name/trademark availability check; Cloudflare, Turnstile, Sentry and hosting accounts; dedicated API key with a spend limit; formal data request to NPPA/PMBI; legal and privacy review; native Hindi review; consented de-identified prescription samples; reaching out to a pharmacist and a doctor for factual review.

---

## 17. Phased plan

| Phase | Goal | Key deliverables | Exit criteria |
|---|---|---|---|
| **0 Discovery** | Replace assumptions with facts; no product code | `data-sources.md`, OCR feasibility result, hosting cost model, competitive re-check, claims review, ADR-001…005 (proposed), `PLAN.md`, `risks.md` | Go/no-go memo with evidence; human approves |
| **1 Foundation** | Walking skeleton | repo, uv/pnpm, Makefile, compose, CI, lint/type/arch tests, health endpoints, migration baseline, pre-commit, README stub | CI green; `make check` and `docker compose up` work |
| **2 Domain core** | Pure logic | parsers, normalisation, Tier A/B matcher, savings, R1 flag, caution resolver, property tests, `methodology.md` | domain ≥ 90% coverage; invariants pass; methodology matches code |
| **3 Pipeline** | Trustworthy data | bronze/silver/gold for S1–S3 (+S2 if allowed), gates, curation CSVs, review queue, release artifacts, scheduled workflow | full run raw→gold in CI; a bad file provably blocked; freshness data available |
| **4 API** | Public read API | search, formulations, products, alternatives, analysis, meta; OpenAPI; caching; rate limiting; search benchmark | contract tests green; p95 targets met on realistic corpus; ADR-002 accepted |
| **5 Stores** | Locator | S4/S5 ingest, geocoding, geo queries, API | pincode and GPS queries correct on fixtures; geo gates pass |
| **6 OCR** | Scan | extractor, hardening, grounding, abuse controls, eval harness, prompt iterations | eval report meets targets or documents the gap; kill-switch and budget cap tested; ADR-004 accepted |
| **7 Web** | The product | all pages and flows, i18n, PWA, a11y, perf budgets, SEO, share reports | Playwright e2e green; Lighthouse and axe budgets met |
| **8 Hardening** | Ready for strangers | threat model, abuse tests, log-scrubbing tests, privacy docs, k6 load tests, backup drill, observability, runbook | no open high/critical findings; restore drill done; load thresholds met |
| **9 Deploy** | Production | staging → prod, domain, Cloudflare, monitoring, status page, rollback drill | prod live behind CDN; alerts tested; rollback < 5 min demonstrated |
| **10 Launch assets** | Story + proof | README/docs polish, press kit, shadow analysis, demo script, seeded good-first-issues, data release v0.1 | launch checklist ticked; human sign-off |

Indicative effort, part-time with Claude Code: P0 3–4 days · P1 1–2 · P2 4–5 · P3 7–10 · P4 4–5 · P5 3 · P6 6–8 · P7 8–10 · P8 4–5 · P9 3–4 · P10 3–4 → roughly **10–12 weeks**. Data work and verification — not code generation — are the critical path.

## 18. Risk register

| # | Risk | Mitigation |
|---|---|---|
| 1 | Official data unavailable in structured or redistributable form | Phase-0 spike; fallback hand-curation of ~300 formulations; formal data request |
| 2 | Brand → formulation coverage too thin | Official + curated scope; clear "not found — try the salt name" UX; community curation |
| 3 | Misleading or defamatory claims | §2 policy; claims review in PR checklist; reproducible statistics; conservative flag rule |
| 4 | Patient harm from substitution | Strict Tier A; caution list; disclaimers; pharmacist/doctor review before launch |
| 5 | OCR hallucination | Grounding to DB; forced confirmation; abstention thresholds; eval gates |
| 6 | Cost blow-out (abuse or press spike) | Turnstile, limits, global budget, kill-switch, provider-level spend limit |
| 7 | Privacy incident | No persistence; redaction by design; log-scrubbing tests; short retention |
| 8 | Source format drift | Schema contracts, alerts, raw snapshots |
| 9 | Legal or regulatory pushback | Neutral wording; corrections/takedown process; counsel review |
| 10 | Solo-maintainer burnout | Small scope; automation; contributor-friendly curation |
| 11 | Downtime during a press spike | CDN, ISR, load test, runbook |
| 12 | Scope creep | Non-goals list; ADR + human approval for additions |

## 19. ADR backlog
001 Modular monolith · 002 Search engine (measure first) · 003 Hosting · 004 OCR provider/model (eval-driven) · 005 Licences · 006 Shared-report storage (server TTL vs URL fragment: privacy ↔ virality ↔ OG previews; default server TTL) · 007 Data promotion (transaction + SCD2 vs release pointer) · 008 Monorepo tooling · 009 i18n scope · 010 Analytics · 011 OCR sync vs async · 012 Map tiles provider · 013 Geocoder.
