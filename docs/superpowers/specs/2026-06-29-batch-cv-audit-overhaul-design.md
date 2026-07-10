# Batch CV Audit — Overhaul (Relevance-Aligned Grouping + Multi-Agent Audit)

**Date:** 2026-06-29
**Status:** Approved (design); pending implementation plan
**Owner skill:** `batch-cv-audit` (`.claude/skills/batch-cv-audit/`) + `tools/batch_audit/`

## Problem

The `batch-cv-audit` pipeline is meant to be a thorough second pass that runs over a whole
batch of generated CVs and fixes anything that doesn't fit the postings they were tailored
for. In practice it is a minimal **2-agents-per-CV** pipeline (one auditor + one skeptic),
biased entirely toward *"don't add fabrications."* It cannot do the one thing the user most
needs.

### Evidence (batch14, from `audit_work/batch14/changelog.json`)

- 94 edits applied across 45 of 49 CVs — but **0 of 94 removed an off-domain narrative
  bullet.** All 25 "removals" were skills-chip de-duplication.
- The deep-tech jargon the user is sick of (`19-table BCNF`, `Drizzle`, `Supabase`,
  `row-level security`) was quoted **21 times in the auditor's justifications as *grounding***
  (proof the candidate is legit) and left verbatim in the shipped CVs.
- The "Acme Elevator Project Coordinator" posting is bundled inside an **Electrical &
  Electronics Engineer** CV (group 17, 7 jobs); its v2 still reads *"Built a full-stack
  TypeScript application on Next.js and Supabase PostgreSQL, using Drizzle ORM…"*. The
  Construction Coordinator CV (group 10) still says *"…applying BCNF principles…"*. Neither
  Acme Docs bullet was touched.
- All 22 skeptic rejections were anti-fabrication (truth-floor). The skeptic has **no
  criterion** for rejecting *retained* off-domain content.
- The audit **cannot question the grouping**: the cluster→CV assignment is a frozen input.
  A fundamentally tech CV aimed at a coordinator/construction role just gets keyword-polished
  against those JDs.

### Root cause (the user's framing)

The generator over-generalizes at the **grouping** step: it buckets jobs that are only
*roughly* similar (sometimes into outright "miscellaneous" buckets). Because a bucket shares
one CV, a skill that only job A requires gets surfaced on the shared CV and reaches job B's
recruiter even though B has no use for it.

## The rule (the heart of this overhaul)

> **Relevance-aligned grouping.** Jobs share one CV only if every skill/keyword that *must*
> appear on that CV (because some posting in the group requires or strongly rewards it) is
> genuinely relevant to **all** the jobs in the group. If a required skill is **even slightly
> irrelevant** to any co-grouped job, those jobs should never have shared a CV → **split them**,
> and regenerate a dedicated CV for the peeled-off job.

The bar is deliberately strict: *slight* irrelevance of a surfaced skill to a co-grouped job
is enough to split. (It is **not** "split only on zero benefit.") Rationale: a shared CV
surfaces the union of the group's skills, and anything surfaced reaches every job's recruiter;
so a skill irrelevant to job B must never have been allowed onto B's CV in the first place.

**Priority:** the audit skill is the primary enforcer of this rule — it is the thorough
second pass the user trusts. Encoding the rule in the generator's `/group` prompt is a
secondary, best-effort bonus; the generator is expected to keep slipping and that is
acceptable.

## Two problems → two fixes

| Situation | Fix |
|---|---|
| **Wrong bucket** — a job carries a skill even slightly irrelevant to it, because it was grouped with a job that needed it | **Split** the job out + **regenerate** a dedicated CV for it |
| **Right bucket, wrong altitude** — content genuinely belongs to the role family but is pitched too deep (e.g. DB internals on a CV where the work is relevant but the jargon is not) | **Re-pitch** the bullet with a conservative edit |
| Ordinary keyword-gap / truth / ATS-fit gaps | Edit (fold-in / rewrite / skill-add), as today |

## Architecture — the pipeline

Runs as a single multi-agent **Workflow** (the deliverable orchestrates subagents; this is
the intended ultracode/maximum-effort shape). Reuses the existing deterministic backend
(`precheck`, `build_bundles`, `apply_edits`, `compile_cvs`, `verify`, `make_readme`); the
agent orchestration in `gen_workflow.py` is rewritten.

```
Step 0  precheck (freshness gate)                       [reuse]
Step 1  build_bundles (enriched: surfaced skills,       [reuse, extend]
        per-job postings, settings, match_scores)
Step 2  gen_workflow → _wf.js                           [rewrite]
Step 3  Workflow run (the stages below)                 [new orchestration]
Step 4  apply_edits (deterministic)                     [reuse, extend]
Step 5  compile_cvs (changed + regenerated)             [reuse, extend]
Step 6  verify (guard edited; honesty-check regenerated)[reuse, extend]
Step 7  make_readme (+ triage/splits/regens)            [reuse, extend]
```

### Stage 1 — Fit & coherence triage (one agent per group)

Reads the group's CV, **all** its postings, and the skills the CV surfaces. Produces:

- per-job fit verdict (`good` / `weak` / `wrong_base`);
- the relevance-alignment check: for each (surfaced skill, job) pair, is the skill relevant
  to that job? Any "slightly irrelevant or worse" hit is a **violation** with a citation;
- a **split proposal** if incoherent — a partition of the group's jobs into coherent
  sub-groups (typically: peel the misaligned job(s) into their own single-job group(s), keep
  the coherent remainder together);
- a **route**: `clean` (no work) / `edit_only` / `split_regenerate`.

### Stage 2 — Multi-lens edit audit (parallel, per CV needing edits)

Four specialist lenses run in parallel, each returning structured edits:

1. **Altitude / relevance** — first-class: find off-domain or over-deep content and re-pitch
   it to the role's altitude (the bullet-scrubbing the old tool never did).
2. **Keyword-gap** — fold missing JD must-haves / nice-to-haves into existing bullets
   (today's primary behavior).
3. **Truth / consistency** — catch over-claims and unsupported tools/scope already baked into
   the CV (removal candidates, not just additions).
4. **ATS / recruiter-fit** — summary framing, ordering, structure.

Findings are merged and de-duplicated before the jury.

### Stage 3 — Two-sided jury (per finding)

- **Juror A (anti-fabrication):** default-reject *additions* (skill_add / bullet_add /
  claim-adding rewrites). Today's skeptic posture.
- **Juror B (anti-noise):** default-approve *removals* and *altitude re-pitches* (they cannot
  manufacture an over-claim); reject only if the edit deletes genuinely on-domain,
  match-relevant content, smuggles in a new claim, or removes an employer/title/date/the
  experience itself.
- **Split-validator:** approves a Stage-1 split only if it cites a concrete "skill X is
  (slightly-or-more) irrelevant to job Y" violation under the rule; rejects splits driven by
  mere title differences.

### Stage 4 — Regeneration (per approved split-out job)

For each peeled-off job (or coherent sub-group), call the **server generation core** for just
that job, with the group's **original settings** (pages, section toggles, keyword/twist
levels). Output a fresh `cv_data`. A light **altitude + truth** sanity check runs on the
result. A regenerated single-job CV is **not** re-split (one job cannot be incoherent).

**Remainder handling.** When a group splits, regenerate a dedicated CV for each *peeled-out*
sub-group. The **coherent remainder** — the dominant cluster the original CV already centers
on — keeps its original CV and goes through the normal edit path (Stages 2–3), including
removal of any skill that *only* a peeled-out job required (now orphaned). If the split is
balanced with no dominant remainder (e.g. 2 software + 2 construction), regenerate *every*
resulting sub-group instead of keeping any original. Heuristic for "dominant remainder": the
sub-group the original CV's existing bullets/skills already serve best.

Integration: factor a pure `generate_cv_data(jobs: list[dict], s: Settings) -> dict` out of
the `/generate` endpoint body (the `CV_MODEL` call + `reconcile_skills` + `proofread_cv`), so
the endpoint and the audit's regen module share identical generation behavior. The endpoint
keeps doing PDF render + cover letter; the audit regen module produces `cv_data` only and
hands it to `compile_cvs`.

### Stage 5 — Completeness critic (per CV, loop-until-dry)

After Stage 3, an agent asks "what did we miss?" against the JD(s). If it surfaces a new,
defensible finding, that finding goes back through the jury; loop until a round is empty
(cap at a small N to bound cost). Prevents the tail of missed issues.

## Safety, outputs, determinism

- **Originals never overwritten.** Edited CVs → `<slug>_v2.pdf`. Regenerated split-out CVs →
  a new, clearly-labelled slug per job (e.g. `<job-title>_REGEN.pdf`).
- **Verify** keeps the existing **byte-identical conservatism guard** (contact / education /
  certs / every employer / title / date unchanged) for *edited* CVs. *Regenerated* CVs are
  intentionally new, so they are exempt from that guard but must pass their own honesty +
  relevance check (no fabricated employer/date/tool; surfaced skills all relevant to the one
  job).
- **Report** (`README_v2.md`) shows, per group: the triage decision; every split + the
  irrelevance citation that justified it + the regenerated CV produced; every applied edit
  with JD evidence + master grounding; every jury rejection with reason.
- Auto-regeneration is on by default (the pass runs over everything); safety comes from
  new-files-only + the report, not from a confirmation prompt.

## Reuse vs build

- **Reuse (deterministic backend):** `precheck`, `build_bundles` (enrich with surfaced-skills
  + per-job posting data), `apply_edits` (applies edits to *existing* CVs only — splits/regens
  are a separate artifact, not an edit; extend only if new edit *types* appear), `compile_cvs`
  (extend to also compile regenerated `cv_data`), `verify` (extend with the regenerated-CV
  honesty/relevance check), `make_readme` (extend with triage/splits/regens).
- **Rewrite:** `gen_workflow.py` — the full agent orchestration, prompts, and JSON schemas.
  The earlier altitude-prompt edits to `RULES` / `AUDIT_HEAD` / `VERIFY_HEAD` are folded into
  the new multi-stage prompts.
- **New:** a regeneration module (`tools/batch_audit/regen.py`) that drives
  `generate_cv_data` for split-out jobs; a small `server.server.generate_cv_data` refactor.
- **Update:** `SKILL.md` to document Stages 1–5 and the regeneration output.

## Generator prevention (secondary)

Add the relevance-aligned grouping rule to the `/group` prompt in `server.py` (~line 572),
alongside the existing anti-catch-all rule: a group is valid only if every skill a posting
forces onto the shared CV is relevant to all jobs in the group; otherwise split. Best-effort;
the audit remains the enforcer.

## Agent output schemas (sketch)

- **Triage** `{ index, slug, group_name, surfaced_skills[], per_job[]{title, company,
  fit:"good"|"weak"|"wrong_base", reasons}, coherence{coherent:bool,
  violations[]{skill, irrelevant_to:{title,company}, severity, explanation},
  partition[][job_index]}, route:"clean"|"edit_only"|"split_regenerate" }`
- **Lens edits** — reuse `EDIT_ITEM` (types: skill_add, bullet_add, bullet_rewrite,
  summary_edit, remove_noise) + a `lens` tag.
- **Jury verdict** per finding `{ approve:bool, reason, tightened_new_text? }`.
- **Regen result** `{ job:{title,company}, cv_data, sanity{honest:bool, all_skills_relevant:bool, notes} }`.
- **Completeness** `{ missed: EDIT_ITEM[] }`.

## Testing / verification

- Unit: `apply_edits` handles every edit type + split/regen records (subset-safe — never
  inject an unapproved claim); `generate_cv_data` returns identical output to the endpoint
  path for the same input (refactor parity).
- Integration smoke: a 3–5 CV slice (including a known wrong-base CV) end-to-end →
  confirm the wrong-base CV is split + regenerated and the regenerated CV carries no
  irrelevant skill; confirm an over-deep-but-relevant bullet is re-pitched, not deleted;
  confirm immutable fields byte-identical on edited CVs.
- The user runs the full pipeline on **batch15** (not batch14).

## Resolved decisions

- **Q1 = A:** the pipeline gains regeneration power (split-out jobs are rebuilt via the real
  generation core), not edit-only.
- **Run target:** nothing runs on batch14; the user applies the overhauled skill to batch15.
- Auto-regenerate split-out jobs by default; everything lands as new files.
- A regenerated single-job CV is not re-split; it gets a light altitude/truth check only.
- Repetition of a good bullet across many CVs is explicitly **fine** — the target is
  irrelevant *placement*, never repetition.

## Out of scope

- Deterministic free-text bullet pruning in `reconcile.py` (stays skills-only; bullet
  relevance is handled by the agent stages + Guidelines altitude rule).
- Rebuilding the `/group` clusterer itself (only a prompt nudge is in scope).
- Running on batch14.
