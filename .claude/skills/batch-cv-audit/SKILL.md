---
name: batch-cv-audit
description: >
  Audit, research, and conservatively edit a whole batch of already-generated CVs against
  the real job postings they were tailored for, then ship `_v2.pdf` versions + a change
  report. USE THIS whenever the user says anything like "do the batch auditing on batchN",
  "audit batch15", "go over the CVs in batchN and check they match the postings", "tighten
  / improve / fix the CVs in a batch", "re-check the generated CVs against the job
  descriptions", or "run the audit pass" — even if they don't name the exact steps. This is
  the one-command entry point for the batch CV audit pipeline in THIS repo (Generations/<batch>
  + scan_dump.json + server/). Do NOT hand-roll the steps; run the tools in tools/batch_audit.
---

# Batch CV Audit

Run the full **triage → audit → jury → regen → edit → recompile → verify → report** pipeline
over every CV in one batch (e.g. `batch15`). The user just names the batch; you run the
sequence below and report what changed.

## What this does (and why)

Each batch under `Generations/<batch>/` is a set of already-generated, already-decent CVs
(typically twist=3, keyword=2, 1 page). This skill takes a **conservative fine-tuning pass**:
for each CV it reads the *real* job posting(s) and the candidate's MasterCV, finds the
highest-leverage gaps, and proposes only **interview-defensible** edits — then a strict
adversarial jury kills any over-claim. Edits are applied **deterministically** so nothing
changes except exactly what's approved; originals are never overwritten (changes land as
`<name>_CV_v2.pdf`). The point is honest ATS/recruiter-fit gains the user can defend in an
interview, not a rewrite.

**Conservative is the default posture.** Most CVs get 0–3 small edits; some get none. Prefer
rewriting an existing bullet (fold in a keyword, no length growth) over adding one. Never
invent employers/dates/degrees/certs/metrics/scope or list a zero-basis tool.

### What changed (v2)

The audit went from a conservative 2-agents-per-CV pass (audit → adversarial skeptic) to a
**multi-stage, multi-subagent pipeline**. Two key upgrades:

1. **Relevance-aligned grouping** — Stage 1 (Triage) inspects each CV against every job in its
   group. If even one skill surfaced in the CV is irrelevant to a particular job, that job is
   split out as a `regen_request`; Step 4b then calls the real generation core (`gpt-5.1`) to
   build a fresh dedicated CV for that job. This fixes the root cause of poor fits, not just the
   symptoms.
2. **Two-sided jury** — Stage 3 replaces the old "default-reject skeptic" with a jury that
   **default-REJECTs fabricated additions** (same guard as before) but also **default-APPROVEs**
   off-domain removals and altitude re-pitches. The old pass only blocked false additions; it
   never removed irrelevant content or re-framed bullets for a different job family. Now it does.

## Data source — read this first

`scan_dump.json` (repo root) is the source of truth: a fresh export holds, per group, the
**real `cv_data`** (the exact CV JSON the PDF was rendered from) plus the full JDs, settings,
and match scores. **It is a MANUAL export of the extension's `chrome.storage.local` and goes
stale** — a batch generated after the last export won't be in it. So always run the freshness
gate first. If stale, ask the user to refresh it: *side panel → expand "Activity log" → click
"Export data (scan_dump.json)" → replace the repo-root `scan_dump.json` with the download.*
(See memory `scan-dump-export`.)

## The pipeline

Run from the repo root. Replace `<batch>` with the batch folder name (e.g. `batch15`).

### Step 0 — freshness gate
```bash
python -m tools.batch_audit.precheck <batch>
```
Exit 0 = `scan_dump.json` covers this batch → proceed. Exit 1 = STALE → STOP and ask the user
to re-export (instructions above), then re-run Step 0. Do not continue on a stale dump — you'd
be auditing the wrong (or missing) data.

### Step 1 — build audit bundles
```bash
python -m tools.batch_audit.build_bundles <batch>
```
Writes `audit_work/<batch>/bundles/NN.json` (one self-contained bundle per CV: original
`cv_data` + full JDs + match_scores + settings) and `index.json`. Confirm the printed
`bundles=` count matches the batch's group count and `missing_pdf=none`.

### Step 2 — generate the audit workflow script
```bash
python -m tools.batch_audit.gen_workflow <batch>
```
Writes `audit_work/<batch>/_wf.js` (per-group index inlined; each subagent reads its bundle +
MasterCV from disk). The workflow is now a **four-stage multi-subagent pipeline**; all prompts
and JSON schemas live in `tools/batch_audit/gen_workflow.py` — tune them there if the posture
needs adjusting.

The four stages per CV:

- **Stage 1 — Triage** (per-group): checks fit + relevance-aligned coherence. If any skill
  surfaced in the CV is even slightly irrelevant to a particular job in the group, that job is
  split out and recorded as a `regen_request` (to be handled by Step 4b). Produces a triage
  route (`clean` / `edit_only` / `split_regenerate`) and a list of coherence violations per group.
- **Stage 2 — Audit (four parallel lens auditors)**: altitude/relevance, keyword-gap,
  truth/consistency, and ATS/recruiter-fit each propose conservative, interview-defensible edits
  against the real JD and MasterCV.
- **Stage 3 — Two-sided Jury**: reviews the proposed edits with asymmetric defaults —
  **default-REJECT fabricated additions** (same guard as before); **default-APPROVE** off-domain
  removals and altitude re-pitches. Unlike the old skeptic this stage also actively removes
  irrelevant content and re-frames bullets for the actual job family.
- **Stage 4 — Completeness critic**: a final pass that checks nothing important was missed
  (e.g. a glaring keyword gap left unfixed, a section the jury approved but the auditors
  overlooked).

### Step 3 — run the workflow (Workflow tool, not a script)
Invoke the **Workflow tool** with `scriptPath: "<repo>/audit_work/<batch>/_wf.js"`. The
pipeline runs in the background; wait for the completion notification, which names an `.output`
file.

Then extract the results:
```bash
python -m tools.batch_audit.save_findings <batch> "<path-to-the-.output-file>"
```
Writes `audit_work/<batch>/findings.json`. Sanity-check the printed `kept_edits` / `rejected`
counts look reasonable (lots of rejects is fine — that's the jury working). Also check
`regen_requests` — if triage split out any jobs those will appear here and be handled at Step 4b.

### Step 4 — apply edits deterministically
```bash
python -m tools.batch_audit.apply_edits <batch>
```
Applies only the jury-kept edits to each `cv_data` → `audit_work/<batch>/patched/NN.json`
(changed groups only) + `changelog.json`. **`edits_failed` should be 0.** If some fail, read
`changelog.json`, see "Handling apply failures" below, fix, and re-run this step (it rebuilds
`patched/` cleanly each time).

### Step 4b — regenerate split-out CVs (NEW)
```bash
python -m tools.batch_audit.regen <batch>
```
Executes the `regen_requests` that Triage (Stage 1) produced. For each split-out job it calls
the real generation core (`server.server.generate_cv_data` — same `gpt-5.1` path used by the
extension) to build a **fresh, dedicated CV** tailored specifically to that one job. This spends
one `gpt-5.1` call per split-out job.

Outputs:
- `audit_work/<batch>/regen/NN.json` — the fresh `cv_data` for each regenerated CV
- `audit_work/<batch>/regen/regen_index.json` — maps each regen entry to its source group + job

If `findings.json` contains no `regen_requests` this step is a no-op (exits 0 immediately).
Regenerated CVs will land as `Generations/<batch>/<job-title-slug>_REGEN.pdf` at Step 5;
originals and `_v2.pdf` files are untouched.

### Step 5 — recompile changed CVs
```bash
python -m tools.batch_audit.compile_cvs <batch>
```
Compiles **two sets** of CVs via the real `server.server.tex_to_pdf_fit`:

- **Patched CVs** (`audit_work/<batch>/patched/NN.json`) → `Generations/<batch>/<slug>_v2.pdf`
  (jury-approved edits applied; original settings preserved)
- **Regenerated CVs** (`audit_work/<batch>/regen/NN.json`) → `Generations/<batch>/<slug>_REGEN.pdf`
  (fresh CVs built for split-out jobs; completely new content)

Originals are untouched. Requires `.env` keys + MiKTeX (same as the server). All entries should
report `ok: True`. To recompile only specific groups: append their indices, e.g.
`... compile_cvs <batch> 11 23 46`.

### Step 6 — verify
```bash
python -m tools.batch_audit.verify <batch>
```
Runs two different verification passes:

- **Patched CVs (`_v2.pdf`):** page count matches original target, each applied edit survived
  the 1-page fit, and the **conservatism guard** — contact/education/certs and every
  employer/title/date are byte-identical to the original. **`immutable-field violations` must be
  0 and `flagged` should be 0.** A flag usually means a high-value edit got trimmed off page 1
  (consider whether that CV warrants `pages:"2"`) or an apply mis-fire — investigate before
  reporting done.
- **Regenerated CVs (`_REGEN.pdf`):** the conservatism byte-identity check does NOT apply (these
  are intentionally new). Instead verify runs a **honesty/relevance check**: confirms all claimed
  skills are grounded in MasterCV, and that the CV targets only the one specific job it was
  regenerated for (not generic). Flag count should still be 0; violations here indicate the
  generator invented content beyond MasterCV scope.

### Step 7 — report + bundle
```bash
python -m tools.batch_audit.make_readme <batch>
```
Writes `Generations/<batch>/README_v2.md` and `bundle_v2.zip` (all `_v2.pdf` + `_REGEN.pdf` +
the report). The report now includes:

- Per-CV assessment + every edit applied, with JD evidence + grounding, plus what the jury
  rejected
- **Each group's triage route** (`clean` / `edit_only` / `split_regenerate`) and any coherence violations Triage
  surfaced
- **"Split-out & Regenerated CVs" section** — lists each job that was split out, why Triage
  flagged it, and the resulting `_REGEN.pdf` filename

Then summarize for the user: X changed / Y as-is / Z regenerated, the edit-type breakdown, a
couple of concrete example edits, notable jury rejections, any splits + what they were for, and
the verify result.

## Handling apply failures (Step 4)

The audit agents are a little loose with how they express edits; `apply_edits` already handles
the common cases (it splits multi-item `skill_add` strings respecting parentheses, dedups on
base tool name so "Azure DevOps" ≠ "Azure", scopes `remove_noise` to its target category, and
treats a `remove_noise` with non-empty `new_text` as a category *trim* = items to keep). If new
failure modes appear in `changelog.json` (look at each failed edit's `_why`), the fix lives in
`tools/batch_audit/apply_edits.py::apply_one` — add the case there and re-run Step 4, rather
than hand-editing JSON. Keep it subset-safe: never inject a claim the agent didn't approve.

## Notes
- Everything under `audit_work/<batch>/`, `Generations/`, and `scan_dump.json` is gitignored;
  `tools/batch_audit/*` is tracked.
- The whole run for a ~50-CV batch is ~7–10M tokens / a few minutes for the workflow + ~3–4 min
  of compiles (more if regen fires for many groups). That's expected — this is a four-stage,
  multi-subagent Workflow pass. Each split-out regen also spends one `gpt-5.1` call.
- If the user wants a *different* posture (e.g. more aggressive twist, or a 2-page allowance),
  say so up front and adjust the prompts in `gen_workflow.py` / the `pages` handling — but the
  honesty floor in the prompts is non-negotiable.
