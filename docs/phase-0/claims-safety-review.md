# Phase 0 — Claims and safety review of SPEC §2 and §3

Scope: anything in the truthful-claims policy or the equivalence engine that could mislead a patient, accuse someone wrongly or encourage a harmful switch. Every rule quoted below was read in the official text on 2026-11-12.

**Outcome (2026-11-12): the owner approved all nine edits in §7, and they are now applied in `docs/SPEC.md` §2, §3, §8, §10 and §15.** The text below is kept as written, as the record of why. Items marked ⚕ still need a pharmacist or doctor before launch.

Sources used:

- **DPCO 2013**, "Amended upto 25.05.2023", <https://www.nppa.gov.in/storage/uploads/pdf/DPCO-inclusive-of-all-ammendmentscompressedpdf-6f9edc1bf7c000eb02b7eee6c180b527.pdf> (SHA-256 `2781ed13…c8fc3d`).
- **S.O. 1575(E)** dated 25 March 2026, the 2026 ceiling-price revision (see `docs/data-sources.md`, S1).
- **Notification 9/2025-Central Tax (Rate)** (see S7).

## 1. What the SPEC marked VERIFY, now verified

| SPEC statement | Finding | Text |
|---|---|---|
| Ceiling price excludes GST | **Confirmed** | S.O. 1575(E): "fixes the prices ... as ceiling prices exclusive of Goods and Services Tax applicable, if any" |
| MRP is the maximum, taxes included | **Confirmed** | DPCO para 2(1)(r): "'maximum retail price' means the ceiling price or the retail price plus local taxes and duties as applicable, at which the drug shall be sold to the ultimate consumer and where such price is mentioned on the pack" |
| Ceiling prices are revised annually with WPI | **Confirmed** | DPCO para 16(1): "The Government shall revise the ceiling prices of scheduled formulations as per the annual wholesale price index (WPI) for preceding calendar year on or before 1st April of every year". For 2026: +0.64956%, effective 1.4.2026 |
| Prices can go down | **Confirmed** | Para 16(4): "In case of decline in wholesale price index, there shall be a corresponding reduction in the maximum retail price" |
| Non-scheduled MRPs may rise about 10% a year | **Confirmed** | Para 20(1): the Government shall "ensure that no manufacturer increases the maximum retail price of a drug more than ten percent of maximum retail price during preceding twelve months" |
| Highest GST rate, "default 12% if unknown" | **Changed.** 5% from 22 Sep 2025; 12% before | Notification 9/2025, Schedule I |
| NPPA complaint channel, "VERIFY current name/URL" | **Pharma Jan Samadhan**, reached from the Pharma Sahi Daam portal ("Lodge a complaint"); helpline 1800 111 255 | NPPA site and portal, read 2026-11-11 |

## 2. Rule R1 (`above_ceiling`) — four gaps that could produce a false flag

R1 is the only place the product says something close to "this price breaks a rule", so a false positive here is the most damaging error the product can make.

**2.1 There is a 45-day lawful transition after a ceiling changes.** Para 13(1), proviso: "in case of scheduled formulations produced or available in the market before the date of notification of ceiling price, the manufacturers shall ensure within a period of forty-five days of the date of such notification that the maximum retail price of such scheduled formulation does not exceed the ceiling price". Para 16(4) repeats the 45 days for downward revisions.
*Proposed edit:* R1 never fires when the applicable ceiling was notified fewer than 45 days before the date of the MRP being compared. Add a margin; I suggest 60 days.

**2.2 A product can lawfully have its own approved price.** S.O. 1575(E) note (b): where a pack-wise ceiling is notified, "for any other pack size manufactured, the manufacturer shall approach NPPA under para 11(3) of DPCO, 2013 for specific price approval". Separate notifications exist for items with special features (IV fluids, for example). A product above the general ceiling may be holding a specific approval we cannot see.
*Proposed edit:* suppress R1 for injections, inhalation products and any formulation with a separately notified price, until we ingest those orders. Add to the copy: "Some products have a separately approved price."

**2.3 The GST rate depends on the date.** Using 12% today would only make the flag rarer, which is the safe direction. Using 5% for a price list printed before 22 Sep 2025 would create false flags.
*Proposed edit:* replace "default 12% if unknown" with a dated `gst_rate` table. When the date of the MRP is unknown, use the highest rate that ever applied (12%).

**2.4 Where the MRP comes from.** Phase 0 found no bulk official source of brand MRPs. If a patient types the MRP from their pack, a typing slip or a multi-strip pack price read as a single-strip price would trigger R1.
*Proposed edit:* for a user-entered price, do not show the R1 wording at all in v1. Show the ceiling, the arithmetic and a neutral line: "The price you entered is higher than the NPPA ceiling price plus GST for this formulation. Please re-check the pack size and MRP, then verify on Pharma Sahi Daam." Never store the entered price.

**Not a gap, but record it:** note (f) says manufacturers "may add Goods and Services Taxes only if they have paid actually or if it is payable". An MRP below ceiling × (1 + GST) is therefore normal and must never be described as a discount.

## 3. Strength extrapolation (§3 normalisation)

The ceiling applies per unit of a stated strength. It says nothing about other strengths, with three exceptions written into the 2026 notification: Enoxaparin (note h), Paclitaxel (note i) and Budesonide respirator solution (note j), where the ceiling applies "with same ratio".

*Proposed edit:* state in §3 that a ceiling is matched on exact strength and form only. The three ratio rules go into a cited curation file. Nothing is extrapolated by code.

Note (g) is an equivalence statement from the regulator: "The formulation of Sodium Valproate includes combination of Sodium Valproate and Valproic Acid both together corresponding to Sodium Valproate of the stated strength." It belongs in `salt_form_equivalence.csv` with this notification as its source. ⚕

## 4. Jan Aushadhi mapping is entirely text-derived

The PMBI list has one free-text `Generic Name` column and no structured composition (`docs/data-sources.md`, S3). Under the existing rule that only `official_list` or `curated_csv` mappings may drive Tier A, **every Jan Aushadhi product starts in the review queue**. That is the correct safety behaviour and a large curation job.

*Proposed edit to §3/§4.2:* say so explicitly, and define the review step: parser proposes, a human approves each row into `curated_csv` with the source line cited. No Jan Aushadhi alternative is shown as a substitute until its row is approved. ⚕ A pharmacist should audit a sample of approved rows before launch (the SPEC already asks for a 50-item audit).

## 5. Wording

| Where | Issue | Proposed edit |
|---|---|---|
| §2 R1 copy: "You can report it via NPPA's complaint channel" | Encourages a complaint on evidence we cannot check | "If the price on your pack still looks higher after checking, NPPA takes reports through Pharma Jan Samadhan." Show only after the user confirms the pack details |
| §2 R4: no "overcharge" | NPPA's own complaint form has a category named "Report Overpricing" | Keep our rule. When naming NPPA's category, quote it as NPPA's term |
| §2 R3: "compares listed MRPs" | With no bulk brand MRPs, one side of the comparison is user-entered | "Compares the MRP you entered with the listed Jan Aushadhi MRP. Pharmacies may charge less than MRP." |
| §0 differentiator 2: "every number traces to an official source" | True for ceilings and Jan Aushadhi prices, not for a user-entered MRP | Add "or is a figure you entered, which we label as such" |
| Store finder links | janaushadhi.gov.in requires "prior permission" before linking | Do not deep-link until permission is given; show name, address and a maps link instead |
| Any statement about data freshness | NPPA: site content "should not be construed as a statement of law" | Methodology page must say the Gazette is authoritative and we may lag it |

## 6. Safety items for professional review ⚕

1. The narrow-therapeutic-index and "talk to your doctor" list in §3 is unsourced. It needs citations and a pharmacist's sign-off before any "cheaper" call to action is shown.
2. Modified-release products: two "SR" tablets of the same strength are not always interchangeable (different release mechanisms). §3 treats release type as a matching key, which is necessary but may not be sufficient. Proposal: put all modified-release products behind the caution treatment until reviewed.
3. Dispersible, chewable and orally disintegrating forms are already distinct. Add paediatric drops and suspensions with different concentrations as a named trap in the parser tests.
4. Jan Aushadhi quality: the product must make no quality statement of its own in either direction. If it says anything, it links PMBI's own published statement.
5. The NPPA app describes a feature as "View therapeutic alternatives". We must not copy that concept: Tier C remains out of scope.

## 7. Summary of proposed SPEC edits

| # | Section | Edit | Needs |
|---|---|---|---|
| 1 | §2 R1 | Add the 45-day rule with a 60-day margin | Owner |
| 2 | §2 R1 | Suppress for injections, inhalation products and separately priced items | Owner |
| 3 | §2 R1 | Dated GST table; 12% when the date is unknown | Owner |
| 4 | §2 R1 / R3 | Separate, softer wording for user-entered prices | Owner |
| 5 | §2 terminology | Remove the VERIFY markers that are now confirmed; cite paragraphs | Owner |
| 6 | §3 | No strength extrapolation except three cited ratio rules | Owner ⚕ |
| 7 | §3 / §4.2 | All Jan Aushadhi mappings start in the review queue | Owner |
| 8 | §3 caution policy | Sources and sign-off; modified-release behind caution | ⚕ |
| 9 | §8 / §10 | No deep links to janaushadhi.gov.in without permission | Owner |
