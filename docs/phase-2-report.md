# Phase 2 report — Domain core

Dates: 2026-11-17. Branch: `phase-2-domain-core`.

Phase 2 builds the pure rules the product rests on: reading strengths, dosage forms and pack sizes; deciding which products may substitute for which; unit prices and potential savings; the above-ceiling rule; and the "talk to your doctor" cautions. It is plain Python in `src/dawacheck/domain/`, with no database, network or file access. Nothing a patient can see changes yet.

## Acceptance criteria

From the Phase 2 row of `docs/PLAN.md`.

| Criterion | Status | Evidence |
|---|---|---|
| Strength, pack, form and release parsers | ✅ | `quantity.py`, `pack.py`, `forms.py` |
| Formulation key | ✅ | `formulation.py`; the spec's example `metformin\|500mg\|tablet\|ir\|oral` is a test |
| Tier A/B matcher | ✅ | `matching.py` |
| Unit-price and savings arithmetic in `Decimal` | ✅ | `pricing.py`; a test fails on any `float` in the domain |
| R1 as approved | ✅ | `ceiling.py`, every condition tested alone and at its boundary |
| Caution resolver | ✅ | `caution.py` |
| Hypothesis tests for every SPEC §3 invariant | ✅ | Equivalence relation (reflexive, symmetric, transitive); never its own alternative; `saving(a→b) = −saving(b→a)`; strength and pack round-trips; deterministic ranking |
| Domain branch coverage ≥ 90% | ✅ | 99%, enforced in `make check` |
| `docs/methodology.md` from the code, each rule linked to a test | ✅ | 30 rules; a test fails if page and code disagree or a cited test is missing |
| The 767-row NPPA fixture parses, unparsed rows listed, none dropped | ✅ | 672 read; 95 listed with reasons in `tests/golden/nppa_s01575e_unparsed.txt` |
| CI green on the pull request | Pending | Filled in when the run finishes |

## Built

| Module | What it does |
|---|---|
| `quantity.py` | Reads strengths: `500 mg`, `30 mg/5 ml`, `1% w/w`, `15,00,000 IU`, `6 lac units`, `200 mcg/dose`, combinations like `200 mg (A) + 28.5 mg (B)/5 ml`. Compares them per unit in exact fractions. Mass, IU, other units, millimoles, each kind of percentage and per-vial/dose/actuation amounts are never converted into one another |
| `forms.py` | Reads dosage form, release type and route. Every word must be explained; one unknown word means the text is refused. Release labels are never merged. A route that is not stated is not guessed |
| `pack.py` | Reads pack sizes: `10 tabs`, `strip of 15` (needs the dosage form), `100 ml`, `1 vial of 2 ml`, `15 g tube`, `3 x 10 tablets`. Kits refused |
| `formulation.py` | A formulation and its canonical key |
| `matching.py` | Tier A and Tier B with the differences listed; trusted mappings only; salt-form equivalence only from reviewed curation, closed under transitivity; ranking by unit price |
| `pricing.py` | Unit prices to 4 places in the unit compared; potential saving only from an entered price; symmetric rounding for display |
| `gst.py` | GST by the MRP's date; the highest rate when unknown |
| `ceiling.py` | Rule R1 with every approved safeguard; a reason for every "nothing to say" |
| `caution.py` | Modified-release and inhalation cautions from the formulation; others only from sourced flags |
| `rules.py` | The 30 rules in plain language, mirrored in `docs/methodology.md` |
| `data/curation/` | `gst_rates.csv`, `salt_form_equivalence.csv` (empty on purpose), `ceiling_notes.csv`, and a README with the rules for each |

## Decided

| # | Decision | Why |
|---|---|---|
| 1 | Release labels (SR, ER, XR, CR, MR, DR, EC, PR, GR) are never treated as interchangeable | Whether two labels are clinically equivalent is a pharmacist's call. Recorded for review (gate G5) |
| 2 | Every modified-release product gets the "talk to your doctor" treatment | Owner-approved spec edit |
| 3 | A form description with any unknown word is refused | "Film coated", "long acting", "(Regular:NPH)" can change what the medicine is |
| 4 | Strengths per dose, per actuation and per vial are kept distinct from each other and from a plain amount | For an inhaler the metered and delivered dose can differ |
| 5 | A route that is not stated ("Drops") is outside the Tier A relation, even for the same product | Eye, ear and oral drops must never be swapped |
| 6 | An unstated salt form equals only another unstated salt form | Never assume what was not written |
| 7 | **Changed from the approved plan:** `salt_form_equivalence.csv` starts empty, and NPPA's Sodium Valproate note went to `ceiling_notes.csv` instead | The note says two forms share a price cap. That is a pricing statement, not evidence that one may replace the other, so it must not drive substitution |
| 8 | NPPA's misspelling "Capusle" is accepted as a listed alias | An explicit, documented entry is not a guess. It affects which rows are read, never which products match |
| 9 | Vocabulary added only as exact readings | Each addition came from a real NPPA row and is covered by a test; none makes two products match that did not before |

## Verified

**`make check`** (lint, format, `mypy --strict`, contracts, unit and architecture tests, domain coverage gate):

```
All checks passed!
99 files already formatted
Success: no issues found in 68 source files
Contracts: 3 kept, 0 broken.
====================== 311 passed, 8 deselected in 28.33s ======================
src/dawacheck/domain/ ... TOTAL   785   6   220   7   99%
```

**`make test-all`** (everything, against PostgreSQL 16):

```
Required test coverage of 80% reached. Total coverage: 98.14%
============================= 319 passed in 28.77s =============================
```

**Real data:** `# 672 of 767 rows parsed; 95 listed below.` The serial numbers 1 to 767 are all present, in order.

**Tests proven to fail when they should:** the methodology test fails when a rule is removed from the page; the float check fails on four planted examples; the architecture contracts still fail on five planted violations.

## Where the 95 unread NPPA rows come from

| Kind | Examples | Right outcome |
|---|---|---|
| No strength stated | Vaccines and immunoglobulins "As licensed", medical gases, peritoneal dialysis solution | Stay unread: biologics already get the caution treatment |
| Price depends on the fill size | `4mg/mL (Pack of 30ML)`, `150mg/mL (2ML)`, `5mg/mL (Less than 10ML Pack)` | Phase 3 records them as pack-specific prices, which R1 already excludes |
| Qualifiers that change the product | `(Long acting)`, `(Regular:NPH)`, enema `(Foam)` vs `(Liquid)`, `(including chewable tablets)` | Stay unread until curated |
| Unusual units and kits | `1 Cubic Meter`, `1 IUD`, `1 Combi Pack`, `5000 KU`, `350mg iodine/mL` | Stay unread |
| Malformed text | `200m g`, `125mg (A) + 31.25 (B)/5mL`, two strengths in one cell | Stay unread; curation can fix individual rows |

## How the work went

- The pricing, GST, ceiling and caution modules were written immediately before their tests in the same step, not strictly test-first as the plan said. All their tests were in place and passing before anything was committed.
- My first version of the real-data test reassembled only 761 rows and mistook a fragment for row 1. The cause was in the test, not the parsers: when a medicine's name wraps onto two lines, the PDF puts part of it before the row number. Splitting at each row's ending fixed it, and a test now requires all 767 serials in order.

## Known gaps

- 95 NPPA rows are unread (above).
- NPPA's ratio notes (Enoxaparin, Paclitaxel, Budesonide) are recorded but not applied. The pipeline applies them in Phase 3 by adding the extra ceiling rows.
- The narrow-therapeutic-index list is empty until professional review (gate G5).
- `TODO(verify)`, carried from Phase 0: whether any medicine was taxed above 12% before 22 September 2025. If one was, the 12% assumption for that period is too low for that product. Recorded in `data/curation/gst_rates.csv`.
- The domain tests take about 28 seconds, mostly the property-based tests at 300 examples each. Acceptable now; can be tuned if it slows work down.

## Next

Phase 3, the data pipeline, starting with NPPA ceiling prices. Before it fetches anything, it needs the contact URL it will announce in its User-Agent (an open owner decision). Jan Aushadhi ingestion still waits for PMBI's permission (gate G1).
