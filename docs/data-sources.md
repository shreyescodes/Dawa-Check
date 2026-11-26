# Data sources — Phase 0 findings

Fetched 2026-11-11 and 2026-11-12. One polite sample per source, at most one request per second per host, with a generic User-Agent. Raw samples and the throwaway inspection scripts are in the gitignored `.local/phase0/` on the owner's machine; only the S1 sample is committed (see S1).

**Markers.** **[P]** read on the primary source on the dates above. **[I]** an inference from what was read. `TODO(verify)` not verified, with what was tried.

## Summary

| ID | Source | Verdict | Structured? | May we redistribute? |
|---|---|---|---|---|
| S1 | NPPA ceiling prices | **Usable now** | Text PDF with a clean table; 97.7% of rows parse with one naive pattern | Yes, with attribution |
| S2 | Brand-level MRPs | **No bulk source exists** | Interactive search only | Not applicable |
| S3 | Jan Aushadhi product list | **Blocked until PMBI gives permission** | Yes (6 columns), but reachable only through the site's own backend | Only "after taking proper permission by sending a mail" |
| S4 | Jan Aushadhi Kendra directory | **Blocked, same reason as S3** | Not inspected | Same as S3 |
| S5 | Pincode coordinates | **Not verified**: data.gov.in forbids automated clients | Unknown | `TODO(verify)` |
| S6 | NLEM 2022 | Usable as reference | PDF | Yes, with attribution (hosted on nppa.gov.in) |
| S7 | GST rates on medicines | **Verified** from the legal notification | Not applicable (a dated rate table we curate) | Not applicable |
| S8 | Ingredient vocabulary | WHO ATC is **not** compatible with open data; Wikidata is | Not applicable | See S8 |
| New | NRCeS Common Drug Codes for India | **Promising, licence unread** | Tab-separated files | `TODO(verify)`: terms are in a `License.txt` inside the package |

The two findings that change the plan are S3 (the Jan Aushadhi list cannot be taken or republished without written permission) and the new source (an official brand → generic mapping with 93,911 branded medicines that the SPEC did not know about).

---

## S1 — NPPA ceiling prices for scheduled formulations

- **Where [P]:** NPPA publishes the annual revision as gazette notifications in its "Circulars / Orders" list, <https://www.nppa.gov.in/en/view_more?id=4>. For 2026 there are three, dated 27 March 2026: 767 formulations under NLEM 2022, 138 under NLEM 2015 and 6 under NLEM 2011. Separate notifications cover coronary stents, IV fluids with special features, Ringer Lactate, Meropenem and Piperacillin + Tazobactam.
- **No consolidated current list [P].** The newest "as on" consolidated PDF at <https://www.nppa.gov.in/en/dpco2013> is dated 30.09.2020. "Compendium of Prices 2026" is a link to an IPDMS dashboard, not a file. No XLS or CSV was seen on the four pages read.
- **Between annual revisions [P]** single S.O. notifications fix or revise individual formulations (for example 03-Nov-2026 Oxaliplatin Injection; 17-Apr-2026 and 03-Sep-2026 fixations under revised Schedule I).
- **Sample [P]:** S.O. 1575(E) dated 25 March 2026, <https://www.nppa.gov.in/storage/uploads/tender/0fd8be342c35d5a46a13b281cadc5e4f.pdf>. 828,785 bytes, 51 pages, `Last-Modified: Wed, 08 Apr 2026`, ETag `"ca571-64eeb73085da7"`, SHA-256 `8c974127f5518cf2a31eb1a7ea69fefa4fbb161ea3a58823e9a5d2587bf7897c`. Committed at `data/fixtures/nppa/`.
- **Format [P]:** text PDF (not scanned), bilingual. The Hindi half extracts as garbled text; the English half (from page 30) is clean.
- **Schema [P]:** `Sl. No.` · `Medicines` · `Dosage form and strength` · `Unit` · `Ceiling price (in Rs.)` · `Existing S.O. No.` · `Date`. Verbatim rows:

  ```
  4 5-aminosalicylic Acid Tablet 400 mg 1 Tablet 8.11 1489(E) 27-03-2025
  5 5-Fluorouracil Injection 250 mg/5 ml 1 ml 2.09 1489(E) 27-03-2025
  7 Abacavir Tablet 300 mg 1 Tablet 49.76 1489(E) 27-03-2025
  764 Zinc Sulphate Dispersible Tablet 20mg 1 Tablet 3.49 1489(E) 27-03-2025
  765 Zoledronic acid Powder for Injection 4mg 1 Vial 2449.49 1489(E) 27-03-2025
  ```

- **Volume [P]:** 767 rows in this notification. Units: tablet 317, ml 217, vial 88, capsule 71, gm 29, dose 13, others 14.
- **Cadence [P]:** annual, effective 1 April. The 2026 revision applies WPI of +0.64956% for 2025 over 2024.
- **Parse difficulty: 2 of 5.** One naive pattern parsed 749 of 767 rows. The 18 failures are multi-line combination rows (ingredient (A) and (B) on separate lines), vaccines "as licensed", and unusual units such as "Pastille". Only 32 rows carry a combination marker.
- **Pitfalls [P]:** the medicine name and the dosage form are not separated by a delimiter. Notes at the end of the notification change the meaning of rows: note (g) treats Sodium Valproate plus Valproic Acid as Sodium Valproate; notes (h), (i), (j) extend three ceilings to other strengths at the same ratio. These notes must be curated by hand, not parsed.
- **Pipeline consequence [I]:** the current ceiling for a formulation is "latest annual notification, overridden by any later S.O.". The pipeline must ingest the notification list, not a single file.
- **robots.txt [P]:** `https://www.nppa.gov.in/robots.txt` returns HTTP 403 (the home page returns 200 to the same client), so no robots rules are published. Treated as: manual, low-rate, document-level fetches only.
- **Terms [P]:** <https://www.nppa.gov.in/en/copyrightpolicy>: "Material featured on this site may be reproduced free of charge in any format or media without requiring specific permission. This is subject to the material being reproduced accurately and not being used in a derogatory manner or in a misleading context. Where the material is being published or issued to others, the source must be prominently acknowledged."
- **Redistributable: yes, with attribution.** No named open licence.
- **Other 2026 annual WPI notifications [P, fetched 2026-11-22]:** S.O. 1581(E) (138 rows under NLEM 2015, 1,431,190 bytes, SHA-256 `5447f882902216c4ea63d23916a70f3ecd71c1466d83369c0f7dee3dc6c81a4d`) and S.O. 1582(E) (6 rows under NLEM 2011, 761,526 bytes, SHA-256 `2edae1205ae68a4a449084eb02fa22b6b60df73401d26f5fbe5ec4ba5fe38ffe`) share the exact 7-column Gazette table layout and are committed under `data/fixtures/nppa/` with provenance in `data/fixtures/nppa/SOURCE.md` and listed in `data/sources/nppa.csv`. Separately notified categories (stents, IV fluids with special features, etc.) remain out of scope for now (see `docs/PLAN.md` backlog).

## S2 — Brand-level prices

- **Pharma Sahi Daam [P]:** <https://nppaipdms.gov.in/NPPA/PharmaSahiDaam/searchMedicine> is an interactive search with three modes (medicine price, ceiling prices, TMR cancer drugs). Results can be printed or saved as Excel one search at a time. No bulk download and no documented API were found on the pages read.
- **Conclusion: only an interactive search.** Under CLAUDE.md rule 7 it is not queried programmatically. `https://nppaipdms.gov.in/robots.txt` returns 404; the host's terms were not read (`TODO(verify)`).
- **Two narrow official slices that do name manufacturers [P], both PDFs on nppa.gov.in:**
  - Retail-price notifications for "new drugs", for example 03-Nov-2026 "retail price fixation of 34 new drugs". Format not inspected (`TODO(verify)`).
  - "Revised MRP of Non-Scheduled Anti-Cancer Drugs" under Trade Margin Rationalisation, effective 09-Nov-2026, posted almost daily, 1.1–1.3 MB each, with an index at <https://www.nppa.gov.in/en/revised-prices>. Not inspected (`TODO(verify)`).
- **Human task:** a formal bulk-data request to NPPA.

## S3 — Jan Aushadhi product list (PMBI)

- **Where [P]:** <https://janaushadhi.gov.in/product-portfolio/product-mrp-list>. The site is a JavaScript application; a plain fetch returns an empty shell.
- **How the data is served [P]:** the page calls the site's own backend (`janaushadhi.gov.in:8443`, paths under `/api/v1/website/`) with a guest token. That is not a documented public download, so it was **not called**. No sample was taken.
- **Schema [P], read from the page's own code:** `Sr.No` · `Drug Code` · `Generic Name` · `Unit Size` · `MRP(in RS.)` · `Group Name`. There is **no separate field for composition, strength or dosage form**; everything is inside the one `Generic Name` string. The page notes "Zero MRP products are under process".
- **Manual route [P]:** the page has a "Download Files" menu with "Download CSV" (built in the browser) and "Download PDF". A person can get the list in under a minute.
- **Terms [P]:** copyright policy at <https://janaushadhi.gov.in/copyright>: "Material featured on this Portal may be reproduced free of charge after taking proper permission by sending a mail to us." Hyperlink policy: "Prior permission is required before hyperlinks are directed from any website or portal to this site."
- **Redistributable: not without written permission.** This also affects deep links to the site.
- **Unknown:** row count, update cadence, how regular the `Generic Name` strings are. All need a sample.
- **Human tasks:** e-mail PMBI for permission to reproduce the list with attribution and to link to the site; download the CSV once in a browser so parser work can start on a private, uncommitted copy.

## S4 — Jan Aushadhi Kendra directory

- **Where [P]:** <https://janaushadhi.gov.in/locate-kendra>, same application and backend as S3; not queried. The site's content-security policy allows HERE geocoding, which suggests coordinates are derived, not stored (`[I]`).
- **Fields, count, coordinates, freshness:** not verified. Same permission issue as S3.
- **Open:** whether a copy exists on data.gov.in (`TODO(verify)`, see S5 for why it was not checked).

## S5 — Pincode to coordinates

- **data.gov.in [P]:** `https://www.data.gov.in/robots.txt` is exactly `User-agent: *` / `Disallow: /`. No page on that host was fetched. Whether the Department of Posts pincode directory there carries latitude and longitude is `TODO(verify)`.
- **Sanctioned route [I]:** data.gov.in offers an API on `api.data.gov.in` that needs a personal API key. Registering for a key is a human task; with it, S4 and S5 can be checked properly.
- **GeoNames [P]:** `download.geonames.org/robots.txt` is also `Disallow: /`, so the India postal-code file was not fetched. Its licence is `TODO(verify)`.
- **India Post [P]:** `www.indiapost.gov.in` blocked the client with a WAF page; not worked around.
- **GODL-India licence text:** not read, because its official copy is on data.gov.in. `TODO(verify)` by opening it in a browser.

## S6 — National List of Essential Medicines

- **[P]** NLEM 2022 is the newest on NPPA's site (2011, 2015 and 2022 are listed): <https://www.nppa.gov.in/storage/uploads/pdf/nlem-2022pdf-0cd1d2b28855bf30128875ab19fc5304.pdf>, about 2 MB. Not downloaded.
- **[P]** Schedule I of DPCO 2013 was revised to NLEM 2022 by S.O. 5249(E) dated 11.11.2022. A "13th DPCO 2013 Amendment dated 30.06.2026" is listed; its content is `TODO(verify)`.
- For the product, S1 already carries the scheduled formulations that have a ceiling price, so S6 is reference material, not a pipeline input.

## S7 — GST on medicines

| Period | Rate on medicines | Source |
|---|---|---|
| From 22 Sep 2025 | **5%** on "All Drugs and medicines" and on headings 3001–3006 (2.5% central tax plus the matching state tax). **Nil** on a named list of drugs | **[P]** Notification No. 9/2025-Central Tax (Rate) dated 17.09.2025, Schedule I entries 225–236; "shall come into force with effect from the 22nd day of September, 2025". The nil list is S. No. 113 of Notification No. 10/2025 (cited in entry 226; not read) |
| Before 22 Sep 2025 | Mostly **12%**, some 5%, some nil | **[P]** GST Council press release of 3 Sep 2025, <https://www.pib.gov.in/PressReleasePage.aspx?PRID=2163555>: "Reduction of GST on all other drugs and medicines from 12% to 5%"; 33 drugs 12% to nil; 3 drugs 5% to nil |

- **No Chapter 30 entry sits in a higher schedule [P]:** in Notification 9/2025 every Chapter 30 row is in Schedule I.
- **No later change found [P]:** the press release of the 57th GST Council meeting (October 2026) does not contain the words drug, medicine or pharma.
- **Highest rate that could apply to a medicine:** 5% for price lists dated 22 Sep 2025 or later; 12% before. `TODO(verify)`: whether any Chapter 30 item was taxed above 12% before September 2025 (the original 2017 notification was not read).
- **Not verified:** the NPPA memorandum on revising MRPs after the cut (reported by secondary sources as dated 12.09.2025).
- **MRP includes taxes [P]:** DPCO 2013 para 2(1)(r), quoted in `docs/phase-0/claims-safety-review.md`.
- Sample: the notification PDF, 552,779 bytes, 56 pages, obtained through the CBIC tax-information portal.

## S8 — Canonical ingredient names

| Vocabulary | Terms | Fit |
|---|---|---|
| WHO ATC/DDD (WHOCC Oslo) | **[P]** <https://atcddd.fhi.no/copyright_disclaimer/>: "Copying and distribution for commercial purposes is not allowed." "Changing or manipulating the material is not allowed." | **Do not redistribute.** Incompatible with an open dataset that allows commercial reuse and modification |
| Wikidata | **[P]** <https://www.wikidata.org/wiki/Wikidata:Licensing>: "All structured data ... is released into the public domain" under CC0 | **Usable** for synonyms and cross-references |
| NPPA and NLEM names | Reproducible with attribution (S1) | **Usable** as the canonical spelling for scheduled medicines |
| WHO INN lists, RxNorm, FDA UNII, ChEBI, Indian Pharmacopoeia | Not checked | `TODO(verify)` only if needed |

**Recommendation.** Build the ingredient list in-repo from NPPA/NLEM names, with Wikidata identifiers for synonyms. Leave `atc_code` empty in v1: therapeutic-class alternatives are out of scope, so nothing needs it.

## New — NRCeS "Common Drug Codes for India"

- **What [P]:** release notes dated 31 August 2026, <https://nrces.in/download/files/pdf/CommonDrugCodesForIndia_ReleaseNotes_20260831.pdf>. Published by the National Resource Centre for EHR Standards, "a program of the Ministry of Health and Family Welfare"; copyright line C-DAC.
- **Contents [P]:** tab-separated files. Substance Master 3,283 · Generic Master 10,305 ("generic medicines and reference to substance and the drug form") · Brand Master 93,911 ("branded medicines and reference to generic medicine") · Product Name Master 72,284 · Supplier Master 8,213 · Drug Form Master 423 · Route of Administration Master 160.
- **Scope [P]:** "covers all medicines, except devices, surgical implants, and combi packs, from" NLEM 2015 and 2022, Pradhan Mantri Jan-Aushadhi Yojana, AMRIT and several programme lists.
- **No prices** are mentioned.
- **Terms [P]:** "available for use under the terms provided in the License.txt file included in the Package." The package itself was not downloaded and the licence is unread.
- **Provenance note [P]:** the corpus includes contributions from AIIMS, 1MG Technologies, C-DAC, RailTel and Pfizer.
- **Why it matters [I]:** SPEC §4.2 assumed no official brand → composition database exists. This may be one. If its licence permits use and redistribution of derived mappings, brand search can cover tens of thousands of brands with `mapping_source = official_list`. If it does not, the plan is unchanged.
- **Human task:** obtain the package from nrces.in and read `License.txt`.

---

## Coverage reality check

**What was actually obtained:** one file, with 767 ceiling prices.

| Question | Answer | Basis |
|---|---|---|
| Formulations with an official ceiling price | 911 in the March 2026 revision (767 + 138 + 6), plus separately notified categories | **[P]** notification titles; only the 767 were inspected |
| Jan Aushadhi products | Unknown | No sample (S3) |
| Brands with an official, redistributable MRP | **None in bulk** | S2 |
| Brands with an official mapping to a generic | Possibly 93,911 | NRCeS, licence unread |

**A rough test of prescription coverage.** I chose 40 molecules that commonly appear on Indian prescriptions and looked for each name in the 767 rows. 29 were present. Absent: losartan, rosuvastatin, ranitidine, vildagliptin, sitagliptin, rabeprazole, levocetirizine, aceclofenac, gabapentin, pregabalin (aspirin is present as acetylsalicylic acid).

Limits of that test: the 40 names are my selection, not a sales-weighted sample; presence of a molecule does not mean the prescribed strength and form has a ceiling; and only 32 of 767 rows are combinations, while fixed-dose combinations are common on real prescriptions. So ceiling prices will apply to a substantial minority of prescribed lines, not most. A defensible percentage needs the Phase 10 shadow-prescription analysis.

**What this means for the product.** Without S3 the central promise (a Jan Aushadhi alternative for a prescribed medicine) has no data. Without bulk brand MRPs, "potential saving" can only be computed from a price the user reads off their own pack. Both are addressed in `docs/PLAN.md`.

## Politeness and identification

The pipeline identifies itself as `DawaCheck-pipeline/0.1.0 (+https://github.com/shreyescodes)` (`src/dawacheck/ingest/http.py`; changed on 2026-11-26 from the repository link, which is private and so unreachable for a site operator, to the owner's public GitHub profile), limits itself to ≤ 1 request/second, forbids redirects, sends `If-None-Match` / `If-Modified-Since` conditional headers, and only downloads URLs explicitly listed in `data/sources/nppa.csv` (ADR-015).
