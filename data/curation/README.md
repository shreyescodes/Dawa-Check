# Curation files

Hand-maintained data the rules depend on. Every row must name its source. A pull request that adds or changes a row is reviewed like code, and `tests/unit/domain/test_curation_files.py` checks every file's shape.

| File | What it holds | Used by |
|---|---|---|
| `gst_rates.csv` | The highest GST rate that could apply to a medicine, by date | `domain/gst.py`, the above-ceiling rule |
| `salt_form_equivalence.csv` | Salt forms of one ingredient that may substitute for each other | `domain/matching.py` (Tier A) |
| `ceiling_notes.csv` | Notes in NPPA's ceiling-price orders that change which products a ceiling covers | The pipeline, from Phase 3 |
| `ceiling_ratio_rules.csv` | Structured ratio-rule expansions cited from NPPA notes (h), (i) and (j) | The pipeline, from Phase 3 |

## Rules for `ceiling_ratio_rules.csv`

Each row derives one additional ceiling-price row from a named serial in an official NPPA notification by multiplying that row's price by `price_multiplier`. Note (j)'s 2 ml respule of 1 mg Budesonide (`1 mg/2 ml = 0.5 mg/ml`) is deliberately **not** added here as a per-ml row, because `0.5 mg/ml` already holds its own per-ml ceiling at S.N. 109 (₹12.19/ml vs ₹13.46/ml for the 2 ml respule of 1 mg); it is a pack-specific rule kept in `ceiling_notes.csv`.

## Rules for `salt_form_equivalence.csv`

This file decides whether two products may be shown as substitutes, so it is a clinical statement, not a pricing one. **It is empty on purpose.** A row may be added only with:

- a source that states the two salt forms are therapeutically equivalent, and
- the name of the pharmacist or doctor who reviewed it, in `reviewed_by`.

A price order that groups two forms under one ceiling (for example note (g) in `ceiling_notes.csv`) is **not** such a source: it says they share a price cap, not that one may replace the other.
