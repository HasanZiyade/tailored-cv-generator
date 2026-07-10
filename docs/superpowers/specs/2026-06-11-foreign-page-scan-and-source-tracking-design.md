# Foreign-Page Scan (LinkedIn + Job Bank) & Source Tracking (Design Spec)

**Date:** 2026-06-11
**Status:** Drafted — pending user review (then `writing-plans`)
**Scope:** Client (`extension/`: new `page-extractors.js`, `manifest.json`, `sidepanel.html`, `sidepanel.js`, `content.js`, `background.js`) + a small server change (`server/server.py` `Job` model + `/bundle` README). HiringCafe's existing flow is untouched.

---

## 1. Context & problem

Today the extension only ingests jobs from **hiring.cafe** — a content script (`content.js`) injected solely on `https://hiring.cafe/*` scrapes the saved-jobs tracker (modal scrape + instant React-data read). Every job lands in `chrome.storage.local` under `jobs` in the shape `{ title, company, description }`, and there is already a manual path — `addManualJob()` in `sidepanel.js` — that appends one job in that same shape and folds it into the default **"All jobs"** batch.

Two gaps:

1. **No way to pull a single posting from another site.** When the user is on a LinkedIn job-view page or a Job Bank Canada posting, the only option is to copy/paste every field by hand via the manual dialog.
2. **No record of where a job came from.** Once dozens of jobs are scanned/added, the workspace, the generated-CV results page, and the bundle README all show only title/company — the user loses track of which posting (and which site) each CV corresponds to.

HiringCafe remains the core of the product; this is an incremental, modular add-on for two secondary sites, plus a metadata field that threads "source" through the whole pipeline.

---

## 2. Goals / non-goals

**Goals**
- A **"Scan this page"** button (on both the initial Scan screen and the Jobs workspace, mirroring "+ Add a job manually") that imports the **single** posting on the current tab into the job pool.
- Support **LinkedIn** job-view pages and **Job Bank Canada** postings now, behind a **modular adapter registry** so a new site is a small, isolated addition.
- On an **unsupported page or empty extraction**, fall back to the existing **manual-add dialog, pre-filled** with whatever could be read (never leave the user stuck).
- **Source tracking:** every job carries where it came from (`source`, optional `source_url`), surfaced in (a) the workspace rows, (b) the generated-CV results page, and (c) the bundle README.
- `source` is **metadata only** — excluded from the GPT prompt; it never influences CV generation.

**Non-goals (this pass)**
- LinkedIn **search/collections** pages with a job selected in a side pane (only the dedicated `/jobs/view/` page is supported now).
- Any site beyond LinkedIn + Job Bank (the registry makes these cheap to add later).
- Bulk/multi-job import from a foreign page (these are single-posting pages → one job per click).
- Dedup of foreign scans (clicking twice adds twice — same as today's `addManualJob`).
- Changing HiringCafe's scan behavior in any way (only a `source` tag is added to its output).

---

## 3. Locked decisions (from brainstorming, 2026-06-11)

1. **Button:** named **"Scan this page"**, present on **both** the Scan screen and the Jobs workspace.
2. **Fallback:** unsupported site or empty extraction → **open the manual-add dialog, pre-filled** (title/source from what we could read).
3. **Structure:** a **modular adapter registry**; LinkedIn + Job Bank ship now; adding sites later is one isolated block each.
4. **HiringCafe is primary and untouched** — foreign scan is a separate path; HiringCafe jobs only gain a `source` label.
5. **New requirement — source tracking:** store the originating site per job and surface it in the workspace, the post-generation results page, and the README, so the user doesn't lose track at scale.

---

## 4. Design

### 4.1 Job shape (additive)

`jobs[]` entries grow two optional fields (both default `""`, fully backward-compatible):

```
{ title, company, description, source, source_url }
```

- `source` — short human label: `"HiringCafe"`, `"LinkedIn"`, `"Job Bank"`, `"Manual"`.
- `source_url` — the posting URL when known; `""` otherwise.

Existing jobs in storage without these fields render as before (treated as empty source).

### 4.2 Adapter registry — `extension/page-extractors.js` (new)

A flat list of self-contained adapters loaded into the **side-panel** context (via `<script src="page-extractors.js">` in `sidepanel.html`, before `sidepanel.js`):

```js
const SITE_ADAPTERS = [
  {
    id: "linkedin", label: "LinkedIn",
    match: (url) => /:\/\/(www\.)?linkedin\.com\/jobs\/view\//.test(url),
    extract: () => { /* runs IN the page; returns {title, company, description} */ },
  },
  {
    id: "jobbank", label: "Job Bank",
    match: (url) => /:\/\/(www\.)?jobbank\.gc\.ca\/jobsearch\/jobposting\//.test(url),
    extract: () => { /* ... */ },
  },
  // future sites: one block each
];
function findAdapter(url) { return SITE_ADAPTERS.find(a => a.match(url)) || null; }
```

**Injection constraint:** each `extract` is injected into the page via
`chrome.scripting.executeScript({ target: { tabId }, func: adapter.extract })`,
so it **must be self-contained** — no closure over module scope; all helpers nested inside; only page globals (`document`, `location`) referenced. Default **ISOLATED** world is sufficient (the data is plain DOM attributes / `document.title`, not React fiber). Extension-injected scripts are exempt from the page's CSP, so LinkedIn's `script-src` / trusted-types do not block the read.

Each `extract` returns `{ title, company, description, url }` (it sets `url = location.href`); `title`/`company`/`description` are `""` when not found.

#### LinkedIn `extract` (validated against `LinkedInNo.txt` / `LinkedInMore.txt`)
- **Title + company:** parse `document.title`, format `"<title> | <company> | LinkedIn"`. Split on `" | "`; if there are ≥3 parts, `company = parts[len-2]` and `title = parts.slice(0, len-2).join(" | ")` (robust to a title that itself contains `" | "`, and drops the trailing `"LinkedIn"`); if only 2 parts (`"<title> | LinkedIn"`), `title = parts[0]`, `company = ""`. The on-page heading uses obfuscated classes, so `document.title` is the stable source.
- **Description:** `document.querySelector('[data-testid="expandable-text-box"]')`, read via a small HTML→text pass (mirrors `content.js`/`background.js` `htmlToText`: `<br>`→newline, `<li>`→`• …\n`, block tags→newline, collapse blank runs). The **full** description is already in the DOM before the "more" button is pressed (it is only CSS-truncated), so **no click is needed**. Fallback if the testid is gone: the container following the `<h2>About the job</h2>` heading.
- `url = location.href`.

#### Job Bank `extract` (validated against `JobBank.txt`)
- **Title:** `document.querySelector('h1')` text (the posting H1).
- **Company:** `document.querySelector('[property="hiringOrganization"] [property="name"]')` text.
- **Description:** `document.querySelector('[property="description"]')` text (schema.org RDFa — the full machine-readable description: Education / Work setting / Tasks / …). Prepend the visible **location** and **salary** when present (the `baseSalary` `MonetaryAmount` + work-location list items) into the same `"Location: …\n\nDetails: …\n\n<description>"` convention the existing scrapes use.
- `url = location.href`.

### 4.3 Flow — `onScanPage()` in `sidepanel.js`

Wired to both `#btn-scan-page` buttons. Mirrors `onScan()`'s tab handling:

1. `const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })`.
2. `const adapter = findAdapter(tab.url)`.
3. **No adapter** → `openManualDialogPrefilled({ source: hostname(tab.url), source_url: tab.url })` and return. (If the user is on hiring.cafe, the message in the dialog hints to use "Scan Saved Jobs" instead.)
4. **Adapter matched:**
   `const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: adapter.extract })`.
   - On injection error (e.g. host permission / restricted page) → pre-filled manual dialog fallback + a one-line activity-log note.
5. `const job = res.result`. If `job.title` **and** `job.description` are both empty → pre-filled manual dialog (prefill title with whatever we got, `source = adapter.label`, `source_url = job.url`).
6. Otherwise build `{ title, company, description, source: adapter.label, source_url: job.url }` and append via the existing **`addManualJob(job)`** path (lands unscored in "All jobs"; `ensureDefaultBatch()` folds it in). Log `Imported "<title>" from <label>`.

`addManualJob` is extended to accept and persist `source`/`source_url` (defaulting to `"Manual"`/`""` for the hand-entry dialog).

### 4.4 Pre-filled manual dialog

The existing dialog (`#manual-job-dialog`) gains the ability to be opened with values:
- New helper `openManualDialogPrefilled({ title, company, location, desc, source, source_url })` sets the inputs before `showModal()` and stashes `source`/`source_url` (e.g. on a module variable or `dataset`) so the existing **Add job** handler persists them.
- The dialog gains a small read-only **Source** line (e.g. `Source: LinkedIn` / hostname) so the user sees where the prefill came from. A new hidden field or module var carries `source`/`source_url` into `addManualJob`.
- Manual hand-entry (no prefill) keeps `source = "Manual"`, `source_url = ""`.

### 4.5 Source on HiringCafe jobs (additive, behavior unchanged)
- `content.js` modal scrape (`extractFromModal` return + the partial-card fallback) → add `source: "HiringCafe"`.
- `background.js` `readSavedJobsFromPage` `mapJob()` → add `source: "HiringCafe"`, and `source_url` from the job object's apply/posting URL **if** one is readily present in the React data (best-effort; `""` otherwise). No new fiber traversal is added for this.

### 4.6 Surfacing source in the UI

**Workspace rows (`renderRow`, `sidepanel.js`):** a small muted source chip after the company line, e.g. `· LinkedIn`. When `source_url` is present, render it as a link (`target="_blank" rel="noopener"`); otherwise plain text. Escaped via the existing `esc()`. No layout overhaul — one inline element.

**Results page (`renderResults`, `sidepanel.js`):** each generated group already carries its full job objects (`result.jobs`). Under each group's job list, show the source per job (e.g. `Title · LinkedIn`, linked when a URL exists), so a finished CV is traceable to its posting/site.

### 4.7 Server — `server/server.py`

- **`Job` model:** add `source: str = ""` and `source_url: str = ""`. (Pydantic ignores unknown fields today, so omission wouldn't break — but explicit fields let the README use them and document the shape.)
- **`jobs_to_text` (GPT prompt input): unchanged** — `source`/`source_url` are deliberately excluded so CV/cover-letter generation is never influenced by where the job came from.
- **`/bundle` README (`bundle()`):** in the **Positions** loop (currently `- {title} @ {company}`), append the source: `- {title} @ {company} — {source}`; when `source_url` is present, render the source as a Markdown link `[{source}]({source_url})`. `BundleResult.jobs` is already `List[dict]`, so `source`/`source_url` arrive intact from the client with no model change needed there (the `Job`-model fields are for `/group` and `/generate` request validation).

### 4.8 `manifest.json`
- Add to `host_permissions`: `https://www.linkedin.com/*`, `https://www.jobbank.gc.ca/*`.
- **No** new `content_scripts` entry — extraction is on-demand injection only (lighter footprint; avoids a persistent script on those SPAs). `scripting` + `tabs` permissions already exist.
- `page-extractors.js` is loaded by `sidepanel.html`, not the manifest; it does not need `web_accessible_resources` (injected as a `func`, not fetched by the page).

---

## 5. Data-flow summary

| Source | Where `source`/`source_url` set | Ingest path |
|---|---|---|
| HiringCafe (modal) | `content.js` `extractFromModal` | existing scan |
| HiringCafe (instant) | `background.js` `mapJob` | existing scan |
| LinkedIn | `page-extractors.js` adapter | `onScanPage` → `addManualJob` |
| Job Bank | `page-extractors.js` adapter | `onScanPage` → `addManualJob` |
| Manual (hand) | `addManualJob` default | manual dialog |
| Unsupported / empty | hostname prefill | manual dialog (pre-filled) |

Surfaced at: **workspace rows** → **results page** → **README**. Never sent to GPT.

---

## 6. Edge cases

- **On hiring.cafe and click "Scan this page":** no `/jobs/view/` match → pre-filled manual dialog; its message hints to use **Scan Saved Jobs** for hiring.cafe. (HiringCafe scanning is unaffected.)
- **LinkedIn `document.title` without `" | "`** (e.g. a redirect/login wall): title parse yields the raw title as `title`, empty company → if description also empty, the pre-filled dialog opens. No crash.
- **"More" not pressed:** description is still complete (CSS-only truncation) — verified against both `LinkedInNo.txt` (pre-expand) and `LinkedInMore.txt` (post-expand); identical description region.
- **Selectors drift** (LinkedIn ships a class/testid change, or Job Bank alters markup): `extract` returns empty → graceful pre-filled-manual fallback rather than a broken silent add. The adapter is the single place to re-point.
- **Restricted/extension pages** (`chrome://`, the Web Store) or a tab without host permission: `executeScript` rejects → caught → pre-filled manual dialog + log note.
- **Legacy jobs without `source`:** render with no chip; README omits the `— source` suffix. Fully backward-compatible.
- **`source_url` injection safety:** rendered via `esc()` and only as an `href` on an `_blank`/`noopener` anchor; never inserted as raw HTML.

---

## 7. Files touched

- `extension/page-extractors.js` — **new**: `SITE_ADAPTERS` registry + `findAdapter`, LinkedIn & Job Bank extractors.
- `extension/manifest.json` — two `host_permissions` entries.
- `extension/sidepanel.html` — two "Scan this page" buttons; load `page-extractors.js`; dialog source line.
- `extension/sidepanel.js` — `onScanPage`, `openManualDialogPrefilled`, `addManualJob` (source), `renderRow` + `renderResults` source display.
- `extension/content.js` — `source: "HiringCafe"` on scraped jobs.
- `extension/background.js` — `source` (+ best-effort `source_url`) in `readSavedJobsFromPage` `mapJob`.
- `server/server.py` — `Job.source`/`Job.source_url`; `/bundle` README source line; `jobs_to_text` unchanged.
- `server/tests/` — README-source and `Job`-model tests (see §8).

---

## 8. Verification

**Automated (pytest, offline):**
- `Job` accepts `source`/`source_url`; defaults are `""`.
- `/bundle` README includes `— <source>` on a position line, and a Markdown link when `source_url` is set.
- `jobs_to_text` output does **not** contain the source value (guard against prompt leakage).

**Extractor validation (offline, against the saved snapshots):** a small Node + jsdom check that loads `LinkedInNo.txt`, `LinkedInMore.txt`, and `JobBank.txt`, runs the corresponding `extract`, and asserts:
- LinkedIn → title `Electrical Engineering New Graduate (Ontario)`, company `AtkinsRéalis`, description contains both `Odyssey` and the final `By submitting your personal information` (full text, no "more" click).
- Job Bank → title `office administrative assistant`, company `Bridgewater Hotel`, description contains `Education:` and `Tasks:`.

**Manual (in Chrome, live):**
1. On a real LinkedIn `/jobs/view/` page → **Scan this page** → job appears in "All jobs" with a `· LinkedIn` chip and correct title/company/description.
2. On a real Job Bank posting → **Scan this page** → correct import with `· Job Bank` chip.
3. On an unsupported page → pre-filled manual dialog opens (title/source filled), saving lands the job with that source.
4. Generate from a batch containing foreign + HiringCafe jobs → results page shows each job's source; downloaded README lists `— LinkedIn` / `— Job Bank` / `— HiringCafe` (linked where a URL exists).
5. HiringCafe **Scan Saved Jobs** still works exactly as before, now tagging jobs `HiringCafe`.
