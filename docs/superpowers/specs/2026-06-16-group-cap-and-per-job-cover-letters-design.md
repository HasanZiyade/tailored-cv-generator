# Group size cap + per-job cover letters — design

**Date:** 2026-06-16
**Status:** Approved (design); plan pending
**Surface:** Chrome side panel (`extension/`) + server (`server/server.py`)

## Problem

Two gaps surfaced from real use:

1. **Groups can grow unbounded.** Inside a batch, `POST /group` (gpt-5-nano) clusters jobs
   into groups, and each group becomes **one tailored CV**. Nothing caps a group's size, so the
   model can pack 10+ similar jobs into a single group, diluting that CV across too many JDs.
2. **You get stuck after the first cover letter in a group.** A group's cover letter is written
   once, from **all** the group's JDs concatenated (`jobs_to_text(req.jobs)`), and stored as a
   single `cl_url`. Once it is set, the results UI swaps the `+ Create cover letter` button for a
   download link — there is no way to produce a **second, job-specific** letter for another job in
   the same group.

## Goals

- Cap each generated group at **7 jobs by default**, with a **per-batch, pre-generation control**
  to adjust the number (range 1–10). Oversized clusters **auto-split** into multiple ≤max groups,
  each producing its own tailored CV. **No jobs dropped.**
- Keep the existing **whole-group** cover letter exactly as-is, and additionally let the user pick
  **a specific job** in a group and generate a letter tailored to that one job — repeatable for
  every job in the group, independently, without getting stuck.

## Non-goals

- No change to the clustering model or its prompt logic beyond a soft size hint + deterministic
  post-split. The split is the guarantee; the prompt hint is advisory only.
- No fix for the model *omitting* a job from all groups (pre-existing behavior; out of scope).
- No cover-letter prompt rewrite — `/cover-letter` already tailors to whatever `jobs` array it is
  given, so a single-job payload needs no server-prompt change.
- No global (cross-batch) max setting — the cap is per-batch, matching the existing per-batch
  options model.
- Server stays stateless: per-job letters travel in the client `results`, like today's `cl_url`.

---

## Part A — Group size cap (default 7, adjustable per batch)

### New setting

`max_group_size` joins the per-batch settings model:

- `DEFAULT_SETTINGS` (`sidepanel.js:146`) gains `max_group_size: 7`.
- `renderBatchOptions` (`sidepanel.js:157`) renders a **number input** beside the existing
  toggles, e.g. in a small labelled row:

  ```
  <label class="opt-num">Max jobs per group:
    <input type="number" data-f="max_group_size" data-batch="${esic}"
           min="1" max="10" value="${s.max_group_size}">
  </label>
  ```

- `readBatchSettings` (`sidepanel.js:188`) reads + clamps it:

  ```
  max_group_size: Math.max(1, Math.min(10, +(f("max_group_size")?.value ?? 7))),
  ```

`effectiveSettings` already spreads `DEFAULT_SETTINGS`, so existing batches without the field
inherit `7` transparently.

### Client → server

In `runGenerationAll` (`background.js`), the multi-job path that calls `/group` (`background.js:343`)
passes the cap:

```
const g = await post("/group", { jobs: bp.jobs, max_group_size: bp.settings?.max_group_size ?? 7 });
```

The other two grouping paths need no change: `individual_cvs` (`background.js:335`) and the ≤1-job
path both yield groups of exactly one job, already under any cap.

### Server enforcement (deterministic split)

The model is not trusted to obey a count. `GroupRequest` (`server.py:227`) gains the field; `/group`
(`server.py:502`) clamps it and post-processes the model's output:

```
class GroupRequest(BaseModel):
    jobs: List[Job]
    max_group_size: int = 7

def _split_oversized(groups: list[dict], max_size: int) -> list[dict]:
    """Split any group with more than max_size job_indices into sequential
    chunks named 'Name (1)', 'Name (2)', …. Groups already within the cap pass
    through unchanged (and keep their original name). Order is preserved."""
    out = []
    for g in groups:
        idxs = g.get("job_indices", []) or []
        name = g.get("name", "Group")
        if len(idxs) <= max_size:
            out.append({"name": name, "job_indices": idxs})
            continue
        chunks = [idxs[i:i + max_size] for i in range(0, len(idxs), max_size)]
        for n, chunk in enumerate(chunks, 1):
            out.append({"name": f"{name} ({n})", "job_indices": chunk})
    return out
```

In `group_jobs`:
- `max_size = max(1, min(10, req.max_group_size))`.
- Add a **soft hint** to the prompt: e.g. `"Keep each group to at most {max_size} jobs; if a role
  type has more, that's fine — they will be split."` (advisory; the split is authoritative.)
- Parse the model JSON as today, then `return {"groups": _split_oversized(parsed.get("groups", []), max_size)}`.

*Result:* every group handed to `/generate` (`background.js:350`) has ≤ max jobs.

---

## Part B — Per-job cover letters (whole-group letter unchanged)

### Result shape

Each result object gains **`job_cl_urls`** — an array aligned by index to `r.jobs`
(slot `i` = the letter URL for `r.jobs[i]`, or absent/null if not yet made). The existing
group-level `cl_url` is untouched. `runGenerationAll` (`background.js:354`) may initialise it
(`job_cl_urls: []`); the client treats a missing array as "none yet" via `(r.job_cl_urls || [])[i]`.

### Reuses `/cover-letter` — no endpoint change

`createCoverLetterForJob(cvUrl, jobIdx, btn)` (new, in `sidepanel.js`, modelled on
`createCoverLetter` at `sidepanel.js:892`):

1. Look up the result by `cv_url`; guard missing `cv_data` (same "Re-generate this batch…" message).
2. `POST /cover-letter` with `{ cv_data: r.cv_data, jobs: [r.jobs[jobIdx]], settings: r.settings || {} }`.
   Because the server does `jobs_to_text(req.jobs)` over the supplied list, a single-job array
   yields a letter tailored to exactly that job — **no server change**.
3. On success, write `target.job_cl_urls[jobIdx] = cl_url` (creating the array if absent) and
   persist `results`; `storage.onChanged` re-renders. On failure, restore the button + inline error.

The whole-group `createCoverLetter` (`sidepanel.js:892`) and the `cover_letter` toggle path are
unchanged.

### Results UI

In `renderResults` (`sidepanel.js:839`):
- Keep the existing group-level `.result-dl` row (CV + whole-group cover-letter / `+ Create`).
- Below it, render a **per-job list**: one row per job in `r.jobs`, showing the job title (+ source),
  and:
  - if `(r.job_cl_urls||[])[i]` is set → a `Cover letter ↓` download link **plus** a small
    `regenerate` link (`.btn-regen-cl-job`);
  - else → a `+ Cover letter` button (`.btn-make-cl-job`).
  - Each control carries `data-cv="${cv_url}"` and `data-job="${i}"`.

Wire both classes into the existing delegated click handler (`sidepanel.js:348`, next to the
`.btn-make-cl` branch) → `createCoverLetterForJob(cv, +job, btn)`.

*Why this kills "stuck":* each job owns its own slot and button, so making job 2's letter never
clears job 1's, and any job's letter can be regenerated in place.

---

## Part C — ZIP bundle + README (so per-job letters aren't download-only)

- `BundleResult` (`server.py:242`) gains `job_cl_urls: Optional[List[Optional[str]]] = None`.
- `/bundle` (`server.py:954`): for each result, in addition to the whole-group letter, iterate
  `job_cl_urls`; for each non-null URL at index `i`, write the PDF into the ZIP as
  `{GroupSafe}_{JobTitleSafe}_CoverLetter.pdf` (reuse the existing `safe` sanitiser on both the
  group name and `jobs[i]["title"]`). On filename collision (duplicate titles in a group), append
  `_2`, `_3`, …. List each in the README.
- The client `downloadZip` (`sidepanel.js:864`) already posts the full `results`; since stored
  results now include `job_cl_urls`, no client change is needed beyond the model accepting the field.

---

## Data flow

```
Cap:   batch Options [Max jobs per group] → readBatchSettings.max_group_size
       → background POST /group {jobs, max_group_size}
       → server _split_oversized → groups each ≤ max → /generate per group

Per-job CL:  results per-job row [+ Cover letter] → panel POST /cover-letter
             {cv_data, jobs:[oneJob], settings} → render_cover_letter → cl_<id>.pdf → {cl_url}
             → panel writes results[match cv_url].job_cl_urls[i] → storage.onChanged → renderResults

Bundle:  Download ZIP → POST /bundle {results incl. job_cl_urls}
         → server writes group CV + whole-group CL + each per-job CL → cv_bundle.zip
```

## Error handling

- `max_group_size` absent (old client/batch) → server default `7`; out-of-range → clamped to 1–10.
- Per-job cover letter on a pre-feature result (no `cv_data`) → inline message, button restored
  (same as whole-group path).
- `/cover-letter` non-2xx / network error → button restored to `+ Cover letter`, inline error.
- LaTeX/`pdflatex` failure → 500 surfaced to client (same path as `/generate`).
- Regenerating a job's letter overwrites its slot with a fresh `run_id`; the old PDF lingers on
  disk harmlessly (identical to today's whole-group regenerate).

## Testing

- **Server (pytest, no API — direct helper tests):**
  - `_split_oversized`: 10 jobs / max 7 → `[0..6]`, `[7..9]` named `"X (1)"`, `"X (2)"`; group of
    exactly 7 → unchanged single group with original name; custom max (e.g. 3) respected; a mix of
    over/under groups splits only the oversized ones; order preserved.
  - `GroupRequest` defaults `max_group_size` to 7 when omitted; `/group` clamps 0→1 and 99→10
    (assert on the value fed to `_split_oversized`).
  - `/bundle` writes one entry per non-null `job_cl_urls` slot with sanitised `{Group}_{Title}`
    names; duplicate titles get `_2` suffixes.
- **Client:** `node --check` clean on `sidepanel.js` / `background.js`. Chrome click-through
  (repo norm for DOM/chrome-API code):
  1. Set **Max jobs per group = 2** on a batch with ≥3 similar jobs → generate → groups split into
     ≤2, named `(1)`/`(2)`, every job present across the split groups.
  2. In a multi-job group result, click job 1's `+ Cover letter` → its download appears; click
     job 2's → job 2 download appears **and job 1's link is still there** (the core assertion).
  3. `regenerate` on job 1 → slot updates, still works.
  4. Whole-group cover letter (toggle on, and `+ Create cover letter`) still behaves as before.
  5. Download ZIP → contains the group CV, the whole-group letter (if any), and each per-job
     letter under a distinct `{Group}_{Title}_CoverLetter.pdf` name.
- **Real-API smoke** (per "validate scoring/generation against real data"): a single-job
  `/cover-letter` call against the live API returns a letter clearly tailored to that one JD —
  run manually, kept out of the unit suite.

## Files touched

- `extension/sidepanel.js` — `DEFAULT_SETTINGS.max_group_size`; `Max jobs per group` number input
  in `renderBatchOptions`; clamp-read in `readBatchSettings`; per-job rows in `renderResults`;
  click-handler branches; new `createCoverLetterForJob`.
- `extension/background.js` — pass `max_group_size` to `/group`; init `job_cl_urls` per result.
- `server/server.py` — `GroupRequest.max_group_size`; `_split_oversized` + clamp + soft prompt hint
  in `/group`; `BundleResult.job_cl_urls`; per-job letters + README in `/bundle`.
- `server/tests/` — `_split_oversized` + clamp/default tests; `/bundle` per-job naming tests
  (alongside existing server tests).
