# Curation files

Hand-maintained data the rules depend on. Every row must name its source. A pull request that adds or changes a row is reviewed like code, and `tests/unit/domain/test_curation_files.py` checks every file's shape.

| File | What it holds | Used by |
|---|---|---|
| `gst_rates.csv` | The highest GST rate that could apply to a medicine, by date | `domain/gst.py`, the above-ceiling rule |
| `salt_form_equivalence.csv` | Salt forms of one ingredient that may substitute for each other | `domain/matching.py` (Tier A) |
| `ceiling_notes.csv` | Notes in NPPA's ceiling-price orders that change which products a ceiling covers | The pipeline, from Phase 3 |

## Rules for `salt_form_equivalence.csv`

This file decides whether two products may be shown as substitutes, so it is a clinical statement, not a pricing one. **It is empty on purpose.** A row may be added only with:

- a source that states the two salt forms are therapeutically equivalent, and
- the name of the pharmacist or doctor who reviewed it, in `reviewed_by`.

A price order that groups two forms under one ceiling (for example note (g) in `ceiling_notes.csv`) is **not** such a source: it says they share a price cap, not that one may replace the other.
