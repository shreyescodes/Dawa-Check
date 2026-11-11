# Phase 0 — Competitive re-check

Read on 2026-11-11 from each product's own site or app-store listing unless marked otherwise. No catalogue pages, prices or app APIs of commercial sites were touched, and no searches were run inside any tool.

**Markers.** **[own]** the product's own page. **[secondary]** press or search summary only. `TODO(verify)` not confirmed.

## 1. What each product does today

| Product | Run by | What it does | Money | Source |
|---|---|---|---|---|
| **Pharma Sahi Daam** | NPPA (built by C-DAC) | Web portal plus Android and iOS apps. Three searches: medicine price by brand or formulation, NPPA ceiling prices with the notification number, and revised prices of anti-cancer drugs. A result row opens "Market Price (Available Brands)". Complaint flow into Pharma Jan Samadhan. Both store listings were updated on the day of this check | None; government | [own] |
| **MediSaathi** | "MediSaathi Rx India", New Delhi | Web only. Compares prices across 7 online pharmacies, groups alternatives "by their active salt and strength", and offers prescription upload with OCR (labelled beta). Says images are processed in memory and not stored. Prices come from "automated scheduled runs from public pharmacy pages" | Google AdSense advertising; says it earns no commission today | [own] |
| **Medkart compare tool** | Medkart, a generic-medicine pharmacy chain | Compares the user's current medicine with Medkart's own price. Alternatives are "based on similar active ingredients and therapeutic uses" | Sells medicines | [own] |
| **Jan Aushadhi Sugam** | PMBI | Android and iOS app. iOS release notes mention multi-language support and voice search (2023). Launch coverage describes a Kendra locator, generic search and brand-versus-generic comparison | None; government | Store metadata [own]; features [secondary], `TODO(verify)` |
| Truemeds, Dava India, SayaCare, Medbuzz | Commercial sellers | Not re-checked in Phase 0 | Sell medicines | `TODO(verify)` |

## 2. Corrections to SPEC §0

1. **Pharma Sahi Daam is more than "price check and complaint flow".** It is a maintained web portal that already shows ceiling prices with their S.O. numbers and other available brands for a formulation. Our "official ceiling price" feature re-presents what the regulator's own tool shows.
2. **MediSaathi already does prescription photo → same-salt alternatives → price comparison**, free. The SPEC's description was accurate; the overlap is larger than its tone suggests.
3. **Medkart's tool is a sales tool**: it compares against Medkart's own prices and uses a looser notion of alternative than same formulation.
4. **A government app already locates Kendras.** A Jan Aushadhi store finder is not new by itself.

## 3. Do the six claimed differentiators hold?

| # | Claim | Verdict |
|---|---|---|
| 1 | Neutral: no checkout, ads or affiliate links | **Holds against commercial tools** (MediSaathi runs ads; Medkart sells). **Not unique**: Pharma Sahi Daam is also neutral, and official |
| 2 | Every number traces to an official source | **Holds, with a caveat**: brand MRPs have no official bulk source, so that side of a comparison would be user-entered |
| 3 | Open code and open data | **Holds for code**: no maintained open-source equivalent was found. One search turned up a 2014 project (TrueMD) and small hobby pages, none verified as active (`TODO(verify)`). **Open data is constrained**: the Jan Aushadhi list needs PMBI's permission to republish |
| 4 | Prescription-first with a human confirmation step | **Weaker than claimed**: MediSaathi has prescription OCR. Whether it makes the user confirm each line is `TODO(verify)` |
| 5 | Pharmacist card in English and Hindi | **Holds**: not seen in any product read. Not an exhaustive search |
| 6 | Jan Aushadhi store finder | **Not a differentiator alone**: the government's app and website already do it |

## 4. What nobody appears to combine

No product read does all of: read a prescription, map each line strictly (same ingredient, strength, form and release) to the Jan Aushadhi equivalent, show the official ceiling price beside it, and hand the patient something to show a pharmacist, in Hindi, without ads or sales.

- Pharma Sahi Daam has the official prices but no prescription flow, no Jan Aushadhi mapping and (on the pages read) no Hindi interface.
- MediSaathi has the prescription flow but is ad-funded, takes prices from commercial pharmacy pages, groups by salt and strength only, and is English-only.

## 5. Proposed honest positioning

> An open-source, ad-free companion to the government's own tools. It reads your prescription, shows you the exact same-formulation Jan Aushadhi option and the official NPPA ceiling price where one exists, and gives you a card in English or Hindi to show the pharmacist. It sells nothing. It shows its sources and its rules, and it points you to Pharma Sahi Daam and your doctor rather than replacing them.

This is a narrower claim than "first" or "only". It should be the README's opening and SPEC §0 has been updated to match.

## 6. Public "Indian medicines" datasets — not to be used

A search surfaced several brand datasets with compositions and prices on Kaggle, Hugging Face and GitHub (for example "A-Z medicine dataset of India", about 250,000 rows; and one described as "web scrapped from 1mg"). Their pages were not opened; licences and provenance are `TODO(verify)`.

Policy regardless of what their licence fields say: these are derived from commercial pharmacy catalogues, which CLAUDE.md rule 7 and SPEC §4.2 option C reject. They are not a data source for this project.

One search result was different in kind: the government's **NRCeS Common Drug Codes for India**. It is recorded in `docs/data-sources.md`.

## 7. Not done

- The four e-commerce sellers were not re-read.
- Substitute features inside the large pharmacy apps were not surveyed.
- Whether Pharma Sahi Daam's "other available brands" is strict same-formulation matching, and whether it lists Jan Aushadhi products, would need running searches in the tool. A person can check this in five minutes.
- The project's own working name was deliberately not searched. Name, domain and trademark checks are a human task (SPEC §16).
