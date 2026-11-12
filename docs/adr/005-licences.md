# ADR-005: Licences for code and for data

- **Status:** Code licence **Accepted** (Apache-2.0, owner's decision, 2026-11-12). Data licence still **Proposed**: it needs the owner's decision and legal review before the first data release.
- **Date:** 2026-11-12

## Context

The project promises open code and open data. Code is ours to license. Data is not: almost all of it derives from government sources whose terms we must pass on, and we cannot grant rights we do not hold.

What each source allows (quotes and URLs in `docs/data-sources.md`):

| Source | Terms | Effect |
|---|---|---|
| NPPA (ceiling prices, NLEM) | Reproduction allowed without permission if accurate, not misleading, and the source is prominently acknowledged | Can be republished with attribution. The "accurate and not misleading" condition travels with the data |
| PMBI (Jan Aushadhi products, Kendras) | Reproduction "after taking proper permission by sending a mail to us" | **Cannot be republished until PMBI agrees in writing** |
| NRCeS Common Drug Codes | A `License.txt` inside the package, not yet read | Unknown |
| WHO ATC/DDD | No commercial distribution, no modification | Excluded from the dataset |
| Wikidata | CC0 | Free to use |
| GST rates, DPCO rules | Facts from legal notifications | Our own curated table, with citations |

## Options for code

| Option | For | Against |
|---|---|---|
| Apache-2.0 | Explicit patent grant; a `NOTICE` file gives attributions a formal home | Slightly longer; needs licence headers or a NOTICE convention |
| MIT | Shortest, most familiar | No patent grant, no attribution mechanism |

## Options for data

| Option | For | Against |
|---|---|---|
| CC BY 4.0 on our curation and compilation, with a notice that underlying government material stays under its publisher's terms | Honest about what we own; reusable | Reusers must read two sets of terms |
| CC0 on everything | Simplest for reusers | We would be waiving rights we do not hold over NPPA and PMBI material |
| ODbL | Share-alike keeps derivatives open | Heavier obligations; discourages reuse by journalists and researchers |

## Decision (proposed)

- **Code:** Apache-2.0.
- **Data we author** (`data/curation/*.csv`, the GST table, mappings a human approved): CC BY 4.0.
- **Data releases:** each release carries a `SOURCES.md` listing every upstream source, its terms and its retrieval date. NPPA-derived tables are included with attribution. **PMBI-derived tables are left out of public releases and of the repository until written permission exists.**
- **Never included:** WHO ATC codes; anything derived from commercial pharmacy catalogues.

## Consequences

- The first open-data release may contain ceiling prices and curation files only. The README must say why Jan Aushadhi data is absent.
- If PMBI declines or does not answer, the product may still display Jan Aushadhi prices only if counsel agrees that display with attribution is acceptable under the site's terms. That is a legal judgement, not an engineering one.
- CI must check that no file under `data/` lacks an entry in the sources manifest.

## Open items

- Legal review of whether CC BY 4.0 on a compilation is compatible with NPPA's "not misleading" condition.
- Read the NRCeS licence.
- `TODO(verify)`: GODL-India text and whether any of these datasets is also published under it on data.gov.in.
