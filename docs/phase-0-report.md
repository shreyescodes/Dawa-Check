# Phase 0 report — Discovery

Dates: 2026-11-11 to 2026-11-12. Branch: `phase-0-discovery`. No product code was written.

## Go / no-go memo

**Recommendation: conditional go.**

Start Phases 1 and 2 and the NPPA half of Phase 3 now. Do not build or publish anything that depends on Jan Aushadhi data until PMBI has given written permission, and send that request immediately.

| Question | Answer | Evidence |
|---|---|---|
| Is official ceiling-price data usable? | **Yes.** 767 formulations in one text PDF; 749 parsed with a single naive pattern; republishable with attribution | `data-sources.md` S1; fixture in `data/fixtures/nppa/` |
| Is Jan Aushadhi product data usable? | **Not yet.** It exists with prices, but the site requires permission by e-mail before reproduction, and offers no public download a script may use | `data-sources.md` S3 |
| Is there official bulk data on brands and their MRPs? | **No** for prices. **Possibly** for brand → generic mapping (NRCeS, 93,911 brands, licence unread) | `data-sources.md` S2 and "New" |
| Does OCR work well enough? | **Unknown.** No API key, so nothing was run. Cost is fine: about $0.01–0.02 a scan, or about $0.001 on the cheaper model | `phase-0/ocr-feasibility.md` |
| Can it be hosted on the budget? | **Yes before launch** ($5–8 a month). **About ₹2,700–3,300 a month from launch**, above the ₹2,000 figure | `phase-0/hosting-cost-model.md` |
| Is the positioning honest? | **After correction.** The regulator's own tool and one commercial site each already do part of this; no product read combines all of it | `phase-0/competitive-check.md` |
| Can the "above ceiling" flag be safe? | **Only with four changes** to the rule | `phase-0/claims-safety-review.md` §2 |

The SPEC's own go/no-go test (§4.2) was: if neither NPPA nor PMBI yields structured, redistributable data, fall back to hand-curation. NPPA passes. PMBI yields structured data that is not yet redistributable. So the test is half met, which is why the recommendation is conditional.

## Decisions needed from the owner, and their outcome

Reviewed with the owner on 2026-11-12.

| # | Decision | Outcome |
|---|---|---|
| 1 | Approve the conditional go, or stop | **Approved: conditional go.** Phase 0 merged as pull request #1 |
| 2 | The nine proposed SPEC edits (`phase-0/claims-safety-review.md` §7) | **All nine approved** and applied to `docs/SPEC.md` |
| 3 | User-entered MRP as the basis for savings | **Approved.** The patient types the MRP; it is never stored |
| 4 | Launch budget of about ₹2,700–3,300 a month, or a different hosting choice (ADR-003) | **Open.** Not needed until Phase 9 |
| 5 | Licences (ADR-005) | **Code: Apache-2.0, decided.** Data licence still open |
| 6 | Whether to ask the OCR provider for zero data retention | **Open.** Needed before Phase 6 ships |
| 7 | The contact URL the pipeline announces | **Open.** Needed before Phase 3 fetches anything |
| 8 | Git identity on commits | **Decided:** keep the account e-mail. The repository is private |

Also decided: CI runs on GitHub from Phase 1; the repository is `shreyescodes/Dawa-Check` (private).

Not yet put to the owner: the OCR corrections to SPEC §5 listed in `phase-0/ocr-feasibility.md` §2. They are needed before Phase 6.

## Human-only tasks found

| Task | Why | Unblocks |
|---|---|---|
| E-mail PMBI asking permission to reproduce the product and Kendra lists with attribution and to link to the site | Their copyright and hyperlink policies require it | Gate G1 |
| Download the Jan Aushadhi product CSV once in a browser, kept private and uncommitted | Parser development needs a real sample; a script may not fetch it | Phase 3 preparation |
| Get the NRCeS "Common Drug Codes for India" package and read `License.txt` | Decides brand coverage | Gate G2 |
| Create a dedicated Anthropic API key with a low spend limit and put it in `.env` | OCR run and Phase 6 | Gate G3 |
| Register for a data.gov.in API key | Its website forbids automated clients; the API is the sanctioned route | Gate G4 |
| Install `uv`, Node with `pnpm`, and `gh` | Only Python 3.9.6, git, make and Docker are on the machine | Gate G6 |
| Find a pharmacist and a doctor willing to review the matching rules and caution list | Safety sign-off | Gate G5 |
| Formal bulk-data request to NPPA for brand-level prices | The only long-term source of official brand MRPs | Risk R2 |
| Check in Pharma Sahi Daam whether "other available brands" is strict same-formulation and whether it lists Jan Aushadhi products | Needs running searches in the tool | Positioning |
| Name, domain, handle and trademark check | Deliberately not searched | Launch |
| Legal review: PMBI display-with-attribution, data licence, DPDP | Legal judgement | Launch |

## What I will build, what I will not, and the riskiest assumptions

**Build:** a neutral web tool where a patient searches a medicine or photographs a prescription, confirms each line, and sees the strict same-formulation Jan Aushadhi option, the official ceiling price where one exists, a card to show the pharmacist in English or Hindi, and the nearest Kendra. A deterministic core decides everything; a vision model only reads text.

**Not build:** sales, ads or affiliate links; therapeutic-class alternatives; dosing or interaction advice; accounts; crowd-sourced prices; native apps; scraping of commercial pharmacies or private APIs.

**Five riskiest assumptions, with the Phase 0 result:**

1. Jan Aushadhi data can be used and republished. **Needs permission.**
2. Official bulk data links brands to compositions and prices. **No for prices; maybe for mappings.**
3. Free-text product names can be mapped to formulations safely at scale. **Only with human approval of every row.**
4. A vision model reads real Indian prescriptions well enough. **Unmeasured.**
5. The "above ceiling" flag can be computed without accusing anyone wrongly. **Not as written; four edits proposed.**

**Contradictions and gaps found in the spec:**

- SPEC §5 requires `temperature 0` and names "tool-use" for structured output. Current models reject both a non-default temperature and forced tool choice.
- SPEC §3 models a `price` for every product and §2 R3 subtracts brand price from alternative price, but no source of brand prices exists.
- SPEC §2 R1 defaults GST to 12%; the rate has been 5% since 22 Sep 2025. It also omits the 45-day transition the law allows.
- SPEC §4.3 schedules "S1/S2 weekly"; S2 does not exist as a feed.
- SPEC §12 says PostgreSQL 16 and lists Supabase as a candidate; Supabase lists 15 and 17 only.
- SPEC §12's ₹2,000 budget holds before launch only.
- CLAUDE.md rule 7 requires a contact URL in the User-Agent; none exists yet.
- SPEC §8 and §10 assume linking to Jan Aushadhi pages; their policy requires permission first.
- CLAUDE.md's definition of done asks for green CI and `make check`. Neither exists until Phase 1, so they do not apply to this phase.

## What was done, step by step

| Step in the Phase 0 prompt | Status | Output |
|---|---|---|
| 1. Summary, risks, spec gaps | Done | This report |
| 2. Data feasibility for S1–S8 | Done for S1, S7, S8. Partly for S2, S3, S4, S6. **Not verified for S5** | `data-sources.md` |
| 3. Coverage reality check | Done as far as one sample allows | `data-sources.md`, last section |
| 4. OCR feasibility | **Not run: no API key.** Kit built and dry-run; provider facts verified | `phase-0/ocr-feasibility.md` |
| 5. Hosting cost model | Done as estimates; several vendor details unverified | `phase-0/hosting-cost-model.md` |
| 6. Competitive re-check | Done for the three main products; four sellers not re-read | `phase-0/competitive-check.md`; SPEC §0 updated |
| 7. Claims and safety review | Done; nine edits proposed, none applied | `phase-0/claims-safety-review.md` |
| 8. ADRs, plan, risks | Done | `adr/001`–`005`, `PLAN.md`, `risks.md` |

## Evidence

Commands were run on the owner's machine in the gitignored `.local/phase0/`. Real outputs:

```
$ python -I scripts/pdf_text.py samples/S1/nppa_wpi_revision_767_nlem2022_2026-03-27.pdf extracted/s1.txt
nppa_wpi_revision_767_nlem2022_2026-03-27.pdf: pages=51 chars=132668 avg_chars_per_page=2601

$ python -I scripts/s1_profile.py extracted/s1.txt
rows joined: 767  parsed by one regex: 749  unparsed: 18
units: [('tablet', 317), ('ml', 217), ('vial', 88), ('capsule', 71), ('gm', 29), ('dose', 13), ...]
rows whose text shows a combination marker: 32
probe molecules present: 29/40

$ python gen.py
wrote 20 images and truth.json to .../ocr/images (65 medicine lines; raqm=False)

$ python run.py --dry-run --models claude-sonnet-5-5,claude-haiku-5-5
20 images; visual tokens per image: min 1798, median 2494, max 2668
  claude-sonnet-5-5: estimated $0.0092-$0.0215 per scan; whole run <= $0.43
  claude-haiku-5-5: estimated $0.0005-$0.0011 per scan; whole run <= $0.02
dry run only: no API calls were made

$ python run.py --limit 1
STOP: no ANTHROPIC_API_KEY found in .../.env. ... No API calls were made.
```

SHA-256 of documents relied on: NPPA S.O. 1575(E) `8c974127…bf7897c`; DPCO 2013 consolidated text `2781ed13…c8fc3d`; GST Council 57th meeting press release `683d39bf…940759c`.

## How the work went, and what that means for trust

- The account's usage limit stopped the work twice. Five research helpers were running in parallel each time and were cut off within about ten minutes. They saved partial notes; I finished the research in one session, with fewer and more targeted fetches than planned.
- As a result the research is **narrower than the Phase 0 prompt asked for**. S5 was not verified at all, S8 covers two vocabularies in depth, four competitors were not re-read, and the hosting model rests on a handful of vendor pages. Every such gap is marked `TODO(verify)` in its document and the decision-relevant ones are listed in `PLAN.md`.
- Some vendor numbers in the hosting notes came through a summarising fetch tool rather than raw page text. They are marked in the cost model and should be re-read before ADR-003 is accepted.
- Politeness rules were kept: one sample per source, no private API was called, data.gov.in and the GeoNames download host were not fetched because their robots.txt forbids it, and the Jan Aushadhi backend was not queried.

## Known gaps

- OCR accuracy: no measurement.
- Jan Aushadhi: no sample, so row count, cadence and name regularity are unknown.
- Kendra directory and pincode data: not inspected.
- DPDP Act status: not examined (SPEC §11 marks it VERIFY; it was outside the Phase 0 list).
- No test of latency from India to Singapore.
- The 13th DPCO amendment (30 June 2026) was not read.

## Decided in this phase

Nothing is final: all five ADRs are **Proposed**. The only changes applied to existing documents are the competitive facts and positioning in SPEC §0.
