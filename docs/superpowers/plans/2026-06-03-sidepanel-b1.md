# Side-panel Foundation (B1) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task (one fresh subagent per task, review the diff between tasks). Steps use checkbox (`- [ ]`) syntax.

**Goal:** Migrate the cramped popup to a Chrome **side panel**, make scanning produce a roomy **fresh-per-session scored job pool**, **fix the "score never appears" bug** by moving `/match` to the background (cancellable, always-resolving), and **harden scraping** — keeping the existing group→generate flow working.

**Architecture:** Client-only changes in `extension/` (MV3, vanilla JS). Keep the proven `chrome.storage`-as-source-of-truth + stateless-observer model. The service worker (`background.js`) gains a cancellable, throttled **scoring queue** that calls A's deterministic `/match`; the panel renders badges from storage. No server changes.

**Tech Stack:** Chrome MV3 (`chrome.sidePanel`, `chrome.storage`, `chrome.alarms`, `chrome.scripting`), vanilla JS/HTML/CSS, `fetch` + `AbortController` against the local FastAPI server (`http://127.0.0.1:8000`).

**Spec:** `docs/superpowers/specs/2026-06-03-sidepanel-b1-foundation-design.md` (locked decisions in §3).

---

## Conventions (read first)

- **Client-only.** Every change is under `extension/`. **No `server/` changes** — A's `/match` already returns `{score, components, matched, missing, disqualifiers_unmet}`.
- **No automated test harness** (decided). Each task's acceptance = **(a) controller code-review of the diff** + **(b) explicit MANUAL-SMOKE steps the USER runs in Chrome**. The controller cannot load the extension/click the UI; after each task, surface the smoke steps and let the user confirm before moving on (or batch smoke at sensible checkpoints). Where a pure helper is easy to verify by reading, the review covers it.
- **Smoke prerequisites** (tell the user once): server running from repo root (`uvicorn server.server:app --reload`), `chrome://extensions` → Developer Mode → **Reload** the unpacked `extension/` after each task, and a hiring.cafe **Saved/Tracker** tab with a few saved jobs.
- **Branch:** continue on `feature/generation-engine` (B builds on A; A not merged). Current HEAD is the B1 baseline.
- **Anchor edits by CONTENT** (the file:line numbers below are from the 2026-06-03 mapping and may drift) — each implementer must READ the current file before editing and confirm the anchor.
- **Commits:** one per task; end every message with the trailer. PowerShell: two `-m` flags, NOT a heredoc:
  `git commit -m "subject" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"`
- **Do not re-litigate** the spec's locked decisions (§3). Build them.

## File structure

| File | Status | Responsibility (after B1) |
|---|---|---|
| `extension/manifest.json` | modify | add `sidePanel` permission + `side_panel.default_path`; remove `action.default_popup` |
| `extension/sidepanel.html` | rename from `popup.html` + edit | side-panel markup: roomy pool list, badge slots, sort control, expandable matched/missing |
| `extension/sidepanel.css` | rename from `popup.css` + edit | full-height layout (drop the 400×580 cramping); badge / gate-unmet / retry styles |
| `extension/sidepanel.js` | rename from `popup.js` + edit | render from storage; pool dedup + sort-by-coverage; badges + retry; **delete `triggerPreMatchIfNeeded`**; trigger background scoring |
| `extension/background.js` | modify | `setPanelBehavior(openPanelOnActionClick)`; **scoring queue** (AbortController + retry + throttle), abort on new-scan/clear |
| `extension/content.js` | modify | fallback selectors, bounded retry/backoff, actionable error categories, card-only fallback |

> **Renaming note:** use `git mv popup.html sidepanel.html` (and `.css`, `.js`) so history is preserved, then update internal references (`<script src>`, `<link href>`, any `popup`-named ids only if needed). Keeping ids stable minimizes churn.

---

### Task 1: Manifest → side panel + open-on-action + file rename

**Files:** `extension/manifest.json`, rename `popup.{html,css,js}` → `sidepanel.{html,css,js}`, `extension/background.js`.

- [ ] **Step 1: Rename the popup files (preserve history)**

```
git mv extension/popup.html extension/sidepanel.html
git mv extension/popup.css  extension/sidepanel.css
git mv extension/popup.js   extension/sidepanel.js
```
In `sidepanel.html`, update the `<link rel="stylesheet" href="popup.css">` → `sidepanel.css` and `<script src="popup.js">` → `sidepanel.js`. Leave element ids as-is.

- [ ] **Step 2: Edit `manifest.json`**

Read it first. Make exactly these changes:
- Add `"sidePanel"` to the `permissions` array.
- Add a top-level `"side_panel": { "default_path": "sidepanel.html" }`.
- Remove `"default_popup": "popup.html"` from `"action"` (keep the `"action": {}` object — possibly with its icon — so the toolbar button still exists and is clickable).

- [ ] **Step 3: Open the panel from the toolbar icon (`background.js`)**

Read `background.js`. Near the top-level init (after the existing keepalive/setup), add (guarded so it never throws on older Chrome):
```javascript
// Open the side panel when the toolbar icon is clicked.
try {
  chrome.sidePanel?.setPanelBehavior?.({ openPanelOnActionClick: true })
    .catch((e) => console.warn("setPanelBehavior failed:", e));
} catch (e) { console.warn("sidePanel API unavailable:", e); }
```

- [ ] **Step 4: Acceptance**

Controller: review the diff — manifest has `sidePanel` perm + `side_panel.default_path`, no `default_popup`; files renamed with refs updated; `setPanelBehavior` guarded.
USER smoke: reload the unpacked extension → click the toolbar icon → **the side panel opens** showing the existing UI; no errors in the side-panel devtools console or the service-worker console.

- [ ] **Step 5: Commit**

```
git add extension/manifest.json extension/sidepanel.html extension/sidepanel.css extension/sidepanel.js extension/background.js
git commit -m "B1: migrate popup to Chrome side panel (manifest + open-on-action + file rename)" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 2: Full-height side-panel layout (remove popup cramping)

**Files:** `extension/sidepanel.css`, `extension/sidepanel.html` (only if structural wrappers are needed).

- [ ] **Step 1: Remove the fixed popup dimensions**

Read `sidepanel.css`. Remove/replace the popup window constraints (the `width: 400px` / `max-height: 580px` rule on `body` or the root container, ~lines 19-21 in the old popup.css). Make the panel fill the side-panel viewport:
```css
html, body { width: 100%; height: 100%; margin: 0; }
body { display: flex; flex-direction: column; }   /* header/steps grow naturally */
```
- [ ] **Step 2: Let the long lists breathe**

The job list (old `max-height: 140px`) and the log panel (old `max-height: 160px`) should grow with available height instead of being tiny scroll boxes. Give the active job-pool list a flexible height (e.g. `flex: 1; min-height: 0; overflow-y: auto;`) and make the log panel a reasonable, collapsible region rather than a fixed 160px. Keep monospace log styling.

- [ ] **Step 3: Acceptance**

Controller: review — no `width:400px`/`max-height` cramping remains; the pool list uses flexible height.
USER smoke: open the panel → it uses the full side-panel height; the job list is roomy (not a 140px scroll box); resizing the side panel reflows sensibly.

- [ ] **Step 4: Commit**

```
git add extension/sidepanel.css extension/sidepanel.html
git commit -m "B1: full-height side-panel layout (drop 400x580 popup cramping)" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 3: Fresh-per-session pool — dedup within scan + sort by coverage

**Files:** `extension/sidepanel.js` (render + sort), and the append/scan path (in `sidepanel.js` and/or `content.js` where jobs are merged).

- [ ] **Step 1: Fresh pool on a new scan**

Read `sidepanel.js` `onScan`/`restart` and `content.js`'s job persistence. Ensure starting a **new** scan (not "scan next page") clears the prior `jobs` AND `preMatchScores`/scoring state from storage before scanning, so the pool is fresh per session. ("Scan next page" still appends.)

- [ ] **Step 2: Dedup within a multi-page scan**

Where appended page results are merged into `jobs` (today ~`content.js:117` persists incrementally), drop duplicates by a normalized key:
```javascript
const jobKey = (j) => `${(j.title||"").trim().toLowerCase()}|${(j.company||"").trim().toLowerCase()}`;
// when merging appended jobs: keep first occurrence per jobKey
```
- [ ] **Step 3: Sort-by-coverage control**

Add a small sort control to `sidepanel.html` (e.g. a `<select id="pool-sort">` with "Scan order" / "Coverage (high→low)"). In `sidepanel.js`'s pool render, sort a COPY of the jobs for display when "coverage" is selected, using each job's score (from `preMatchScores`, by index); jobs without a score yet sort last. Never mutate the stored `jobs` order (indices must stay stable for generation + score mapping).

- [ ] **Step 4: Acceptance**

Controller: review — new scan clears pool+scores; append dedups by normalized title+company; sort uses a display copy (stored order/indices untouched).
USER smoke: scan → pool appears; "scan next page" appends without duplicate rows; a fresh "Scan saved jobs" replaces the pool; toggling sort reorders the display (and generation still targets the right jobs).

- [ ] **Step 5: Commit**

```
git add extension/sidepanel.js extension/sidepanel.html extension/content.js
git commit -m "B1: fresh-per-session pool with within-scan dedup and sort-by-coverage" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 4: Move scoring to the background — the score-bug fix (cancellable, always-resolving)

**Files:** `extension/background.js` (new scoring queue + message handler), `extension/sidepanel.js` (delete `triggerPreMatchIfNeeded`; trigger background scoring; render from storage).

This is the core of B1. Today `popup.js:242 triggerPreMatchIfNeeded` runs an uncancelled `Promise.all` of `/match` from the popup and sticks `preMatchFetching=true` on close. Replace it with a SW-owned, cancellable, throttled queue.

- [ ] **Step 1: Add a scoring queue to `background.js`**

Read `background.js` (note the existing `post()` AbortController helper ~lines 252-274, the message handler ~38-62, and the `chrome.storage` usage). Add a scoring routine. Use a per-run token (like `genToken`) so a new scan/clear aborts the old run, and an `AbortController` per in-flight fetch. Write results incrementally to `storage.local.preMatchScores` (array aligned to `jobs` by index); never leave a permanent "fetching" flag.

```javascript
// ── JD-coverage scoring (cancellable, throttled) ────────────────────────────
let scoreAbort = null;            // AbortController for in-flight /match calls
const SCORE_CONCURRENCY = 3;
const SCORE_RETRIES = 2;

async function scoreOneJob(job, signal) {
  for (let attempt = 0; attempt <= SCORE_RETRIES; attempt++) {
    try {
      const r = await fetch(`${API}/match`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job }),
        signal,
      });
      if (r.ok) return await r.json();
    } catch (e) {
      if (signal.aborted) throw e;          // abort -> stop retrying
    }
  }
  return { error: true };                    // sentinel -> renders "—" + retry
}

async function runScoring(scoreToken) {
  const { jobs = [] } = await chrome.storage.local.get("jobs");
  if (!jobs.length) return;
  scoreAbort?.abort();
  scoreAbort = new AbortController();
  const signal = scoreAbort.signal;

  // Seed an aligned scores array (null = pending) so the panel can render slots.
  const scores = new Array(jobs.length).fill(null);
  await chrome.storage.local.set({ preMatchScores: scores, scoreToken });

  let next = 0;
  async function worker() {
    while (next < jobs.length) {
      const i = next++;
      if (signal.aborted) return;
      const result = await scoreOneJob(jobs[i], signal).catch(() => ({ error: true }));
      // Stale-run guard: a newer scan/clear changed the token -> drop this write.
      const cur = await chrome.storage.local.get("scoreToken");
      if (cur.scoreToken !== scoreToken || signal.aborted) return;
      const s = (await chrome.storage.local.get("preMatchScores")).preMatchScores || scores;
      s[i] = result;
      await chrome.storage.local.set({ preMatchScores: s });
    }
  }
  await Promise.all(Array.from({ length: Math.min(SCORE_CONCURRENCY, jobs.length) }, worker));
}
```
(`API` is the existing base-URL constant in `background.js` — reuse it. If scoring should respect a user toggle, gate the trigger, not this function.)

- [ ] **Step 2: Trigger scoring + allow re-drive / per-job retry via a message**

In the `chrome.runtime.onMessage` handler, add an action (e.g. `"scoreJobs"`) that calls `runScoring(Date.now().toString())` and returns `{ok:true}`. Also abort scoring (`scoreAbort?.abort()`) wherever state is cleared/cancelled (the `clearState`/restart path).

- [ ] **Step 3: Drive scoring from the panel + delete the orphan path**

In `sidepanel.js`: **delete `triggerPreMatchIfNeeded`** entirely. After a scan completes (status `"scanned"`), if auto-scoring is on (default), send `{action:"scoreJobs"}` to the background once. Render badges purely from `storage.preMatchScores` via the existing `chrome.storage.onChanged` observer. Add a per-job **retry** that re-sends `scoreJobs` (or a single-job variant) for jobs whose score is the `{error:true}` sentinel. Remove any reads/writes of `preMatchFetching`.

- [ ] **Step 4: Acceptance (KEY REGRESSION)**

Controller: review — `triggerPreMatchIfNeeded` and `preMatchFetching` are gone; scoring lives in the SW with `AbortController` + token staleness; writes are index-aligned; new scan/clear aborts.
USER smoke: enable scores → scan → badges fill in incrementally. **Regression: while badges are still filling, CLOSE the side panel, then REOPEN it → scores continue/finish (not stuck on "…").** Start a new scan mid-scoring → old scoring stops, new pool scores fresh. Kill the server, scan → jobs show "—" with a retry that works once the server is back.

- [ ] **Step 5: Commit**

```
git add extension/background.js extension/sidepanel.js
git commit -m "B1: move JD-coverage scoring to the background (cancellable, always-resolving) — fixes score-never-appears bug" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 5: Coverage badge rendering — %, matched/missing, gate marker, expand, retry

**Files:** `extension/sidepanel.js` (badge render), `extension/sidepanel.css` (styles), `extension/sidepanel.html` (only if a row template is needed).

- [ ] **Step 1: Badge content**

In the pool row render, for each job read its entry in `preMatchScores`:
- `null` → pending pill ("…").
- `{error:true}` → "—" pill + a small **Retry** button.
- a score object → show `score` as a coverage % pill, plus a compact `matched.length`✓ / `missing.length`✗ count. If `disqualifiers_unmet?.length`, add a distinct **"gate unmet"** marker/colour.

```javascript
function renderBadge(score) {
  if (score == null) return `<span class="badge pending">…</span>`;
  if (score.error)  return `<span class="badge err">—</span><button class="retry" data-i="{i}">retry</button>`;
  const gate = (score.disqualifiers_unmet||[]).length ? `<span class="badge gate">gate unmet</span>` : "";
  const m = (score.matched||[]).length, x = (score.missing||[]).length;
  return `<span class="badge cov">${score.score}</span><span class="mm">${m}✓ / ${x}✗</span>${gate}`;
}
```
(Adapt to the codebase's DOM-building style — if it uses `createElement` rather than innerHTML, match that and keep it XSS-safe by setting `textContent` for any job-derived strings.)

- [ ] **Step 2: Expandable matched/missing**

Clicking a badge (or a caret) expands the row to list `matched[]` and `missing[]` terms (read-only text in B1; interactive gap-chips are B3). Toggle via a class; render terms with `textContent`.

- [ ] **Step 3: Styles**

Add `.badge` variants (`cov`/`pending`/`err`/`gate`), the `.mm` counts, and the expand area to `sidepanel.css` using the existing accent/error palette.

- [ ] **Step 4: Acceptance**

Controller: review — badge states (pending/error/scored/gate) all handled; job-derived text is escaped (`textContent`, not raw innerHTML); retry wired to Task 4.
USER smoke: badges show a number + ✓/✗ counts; a disqualifier JD shows "gate unmet"; expanding a row lists matched/missing; a failed job's Retry recovers it.

- [ ] **Step 5: Commit**

```
git add extension/sidepanel.js extension/sidepanel.css extension/sidepanel.html
git commit -m "B1: coverage badge (score + matched/missing + gate marker + expand + retry)" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 6: Harden scraping — fallback selectors, bounded retry, actionable errors

**Files:** `extension/content.js`.

- [ ] **Step 1: Fallback selectors**

Read `content.js`. For each brittle query (`getJobTitleSpans` ~26-33; `extractFromModal` h2/company/desc ~155-179), try resilient anchors FIRST (`[data-testid=...]`, `[role="dialog"]`, semantic tags like `article`), then fall back to the current Tailwind-class selectors. Keep the de-dup `Set` pattern. Encapsulate each as a small `firstMatch([...selectors])` helper so a single class rename no longer zeroes the scan.

- [ ] **Step 2: Bounded retry/backoff on modal open + card-only fallback**

Replace the fixed 5s modal wait (~line 94) with a bounded poll + a couple of re-click attempts (backoff). On persistent modal failure, **keep the existing card-only save** (don't drop the job) and tag it as `partial: true` so the panel can show it scraped without details.

- [ ] **Step 3: Actionable error categories**

Surface distinct, user-readable errors to the panel (via the existing storage/error channel): `"0 job cards found — are you on the Saved/Tracker tab?"`, `"Couldn't open job details (page layout may have changed)"`, and (when `/match`/server is unreachable during scoring — handled in Task 4) a server-down hint. Replace the generic failure path.

- [ ] **Step 4: Acceptance**

Controller: review — every brittle selector has a fallback via `firstMatch`; modal failure → card-only `partial` save, not a drop; errors are categorized.
USER smoke: scan on the correct tab works as before; scan on the WRONG tab → the "0 cards / wrong tab?" message; if a modal won't open for a job, that job still lands in the pool (marked partial) and the scan continues.

- [ ] **Step 5: Commit**

```
git add extension/content.js
git commit -m "B1: harden hiring.cafe scraping (fallback selectors, bounded retry, actionable errors, card-only fallback)" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 7: Verify the ported generate flow (no behavior change)

**Files:** none expected (verification); small fixes only if the rename/layout broke wiring.

- [ ] **Step 1: Confirm generate still works in the panel**

Read `sidepanel.js` `onGenerate` + `background.js` `runGeneration`. Confirm the group→generate→results/download flow is intact after the rename and that `readSettings` still sends the current fields (A's new fields intentionally omitted → server defaults apply). Fix only what the rename/layout changes broke.

- [ ] **Step 2: Acceptance**

Controller: review any fixes are minimal and scoped.
USER smoke: scan → (scores) → "Group & Generate" → progress → results with working download links (grouped mode AND the "one CV per job" toggle). Close the panel mid-generation → reopen → it still completes (background-owned, as today).

- [ ] **Step 3: Commit (only if changes were needed)**

```
git add extension/sidepanel.js extension/background.js
git commit -m "B1: keep group->generate flow working in the side panel" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 8: Final cleanup + full B1 smoke pass

**Files:** any stray `popup`-named references; docs.

- [ ] **Step 1: Cleanup**

Grep `extension/` for lingering `popup` references (file names, comments, ids that imply popup-only behavior) and reconcile. Ensure no dead `triggerPreMatchIfNeeded`/`preMatchFetching` remain. Update `CLAUDE.md`'s extension-load note if it still says "popup".

- [ ] **Step 2: Full B1 smoke (USER) — the spec §6 checklist**

- Toolbar icon opens the side panel; persists while browsing hiring.cafe.
- Scan (single + multi-page append) → roomy pool; within-scan dedup; fresh scan replaces pool.
- Auto-scoring → badges resolve incrementally; sort-by-coverage works; gate-unmet flagged; failed job → "—" + retry.
- **Score-bug regression:** close panel mid-scoring → reopen → scores still resolve.
- Generate (grouped + individual) → download works.
- Scraping: actionable error on wrong tab; card-only fallback when a modal won't open.

- [ ] **Step 3: Commit + update trackers**

```
git add -A
git commit -m "B1: cleanup + final side-panel smoke pass" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```
Then mark B1 done in `todo.md`/`context.md` and start B2 (brainstorm→spec→plan→build).

---

## Self-review checklist (controller, before building)
- Spec §3 locked decisions each map to a task: side panel (T1/T2), fresh pool+dedup+sort (T3), auto-score-in-background+delete-orphan (T4), badge %+matched/missing+gate+expand (T5), hardened scraping (T6), generate ported (T7), legacy settings kept (T7 — unchanged). ✓
- No server changes anywhere. ✓
- Acceptance is review + manual smoke (no pytest), with the close-panel-mid-scoring regression called out explicitly (T4, T8). ✓
- Edits anchored by content with read-before-edit (line numbers may drift). ✓
