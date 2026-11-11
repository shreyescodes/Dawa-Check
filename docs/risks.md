# Risk register

Last updated 2026-11-12 (end of Phase 0). Extends SPEC §18 with what Phase 0 found. Review at the end of every phase.

Likelihood and impact: H high, M medium, L low. These are my judgements, not measurements.

## Top five now

1. **R1 — PMBI permission** for Jan Aushadhi data is required and not yet requested.
2. **R2 — No official bulk brand MRPs**, so savings rest on user-entered prices.
3. **R5 — OCR accuracy on real handwriting is unmeasured.**
4. **R3 — A false "above ceiling" flag** from transition periods, special approvals or a mistyped price.
5. **R13 — Curation load**: every Jan Aushadhi mapping needs human approval.

## Register

| # | Risk | L | I | Phase 0 evidence | Mitigation | Owner | Status |
|---|---|---|---|---|---|---|---|
| R1 | Jan Aushadhi data cannot be used or republished | M | H | PMBI copyright policy requires permission by e-mail; data is served only by the site's backend | Send the request now (gate G1); get counsel's view on display with attribution; fallback product without Jan Aushadhi data | Human | **Open, not started** |
| R2 | Brand → formulation and brand MRP coverage too thin | H | H | No bulk source at NPPA. NRCeS may give 93,911 brand → generic mappings; licence unread. No prices anywhere | User-entered MRP; ADR-014; curated top-N; formal request to NPPA; "not found — try the salt name" | Human + ADR | Open |
| R3 | Misleading or defamatory claim, especially a false `above_ceiling` | M | H | DPCO gives 45 days to bring stock in line; specific price approvals exist; GST changed in Sep 2025 | The four R1 edits in the claims review; flag off by default until approved; claims review in every PR | Owner | Edits proposed |
| R4 | Patient harm from a wrong substitution | L | H | Jan Aushadhi names are free text; three regulator notes change strength matching | Strict Tier A; parser output never drives Tier A; cited curation; caution list; pharmacist review (G5) | Human | Open |
| R5 | OCR reads real prescriptions badly or invents lines | M | M | Not measured: no API key. The provider's own docs warn about low-quality and rotated images | Grounding against the database; forced confirmation; abstention thresholds; eval gates; manual search always available | Phase 6 | Open |
| R6 | Cost blow-out | L | M | Scan cost estimated at $0.009–0.022 (Sonnet 5.5) or about $0.001 (Haiku 5.5). Vercel CDN tier is the largest line at 100× | Turnstile, limits, daily budget, kill-switch, provider spend cap; web-tier exit in ADR-003 | Phases 6, 9 | Open |
| R7 | Privacy incident | L | H | Provider deletes API inputs within 30 days by default; flagged content up to 2 years; processing outside India; zero retention needs a sales arrangement | No persistence on our side; accurate notice and consent; log-scrubbing tests; decide whether to request zero retention | Owner | Open |
| R8 | Source format drift | M | M | NPPA publishes PDFs with no schema; the Jan Aushadhi site is a JavaScript app that can change without notice | Schema contracts, raw snapshots with hashes, loud failures, row-count delta gate | Phase 3 | Open |
| R9 | Legal or regulatory pushback | L | H | NPPA: content "should not be construed as a statement of law". PMBI requires permission even to link | Neutral wording; Gazette cited as authoritative; no deep links without permission; corrections process; counsel review | Human | Open |
| R10 | Solo-maintainer burnout | M | M | Phase 0 alone surfaced seven gates that need the owner | Small scope; automation; do unblocked phases first | Owner | Open |
| R11 | Downtime during a press spike | M | M | Vercel Hobby stops serving when its allowance is used; Neon Free cannot stay awake | Paid plans from launch; CDN caching; load test; runbook | Phase 9 | Open |
| R12 | Scope creep | M | M | Phase 0 added two ADRs and several backlog items | Backlog in PLAN.md; ADR and approval for additions | Owner | Controlled |
| R13 | Curation effort exceeds capacity | H | M | Every Jan Aushadhi row and the notification notes need human approval | Parser proposes, human approves in batches; prioritise the most-prescribed molecules; contributor workflow | Phase 3 | **New** |
| R14 | The product duplicates the regulator's own tool | M | M | Pharma Sahi Daam already shows ceiling prices and other brands, and is actively updated | Position as a companion; link to it; focus on the prescription → Jan Aushadhi → pharmacist-card path nobody combines | Owner | **New** |
| R15 | Provider API changes break the extractor | M | L | `temperature` and forced tool choice, both assumed by the SPEC, are rejected by current models | `VisionExtractor` interface; contract test with recorded fixtures; pin and re-verify the API version each phase | Phase 6 | **New** |
| R16 | Latency from Singapore misses targets | M | M | No Indian region on the container hosts or Neon | Edge caching in India; measure in Phase 9 before accepting ADR-003; Supabase Mumbai as an alternative | Phase 9 | **New** |
| R17 | A fact in these documents is wrong because it was only partly verified | M | M | Research was interrupted twice by usage limits; several items remain `TODO(verify)` | Each claim is marked; the table in PLAN.md lists the ones that could change a decision; re-verify before relying | All phases | **New** |
| R18 | Working name unusable | M | L | Not checked: name, domain and trademark are human tasks | Check before any public launch; the name appears in few places | Human | Open |

## Retired or reduced since the SPEC

- **"Official ceiling-price data unavailable in structured form"** (part of SPEC risk 1): reduced. The 2026 notification is a text PDF whose table parses cleanly and may be republished with attribution.
- **"GST rate unknown"**: retired. Verified from the legal notification.
