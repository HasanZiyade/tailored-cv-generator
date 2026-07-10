# Non-Destructive Navigation Between Workspace & Results (Design Spec)

**Date:** 2026-06-06
**Status:** Drafted — pending user review (then `writing-plans`)
**Scope:** Client only (`extension/sidepanel.html`, `extension/sidepanel.js`). No server change.

---

## 1. Context & problem

The side panel is a linear flow driven by a single `status` field in `chrome.storage.local`:
`scanning → scanned (Workspace) → grouping/generating (Progress) → done (Results)`.
Jobs, batches, per-batch options, and scores live in storage **independently** of `status`.

The reported pain: after generating CVs, the user wanted to **adjust options slightly and regenerate**, but the Results screen's only button is **"Start over"**, which calls `restart()` — and `restart()` wipes all of `chrome.storage.local` (jobs, batches, options, scores). Manually-added jobs are then gone, forcing the user to re-enter every posting by hand.

The same data-loss trap exists on the **"Cancel"** button during generation (also `restart()`).

Crucially, **nothing requires the wipe to navigate**: the jobs/batches are still in storage when the Results screen shows. Flipping `status` back to `scanned` re-renders the Workspace with everything intact.

---

## 2. Goals / non-goals

**Goals**
- A **non-destructive "Back to jobs"** path from Results → Workspace, preserving jobs, batches, per-batch options, and scores.
- **"Cancel" during generation** aborts the in-flight run **without wiping** — it returns to the Workspace with jobs intact.
- A **"View generated CVs (N) →"** forward path from Workspace → Results, so after going back to tweak the user can return to already-made PDFs **without paying to regenerate** (until they actually regenerate).
- Preserve the explicit **full-reset** paths ("Scan Again", "Start over") unchanged.

**Non-goals (this pass)**
- Generation history / keeping multiple past result sets. Starting a new generation still nulls `results` (existing behavior).
- Any change to grouping, scoring, or the server.
- Per-batch result navigation; "View generated CVs" reflects only the most recent successful run.

---

## 3. Locked decisions (from brainstorming, 2026-06-06)

1. **Scope = both traps.** Fix the Results "back" path AND make "Cancel" non-destructive.
2. **Keep old CVs until regenerated.** A "View generated CVs (N)" link stays on the Workspace while `results` exist in storage.
3. **Approach = status-driven navigation, no wipe.** Reuse the existing state machine; navigation = flipping `status`. (Snapshot/restore and a separate edit-mode overlay were considered and rejected as heavier and solving a problem we don't have — the user wants to *not wipe*, not wipe-then-restore.)

---

## 4. Design

### 4.1 Navigation helper
`goToWorkspace()` → `chrome.storage.local.set({ status: "scanned" })`.
Because `restoreUI`'s `scanned` case calls `ensureDefaultBatch()` + `renderWorkspace(state)` + `showStep("jobs")`, this lands on the Workspace with all data intact. `ensureDefaultBatch()` only validates existing batch indices (no-op write when batches already exist), so no spurious re-render.

### 4.2 Results screen — "← Back to jobs"
New **primary** button `#btn-back-to-jobs` above "Start over". Wired to `goToWorkspace()`. "Start over" (`#btn-restart`) keeps calling `restart()` (full wipe), demoted to secondary styling — it remains the genuine fresh-start path.

### 4.3 Non-destructive Cancel
`#btn-cancel` is rewired from `restart` to a new `cancelGeneration()`:
1. `setProgress("Cancelling…")` for immediate feedback.
2. `chrome.storage.local.set({ status: "cancelled", genToken: <fresh value> })`.
   - `status: "cancelled"` → background's `onChanged` listener aborts the in-flight fetch (`currentController.abort()`).
   - A changed `genToken` makes the in-flight `runGenerationAll` **stale** at its `isStale()` checkpoints (`status === "cancelled" || stored !== genToken`), so it unwinds and **never** reaches `patchStorage({ status: "done" })`.
3. After a short delay (~300 ms, enough for the abort event to be processed) → `chrome.storage.local.set({ status: "scanned" })` to show the Workspace.

`genToken` must be a value distinct from any `Date.now().toString()` the background would set; we use a `"cancel-"`-prefixed string so a subsequent real generation (which sets its own `Date.now()` token) is unaffected.

Note: a started generation already nulls `results` at its very beginning, so after a cancel there are correctly no generated CVs to "view".

### 4.4 Workspace — "View generated CVs (N) →"
New button `#btn-view-results` in the jobs section, hidden by default (`hidden` class).
- In `restoreUI`'s `scanned` case, after `renderWorkspace`, toggle it: if `state.results?.length`, set text to `View generated CVs (${n}) →` and unhide; otherwise hide.
- Wired to `chrome.storage.local.set({ status: "done" })` → `restoreUI` renders Results from the still-present `state.results`.

### 4.5 Unchanged full-reset paths
`#btn-rescan` (Workspace "Scan Again") and `#btn-restart` (Results "Start over") keep calling `restart()`. These are the only paths that wipe.

---

## 5. State-machine summary (after change)

| From screen | Button | Action | Wipes? |
|---|---|---|---|
| Results | ← Back to jobs | `status → scanned` | No |
| Results | Start over | `restart()` | Yes |
| Progress | Cancel | abort + `status → scanned` | No |
| Workspace | View generated CVs → | `status → done` | No |
| Workspace | Scan Again | `restart()` | Yes |

---

## 6. Edge cases

- **Cancel race:** correctness does not depend on the 300 ms delay — the bumped `genToken` alone guarantees staleness; the delay only guarantees the abort event is processed and shows the "Cancelling…" beat.
- **Regenerate replaces results:** clicking Generate after going back nulls `results` at the start of the run; the "View generated CVs" link reflects only the latest successful run. Matches existing per-batch regeneration behavior.
- **Panel reopen:** `status` is persisted, so closing/reopening the panel restores the correct screen (Workspace with the view link, or Results), consistent with the in-session view.
- **Auto-score on back:** entering `scanned` re-runs `restoreUI`'s auto-score guard; it only (re)scores pending/errored jobs and is gated by `scoreRequested`, so a back navigation does not trigger surprise rescoring of already-scored jobs.

---

## 7. Verification (manual — no UI test harness)

1. Add ≥2 jobs manually → Generate → land on Results.
2. Click **← Back to jobs** → Workspace shows with all jobs, batches, and option toggles intact (nothing re-entered).
3. Change an option / batch → **View generated CVs (N) →** still returns to the old PDFs.
4. Click **Generate** again → new Results; the view-link count reflects the new run.
5. Start a generation → click **Cancel** mid-run → lands on Workspace, jobs intact, no orphaned "generating" state; the activity log shows the cancel.
6. From Workspace, **Scan Again**, and from Results, **Start over**, both still fully reset (confirm jobs cleared).
