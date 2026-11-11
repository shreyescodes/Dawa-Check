# DawaCheck — Claude Code prompt pack

One giant "build everything" prompt fails in practice: context fills up, Claude drifts, nothing gets verified. So the build is split in three layers:

- `CLAUDE.md` — standing orders, loaded automatically every session.
- `docs/SPEC.md` — the product and technical spec. Source of truth.
- **This file** — short prompts you paste, one phase per session.

---

## 0. Setup (10 minutes, you)

```bash
mkdir dawacheck && cd dawacheck && git init
mkdir docs
# copy CLAUDE.md into the repo root, SPEC.md into docs/SPEC.md
git add . && git commit -m "docs: add standing orders and spec"
```

1. Create a **dedicated Anthropic API key** (own workspace, low monthly spend limit) for OCR experiments and evals. Put it in `.env` — never paste keys into prompts. Don't give Claude Code production credentials.
2. Start `claude` in the repo root. Begin each phase in **Plan Mode** (Shift+Tab cycles modes; check `/help` for your version).
3. **One phase per session.** `/clear` between phases. Every phase ends with a committed report, so nothing lives only in chat history.
4. Review the diffs for `domain/` and anything security-sensitive yourself. That code is your interview material.

---

## 1. Prompt 0 — Kickoff (Phase 0: Discovery) — paste this first

```
You are the founding engineer and acting CTO for DawaCheck, an open-source tool for Indian patients. Read CLAUDE.md and docs/SPEC.md fully now.

This session is PHASE 0: DISCOVERY. Do not write product code. Your job is to replace my assumptions with verified facts and produce a build plan I can approve.

Do, in this order:
1. Summarise back in ≤15 lines: what you will build, what you will NOT build, and the 5 riskiest assumptions. Flag contradictions or gaps in the spec.
2. Data feasibility spike (use subagents in parallel where it helps). For each source S1–S8 in SPEC §4: find the real primary source; check robots.txt, terms and licence; download ONE sample (obey the politeness rules); record format, schema, cadence, size, parse difficulty and whether it is redistributable. Write docs/data-sources.md. Put samples under data/fixtures/ only if the licence permits.
3. Coverage reality check: from what you actually obtained, estimate how many formulations, brands and Jan Aushadhi products we can cover, and roughly what share of common prescriptions that might handle. State your method and its limits.
4. OCR feasibility: generate ~20 synthetic prescription images (printed + handwriting-style fonts, noise, skew), run them through a throwaway script against the vision model (read the key from .env; stop and tell me if there is no key). Report rough accuracy and cost per scan. Do not commit the script as product code.
5. Hosting/cost model: compare H1–H3 from SPEC §12 using current pricing from primary sources. Table for idle, 10x and 100x traffic, including OCR spend.
6. Competitive re-check: verify what Pharma Sahi Daam, Medkart's compare tool and MediSaathi actually do today (features, sources cited, open or closed, ads/affiliate). Update SPEC §0 if reality differs.
7. Claims and safety review: audit SPEC §2 and §3 for anything that could mislead or harm; propose edits.
8. Write ADR-001…005 as PROPOSED (options + evidence), docs/PLAN.md (phase backlog with acceptance criteria and a go/no-go recommendation) and docs/risks.md.

Rules: verify, don't recall. Mark every unverified claim TODO(verify). Cite URLs and retrieval dates. No scraping beyond one polite sample per source. No new dependencies. Commit docs only.

Finish with: (a) go/no-go recommendation with evidence, (b) the decisions you need from me, (c) human-only tasks you found (accounts, permissions, legal, data requests). Then stop and wait.
```

**Your job after Phase 0:** read `data-sources.md` and the go/no-go memo critically. If the data isn't there, change the plan *now* — this is the cheapest moment to be wrong.

---

## 2. Generic phase prompt (use for Phases 1–10)

```
We are starting PHASE <N>: <name>.

1. Read CLAUDE.md, the relevant sections of docs/SPEC.md, docs/PLAN.md, the latest docs/phase-*-report.md and docs/adr/.
2. Enter plan mode: restate scope and acceptance criteria, list the files you will create or change, the tests you will write first, the risks, and any decisions that need an ADR. Wait for my approval.
3. After approval, implement in small commits on branch phase-<N>-<slug>. Run `make check` after every meaningful change.
4. Verify against the acceptance criteria and show evidence: real command output, test names, benchmark numbers.
5. Write docs/phase-<N>-report.md, update docs/PLAN.md, update CLAUDE.md commands if they changed, add 3–5 entries to docs/learning/interview-notes.md. Stop.

Phase focus and traps:
<paste the block for this phase from below>
```

### Phase focus blocks

**Phase 1 — Foundation.** Build the walking skeleton only: monorepo, uv + pnpm, Makefile targets listed in CLAUDE.md, docker-compose (api, db, optional redis, web), Alembic baseline, `/healthz` and `/readyz`, structlog with request IDs, pydantic-settings, pre-commit (ruff, mypy, gitleaks), import-linter contracts, GitHub Actions CI, PR template, README stub, ADR-001 accepted. *Traps:* building features early; tool sprawl; CI that passes because nothing is tested.

**Phase 2 — Domain core.** Pure Python, no I/O. Units and strength parser, pack parser, dosage-form/release normaliser, formulation key, Tier A/B matcher, unit-price and savings calculators (Decimal), the R1 above-ceiling rule from SPEC §2, caution-flag resolver. Hypothesis tests for every invariant in SPEC §3. Write `docs/methodology.md` *from the code* so every rule maps to a test. *Traps:* float arithmetic; silently dropping unparseable packs; stripping SR/XL/DS naively; matching on name similarity instead of structure.

**Phase 3 — Data pipeline.** Implement S1 and S3 first (official, verifiable); add S2 only if Phase 0 found a permitted route. Bronze store, parsers with schema contracts and fixtures, quality gates (SPEC §4.3) with a test proving a bad file is blocked, SCD2 prices, review queue, curation-CSV loaders with validation, open-data release script, scheduled workflow, freshness data. *Traps:* guessing brand→formulation mappings; letting an LLM fill gaps; promoting data when a gate fails; committing raw files the licence forbids.

**Phase 4 — API.** `pg_trgm` search with golden relevance tests and a benchmark on a 10× synthetic corpus (then accept or reject ADR-002), plus formulations, products, alternatives, analysis and meta endpoints. Cache-Control/ETag, rate-limiter interface, problem+json, OpenAPI snapshot test, schemathesis, generated TS client. *Traps:* ORM models leaking into responses; N+1 queries; float maths; unbounded result sizes.

**Phase 5 — Stores.** Ingest stores and pincodes; offline geocoding job with confidence scores (ADR-013); PostGIS queries (or fallback); `/v1/stores/*`; geo sanity gates; fixture tests around known coordinates; test that coordinates are never stored and are truncated in logs. *Traps:* geocoding at request time; trusting bad coordinates; unbounded radius.

**Phase 6 — OCR.** `VisionExtractor` interface and the Anthropic implementation; image hardening; structured extraction; DB grounding with thresholds; abuse controls (Turnstile, limits, budget, kill-switch); synthetic-data generator and eval harness; prompt v1 and measured iterations; ADR-004. *Traps:* committing real prescriptions; logging extracted text; auto-selecting low-confidence matches; letting the model "correct" drug names; obeying text found inside images.

**Phase 7 — Web.** Order: design tokens and layout → search → formulation page → pharmacist card → scan flow (compression, EXIF strip, confirm step) → analysis view → stores → share report → methodology and data pages → Hindi → PWA → SEO. Generated API client only. Performance and a11y budgets in CI. *Traps:* dark patterns; fear-mongering copy; hard-coded English strings; heavy map bundle on first load; showing Tier B as a substitute.

**Phase 8 — Hardening.** Threat model with abuse-case tests; CSP and headers; log-scrubbing tests (no image, text or IP leakage); dependency and secret scans; k6 load tests with findings fixed; backup/restore drill; failure injection (DB down, provider 5xx, pipeline gate failure); dashboards and alerts; runbook; DRAFT privacy/terms/disclaimer. *Trap:* declaring "secure" without evidence.

**Phase 9 — Deploy.** Teach as you go: for every operational concept (env vars and secrets, TLS, CDN/reverse proxy, health checks, migrations on deploy, logs, backups, rollbacks) add a plain-language entry to `docs/learning/production-101.md`. Deploy staging first, run smoke tests, do a rollback drill, then production. Write the "front page of the news" runbook. *Traps:* secrets in CI logs; migrations that break the previous version; no rollback path.

**Phase 10 — Launch assets.** README and docs polish with architecture diagram, eval table and load-test summary; press kit; shadow-prescription analysis (reproducible, wording per SPEC §2); demo script; 15 seeded good-first-issues; data release v0.1; final adversarial review; produce the launch checklist with the human-only items. *Trap:* any statistic you can't regenerate from `analysis/`.

---

## 3. Review prompts (run in a FRESH session or subagent after each phase and before launch)

**Hostile journalist + pharmacist**
```
Act as a sceptical health journalist and a senior pharmacist reviewing DawaCheck. Read docs/SPEC.md §2–3, docs/methodology.md and walk every user-facing screen and string in the repo. Find anything that could mislead, imply wrongdoing, be defamatory, or lead a patient to a harmful switch. Output a table: finding, where, severity, suggested fix. Do not edit files.
```

**Security reviewer**
```
Act as an application-security reviewer. Using SPEC §11 and docs/threat-model.md, review the code for upload abuse, prompt injection, cost abuse, PHI leakage (logs, analytics, share links, error messages), SSRF, authz on report deletion, header and CORS configuration, dependency and secret hygiene. Attempt the abuse cases against the local stack. Output findings with severity and reproduction steps. Do not edit files.
```

**SRE reviewer**
```
Act as an SRE. Assume 100x traffic from a front-page news story, then a DB outage, an LLM-provider outage, and a failed data-pipeline run. Review the code, config and docs/runbook.md. List what breaks, what alerts would (not) fire, and runbook gaps. Do not edit files.
```

**Spec-conformance reviewer**
```
Compare the implementation to docs/SPEC.md section by section. List every deviation, every unmet acceptance criterion, and every TODO(verify) still open. Do not edit files.
```

**Data auditor**
```
Randomly sample 50 products from the database. For each, verify formulation, strength, pack, MRP and ceiling price against the primary sources recorded in docs/data-sources.md. Report the error rate by field, the root causes, and the fixes. Do not edit files.
```

**Hiring-manager view**
```
Write docs/demo-script.md (a 5-minute walkthrough) and the 10 hardest interview questions this project invites (system design, trade-offs, failure modes, data quality, LLM safety), each with a crisp answer grounded in specific files, ADRs and measurements in this repo.
```

---

## 4. Operating prompts

**Resume after /clear**
```
Re-read CLAUDE.md, docs/SPEC.md, docs/PLAN.md and the latest docs/phase-*-report.md. Run `git status` and `git log --oneline -20`. Summarise the current state in 10 lines, then continue the current phase from the last unfinished step. Do not redo finished work.
```

**When it loops or guesses**
```
Stop. State what you believe is true, what you have verified, and what you are guessing. Propose two options with trade-offs. Do not change code until I choose.
```

**Scope guard**
```
That is outside the current phase. Add it to the docs/PLAN.md backlog with a one-line rationale and continue with the phase.
```

**Evidence check**
```
Show me the evidence: the exact commands you ran and their real output.
```

---

## 5. Habits that keep this on the rails

- Use subagents for research-heavy work (data spike, competitive check) so the main context stays clean.
- Commit after every green step. If a session goes sideways, `git reset` is cheaper than arguing.
- Don't auto-accept edits blindly on migrations, auth/rate-limit code and anything in `domain/`.
- Never let a phase end without its report — that file is what the next session reads.
- Treat `TODO(verify)` as debt with interest: clear them before Phase 8.
- Keep a short "decisions I made" list for yourself. When an interviewer asks "why Postgres search?", the answer should be an ADR you actually read.
