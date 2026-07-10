# Generation Core v2 — Relevance + Recall, Reliability, and an Evaluation Harness

**Status:** Approved design (2026-06-14). Sub-project **SP1** of the CV-quality SOTA overhaul.
**Author:** brainstormed with Jane; grounded in the 32-CV audit (`audit_work/audit_diagnosis.json`) + cited research report (`audit_work/research_report.json`).

---

## 1. Problem

A 32-CV audit of `batch13` (mean severity 2.44) and a trusted-source research pass converge on one root cause:

> The `/generate` pipeline enforces a strong **truthfulness** gate but has **no role-family relevance gate and no active recall pass**. The CV — including the skills section — is produced in a single `gpt-5.1` call (`server.py:701-748`) and never reconciled against what each job actually asks for. The coverage/ontology machinery that `/match` uses (`extract_requirements`, `score_coverage`, `find_terms_in_text`, `is_transferable`, `same_family`) is **imported at `server.py:21` but never called during generation**.

Consequently precision fails in **both directions at once**:

- **Leak-in (precision):** true-but-off-domain MasterCV tokens survive because they are honest — industrial-controls (PLC / Ladder Logic / Studio 5000 / OPC / MQTT / TCP-IP / I2C / Simulink), the Acme Docs web stack (Next.js / Supabase / Drizzle / Sentry / Stripe), and the full big-data/multi-cloud/BI stack — on ~24 of 32 non-matching CVs (severity 3–5). This is the OPC/TCP-IP-on-an-AI-HR-role problem.
- **Miss-out (recall):** JD-named keywords the candidate genuinely supports (CI/CD, literal "Git", PowerPoint, "unit testing", exact "OPC-UA" spelling) and safe same-family siblings (Selenium-from-Playwright, Snowflake-from-Databricks, Siemens NX-from-SolidWorks) are left unclaimed — 3–8 missing per CV, even at `keyword_level=2`/`twist_level=3`.

What is **not** broken (do not regress): over-claims are ~zero, and `twist_level=3` is rated "appropriate" in 28/32 CVs. The system is honest; it lacks relevance + recall.

Research corroborates the fix direction: **exact-phrase JD mirroring is the single highest-leverage tactic** (88–94% of *qualified* candidates are cut for not matching a JD's literal wording — HBS *Hidden Workers*), **specificity beats volume** (generic skill-padding *lowers* callbacks — Bertrand & Mullainathan), and for the generator, **Structured Outputs + de-conflicted prompts + XML multi-doc input** are OpenAI's own guidance for `gpt-5.1`.

## 2. Guiding principle (from the user)

**Aggressive-but-bridgeable interpolation, never a domain leap.** If the candidate has hands-on experience with something adjacent, the CV *should* claim the JD's requested sibling/tool even when not literally used — bar = the **interview-prep test** (could the candidate ramp up from real adjacent experience by watching a YouTube playlist before the interview?). Endorsed: SolidWorks→Siemens NX, Databricks→Snowflake, Salesforce→SAP, Allen-Bradley PLC→RSLogix, payments work→Stripe/Resend, Claude→Claude Code/Cowork. Hard limit: never claim a genuinely different domain with zero grounding (astrophysics, designing engines/gears). Treated as claimable in this build: **Claude Code, Claude Cowork, RSLogix, Stripe, Resend.** The system must make these calls itself, without per-fact interrogation. See memory `cv-interpolation-philosophy`.

## 3. Goals / Non-goals

**Goals (SP1):**
1. A reliable generation call (Structured Outputs; no retry/regex loop).
2. JD-requirements extraction wired into generation (use the imported-but-unused machinery).
3. A **relevance + recall reconciliation engine** over the skills section: prune off-domain foreign-family tokens; surface JD-named + bridgeable terms in the JD's exact wording.
4. Exact-phrase JD mirroring + a de-conflicted, XML-fed, end-anchored generation prompt.
5. A repeatable **evaluation harness** (reusing the audit infra) with a `batch13` baseline, so every change is measured and cannot silently regress.

**Non-goals (deferred to later sub-projects — do not build here):**
- SP2 (Evidence & Intent): comment-independent high-value-detail detector, auditable comment checklist, projects-toggle relocation, quantification injection, MasterCV enrichment. *(MasterCV enrichment is a trivial data edit that may be done opportunistically, but its behavior is SP2.)*
- SP3: `/group` coherence. SP4: output-hygiene QA pass, twist-3 lexical guardrails, photo-free/single-column template. SP5 work folded into the harness here only as far as scoring.

## 4. Architecture — "generate, then reconcile"

```
/generate(req)
  ├─ 1. extract_jd_targets(jobs)        # gpt-5-nano: must/nice/disqualifiers + ontology terms + raw JD tokens
  ├─ 2. generate_cv(jobs, settings, jd_targets)   # gpt-5.1 + Structured Outputs (strict JSON schema)
  ├─ 3. reconcile_skills(cv_data, jd_targets, settings)   # PRUNE + RECALL (deterministic + LLM hybrid)
  ├─ 4. proofread_cv(cv_data)           # unchanged
  └─ 5. tex_to_pdf_fit(cv_data, ...)    # unchanged (packer already ranks bullets by JD relevance)
```

Reconciliation operates **only on `cv_data.skills`** (atomic, low-risk tokens). Experience bullets keep the in-model twist + the existing deterministic packer (`packer.choose_bullet_to_drop`, already JD-keyword-aware) — mechanical bullet pruning is explicitly out of scope (too context-dependent, fabrication-adjacent).

### Component A — Evaluation harness (built FIRST)

- New `tools/eval_generation.py` (+ helpers). Inputs: the per-cluster bundles already in `audit_work/bundles/` (JDs + settings + the *existing* `batch13` `cv_data`).
- **Deterministic metrics** per CV (network-free, reuse `ontology`/`coverage`/`packer._tokens`):
  - `irrelevant_count` — skill items in a gated foreign family with zero JD-term overlap.
  - `must_have_coverage` — fraction of `extract_requirements.must_haves` satisfied via `coverage._covered`.
  - `missing_must_haves` — count not covered though owned/bridgeable.
  - `overclaim_count` — skill terms not supported by `CANDIDATE_SKILLS` and not JD-bridgeable (must stay ~0).
- **LLM-judged metric** (optional, gpt-4.1-mini): a relevance/quality rubric score, for spot validation.
- **Baseline:** run metrics over the 32 existing `batch13` CVs and record to `audit_work/eval_baseline.json`. SP1 must improve `irrelevant_count` and `missing_must_haves` markedly with `overclaim_count` held ~0.
- **Model snapshot pinning:** introduce a `MODELS` config mapping (`gpt-5.1`, `gpt-5-nano`, `gpt-4.1-mini`) to dated snapshot ids; the eval records the snapshot used. (Validates "green mock ≠ working" per memory `validate-scoring-against-real-data`.)

### Component B — Reliability backbone (Structured Outputs)

- Replace the 3-attempt parse/retry/regex-fence loop (`server.py:723-743`) with OpenAI **Structured Outputs**: `response_format={"type":"json_schema","json_schema":{"name":"tailored_cv","strict":true,"schema":CV_SCHEMA}}`.
- `CV_SCHEMA` (new module `server/cv_schema.py`): strict mode requires `additionalProperties:false` and **every** property in `required`; optional/toggled sections are expressed as **nullable** (`type:["array","null"]`), never omitted. One static schema always contains `contact, summary, education, certifications, experience, skills, projects, match_scores, justification`; the prompt instructs `null` for toggled-off sections (`projects`, `match_scores`, `certifications`).
- Schema cleanups: `skills[].items` becomes `array[string]` (kill the list→string normalization hack at `server.py:746-748`; join in the template). Promote `certifications` and add `honors` as first-class nullable fields (research: honors/certs lift callbacks).
- **Plan task 0-pre:** verify `gpt-5.1` accepts `response_format=json_schema` on Chat Completions against the real API before committing (we know it rejects `temperature` → do not assume). If unsupported on the pinned snapshot, fall back to JSON mode + a single strict re-ask, but keep the schema as the contract.

### Component C — JD-requirements extraction + prompt rebuild

- New `extract_jd_targets(jobs, client)` (in `server/coverage.py` or a new `server/jd_targets.py`): returns `{must_haves, nice_to_haves, disqualifiers}` (via the existing `extract_requirements`, one `gpt-5-nano` call over the combined JDs) **plus** `ontology_terms = find_terms_in_text(jobs_text)` and `raw_tokens = packer._tokens(jobs_text)`. Cached per generation; this is the single source of "what the jobs ask for."
- Feed `must_haves`/`nice_to_haves` into `build_generation_system` with an **exact-phrase mirroring** instruction: "When you hold or can bridge a skill the jobs name, use the JD's exact surface wording (e.g. write 'OPC-UA' if the JD says 'OPC-UA')."
- Prompt rebuild (`build_generation_system`, `server.py:603-698`) per OpenAI `gpt-5.1` guidance:
  - **De-conflict** rules; remove ALL-CAPS emphasis (STATIC/OVERRIDE/PAGE BUDGET/HARD_NEVER) → plain declarative sentences + Markdown headers.
  - Feed JDs as **XML** (`<jobs><job id="1"><title>…</title><description>…</description></job>…</jobs>`) — replaces `jobs_to_text` for the generation call (research: JSON performs poorly for multi-doc; XML/pipe better).
  - **Restate** the load-bearing constraints (bullet budget, "emit every enabled section, do not truncate", honesty cap) as a short reminder block placed **after** MasterCV + JDs (research: long-context instructions perform best at both ends).
- **`keyword_level` semantics fix** (`KEYWORD_LEVEL_DEFS`, `server.py:549-560` + Guidelines): redefine level 2 from "surface every keyword the candidate can honestly claim" → "surface every **JD-referenced** keyword the candidate can honestly claim or bridge." Aggressiveness raises recall on what the jobs ask for, not on the whole inventory.

### Component D — Relevance + Recall reconciliation engine (hybrid)

New module `server/reconcile.py`, called after generation, operating on `cv_data["skills"]` given `jd_targets` + resolved `(keyword_level, twist_level)`.

**Aggressiveness policy:** bridging is enabled when `keyword_level >= 2` (or `twist_level >= 3`). Conservative levels do deterministic-only, JD-named-only.

**D1. Deterministic layer (always; zero fabrication risk):**
- *Prune:* for each skill item, map to canonical via `normalize_term`. Drop it iff it belongs to a **gated foreign family** AND has zero JD overlap (not in `ontology_terms`, not `same_family` with any JD ontology term, not in `raw_tokens`). Gated families (new tags via the ontology expansion below): `industrial_automation`, `web_stack`, `big_data`, and a `multi_cloud` cap (≤1–2 cloud parents unless the JDs name more). **Never prune** a `CORE_IDENTITY` allowlist (Python, SQL, Excel, Git, …).
- *Recall:* for each `must_have`/`nice_to_have` term, if `coverage._covered(term, cv_terms, CANDIDATE_SKILLS)` is True but the term (in the JD's surface form) is absent from rendered skills, **add** it.

**D2. LLM reconciler (open-vocab; only at aggressive levels):**
- One `gpt-4.1-mini` (temp 0) call: given the draft skills, the **uncovered** JD must/nice terms, the condensed MasterCV profile (`CANDIDATE_PROFILE`), and the interview-prep policy, return `{add:[{term, bridges_from}], drop:[{term, reason}]}`.
- **Deterministic guard on adds (anti-fabrication):** an `add` is accepted only if its `term` appears in `jd_targets` (must/nice/raw_tokens) **and** `bridges_from` matches a real `CANDIDATE_SKILLS`/MasterCV token. This makes domain leaps impossible: the engine can only ever surface things the *job asked for* that bridge from something *real* — it cannot invent a tool out of nothing.
- **Deterministic guard on drops:** a reconciler `drop` is applied only if the term is **not** in `jd_targets` and **not** in `CORE_IDENTITY`. So the LLM can clear the off-domain tail the family-gate missed, but can never remove a JD-relevant or core skill.
- Fallback: if the reconciler errors/empties, keep deterministic-only output. Never block or crash a job.

**D3. Ontology expansion** (`server/ontology.py`): add the missing load-bearing families so D1 covers more: `industrial_automation` (PLC, Studio 5000, RSLogix, Ladder Logic, Structured Text, Function Block, Allen-Bradley, Modbus, EtherNet/IP, Profinet), `web_stack` (Next.js, Supabase, Drizzle, Sentry, Resend, Recharts, Vitest, Playwright), `erp` (SAP, Oracle ERP — siblings of Salesforce-adjacent ops), `power_platform` (Power Automate, Power Apps, Power Platform, SharePoint, Copilot), `ai_assistant` (Claude Code, Claude Cowork, Cursor, GitHub Copilot). Each gets aliases + family + parent. Unit-tested.

### Component E — Data flow, error handling, testing

- **Flow:** §4 diagram. `reconcile_skills` is a pure-ish dict transform (plus one optional LLM call) — unit-testable, never mutates input.
- **Errors:** every new step degrades safely — extraction failure → empty targets (generation still runs, prompt just lacks the mirroring hints); reconciler failure → deterministic-only; Structured Outputs unsupported → JSON-mode fallback. A generation never 500s on a reconciliation/extraction hiccup.
- **Testing:**
  - **pytest units** (mock LLM): `cv_schema` validity, `reconcile` prune/recall/guard, ontology expansion (`same_family`/`is_transferable`/`find_terms_in_text` for new families), prompt assembly (no contradictions, XML well-formed).
  - **Eval gate (real API):** the harness on the 32 `batch13` clusters — the *real* acceptance gate per memory `validate-scoring-against-real-data`. Mock-green is necessary, not sufficient.

## 5. Decisions resolved
- Scope = everything (P0–P2), **decomposed** into SP1–SP5; this spec is SP1 only.
- Reconciliation engine = **hybrid** (deterministic + LLM), not LLM-only and not deterministic-only.
- Pruning scope = **skills only** (bullets stay with in-model twist + existing packer).
- Architecture optimized for "airtight, future-proof, highest reliability" over cost/speed (user mandate).

## 6. Open items for the plan (not blockers)
- `CORE_IDENTITY` allowlist exact membership + fuzzy-match threshold for spelling variants (PostgreSQL/Postgres, CI/CD/continuous integration) — finalize in the plan.
- Confirm `gpt-5.1` Structured Outputs support on the pinned snapshot (plan task 0-pre).
- Whether the LLM reconciler runs on every aggressive run or only when deterministic recall leaves uncovered must-haves (perf vs coverage) — default: only when uncovered must-haves remain.

## 7. Artifacts / references
- Audit: `audit_work/audit_diagnosis.json`, `audit_work/audit_full.json`, `audit_work/audit_lenses.json`.
- Research: `audit_work/research_report.json` (Tier-1/2 cited).
- Code touched: `server/server.py` (`/generate`, `build_generation_system`), `server/coverage.py`, `server/ontology.py`, new `server/cv_schema.py`, new `server/reconcile.py`, new `tools/eval_generation.py`. Restart server after MasterCV/Guidelines edits.
