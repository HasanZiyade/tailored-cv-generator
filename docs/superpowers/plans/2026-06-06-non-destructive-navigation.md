# Non-Destructive Navigation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the user navigate Results → Workspace (and back) and cancel generation without wiping their jobs/batches/options.

**Architecture:** Pure client change. Reuse the existing `status`-driven state machine in the side panel — navigation becomes flipping `status` in `chrome.storage.local` instead of calling the destructive `restart()`. Cancel additionally bumps `genToken` to make the in-flight background run discard itself.

**Tech Stack:** Vanilla JS Chrome extension (MV3), `chrome.storage.local`, no build step, no JS test harness.

**Verification note:** This extension has **no automated UI test harness**. Each task is verified by loading the unpacked extension in Chrome and clicking through. "Run/Expected" steps describe manual browser checks. Per the user's standing rule, **commits are made only when the user asks** — the final commit step is gated on that.

---

## File Structure

- **Modify** `extension/sidepanel.html` — add `#btn-back-to-jobs` (Results), add `#btn-view-results` (Workspace).
- **Modify** `extension/sidepanel.js` — add `goToWorkspace()`, add `cancelGeneration()`, rewire `#btn-cancel`, wire the two new buttons, toggle `#btn-view-results` visibility in `restoreUI`'s `scanned` case.

No new files. No server change.

---

## Task 1: Add the two navigation buttons to the HTML

**Files:**
- Modify: `extension/sidepanel.html` (Results section ~line 71-75, Jobs section ~line 56-60)

- [ ] **Step 1: Add "← Back to jobs" to the Results section**

In `extension/sidepanel.html`, replace the Results section body so the back button sits above "Start over":

```html
    <!-- Step 4: Results -->
    <section id="step-results" class="step hidden">
      <p class="hint success">Done! Download your tailored CVs below.</p>
      <div id="results-list"></div>
      <button id="btn-back-to-jobs" class="btn-primary" style="margin-top:8px;">&larr; Back to jobs &amp; options</button>
      <button id="btn-restart" class="btn-secondary" style="margin-top:6px;">Start over</button>
    </section>
```

- [ ] **Step 2: Add "View generated CVs" to the Jobs section**

In `extension/sidepanel.html`, in the `#step-jobs` section, add the view-results button immediately after the `Generate all batches` button (before `#btn-rescan`):

```html
      <button id="btn-generate-all" class="btn-primary">Generate all batches</button>
      <button id="btn-view-results" class="btn-secondary hidden" style="margin-top:6px;">View generated CVs &rarr;</button>
      <button id="btn-rescan" class="btn-secondary" style="margin-top:6px;">Scan Again</button>
```

- [ ] **Step 3: Verify the markup loads**

Run: `chrome://extensions` → reload the unpacked extension → open the side panel.
Expected: panel opens with no console errors; the new buttons are not yet wired (clicking does nothing / `#btn-view-results` is hidden).

---

## Task 2: Non-destructive "Back to jobs" + `goToWorkspace()` helper

**Files:**
- Modify: `extension/sidepanel.js` (add helper near other utilities; wire button in the init IIFE)

- [ ] **Step 1: Add the `goToWorkspace()` helper**

In `extension/sidepanel.js`, add this function next to `restart()` (in the Utilities section, ~after line 701):

```javascript
// Non-destructive: return to the Workspace WITHOUT wiping jobs/batches/scores.
// The status flip is what makes the back-navigation stick across storage.onChanged.
function goToWorkspace() {
  chrome.storage.local.set({ status: "scanned" });
}
```

- [ ] **Step 2: Wire `#btn-back-to-jobs` in the init IIFE**

In `extension/sidepanel.js`, next to the existing button wiring (~line 197-200, where `btn-restart`/`btn-cancel`/`btn-rescan` are wired), add:

```javascript
  document.getElementById("btn-back-to-jobs").addEventListener("click", goToWorkspace);
```

- [ ] **Step 3: Verify back-navigation preserves state**

Run: reload extension → add 2 jobs manually → set a distinctive option (e.g. toggle "Allow 2 pages") → Generate → on Results click **← Back to jobs**.
Expected: Workspace reappears with **both jobs still present**, batches intact, and the "Allow 2 pages" toggle still set. Nothing had to be re-entered.

---

## Task 3: Forward path — "View generated CVs (N) →"

**Files:**
- Modify: `extension/sidepanel.js` (wire button; toggle visibility in `restoreUI` `scanned` case ~line 365-379)

- [ ] **Step 1: Wire `#btn-view-results` in the init IIFE**

In `extension/sidepanel.js`, near the other button wiring, add:

```javascript
  document.getElementById("btn-view-results").addEventListener("click", () =>
    chrome.storage.local.set({ status: "done" }));
```

- [ ] **Step 2: Toggle the button's visibility/label in `restoreUI`**

In `extension/sidepanel.js`, in `restoreUI`'s `case "scanned":` block, after `renderWorkspace(state);`, add the visibility toggle:

```javascript
    case "scanned": {
      const ps = state.preMatchScores;
      ensureDefaultBatch();   // fire-and-forget: the resulting storage write re-renders via the observer
      renderWorkspace(state);
      // Forward link to already-generated CVs (preserved until the next generation nulls results).
      const viewBtn = document.getElementById("btn-view-results");
      if (viewBtn) {
        const n = Array.isArray(state.results) ? state.results.length : 0;
        if (n) { viewBtn.textContent = `View generated CVs (${n}) →`; viewBtn.classList.remove("hidden"); }
        else { viewBtn.classList.add("hidden"); }
      }
      showStep("jobs");
```

(Leave the rest of the `scanned` case — the auto-score block and `break;` — unchanged.)

- [ ] **Step 3: Verify the forward link round-trips**

Run: from the previous test's Workspace (after Back to jobs), confirm **View generated CVs (N) →** is visible with the right count → click it.
Expected: Results screen reappears with the same download links (no regeneration, no server call). Clicking **← Back to jobs** again returns to Workspace with the link still shown.

---

## Task 4: Non-destructive Cancel

**Files:**
- Modify: `extension/sidepanel.js` (add `cancelGeneration()`; rewire `#btn-cancel` from `restart`)

- [ ] **Step 1: Add `cancelGeneration()`**

In `extension/sidepanel.js`, add next to `goToWorkspace()`:

```javascript
// Abort the in-flight generation, then return to the Workspace WITHOUT wiping.
// status:"cancelled" makes background.js abort the current fetch; the changed
// genToken makes runGenerationAll's isStale() checks discard the run (so it never
// flips status to "done"). After a short beat we land back on the Workspace.
function cancelGeneration() {
  setProgress("Cancelling…");
  const ts = new Date().toLocaleTimeString();
  chrome.storage.local.get(["logs"], ({ logs }) => {
    const updated = [...(logs || []), { ts, message: "Generation cancelled — back to your jobs." }].slice(-200);
    chrome.storage.local.set({ logs: updated });
  });
  chrome.storage.local.set({ status: "cancelled", genToken: "cancel-" + Date.now() });
  setTimeout(() => chrome.storage.local.set({ status: "scanned" }), 300);
}
```

- [ ] **Step 2: Rewire `#btn-cancel` from `restart` to `cancelGeneration`**

In `extension/sidepanel.js`, change the existing wiring (~line 198):

```javascript
  document.getElementById("btn-cancel").addEventListener("click", cancelGeneration);
```

(Leave `btn-restart` and `btn-rescan` wired to `restart` — they are the intentional full-reset paths.)

- [ ] **Step 3: Verify cancel is non-destructive and actually aborts**

Run: add ≥2 jobs → Generate → while the spinner shows "Generating…", click **Cancel**.
Expected:
- Panel briefly shows "Cancelling…", then the **Workspace** with both jobs still present.
- Activity log shows "Generation cancelled — back to your jobs."
- Status does **not** later flip to "done" (no Results screen pops up a few seconds later) — confirms the background run discarded itself via the bumped `genToken`.
- Clicking **Generate** again starts a fresh run normally.

---

## Task 5: Final regression sweep + commit

- [ ] **Step 1: Confirm the full-reset paths still wipe**

Run: from Workspace click **Scan Again**; separately, generate then from Results click **Start over**.
Expected: both clear all jobs/batches (the Scan screen returns empty) — unchanged behavior.

- [ ] **Step 2: Confirm panel-reopen restores the right screen**

Run: go Back to jobs (results preserved) → close the side panel → reopen it.
Expected: Workspace reappears with the "View generated CVs (N) →" link still shown (status persisted in storage).

- [ ] **Step 3: Commit (only when the user asks)**

When the user approves committing, branch off `main` first, then:

```bash
git checkout -b fix/non-destructive-navigation
git add extension/sidepanel.html extension/sidepanel.js docs/superpowers/specs/2026-06-06-non-destructive-navigation-design.md docs/superpowers/plans/2026-06-06-non-destructive-navigation.md
git commit -m "fix(sidepanel): non-destructive Back/Cancel — stop wiping jobs on navigation"
```

---

## Self-review

**Spec coverage:** §4.1 goToWorkspace → Task 2; §4.2 Results back button → Tasks 1+2; §4.3 non-destructive Cancel → Task 4; §4.4 View generated CVs → Tasks 1+3; §4.5 unchanged resets → Task 5. All §4 items covered. §7 verification steps map onto the per-task "Verify" steps.

**Placeholder scan:** no TBD/TODO; every code step shows the full code.

**Type/name consistency:** `goToWorkspace`, `cancelGeneration`, `#btn-back-to-jobs`, `#btn-view-results`, `#btn-cancel`, `#btn-restart`, `#btn-rescan`, `genToken` used consistently across tasks and match the existing identifiers in `background.js` (`genToken`, `status`, `results`).
