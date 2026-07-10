# Batch move-to-destination + on-demand cover letter — design

**Date:** 2026-06-13
**Status:** Approved (design); plan pending
**Surface:** Chrome side panel (`extension/`) + one server endpoint (`server/server.py`)

## Problem

Three gaps surfaced from real use:

1. **No way to move selected jobs into an *existing* batch.** The only move control is
   `Move selected → new batch`, which always carves out a brand-new batch.
2. **No way to move jobs back to the default "All jobs" batch.** Once jobs are in a
   user batch, the only way out is `remove` (which dumps the *whole* batch back), not a
   per-selection move.
3. **No way to add a cover letter after the fact.** If a batch generated with the cover
   letter toggle off, the results page offers no path to produce one for a given CV
   without re-running the whole batch (which would also regenerate a *different* CV).

All three are small, cohesive workspace/results UX fixes, so they share one spec.

## Goals

- Move any selection of jobs to **any** destination batch: a new batch, an existing
  batch, or back to "All jobs" — from one control.
- From the results page, generate a cover letter for **one** already-generated CV, written
  from **that exact CV** (plus the group's job info), without touching the CV PDF.

## Non-goals

- No drag-and-drop. No multi-destination splitting. No reordering of batches.
- No server-side run/state storage — the server stays stateless (the CV JSON travels to
  the client and back, matching the existing `/bundle` pattern).
- No change to grouping, scoring, or generation logic beyond exposing the CV JSON.

---

## Part A — Move selected jobs to any destination (client-only)

### UI

Replace the single `Move selected → new batch` button (`sidepanel.html` `.batch-actions`,
wired at `sidepanel.js:362`) with a native `<select id="move-dest">` dropdown plus its
label. Placeholder option is `Move selected to…`. Options, in order:

1. `+ New batch…`  (value `__new__`)
2. `All jobs`  (value = the default batch id, `all`)
3. one option per existing **non-default** batch, value = batch id, text = batch name

Choosing a destination:
- validates that ≥1 job is selected (else inline error via `genError`, same as today);
- `+ New batch…` → `prompt()` for a name (cancel = abort), then create + move;
- any batch id → move the selection there;
- always resets the `<select>` back to the placeholder afterward.

The `<select>` is **outside** `#workspace`, so it is repopulated by a small
`renderMoveDest(batches)` helper called from `renderWorkspace`. Guard: skip repopulating
while the select is the active element (mirrors the existing `activeElement` guard in
`renderWorkspace` so it never redraws out from under an open dropdown).

### Logic

Generalize `moveSelectionToNewBatch` into:

```
async function moveSelectionToBatch(destId) {
  if (!selection.size) return;
  const { batches = [] } = await chrome.storage.local.get("batches");
  for (const b of batches) b.jobIndices = b.jobIndices.filter(i => !selection.has(i));
  const dest = batches.find(b => b.id === destId);
  if (dest) dest.jobIndices.push(...selection);
  await chrome.storage.local.set({ batches: batches.filter(b => b.isDefault || b.jobIndices.length) });
  await ensureDefaultBatch();        // safety net: fold any now-unassigned index back into "All jobs"
  selection.clear(); saveSelection();
}
```

- **Existing batch** → `dest` found, indices appended.
- **All jobs** → `destId === "all"`; `dest` is the default batch, indices appended to it.
- **New batch** → keep the existing `moveSelectionToNewBatch(name)` path (creates `b<seq>`,
  inherits the default batch's settings), since it allocates `batchSeq` and a name.

A non-default batch fully emptied by a move is pruned (existing behavior). `ensureDefaultBatch`
remains the invariant-keeper: every job index lives in exactly one batch.

### Why this is safe

The batch model already enforces single-membership (`moveSelectionToNewBatch` strips the
selection from all batches before assigning). Selection is a global set of original job
indices spanning all batches, so jobs can be selected from any batch and moved anywhere.
No server or storage-schema change.

---

## Part B — On-demand cover letter from the results page

### UI

In `renderResults` (`sidepanel.js:795`), each result group's `.result-dl` row currently
renders `[CV]` and, when `cl_url` is set, `[Cover letter]`. Add: when `cl_url` is **falsy**,
render `[ + Create cover letter ]` (class `.btn-make-cl`, carrying the result's unique
`cv_url` as a data attribute).

Click flow (handled in the panel, like `downloadZip`):
1. Disable the button, set text to `Writing…`.
2. Look up the result in stored `results` by `cv_url`.
3. If the result has **no** `cv_data` (e.g. generated before this feature) → restore the
   button and show `genError`: "Re-generate this batch to enable cover letters."
4. `POST /cover-letter` with `{ cv_data, jobs, settings }`.
5. On success → write the returned `cl_url` into that result in storage; the
   `storage.onChanged` observer re-renders the row, turning the button into a
   `[ Cover letter ]` download link. On failure → restore button, show `genError`.

The CV PDF is never regenerated or replaced.

### Server changes (`server/server.py`)

1. **Extract** the cover-letter block currently inline in `/generate` (lines ~752–768:
   prompt → `gpt-4.1-mini` → `proofread` → `cl_template` render → `tex_to_pdf`) into a
   reusable helper, e.g.:

   ```
   async def render_cover_letter(cv_data: dict, jobs_text: str, settings: Settings, run_id: str) -> str
   ```

   returning the `cl_url`. `/generate` calls it (no behavior change; `twist_level` is the
   resolved value, same as today).

2. **`/generate` returns `cv_data`.** Add `cv_data` (the full tailored CV JSON, post-proofread
   and post-skills-normalization) to the returned dict. `/generate` returns a plain dict (no
   declared response model), so this is a one-line addition — `BundleResult` and other models
   are untouched.

3. **New endpoint `POST /cover-letter`:**

   ```
   class CoverLetterRequest(BaseModel):
       cv_data: dict
       jobs: List[Job]
       settings: Settings

   @app.post("/cover-letter")
   async def cover_letter(req: CoverLetterRequest) -> {"cl_url": str}:
       jobs_text = jobs_to_text(req.jobs)
       _, twist_level = resolve_levels(req.settings)
       run_id = str(uuid.uuid4())[:8]
       cl_url = await render_cover_letter(req.cv_data, jobs_text, req.settings, run_id)
       return {"cl_url": cl_url}
   ```

   It does **not** force `settings.cover_letter`; the caller's intent is explicit. `twist_level`
   and `settings` (for the `cl_template` render) are reused exactly as in `/generate`, so the
   letter matches the CV the user already has.

### Client storage of `cv_data` + `settings`

In `runGenerationAll` (`background.js:353`), the `/generate` call now also yields `cv_data`.
Store it and the batch's `settings` in each result:

```
const { cv_url, cl_url, justification, match_scores, cv_data } = await post("/generate", { jobs: groupJobs, settings: bp.settings });
out.push({ batch: bp.name, name: group.name, jobs: groupJobs, cv_url, cl_url, justification, match_scores, cv_data, settings: bp.settings });
```

`results` already persists to `chrome.storage.local`; `cv_data` is a few KB of JSON per
result — bounded and acceptable. `settings` is the batch's resolved settings object
(includes `comments`), which `/cover-letter` needs for `twist_level` + template rendering.

---

## Data flow

```
Move:    select rows (any batch) → move-dest dropdown → moveSelectionToBatch(destId)
         → batches rewritten in chrome.storage.local → storage.onChanged → renderWorkspace

Cover:   results row [+ Create cover letter] → panel POST /cover-letter {cv_data,jobs,settings}
         → server render_cover_letter → cl_<id>.pdf → {cl_url}
         → panel writes cl_url into results[match by cv_url] → storage.onChanged → renderResults
```

## Error handling

- Move with empty selection → inline `genError`, no-op.
- `+ New batch…` cancelled at the prompt → abort, reset dropdown.
- Cover letter on a pre-feature result (no `cv_data`) → inline message, button restored.
- `/cover-letter` non-2xx or network error → button restored to `+ Create cover letter`,
  inline `genError`.
- LaTeX/`pdflatex` failure on the server → 500 surfaced to the client as the error text
  (same path as `/generate` failures).

## Testing

- **Server (pytest, mocking OpenAI + `tex_to_pdf`, like existing tests):**
  - `/generate` response now includes `cv_data`.
  - `/cover-letter` returns a `cl_url` given `{ cv_data, jobs, settings }`, and routes
    through `render_cover_letter` (assert the prompt builder is fed the supplied `cv_data`).
  - `render_cover_letter` parity: `/generate`'s letter and a `/cover-letter` call on the
    same `cv_data` use the same prompt/render path.
- **Client:** `node --check` clean on `sidepanel.js` / `background.js`. UI verified by a
  Chrome click-through (repo norm — sidepanel logic is DOM/chrome-API heavy and not unit
  tested):
  1. Select jobs across batches → move to a new batch, an existing batch, and back to
     "All jobs"; counts + membership update; empty user batch disappears.
  2. Generate a batch with cover letter **off** → results row shows `+ Create cover letter`
     → click → row turns into a `Cover letter` download → PDF matches the CV.
  3. A result whose cover letter already exists shows no button.

## Files touched

- `extension/sidepanel.html` — swap the move button for the `move-dest` dropdown.
- `extension/sidepanel.js` — `renderMoveDest`, `moveSelectionToBatch`, dropdown handler,
  `+ Create cover letter` button + handler in `renderResults`.
- `extension/background.js` — capture + store `cv_data` and `settings` per result.
- `server/server.py` — `render_cover_letter` helper, `cv_data` added to the `/generate`
  return dict, new `/cover-letter` endpoint + `CoverLetterRequest`.
- `server/tests/` — cover-letter endpoint + `cv_data` field tests (alongside the existing
  `test_cover_letter_prompt.py`).
