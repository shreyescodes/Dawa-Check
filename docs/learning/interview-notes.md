# Interview notes

Design questions this project answers, with short answers grounded in files in this repository. Three to five entries are added at the end of each phase.

## Phase 0 — Discovery

### 1. "Why did you spend a phase writing documents before any code?"

Because the product's value depends on data I did not control, and checking was cheap. Phase 0 found that the Jan Aushadhi price list, the centre of the product, cannot be republished without written permission from its publisher, and that no official bulk source of brand prices exists at all. Had I built the pipeline and UI first, both would have been designed around data I could not use. See `docs/phase-0-report.md` (go/no-go memo) and `docs/data-sources.md` (S2, S3).

### 2. "How do you decide whether a data source is usable?"

Four checks per source, recorded with URL and date: does the site's robots.txt allow an automated client, what do its terms say about reuse (quoted verbatim), is the data structured, and can one sample be parsed. For NPPA ceiling prices the answer was a text PDF with a table where 749 of 767 rows parsed with one naive pattern, under a policy that allows reproduction with attribution. For data.gov.in the robots file was `Disallow: /`, so I fetched nothing and recorded that the documented API with a key is the legitimate route. See `docs/data-sources.md`.

### 3. "Your tool can say a price exceeds the legal ceiling. How do you avoid a false accusation?"

By reading the rule itself. The Drugs (Prices Control) Order 2013 gives manufacturers 45 days to bring stock already in the market in line with a new ceiling, lets a product hold its own specifically approved price, and defines MRP as ceiling price plus taxes, where the tax rate changed from 12% to 5% in September 2025. Each of those is a way a naive comparison produces a false flag. The review proposes a 60-day quiet period after any notification, suppression for categories with separate price orders, a dated tax table, and softer wording when the price was typed by the user. See `docs/phase-0/claims-safety-review.md` §2.

### 4. "The model call in your spec used temperature 0. Why did you remove it?"

The current models reject non-default sampling parameters, and the default model also rejects forced tool choice, so both assumptions in the spec were out of date. Structured output now comes from a JSON schema on the response format. I also stopped treating a sampling setting as a source of determinism: the model only transcribes, every line is matched against the database by deterministic code, and the user confirms each line. See `docs/phase-0/ocr-feasibility.md` §2 and ADR-004.

### 5. "What did you find that you were not looking for?"

A government publication called Common Drug Codes for India, which maps 93,911 branded medicines to generic medicines. The spec assumed no official brand-to-composition database existed. I found it through a search for scraped datasets I intended to rule out. I have not read its licence, so it is recorded as a lead with a named next step, not as a solution. See `docs/data-sources.md` ("New") and gate G2 in `docs/PLAN.md`.
