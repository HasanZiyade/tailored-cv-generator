# Sub-project A — Generation Engine & CV Quality (Design Spec)

**Date:** 2026-06-02
**Status:** Draft for user review
**Scope:** Server-side generation only (`server/server.py`, `Guidelines.md`, `server/cv_template.tex`, `server/cl_template.tex`). The side-panel workspace UI, batching, filtering, human-in-the-loop grouping, preview/edit, and the slider *controls* are **Sub-project B** and out of scope here. Sub-project A makes the server accept the new settings fields, implement the behavior, and ship sensible defaults so it is independently testable.

---

## 1. Context & problem

`tailored-cv-generator` generates tailored CVs for Jane (recent M.Eng grad, Anytown ON) applying broadly. Diagnosed job-search bottleneck: **"mostly silence."** Risk appetite: **max keywords / ATS**, with an explicit, *separate* desire to "twist" experiences toward each role.

Two evidence workflows (source-gated to primary/academic/government/standards sources, with adversarial review) established what actually moves outcomes vs. folklore. **This spec is grounded in that evidence, not vendor blogs.** See §7.

### The honest frame
The dominant drivers of silence — application volume, referral/sourcing channel, eligibility/work-authorization knockouts, ghost postings — are **outside** what a CV tool can change. What the tool *can* do, in descending order of evidence strength:
1. Ship **error-free, clear prose** (the only large, clean causal levers).
2. Surface **verifiable** human capital and keep claims defensible.
3. Provide an **internal JD-coverage metric** for triage (NOT a hire-probability).

Keyword coverage and "twisting" are bounded levers with no proven applicant-side callback effect; they are offered because the user wants them, with the risks made explicit and the defaults set safe.

---

## 2. Goals / non-goals

**Goals**
- Replace self-sabotaging generation rules with evidence-grounded ones, preserving the user's anti-AI-voice intent.
- Make the CV pack **one dense, relevant page** (1-page default; optional override).
- Implement **two independent, objective sliders**: keyword aggressiveness + experience twisting.
- Replace the subjective `/match` score with a **structured, explainable JD-coverage score** and fix the "score never appears" bug as a side effect.
- Improve the cover letter by feeding it the full tailored CV under guardrails.

**Non-goals (this spec)**
- Any UI work, batching, grouping, preview/edit, history (→ Sub-project B).
- Promising callback/interview lift from keyword or twist features (evidence does not support it).

---

## 3. Design decisions

### A1 — Human-tone bullets (replaces the blunt punctuation ban)
- **Remove** `Guidelines.md` rule 7 (line 22): "10–12 words. Hard limit… No sub-clauses, no em-dashes, no parenthetical lists." It has no evidence base and its uniformity is itself an AI tell.
- **Replace with** a human-tone ruleset:
  - Plain verbs (built, wrote, set up, ran, tested, automated, measured); ban booster verbs/adjectives (spearheaded, leveraged, utilized, orchestrated, robust, dynamic, results-driven, proven track record, etc.).
  - **Vary** bullet structure and length; do not force identical "verb + object + by N" shape.
  - **≤ 1 subordinate clause per bullet**; allow em-dashes/clauses where they read naturally (the tell is over-use/uniformity, not the character).
  - Numbers **only where real and interview-defensible** (see A3).
  - Concrete nouns over abstract competence labels ("wrote SQL against the sales warehouse", not "utilized data-analysis competencies").
  - Mild register is fine ("helped", "worked with") when accurate.
- **Length is a design choice, not a research finding:** concise but not rigidly capped; the 1-page packer (A1-packer) governs how much survives.
- **AI-tell enforcement:** primarily a prompt instruction. Optional server-side post-filter MUST be word-boundary + case-aware, carry a documented exception list (e.g., "robustness testing", a JD that itself uses a term), cap regeneration at **1–2 attempts**, then **flag rather than loop**. It does not strictly dominate the prompt-only approach.
- **Packer (replaces the 10–12 total-bullet cap + reworks `_llm_trim_cv`/`_llm_expand_cv`):** the model returns more candidate bullets than needed, ranked by JD relevance; the fit engine selects/expands to fill one page at high density (`MIN_PAGE_FILL` raised, ~0.93). Trim removes the **weakest/least-relevant bullets** (≥1 per role, preserve keyword-bearing lines), terminating on page-fit, not a numeric quota.

### A2 — Summary (corrected: short, capability-first)
- Keep it **short** (one sentence, ~20 words): degree + target field + 2 *real* JD-relevant tools/skills.
- **Ban**: "looking to break into / aspiring / seeking / eager / hoping" and character adjectives ("motivated", "detail-oriented", "proven track record").
- *Correction:* the earlier 35–45-word proposal was not evidence-based; unverifiable trait claims are discounted (Kessler 2019; Cole et al. 2009).

### A3 — Quantify only where real (corrected)
- **No per-bullet quota.** Numbers appear only where a real figure exists in the master CV and Jane could state it under questioning. Forcing a metric on every bullet is unsupported folklore and an AI tell.

### A4 — Two sliders (see §4 in full)
- Slider 1: keyword aggressiveness. Slider 2: experience twisting (objective leveled framework). Server accepts `keyword_level` and `twist_level`; defaults: keyword **Aggressive** (per the user's stated max-keyword stance), twist **cap = Level 2**, Level 3 available but **off by default** (user decision 2026-06-02).

### A5 — Skills section
- Keep **tools-only, JD-gated**, but a listed tool **must be supported by the master CV** OR be a permitted same-family transferable substitution (§4). Do not cut a real, role-relevant tool merely because one JD omitted it; **do** keep a role-family relevance filter (no CAD tools on a data CV). Mirror the JD's **exact spelling** (CI/CD not "continuous integration"; PostgreSQL not Postgres). Drop the acronym+expansion pairing idea (rule conflict). **Honest caveat:** self-listed skills are "cheap talk" (~0 screen effect, Kessler 2019) — this aids matching/readability, not callbacks.

### A6 — Outcome clauses
- Soften `Guidelines.md` rule 11: allow **factual, concrete** outcome/purpose clauses (what it produced/enabled/decided); still ban empty significance filler ("demonstrating more than entry-level…").

### A7 — ATS-safe, density-tuned single-column layout
- Rework `cv_template.tex` header (lines 34–48) from a two-column minipage to a **single full-width block**: name line + one pipe/bullet-separated contact line (Email | Phone | LinkedIn | GitHub | **Location** — Location is currently dropped). Keep everything in the document body (already true; no `fancyhdr`).
- Tune `LAYOUT_PRESETS` for maximal one-page fill.
- *Honest note:* the "uncontactable / 25% header miss" framing was overstated (email/phone are already body text). Value here is clean linear parse + surfacing Location, at near-zero cost.

### A8 — "JD coverage" score (replaces subjective `/match`; fixes the bug)
- **Naming:** label it **"JD coverage,"** never "fit" or "hire probability" (Sackett et al. 2022: resume cues are low-to-moderate validity).
- **Pipeline:** one `gpt-5-nano` extraction call (temperature 0, **pinned model version**, JSON schema) parses JD → `{must_haves[], nice_to_haves[], disqualifiers[]}` and CV → `evidence_terms[]`. All scoring **arithmetic is pure Python**. The LLM never emits the number.
- **Framing (corrected):** call it **"structured and explainable," NOT "objective/deterministic"** — the extraction step is the dominant variance/validity source. Mitigate by pinning the model, **caching extractions per JD**, and always surfacing `matched[]`/`missing[]` so the number is auditable.
- **Matching:** **ontology lookup is primary** (canonical names, synonyms, families, parent/child). Embedding cosine is a **low-confidence suggester requiring confirmation**, NOT an auto-match at a fixed global threshold (a fixed 0.78 falsely matches Java/JavaScript, C/C#, React/React-Native — reintroducing fabrication risk).
- **Components (weights TBD/tunable):** must-have coverage, nice-to-have coverage, title/role alignment, `evidence_strength`, disqualifier flags.
- **`evidence_strength` must be non-gameable:** computed in Python by comparing each CV term against the **master CV** via the ontology (verbatim / documented-synonym / family-substitution), NOT from a generator self-reported twist level.
- **Penalties vs caps are separate operations:** unmet hard disqualifiers apply a cap (e.g., one unmet must-have caps the score) — the specific numbers (49/30 caps, cosine threshold) are **untuned TBD parameters** to calibrate on real JD/CV pairs, not settled values.
- **Bug fix (free):** compute coverage **server-side, invoked from the background**, not via the popup's `triggerPreMatchIfNeeded` fan-out (which orphans on popup close and sticks `preMatchFetching=true`, permanently blocking retry). Deterministic ontology matching is near-instant; batch embedding calls if used.

### A9 — Cover letter
- Feed the **full tailored `cv_data`** (summary + experience bullets + skills) into the letter prompt, not just the 20-word summary. **Inject the embellishment/twist guardrails** (currently the letter prompt has none). **Drop** the "echo 5–6 JD keywords" instruction (stuffing). Tone/length/company controls → Sub-project B.

### A10 — New, evidence-backed additions
- **Spell/grammar pass before PDF** — the single strongest causal lever (Sterkens 2023). Never inject errors to "look human."
- Optional **"References available"** line (Abel 2020: reference letter +60% callbacks).
- **Gap-minimization** framing for a new grad (education/projects keep the timeline continuous) — Kroft 2013.
- **1-page default**; `settings.pages` accepts `1 | 2 | auto`; the engine always optimizes density.

---

## 4. The two-slider model (full)

### Slider 1 — Keyword aggressiveness (`keyword_level`: 0 Conservative / 1 Balanced / 2 Aggressive)
How hard the generator pursues JD↔CV term coverage. Conservative: only directly-supported keywords, no substitution. Balanced: directly-supported + Level-2 transferable substitutions + JD phrasing mirroring for genuine matches. **Aggressive (default, per the user's max-keyword stance):** maximize must-have coverage within what the master CV + transferable rule allow, then a post-generation pass re-covers still-missing must-haves that have a legitimate basis. **Never authorizes fabrication at any level.**

### Slider 2 — Experience twisting (`twist_level`, objective leveled framework)
**Dimensions (objective axes):** verifiability · interview-defensibility · reference-exposure · magnitude-of-deviation.

| Level | Meaning | Status |
|---|---|---|
| 0 | Verbatim / select true bullets | Floor; always allowed |
| 1 | Reword in the JD's vocabulary (same fact) | Supported (Kessler, van Inwegen/Wiles) |
| 2 | Reframe/emphasize the JD-relevant facet of *real* work | **Default cap**; defensible |
| 3 | Scope/seniority inflation ("helped migrate" → "led migration") | **Available, OFF by default**; reference-exposed, no proven benefit |
| 4 | Fabrication (unused tools, fake dates/titles/degrees, invented numbers, others' authorship) | **Forbidden at every setting** |

**Twist ceiling decision (2026-06-02): Level 3 is available but OFF by default.** The slider's default cap is Level 2; the user may raise it to Level 3 per batch (Sub-project B UI), with the reference/interview-exposure risk flagged in the UI.

**Hard-never list (inviolable, independent of any slider):** employer names/titles/dates exactly as master CV; degrees/institutions/GPA/grad dates/designations; certifications (real issuer/year only); named tools never touched; invented quantified outcomes; claiming others' authorship.

**Transferable-tool rule (the user's "claim the JD tool as known" ask, bounded):** a JD tool absent from the master CV may be claimed **only** as a same-family transferable substitution, **only up to Level 2**, phrased as transferable/familiar (not deep production): owns PostgreSQL/MySQL → "SQL"; owns Power BI → surface "Tableau"; owns scikit-learn → "machine learning" but **not** "expert in Snowflake." No same-family hook → the tool stays a `missing` keyword, not a fabrication. Encoded via the **same ontology** as the scoring engine (one ontology, three consumers: matching, substitution, skills dedup).

**Slider interaction:** independent, but the twist cap **gates** keyword pursuit — keyword aggressiveness may only reach for a term using twisting at/below the current cap. E.g., Aggressive keywords + Level-1 cap = surface only verbatim-supported terms (transferable substitution, a Level-2 move, is disabled). Both sliders are bounded above by the hard-never list.

**Prompt scaffolding (real build, not a rename):** `Settings.embellishment` (string, server.py:103, injected bare at :351) is replaced by `keyword_level` + `twist_level`, and the `/generate` system prompt gains: the level ladder, the interview-defensibility test, and the inviolable hard-never block. Add a **cap-adherence check** (LLM honoring per-bullet caps is unverified and must be tested, not assumed).

**Backward-compatibility:** the server keeps accepting a legacy `embellishment` string (mapping `low`→twist cap 1 / keyword Conservative, `medium`→twist cap 2 / keyword Balanced, `high`→twist cap 2 / keyword Aggressive) until the Sub-project B UI ships the new sliders, so Sub-project A is shippable without breaking the current popup. The legacy field never unlocks Level 3 (that requires the explicit new control).

---

## 5. Affected files (implementation map)
- `Guidelines.md` — rules 6/7 (bullet cap/length), 8/summary line 23, 10 (drop ATS-gatekeeper justification), 11–12, 29–39 (skills), add quantify-where-real, human-tone ruleset, twist-level ladder, hard-never.
- `server/server.py` — `Settings` model (103): replace `embellishment` with `keyword_level`, `twist_level`, add `pages`, `references_line`; `/generate` system prompt (339–383) scaffolding + cap check + spell/grammar pass; `_fit_search`/`_llm_trim_cv`/`_llm_expand_cv` (180–285) → relevance-aware packer; `/match` (309–325) → new `/score`/coverage pipeline + ontology constant loaded at startup; cover-letter call (424–443) inputs+guardrails; `/group` (290–306) to also see descriptions.
- `server/cv_template.tex` — single-column header (34–48); preset tuning.
- `server/cl_template.tex` — minor (company addressing comes in B).
- New: ontology JSON/dict constant; coverage scorer module.

## 6. Testing / verification
- Generate against ≥3 sample JDs (data, embedded, generic SWE); confirm: one full page (~≥0.92 fill), no banned tokens, ≤1 subordinate clause/bullet, no fabricated tools, dates/titles verbatim.
- Coverage score: sanity spread (a Terraform/Go infra JD scores low; a Python/SQL/Power BI JD high); `matched`/`missing` populated; same JD+CV → same score (caching).
- Twist caps: at cap=Level 2, no "led/owned/sole" inflations appear unless present in master CV; at cap=Level 3 (opt-in), inflation appears and is flagged.
- Spell/grammar pass: inject a typo fixture → corrected before PDF.
- Bug regression: trigger scan, close panel mid-score, reopen → score still resolves (server-side/background).

## 7. Evidence basis (primary sources only)
- Kessler, Low & Sullivan, *AER* 2019 — verifiable human capital dominates; self-listed skills ≈ 0 ("cheap talk").
- van Inwegen/Wiles, Munyikwa & Horton, *NBER* w30886, 2023 — writing-clarity assistance +8% hires (clarity, NOT keyword mirroring).
- Sterkens et al., *PLOS ONE* 2023 — spelling/grammar errors: 2→−7.3pp, 5→−18.5pp interview probability.
- Bertrand & Mullainathan, *AER* 2004; Kline, Rose & Walters, *QJE* 2022; Quillian et al., *PNAS* 2017 — name/demographic callback gaps (outside tool; quality return is racially unequal).
- Kroft, Lange & Notowidigdo, *QJE* 2013 — unemployment-duration callback decay.
- Abel, Burger & Piraino, *AEJ:Applied* 2020 — reference letter +60% callbacks.
- Pina et al. 2023 — eye-tracking: Experience/Education dwell most predicts advancing (the "6-second scan" / F-pattern heatmap are vendor folklore).
- Sackett, Zhang, Berry & Lievens, *JAP* 2022 — resume cues low-to-moderate validity → label score "coverage," not "fit."

## 8. Corrections to earlier claims in this project (honesty record)
1. "Quantify aggressively" — **unsupported folklore**; quantify only where real.
2. The blunt em-dash/sub-clause ban removal — the ban lacked evidence, but a blanket ban makes text *more* AI-like; replace with a clause-cap (user's anti-AI intent preserved).
3. "Keyword maxing beats the ATS / lifts callbacks" — **no applicant-side evidence**; "75% auto-reject" and "6-second scan" are debunked vendor marketing. Coverage is an internal metric only.
4. "Two-column header makes you uncontactable" — overstated.
5. 35–45-word summary — not evidence-based; keep it short.
6. The match score is not a "fit"/objective measure — it is structured JD coverage, extraction-dependent.

## 9. Open / TBD parameters
- Coverage component weights; disqualifier cap values (49/30 placeholders); embedding-cosine confirmation policy and per-family thresholds.
- Exact `MIN_PAGE_FILL` target and preset tuning.
- AI-tell exception list contents and regeneration attempt cap.
- Keyword aggressiveness default set to **Aggressive** per the user's stated max-keyword stance; confirm acceptable (Balanced is the safer alternative if interview-defensibility of substitutions is a concern).
