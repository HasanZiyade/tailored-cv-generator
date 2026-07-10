# Sub-project B1 — Side-panel Foundation, Scored Pool & Score-Bug Fix (Design Spec)

**Date:** 2026-06-03
**Status:** Approved (user sign-off 2026-06-03) — ready for implementation plan
**Parent:** Sub-project B (Chrome side-panel workspace & pipeline), phase 1 of 3.
**Depends on:** Sub-project A (generation engine) — built on branch `feature/generation-engine`; A's deterministic `/match` already returns `{score, components, matched, missing, disqualifiers_unmet}`.
**Scope:** Client-only (the `extension/` folder). **No server changes.** This phase migrates the popup to a Chrome **side panel**, makes scanning produce a roomy **fresh-per-session scored job pool**, fixes the "score never appears" bug client-side, and hardens scraping — while keeping the existing group→generate flow working. The advanced selection/batching/3-tier-settings work is **B2**; preview/edit/resumable-runs/history/keyword-gap-chips are **B3**.

---

## 1. Context & problem

The extension today is a cramped 400×580 **popup** (`extension/popup.html/css/js`) driving a content-script scraper (`content.js`) and a service-worker generator (`background.js`) over `chrome.storage.local`. Three concrete problems motivate B1:

1. **The score never reliably appears.** `popup.js:242` `triggerPreMatchIfNeeded` fires an **uncancelled** `Promise.all` of `/match` fetches from the *popup*, sets `preMatchFetching=true`, and has no error handling. Close the popup mid-fetch and the flag sticks forever (`popup.js:244` early-returns on it), permanently blocking retry. The score work is orphaned because it runs in the popup, not the background.
2. **The UI is too small.** 400×580 with a 140px job list and 160px log panel; everything is cramped and scrolly.
3. **A's new engine is partly dormant + scraping is brittle.** `readSettings` (`popup.js:302`) sends only legacy fields; scraping (`content.js`) relies on exact Tailwind selectors with fixed 5s waits and no retry/fallback, so a hiring.cafe CSS tweak silently breaks scanning.

B1 fixes #1 and #2 fully and meaningfully improves #3 (scraping robustness), and lays the side-panel foundation the rest of B builds on. A's settings exposure is intentionally **B2**.

---

## 2. Goals / non-goals

**Goals**
- Replace the popup with a **Chrome side panel** (roomy, persistent, full-height) — same proven storage-observer state model.
- Scanning produces a **fresh-per-session job pool** rendered in a roomy, sortable list.
- **Auto-fetch JD-coverage scores in the background** on scan completion, cancellable and always-resolving — the real fix for the orphan bug.
- **Harden scraping**: fallback selectors, bounded retry/backoff, actionable errors.
- Keep the **existing group→generate flow** working end-to-end inside the panel (A's engine runs at its safe server defaults).

**Non-goals (this phase)**
- Advanced filters, manual multi-select, batches, 3-tier settings, surfacing A's `keyword_level`/`twist_level`/`pages`/`references_line` sliders, human-in-the-loop grouping → **B2**.
- Preview/inline-edit, regenerate-one-group, JD keyword-gap chips, resumable runs across SW termination, cover-letter tone/length/company controls, generation history, honesty/referral nudge → **B3**.
- Any server/`/match`/`/generate` change. Deeper scrape strategies (page-state/JSON parsing) beyond fallback-selectors + retry.
- A cross-session persistent/curated pool (explicitly rejected — pool is fresh per session).

---

## 3. Locked decisions (from brainstorming, 2026-06-03)

- **Pool lifecycle: fresh each session.** A new scan replaces the pool; no cross-session persistence/curation. Dedup applies only **within** a multi-page scan (append). hiring.cafe remains the durable store.
- **Scoring trigger: auto on scan.** Every scanned job is scored automatically in the background.
- **Settings UI: keep current controls as-is in B1** (legacy embellishment slider stays, mapped server-side via `resolve_levels`); the real sliders arrive in B2.
- **No new JS test runner in B1** — manual smoke + the already-unit-tested server.
- **Coverage badge:** coverage `%` + compact `matched/missing` counts, with an expandable matched/missing list; full keyword-gap chips deferred to B3.
- **Side panel replaces the popup** (toolbar icon opens the panel).

---

## 4. Design decisions

### B1.1 — Side-panel surface (replaces popup)
- **manifest.json:** add `"sidePanel"` to `permissions`; add `"side_panel": {"default_path": "sidepanel.html"}`; remove `action.default_popup` (keep `action` so the toolbar icon is clickable). In the service worker, call `chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true })` (guarded for availability) so clicking the toolbar icon opens the panel.
- **Files:** rename/repurpose `popup.html`→`sidepanel.html`, `popup.css`→`sidepanel.css`, `popup.js`→`sidepanel.js` (or keep filenames and just repoint manifest — implementation plan decides; the spec requires the side panel to be the surface). The panel is full-height: drop the `max-height` cramping; the job list and log panel grow to use available height.
- **State model unchanged in principle:** keep `chrome.storage`-as-source-of-truth with the panel as a stateless observer (`chrome.storage.onChanged` → re-render). Transient run/scoring state may live in `chrome.storage.session`; durable-within-session data (jobs, settings) in `chrome.storage.local`. Keep the keepalive port + alarms pattern from `background.js`.

### B1.2 — Scan → fresh pool
- Scan flow (`content.js` driven by the panel, as today): "Scan saved jobs" replaces the pool; "scan next page" appends. **Fresh per session:** starting a new scan clears the prior pool (and its scores).
- **Dedup within a scan:** when appending pages, drop duplicates by a normalized key = `lower(trim(title)) + "|" + lower(trim(company))`.
- Pool rendered as a roomy list: each row shows title, company, location (if scraped), and a coverage badge slot. The list is **sortable by coverage** (descending) for triage, and by scan order.

### B1.3 — Hardened scraping
- Keep the MAIN-world click injection (it solves React event isolation).
- Add **fallback selectors** for title/company/modal/description (try `data-testid`/role-based anchors first where present, then the current Tailwind-class selectors) so a single class change does not zero out the scan.
- Replace the fixed 5s modal wait with a **bounded retry/backoff** (e.g., poll up to ~6s with a couple of re-click attempts) and, on persistent failure, **save the card-only data** (current fallback) rather than dropping the job.
- **Actionable errors** surfaced to the panel: distinguish "0 cards found (wrong tab?)", "modal never opened", and "network/API down", instead of a generic failure.

### B1.4 — Auto-coverage scoring (the score-bug fix)
- **Move scoring to the background service worker.** On scan completion, the SW iterates the pool and calls `POST /match` per job, using `AbortController` (mirroring the existing `post()` helper) with a **bounded retry** per job. Results are written to `chrome.storage` incrementally as they resolve; the panel renders badges from storage.
- **Delete** `triggerPreMatchIfNeeded` and the popup-side `preMatchFetching` fan-out. Scoring state is owned by the SW and is **cancellable + re-drivable**: a new scan/clear aborts in-flight scoring; a per-job failure writes a sentinel (e.g., `null`/`"error"`) that renders as a "—" badge with a **retry** affordance — never a stuck "…".
- Concurrency: scoring runs as a small **throttled queue** (a few in flight at once) to avoid hammering the local server.
- **Badge content:** coverage `%`, plus compact `matched/missing` counts (e.g., `72 · 5✓ / 2✗`); disqualifier-capped jobs get a distinct **"gate unmet"** marker (from `disqualifiers_unmet`). An expand/tooltip lists matched[] and missing[] terms. (Full interactive keyword-gap chips → B3.)
- Auto-score respects the user's existing intent control: the "show match scores" affordance becomes **on by default** (auto), but a toggle can suppress auto-scoring for users who don't want the calls.

### B1.5 — Generate (ported, engine unchanged)
- Keep the existing `background.js` `runGeneration` group→generate loop and the panel's generate→progress→results/download flow. It remains fully usable.
- `readSettings` continues to send the current fields. A's new fields are **omitted**, so the server applies its safe defaults (`keyword_level=2` Aggressive, `twist_level=2` cap, `pages="1"`, `references_line=false`) via `resolve_levels` + the legacy `embellishment` mapping. No new sliders in B1.

### B1.6 — Reliability & error handling
- `AbortController` on scoring (generation already has it); abort on new-scan/clear/cancel.
- Per-job scoring failure → "—" badge + retry; scan failure → actionable message; generation unchanged (already has staleness/orphan-run detection).
- Keep `genToken` staleness + the SW orphan-run→error guard.

### B1.7 — What stays the same (deliberately)
- The `chrome.storage` state machine and message-passing topology (panel ↔ storage ↔ background ↔ content) are kept; B1 grows the surface and moves scoring server-ward, not a rewrite.

---

## 5. Affected files (implementation map)
- `extension/manifest.json` — add `sidePanel` permission + `side_panel.default_path`; remove `default_popup`.
- `extension/popup.html` → `extension/sidepanel.html` — side-panel layout (roomy, full-height, sortable pool, badge slots, expandable matched/missing).
- `extension/popup.css` → `extension/sidepanel.css` — remove cramping; full-height layout; badge + "gate unmet" styles.
- `extension/popup.js` → `extension/sidepanel.js` — render from storage; **delete `triggerPreMatchIfNeeded`**; pool dedup + sort-by-coverage; badge rendering + retry affordance; scan/generate wiring unchanged in shape.
- `extension/background.js` — add `setPanelBehavior(openPanelOnActionClick)`; add background **scoring queue** (`AbortController` + retry + throttle), triggered on scan completion / a `scoreJobs` message; abort on new-scan/clear.
- `extension/content.js` — fallback selectors, bounded retry/backoff, actionable error categorization, card-only fallback retained.

## 6. Testing / verification
No JS test runner is added in B1. Verify by **manual smoke on hiring.cafe** plus targeted regression:
- Scan (single + multi-page append) → pool renders, dedups within the scan, fresh scan replaces the pool.
- Auto-scoring → badges resolve incrementally; sort-by-coverage works; disqualifier-capped jobs show the "gate unmet" marker; a job that fails scoring shows "—" + retry (not a stuck "…").
- **Score-bug regression (the key gate):** start a scan, **close the side panel mid-scoring, reopen** → scores still resolve (scoring owned by the SW, not orphaned).
- Generate (grouped + individual) → progress → download still works end-to-end with A's engine at defaults.
- Scraping resilience: actionable error on wrong tab / 0 cards; card-only fallback when a modal won't open.
- Side panel opens from the toolbar icon and persists while browsing.

## 7. Scope boundary (what B1 explicitly does NOT do)
- **B2:** advanced filters, manual multi-select, batches + per-batch settings, 3-tier (global→batch→group) settings surfacing A's `keyword_level`/`twist_level` (incl. L3 opt-in + risk note)/`pages`/`references_line`, human-in-the-loop grouping (move/merge/split/rename or manual).
- **B3:** preview + inline edit before PDF, regenerate-one-group, interactive JD keyword-gap chips, resumable runs across SW termination, cover-letter tone/length/company controls, generation history, dismissible honesty/referral nudge, deeper scrape strategies.

## 8. Open / TBD (minor, decide during planning)
- Exact filenames: rename `popup.*`→`sidepanel.*` vs keep names + repoint manifest (cosmetic; plan decides).
- Scoring queue concurrency limit (default ~3-4) and per-job retry count/backoff (default ~2 retries).
- Whether the legacy "individual_cvs" toggle stays visible (kept by default — it's existing behavior).
- Badge exact glyphs/format (e.g., `72 · 5✓/2✗`) — cosmetic.
