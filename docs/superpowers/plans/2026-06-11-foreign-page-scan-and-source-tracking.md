# Foreign-Page Scan (LinkedIn + Job Bank) & Source Tracking — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a "Scan this page" button that imports the single job posting on a LinkedIn `/jobs/view/` or Job Bank Canada page into the pool via a modular adapter registry, and thread a per-job `source`/`source_url` field through the workspace, results page, and bundle README.

**Architecture:** A new `extension/page-extractors.js` holds a flat `SITE_ADAPTERS` registry; each adapter's self-contained `extract()` is injected into the page with `chrome.scripting.executeScript({func})` (default isolated world, exempt from page CSP) and returns `{title, company, description, url}`. The side panel calls the existing `addManualJob()` path so foreign jobs land in the default "All jobs" batch exactly like manual entries; unsupported/empty pages fall back to the pre-filled manual dialog. `source` is metadata only — it is surfaced in the UI and README but excluded from the GPT prompt. HiringCafe's scan is untouched apart from tagging its jobs `source: "HiringCafe"`.

**Tech Stack:** Vanilla JS Chrome extension (MV3), FastAPI + Pydantic server, pytest (server), Node + jsdom (extractor unit tests).

**Spec:** `docs/superpowers/specs/2026-06-11-foreign-page-scan-and-source-tracking-design.md`

---

## File structure

| File | Responsibility | Action |
|---|---|---|
| `server/server.py` | `Job` model gains `source`/`source_url`; `build_readme()` extracted from `bundle()` and renders source | Modify |
| `server/tests/test_source_tracking.py` | Server tests: model fields, prompt no-leak, README source rendering | Create |
| `extension/page-extractors.js` | `SITE_ADAPTERS` registry + `findAdapter`; LinkedIn & Job Bank extractors; dual browser/Node export | Create |
| `extension/tests/package.json` | jsdom devDependency + `test` script | Create |
| `extension/tests/build-fixtures.cjs` | One-time: slice job-content subtrees out of the local raw snapshots into committed fixtures | Create |
| `extension/tests/fixtures/*.html` | Sanitized fixtures (real DOM subtrees, no tracking scripts) | Create |
| `extension/tests/extractors.test.cjs` | jsdom unit tests for the adapters | Create |
| `extension/manifest.json` | `host_permissions` for the two sites | Modify |
| `extension/sidepanel.html` | Two "Scan this page" buttons; load `page-extractors.js`; dialog source/hint lines | Modify |
| `extension/sidepanel.css` | `.job-source` muted chip styling | Modify |
| `extension/sidepanel.js` | `onScanPage`, `openManualDialogPrefilled`, `addManualJob` source, row/results source display, button wiring | Modify |
| `extension/content.js` | Tag modal-scraped jobs `source: "HiringCafe"` | Modify |
| `extension/background.js` | Tag instant-read jobs `source: "HiringCafe"` (+ best-effort `source_url`) | Modify |
| `.gitignore` | Ignore `node_modules/` and the raw local snapshots | Modify |

---

## Task 1: Server — `Job` gains `source`/`source_url`; prompt never leaks source

**Files:**
- Modify: `server/server.py:158-161` (the `Job` model)
- Test: `server/tests/test_source_tracking.py`

- [ ] **Step 1: Write the failing tests**

Create `server/tests/test_source_tracking.py`:

```python
# server/tests/test_source_tracking.py
"""Source tracking: jobs carry where they came from (source/source_url). The
field is metadata — surfaced in the README (Task 2) but NEVER fed to the model,
so it cannot influence CV generation."""


def test_job_accepts_source_fields():
    from server.server import Job
    j = Job(title="X", company="Acme", description="d",
            source="LinkedIn", source_url="https://www.linkedin.com/jobs/view/1/")
    assert j.source == "LinkedIn"
    assert j.source_url == "https://www.linkedin.com/jobs/view/1/"


def test_job_source_defaults_empty():
    from server.server import Job
    j = Job(title="X")
    assert j.source == ""
    assert j.source_url == ""


def test_jobs_to_text_excludes_source():
    from server.server import Job, jobs_to_text
    text = jobs_to_text([Job(
        title="Data Analyst", company="Acme", description="Need Python and SQL.",
        source="LinkedIn", source_url="https://secret.example/x",
    )])
    assert "Need Python and SQL." in text       # real content survives
    assert "LinkedIn" not in text               # source label not leaked
    assert "secret.example" not in text         # source url not leaked
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest server/tests/test_source_tracking.py -v`
Expected: `test_job_accepts_source_fields` and `test_job_source_defaults_empty` FAIL (Pydantic `Job` has no `source`/`source_url`; defaults/attrs missing). `test_jobs_to_text_excludes_source` PASSES already (jobs_to_text never referenced source) — that is fine; it is the regression guard.

- [ ] **Step 3: Add the fields to the `Job` model**

In `server/server.py`, change the `Job` model (currently lines 158-161):

```python
class Job(BaseModel):
    title: str
    company: str = ""
    description: str = ""
    source: str = ""        # where this job came from: HiringCafe | LinkedIn | Job Bank | Manual
    source_url: str = ""     # the posting URL when known; metadata only — excluded from jobs_to_text
```

Leave `jobs_to_text` (lines 246-249) unchanged — it must keep emitting only title/company/description.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest server/tests/test_source_tracking.py -v`
Expected: all 3 PASS.

- [ ] **Step 5: Commit**

```bash
git add server/server.py server/tests/test_source_tracking.py
git commit -m "feat(server): Job carries source/source_url (excluded from GPT prompt)"
```

---

## Task 2: Server — extract `build_readme()` and render source in the bundle README

**Files:**
- Modify: `server/server.py:878-930` (the `bundle()` endpoint)
- Test: `server/tests/test_source_tracking.py` (append)

- [ ] **Step 1: Write the failing tests**

Append to `server/tests/test_source_tracking.py`:

```python
def test_build_readme_includes_source_label():
    from server.server import build_readme, BundleResult
    md = build_readme([BundleResult(
        name="Data roles",
        jobs=[{"title": "Analyst", "company": "Acme", "source": "LinkedIn"}],
        cv_url="/download/x_CV.pdf",
    )])
    assert "- Analyst @ Acme — LinkedIn" in md


def test_build_readme_links_source_url():
    from server.server import build_readme, BundleResult
    md = build_readme([BundleResult(
        name="Data roles",
        jobs=[{"title": "Clerk", "source": "Job Bank",
               "source_url": "https://www.jobbank.gc.ca/jobsearch/jobposting/49683083"}],
        cv_url="/download/x_CV.pdf",
    )])
    assert "[Job Bank](https://www.jobbank.gc.ca/jobsearch/jobposting/49683083)" in md


def test_build_readme_omits_source_when_absent():
    from server.server import build_readme, BundleResult
    md = build_readme([BundleResult(
        name="Data roles",
        jobs=[{"title": "Analyst", "company": "Acme"}],
        cv_url="/download/x_CV.pdf",
    )])
    positions = md.split("Positions:")[1].split("---")[0]
    assert "- Analyst @ Acme\n" in positions
    assert "—" not in positions          # no dangling em-dash when there's no source
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest server/tests/test_source_tracking.py -k build_readme -v`
Expected: FAIL — `ImportError: cannot import name 'build_readme'`.

- [ ] **Step 3: Extract `build_readme()` and add source rendering**

In `server/server.py`, add a module-level function (place it just above the `@app.post("/bundle")` decorator at line 878):

```python
def build_readme(results: List[BundleResult]) -> str:
    """Render the bundle README markdown. Pure (no filesystem) so it is unit-
    testable. Each position line shows the job's source when present, linked to
    source_url when we have it."""
    readme = f"# CV Bundle\n\n**Generated:** {date.today().strftime('%B %d, %Y')}\n\n---\n\n"
    for i, result in enumerate(results, 1):
        safe = re.sub(r"[^\w\s-]", "", result.name).strip().replace(" ", "_")

        readme += f"## Group {i}: {result.name}\n\n"
        readme += "**Positions:**\n\n"
        for job in result.jobs:
            line = f"- {job.get('title', '')}"
            if job.get("company"):
                line += f" @ {job['company']}"
            source = job.get("source")
            if source:
                source_url = job.get("source_url")
                line += f" — [{source}]({source_url})" if source_url else f" — {source}"
            readme += line + "\n"
        readme += "\n**Files:** "
        files_note = f"`{safe}_CV.pdf`"
        if result.cl_url:
            files_note += f", `{safe}_CoverLetter.pdf`"
        readme += files_note + "\n\n"
        if result.justification:
            readme += f"**Tailoring notes:** {result.justification}\n\n"
        if result.match_scores:
            readme += "**Post-match scores (tailored CV vs. each job):**\n\n"
            readme += "| Job | Score | Matched | Missing |\n"
            readme += "|-----|-------|---------|----------|\n"
            for ms in result.match_scores:
                job_label = esc_md(ms.get("title", ""))
                if ms.get("company"):
                    job_label += f" @ {esc_md(ms['company'])}"
                matched = ", ".join(ms.get("matched") or []) or "—"
                missing = ", ".join(ms.get("missing") or []) or "—"
                readme += f"| {job_label} | {ms.get('score', '?')}% | {matched} | {missing} |\n"
            readme += "\n"
        readme += "---\n\n"
    return readme
```

Then replace the README-building lines **inside** `bundle()` so the endpoint calls the helper. The current body (lines 880-930) builds `readme` inline and writes files in the same loop; rewrite it to build the README via the helper and keep a separate loop for zipping the PDFs:

```python
@app.post("/bundle")
async def bundle(req: BundleRequest):
    run_id = str(uuid.uuid4())[:8]
    zip_path = OUTPUT_DIR / f"bundle_{run_id}.zip"

    readme = build_readme(req.results)

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for result in req.results:
            safe = re.sub(r"[^\w\s-]", "", result.name).strip().replace(" ", "_")
            cv_file = result.cv_url.split("/")[-1]
            cv_path = OUTPUT_DIR / cv_file
            if cv_path.exists():
                zf.write(cv_path, f"{safe}_CV.pdf")
            if result.cl_url:
                cl_file = result.cl_url.split("/")[-1]
                cl_path = OUTPUT_DIR / cl_file
                if cl_path.exists():
                    zf.write(cl_path, f"{safe}_CoverLetter.pdf")
        zf.writestr("README.md", readme)

    return {"zip_url": f"/download-zip/bundle_{run_id}.zip"}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest server/tests/test_source_tracking.py -v`
Expected: all 6 PASS.

- [ ] **Step 5: Run the full server suite to confirm no regression**

Run: `python -m pytest server/tests -q`
Expected: all pass (the prior suite count, +6).

- [ ] **Step 6: Commit**

```bash
git add server/server.py server/tests/test_source_tracking.py
git commit -m "feat(server): bundle README shows each job's source (extracted build_readme)"
```

---

## Task 3: Extension test harness — jsdom + fixtures from the real snapshots

**Files:**
- Create: `extension/tests/package.json`
- Create: `extension/tests/build-fixtures.cjs`
- Create: `extension/tests/fixtures/linkedin-jobview.html`, `extension/tests/fixtures/jobbank-posting.html` (generated)
- Modify: `.gitignore`

- [ ] **Step 1: Ignore node_modules and the raw local snapshots**

Append to `.gitignore`:

```gitignore
# JS extractor test tooling
extension/tests/node_modules/

# Raw page snapshots used to derive test fixtures (may contain session/tracking IDs — keep local)
JobBank.txt
JobPosting.txt
LinkedInMore.txt
LinkedInNo.txt
```

- [ ] **Step 2: Create the test package manifest**

Create `extension/tests/package.json`:

```json
{
  "name": "cv-tailor-extension-tests",
  "private": true,
  "version": "1.0.0",
  "description": "Offline jsdom tests for the page extractors.",
  "scripts": {
    "build-fixtures": "node build-fixtures.cjs",
    "test": "node extractors.test.cjs"
  },
  "devDependencies": {
    "jsdom": "^24.0.0"
  }
}
```

- [ ] **Step 3: Install jsdom**

Run: `cd extension/tests && npm install`
Expected: `node_modules/` appears with jsdom; no error. (Returns to repo root for later commands.)

- [ ] **Step 4: Create the fixture builder**

Create `extension/tests/build-fixtures.cjs`. It slices ONLY the job-content subtree out of the local raw snapshots (so committed fixtures carry no LinkedIn tracking scripts/IDs). Requires the raw `*.txt` snapshots at the repo root (present during development; the script errors clearly if absent).

```js
// One-time fixture builder. Reads the raw page snapshots at the repo root and
// writes small, sanitized fixtures (real DOM subtrees only) for the jsdom tests.
// Re-run when a site's markup changes and you re-capture a snapshot.
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const ROOT = path.join(__dirname, "..", "..");
const OUT = path.join(__dirname, "fixtures");
fs.mkdirSync(OUT, { recursive: true });

function docFrom(file) {
  const p = path.join(ROOT, file);
  if (!fs.existsSync(p)) throw new Error(`Missing raw snapshot: ${file} (keep it at the repo root to (re)build fixtures)`);
  return new JSDOM(fs.readFileSync(p, "utf8")).window.document;
}
function outer(doc, sel) {
  const el = doc.querySelector(sel);
  if (!el) throw new Error(`Selector not found while building fixture: ${sel}`);
  return el.outerHTML;
}

// LinkedIn: title (carries "Title | Company | LinkedIn") + the "About the job"
// section. The inner expandable-text-box span is line-clamped to the intro, and a
// spec-compliant parser (jsdom AND Chrome) floats the rest of the posting out of
// the span into sibling nodes — so we must capture the ancestor that holds BOTH
// the span and the "About the job" heading (the whole section), not just the span.
const li = docFrom("LinkedInNo.txt");
const liSpan = li.querySelector('[data-testid="expandable-text-box"]');
if (!liSpan) throw new Error('Selector not found while building fixture: [data-testid="expandable-text-box"]');
const liHeading = [...li.querySelectorAll("h2,h3")].find((n) => /about the job/i.test(n.textContent || ""));
let liContainer = liSpan;
while (liContainer.parentElement && liHeading && !liContainer.contains(liHeading)) liContainer = liContainer.parentElement;
fs.writeFileSync(path.join(OUT, "linkedin-jobview.html"),
  `<!doctype html><html><head><meta charset="utf-8"><title>${li.title}</title></head>` +
  `<body><main>${liContainer.outerHTML}</main></body></html>`);

// Job Bank: h1 + hiringOrganization + the details list (location/salary) + description.
const jb = docFrom("JobBank.txt");
const h1 = outer(jb, "h1");
const org = outer(jb, '[property="hiringOrganization"]');
const desc = outer(jb, '[property="description"]');
const salEl = jb.querySelector('[property="baseSalary"]');
const detailsUl = salEl && salEl.closest("ul");
const details = detailsUl ? detailsUl.outerHTML : "";
fs.writeFileSync(path.join(OUT, "jobbank-posting.html"),
  `<!doctype html><html><head><meta charset="utf-8"><title>${jb.title}</title></head>` +
  `<body>${h1}${org}${details}<div>${desc}</div></body></html>`);

console.log("Fixtures written to", OUT);
```

- [ ] **Step 5: Generate the fixtures**

Run: `cd extension/tests && node build-fixtures.cjs`
Expected: `Fixtures written to …/fixtures`; two files created. Open `fixtures/linkedin-jobview.html` and confirm it contains `data-testid="expandable-text-box"`, the words `Odyssey` and `By submitting your personal information`, and a `<title>… | … | LinkedIn</title>`. Confirm `fixtures/jobbank-posting.html` contains `<h1>…office administrative assistant…`, `Bridgewater Hotel`, and `property="description"`.

- [ ] **Step 6: Commit**

```bash
git add .gitignore extension/tests/package.json extension/tests/package-lock.json extension/tests/build-fixtures.cjs extension/tests/fixtures/
git commit -m "test(extension): jsdom harness + sanitized LinkedIn/Job Bank fixtures"
```

---

## Task 4: Extension — `page-extractors.js` adapter registry + extractors (TDD)

**Files:**
- Create: `extension/page-extractors.js`
- Create: `extension/tests/extractors.test.cjs`

- [ ] **Step 1: Write the failing tests**

Create `extension/tests/extractors.test.cjs`:

```js
// Offline jsdom tests for the site adapters. We set global.document/location to
// a jsdom window so each adapter's self-contained extract() runs exactly as it
// would when injected into the page. The extractors use textContent-based
// htmlToText (NOT innerText), so jsdom — which doesn't implement innerText —
// exercises the real code path.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");
const { SITE_ADAPTERS, findAdapter } = require("../page-extractors.js");

function runExtract(adapterId, fixtureFile, url) {
  const adapter = SITE_ADAPTERS.find((a) => a.id === adapterId);
  const html = fs.readFileSync(path.join(__dirname, "fixtures", fixtureFile), "utf8");
  const dom = new JSDOM(html, { url });
  global.document = dom.window.document;
  global.location = dom.window.location;
  try { return { result: adapter.extract() }; }
  finally { delete global.document; delete global.location; }
}

let failures = 0;
function test(name, fn) {
  try { fn(); console.log("ok -", name); }
  catch (e) { failures++; console.error("FAIL -", name, "\n   ", e.message); }
}

test("findAdapter matches LinkedIn job-view URLs", () => {
  assert.strictEqual(findAdapter("https://www.linkedin.com/jobs/view/4426596030/").id, "linkedin");
});
test("findAdapter matches Job Bank posting URLs", () => {
  assert.strictEqual(findAdapter("https://www.jobbank.gc.ca/jobsearch/jobposting/49683083").id, "jobbank");
});
test("findAdapter returns null for unsupported URLs", () => {
  assert.strictEqual(findAdapter("https://example.com/careers"), null);
  assert.strictEqual(findAdapter("https://hiring.cafe/myhiringcafe/tracker"), null);
});

test("LinkedIn extractor pulls title, company, full description", () => {
  const { result } = runExtract("linkedin", "linkedin-jobview.html",
    "https://www.linkedin.com/jobs/view/4426596030/");
  assert.strictEqual(result.title, "Electrical Engineering New Graduate (Ontario)");
  assert.match(result.company, /AtkinsR/);                       // accent-encoding tolerant
  assert.match(result.description, /Odyssey/);                   // start of the JD
  assert.match(result.description, /By submitting your personal information/); // end of the JD (full section, not just the clamped intro span)
  assert.match(result.description.trim(), /Privacy Notice\.?$/);  // the "… more" toggle button was stripped, not slurped in
  assert.ok(!/About the job/i.test(result.description), "the section heading must be stripped from the description");
  assert.match(result.url, /linkedin\.com\/jobs\/view\/4426596030/);
});

test("Job Bank extractor pulls title, company, description", () => {
  const { result } = runExtract("jobbank", "jobbank-posting.html",
    "https://www.jobbank.gc.ca/jobsearch/jobposting/49683083");
  assert.strictEqual(result.title, "office administrative assistant");
  assert.strictEqual(result.company, "Bridgewater Hotel");
  assert.match(result.description, /Education:/);
  assert.match(result.description, /Tasks:/);
  assert.match(result.description, /Location: On site/);            // work-location fold-in
  assert.match(result.description, /Salary: 26\.00 hourly/);        // salary fold-in, hidden $/HOUR spans stripped
  assert.match(result.url, /jobbank\.gc\.ca\/jobsearch\/jobposting\/49683083/);
});

if (failures) { console.error(`\n${failures} test(s) failed`); process.exit(1); }
console.log("\nAll extractor tests passed");
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd extension/tests && node extractors.test.cjs`
Expected: FAIL — `Cannot find module '../page-extractors.js'`.

- [ ] **Step 3: Write `page-extractors.js`**

Create `extension/page-extractors.js`:

```js
// ── External job-site adapters ────────────────────────────────────────────────
// One block per site: how to RECOGNISE its URL (`match`) and how to EXTRACT the
// single posting on the page (`extract`). `extract` is injected into the page via
// chrome.scripting.executeScript({func}); it is therefore SELF-CONTAINED — it
// closes over nothing in this module and uses only page globals (document,
// location). That injection constraint is why htmlToText is inlined per adapter
// rather than shared. Each extract returns { title, company, description, url };
// fields are "" when not found, so the caller can fall back to the manual dialog.
//
// Dual-mode: in Chrome this defines SITE_ADAPTERS/findAdapter as side-panel
// globals (loaded via <script> in sidepanel.html); under Node (tests) it also
// exports them via module.exports.

const SITE_ADAPTERS = [
  {
    id: "linkedin",
    label: "LinkedIn",
    match: (url) => /:\/\/(www\.)?linkedin\.com\/jobs\/view\//.test(url || ""),
    extract: () => {
      function htmlToText(el) {
        if (!el) return "";
        const div = el.cloneNode(true);
        div.querySelectorAll("button,script,style,noscript").forEach((n) => n.remove()); // drop the "… more" toggle etc.
        div.querySelectorAll("br").forEach((br) => br.replaceWith("\n"));
        div.querySelectorAll("li").forEach((li) => { li.prepend("• "); li.append("\n"); });
        div.querySelectorAll("p,div,section,h1,h2,h3,h4,h5,h6,tr,ul,ol").forEach((n) => n.append("\n"));
        return (div.textContent || "").replace(/\n{3,}/g, "\n\n").replace(/[ \t]+\n/g, "\n").trim();
      }
      // Title + company from document.title: "Title | Company | LinkedIn".
      // The on-page heading uses obfuscated classes, so document.title is the
      // stable source. Robust to a title that itself contains " | ".
      let title = "", company = "";
      const raw = (document.title || "").trim();
      const parts = raw.split(" | ").map((s) => s.trim()).filter(Boolean);
      if (parts.length >= 3) {
        company = parts[parts.length - 2];
        title = parts.slice(0, parts.length - 2).join(" | ");
      } else if (parts.length === 2) {
        title = parts[0];
      } else {
        title = raw;
      }
      // Description: the "About the job" section. The expandable-text-box span is
      // line-clamped to the intro, and a spec-compliant parser (Chrome included)
      // floats the rest of the posting into sibling nodes — so reading the span
      // alone truncates it. Read the smallest ancestor holding BOTH the box and the
      // "About the job" heading, then drop the heading (htmlToText drops the toggle).
      const box = document.querySelector('[data-testid="expandable-text-box"]');
      const heading = [...document.querySelectorAll("h2,h3")].find((n) => /about the job/i.test(n.textContent || ""));
      let container = box;
      if (box && heading) { let el = box; while (el && !el.contains(heading)) el = el.parentElement; container = el || box; }
      container = container || (heading && heading.parentElement) || null;
      let description = "";
      if (container) {
        const clone = container.cloneNode(true);
        clone.querySelectorAll("h1,h2,h3").forEach((n) => { if (/about the job/i.test(n.textContent || "")) n.remove(); });
        description = htmlToText(clone);
      }
      return { title, company, description, url: location.href };
    },
  },
  {
    id: "jobbank",
    label: "Job Bank",
    // Any jobbank.gc.ca path with a "jobposting/<id>" — covers /jobsearch/jobposting/…
    // and the /jobsearch/favourites/jobposting/… route reached from the favourites list.
    match: (url) => /:\/\/(www\.)?jobbank\.gc\.ca\/.*jobposting\/\d/.test(url || ""),
    extract: () => {
      function htmlToText(el) {
        if (!el) return "";
        const div = el.cloneNode(true);
        div.querySelectorAll("button,script,style,noscript").forEach((n) => n.remove()); // drop the "… more" toggle etc.
        div.querySelectorAll("br").forEach((br) => br.replaceWith("\n"));
        div.querySelectorAll("li").forEach((li) => { li.prepend("• "); li.append("\n"); });
        div.querySelectorAll("p,div,section,h1,h2,h3,h4,h5,h6,tr,ul,ol").forEach((n) => n.append("\n"));
        return (div.textContent || "").replace(/\n{3,}/g, "\n\n").replace(/[ \t]+\n/g, "\n").trim();
      }
      const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
      const title = clean((document.querySelector("h1") || {}).textContent);
      const company = clean((document.querySelector('[property="hiringOrganization"] [property="name"]') || {}).textContent);
      const desc = htmlToText(document.querySelector('[property="description"]'));
      // Best-effort visible location + salary, folded into the existing convention.
      let location_ = "", salary = "";
      const sal = document.querySelector('[property="baseSalary"]');
      if (sal) {
        const c = sal.cloneNode(true);
        c.querySelectorAll(".hidden,[hidden]").forEach((n) => n.remove()); // drop hidden currency/unit machine-text
        salary = clean(c.textContent);
      }
      const locLi = [...document.querySelectorAll("li")].find((li) => /work location/i.test(li.textContent || ""));
      if (locLi) location_ = clean(locLi.textContent).replace(/^.*work location/i, "").trim();
      const parts = [];
      if (location_) parts.push("Location: " + location_);
      if (salary) parts.push("Salary: " + salary);
      if (desc) parts.push(desc);
      return { title, company, description: parts.filter(Boolean).join("\n\n"), url: location.href };
    },
  },
];

function findAdapter(url) {
  return SITE_ADAPTERS.find((a) => a.match(url)) || null;
}

// Node test export (no-op in the browser, where `module` is undefined).
if (typeof module !== "undefined" && module.exports) {
  module.exports = { SITE_ADAPTERS, findAdapter };
}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd extension/tests && node extractors.test.cjs`
Expected: `All extractor tests passed` (5 `ok -` lines, exit 0).

- [ ] **Step 5: Syntax-check the browser entrypoint**

Run: `node --check extension/page-extractors.js`
Expected: no output, exit 0.

- [ ] **Step 6: Commit**

```bash
git add extension/page-extractors.js extension/tests/extractors.test.cjs
git commit -m "feat(extension): page-extractors registry + LinkedIn/Job Bank extractors"
```

---

## Task 5: Extension — manifest, buttons, dialog fields, CSS

**Files:**
- Modify: `extension/manifest.json:7-10` (`host_permissions`)
- Modify: `extension/sidepanel.html` (buttons, script tag, dialog lines)
- Modify: `extension/sidepanel.css` (`.job-source`)

- [ ] **Step 1: Add host permissions for the two sites**

In `extension/manifest.json`, replace the `host_permissions` array (lines 7-10):

```json
  "host_permissions": [
    "https://hiring.cafe/*",
    "https://www.linkedin.com/*",
    "https://www.jobbank.gc.ca/*",
    "http://127.0.0.1:8000/*"
  ],
```

- [ ] **Step 2: Load the extractor registry before the panel script**

In `extension/sidepanel.html`, change the script tag near the end (line 113) from:

```html
  <script src="sidepanel.js"></script>
```

to:

```html
  <script src="page-extractors.js"></script>
  <script src="sidepanel.js"></script>
```

- [ ] **Step 3: Add the "Scan this page" button to the Scan screen**

In `extension/sidepanel.html`, in `#step-scan`, immediately after the `#btn-manual-scan` button (line 23), add:

```html
      <button id="btn-scan-page" class="btn-secondary" style="margin-top:6px;">+ Scan this page (LinkedIn / Job Bank)</button>
```

- [ ] **Step 4: Add the "Scan this page" button to the Jobs workspace**

In `extension/sidepanel.html`, in `#step-jobs`, immediately after the `#btn-manual-jobs` button (line 54), add:

```html
      <button id="btn-scan-page-2" class="btn-secondary" style="margin-top:6px;">+ Scan this page (LinkedIn / Job Bank)</button>
```

- [ ] **Step 5: Add source + hint lines to the manual dialog**

In `extension/sidepanel.html`, inside `#manual-job-form`, immediately after the `<h3 class="mj-title">…</h3>` line (line 91), add:

```html
        <p id="mj-hint" class="mj-hint hidden"></p>
        <p id="mj-source-line" class="mj-source-line hidden"></p>
```

- [ ] **Step 6: Style the source chip and dialog lines**

Append to `extension/sidepanel.css`:

```css
/* Source provenance chip on job rows / results (muted; links open the posting) */
.job-source {
  color: #6b7280;
  font-size: 11px;
  font-weight: 500;
  text-decoration: none;
  white-space: nowrap;
}
a.job-source:hover { text-decoration: underline; }

/* Manual-dialog prefill hints */
.mj-hint { margin: 0 0 8px; font-size: 12px; color: #374151; }
.mj-source-line { margin: 0 0 8px; font-size: 12px; color: #6b7280; }
```

- [ ] **Step 7: Syntax-check (HTML/CSS have no compiler; verify the JSON parses)**

Run: `node -e "JSON.parse(require('fs').readFileSync('extension/manifest.json','utf8')); console.log('manifest ok')"`
Expected: `manifest ok`.

- [ ] **Step 8: Commit**

```bash
git add extension/manifest.json extension/sidepanel.html extension/sidepanel.css
git commit -m "feat(extension): Scan-this-page buttons, dialog source/hint lines, host perms"
```

---

## Task 6: Extension — `onScanPage`, pre-filled dialog, source-aware `addManualJob`

**Files:**
- Modify: `extension/sidepanel.js` (`addManualJob`; new module-scope dialog helpers + `onScanPage`; init wiring; manual-dialog block)

- [ ] **Step 1: Make `addManualJob` carry source/source_url**

In `extension/sidepanel.js`, replace `addManualJob` (lines 31-37):

```js
async function addManualJob(job) {
  const { jobs = [], preMatchScores } = await chrome.storage.local.get(["jobs", "preMatchScores"]);
  const entry = {
    title: job.title,
    company: job.company || "",
    description: job.description || "",
    source: job.source || "Manual",
    source_url: job.source_url || "",
  };
  const patch = { jobs: [...jobs, entry], status: "scanned" };
  if (Array.isArray(preMatchScores)) patch.preMatchScores = [...preMatchScores, null]; // keep index-aligned
  await chrome.storage.local.set(patch);
  await ensureDefaultBatch();   // fold the new job's index into "All jobs"
}
```

- [ ] **Step 2: Add module-scope dialog state + helpers + `onScanPage` + `logLine`**

In `extension/sidepanel.js`, add near the top (e.g. after the `selection`/`saveSelection` block around line 23) these module-scope members. They live at module scope (not inside the init IIFE) so the top-level `onScanPage` can use them:

```js
// Carries the source for whatever the manual dialog is about to save (set by the
// pre-filled open path; reset to Manual on a plain open / form clear).
let mjSource = "Manual";
let mjSourceUrl = "";

function hostnameOf(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; }
}

// Append one activity-log line from the panel (mirrors the inline pattern used
// by cancelGeneration); the background/content scripts use their own addLog.
async function logLine(message) {
  const ts = new Date().toLocaleTimeString();
  const { logs } = await chrome.storage.local.get(["logs"]);
  const updated = [...(logs || []), { ts, message }].slice(-200);
  await chrome.storage.local.set({ logs: updated });
}

// Open the manual-add dialog, optionally pre-filled (used as the fallback when a
// page isn't a supported site or auto-extraction comes up empty).
function openManualDialogPrefilled(opts = {}) {
  const { title = "", company = "", location = "", desc = "",
          source = "Manual", source_url = "", hint = "" } = opts;
  document.getElementById("mj-title").value = title;
  document.getElementById("mj-company").value = company;
  document.getElementById("mj-location").value = location;
  document.getElementById("mj-desc").value = desc;
  mjSource = source || "Manual";
  mjSourceUrl = source_url || "";
  const srcLine = document.getElementById("mj-source-line");
  if (mjSource && mjSource !== "Manual") { srcLine.textContent = `Source: ${mjSource}`; srcLine.classList.remove("hidden"); }
  else { srcLine.classList.add("hidden"); }
  const hintEl = document.getElementById("mj-hint");
  if (hint) { hintEl.textContent = hint; hintEl.classList.remove("hidden"); }
  else { hintEl.classList.add("hidden"); }
  document.getElementById("mj-error").classList.add("hidden");
  document.getElementById("manual-job-dialog").showModal();
  document.getElementById("mj-title").focus();
}

// Import the single posting on the active tab (LinkedIn / Job Bank). Unsupported
// site or empty extraction -> pre-filled manual dialog. Mirrors onScan's tab handling.
async function onScanPage() {
  hideError(scanError);
  hideError(genError);

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) { openManualDialogPrefilled({ hint: "Couldn't find the active tab — paste the posting below." }); return; }

  const adapter = findAdapter(tab.url || "");   // from page-extractors.js
  if (!adapter) {
    const onHiringCafe = /:\/\/(www\.)?hiring\.cafe/.test(tab.url || "");
    openManualDialogPrefilled({
      source: hostnameOf(tab.url) || "Manual",
      source_url: tab.url || "",
      hint: onHiringCafe
        ? "This is hiring.cafe — use “Scan Saved Jobs” for the tracker, or paste a single posting below."
        : "This site isn't auto-supported yet — paste the posting below (we saved where it's from).",
    });
    return;
  }

  let result = null;
  let injectError = false;
  try {
    const [inj] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: adapter.extract });
    result = inj?.result || null;
  } catch (e) {
    injectError = true;
    await logLine(`Scan this page: couldn't access the page (${e.message}).`);
  }

  const gotTitle = (result?.title || "").trim();
  const gotDesc = (result?.description || "").trim();
  if (!gotTitle && !gotDesc) {
    openManualDialogPrefilled({
      title: result?.title || "",
      source: adapter.label,
      source_url: (result && result.url) || tab.url || "",
      hint: injectError
        ? `Couldn't access this ${adapter.label} page (it may be restricted or still loading) — paste the posting below.`
        : `Couldn't read this ${adapter.label} page automatically — paste the posting below.`,
    });
    return;
  }

  await addManualJob({
    title: gotTitle,
    company: (result.company || "").trim(),
    description: gotDesc,
    source: adapter.label,
    source_url: result.url || tab.url || "",
  });
  await logLine(`Imported “${gotTitle}” from ${adapter.label}.`);
  showStep("jobs");
}
```

- [ ] **Step 3: Wire the two buttons in the init IIFE**

In `extension/sidepanel.js`, in the init IIFE next to the existing scan wiring (after line 191 `document.getElementById("btn-add-more")…`), add:

```js
  document.getElementById("btn-scan-page").addEventListener("click", onScanPage);
  document.getElementById("btn-scan-page-2").addEventListener("click", onScanPage);
```

- [ ] **Step 4: Route the manual-dialog block through the new helpers**

In `extension/sidepanel.js`, in the "Manual job add (shared dialog)" block (lines 224-253), make three edits so plain opens reset the source and saves carry it:

(a) `clearManualForm` — also reset source state and hide the new lines:

```js
  const clearManualForm = () => {
    ["mj-title", "mj-company", "mj-location", "mj-desc"].forEach(id => { document.getElementById(id).value = ""; });
    document.getElementById("mj-error").classList.add("hidden");
    document.getElementById("mj-hint").classList.add("hidden");
    document.getElementById("mj-source-line").classList.add("hidden");
    mjSource = "Manual";
    mjSourceUrl = "";
  };
```

(b) Replace the local `openManualDialog` definition with a thin call to the module helper (a plain, non-prefilled open):

```js
  const openManualDialog = () => openManualDialogPrefilled();
```

(c) In the `#mj-add` click handler, pass the carried source to `addManualJob`. Replace its `addManualJob` call (line 251):

```js
    await addManualJob({ title, company, description, source: mjSource, source_url: mjSourceUrl });
```

- [ ] **Step 5: Syntax-check**

Run: `node --check extension/sidepanel.js`
Expected: no output, exit 0.

- [ ] **Step 6: Commit**

```bash
git add extension/sidepanel.js
git commit -m "feat(extension): onScanPage import + pre-filled manual fallback + source-aware addManualJob"
```

---

## Task 7: Extension — show source on workspace rows and the results page

**Files:**
- Modify: `extension/sidepanel.js` (`renderRow` ~lines 538-554; `renderResults` ~lines 673-692)

- [ ] **Step 1: Add a `sourceChip` helper and show it on each row**

In `extension/sidepanel.js`, add this helper just above `renderRow` (line 538):

```js
// Muted provenance chip: links to the posting when we have a safe http(s) URL.
// source_url can come from third-party data (e.g. HiringCafe apply_url), so only
// http(s) becomes a real link — never javascript:/data:/etc.
function sourceChip(job) {
  if (!job || !job.source) return "";
  const label = `· ${esc(job.source)}`;
  const url = job.source_url || "";
  return /^https?:\/\//i.test(url)
    ? `<a class="job-source" href="${esc(url)}" target="_blank" rel="noopener">${label}</a>`
    : `<span class="job-source">${label}</span>`;
}
```

Then, in `renderRow`, replace the company line (line 548) so the chip shows next to the company (or alone when there's no company):

```js
        ${job.company
          ? `<div class="job-company">${esc(job.company)} ${sourceChip(job)}</div>`
          : (job.source ? `<div class="job-company">${sourceChip(job)}</div>` : "")}
```

- [ ] **Step 2: Show source per job on the results page**

In `extension/sidepanel.js`, in `renderResults` (the `.result-group-jobs` line, ~line 683), replace:

```js
          <div class="result-group-jobs">${r.jobs.map(j => esc(j.title)).join(" · ")}</div>
```

with:

```js
          <div class="result-group-jobs">${r.jobs.map(j =>
            esc(j.title) + (j.source ? ` <span class="job-source">(${esc(j.source)})</span>` : "")
          ).join(" · ")}</div>
```

- [ ] **Step 3: Syntax-check**

Run: `node --check extension/sidepanel.js`
Expected: no output, exit 0.

- [ ] **Step 4: Commit**

```bash
git add extension/sidepanel.js
git commit -m "feat(extension): surface job source on workspace rows and results page"
```

---

## Task 8: Extension — tag HiringCafe jobs with their source

**Files:**
- Modify: `extension/content.js` (`extractFromModal` ~line 352; partial fallback ~line 184)
- Modify: `extension/background.js` (`mapJob` ~lines 262-285)

- [ ] **Step 1: Tag modal-scraped jobs (content.js)**

In `extension/content.js`, in `extractFromModal`, change the return (line 352):

```js
  return { title, company, description: parts.join("\n\n"), source: "HiringCafe", source_url: "" };
```

And in `runScan`, the partial fallback push (line 184) — keep it index-shaped with a source:

```js
        newJobs.push({ title, company: cardCompany, description: "", partial: true, source: "HiringCafe", source_url: "" });
```

- [ ] **Step 2: Tag instant-read jobs (background.js)**

In `extension/background.js`, in `mapJob` (the `readSavedJobsFromPage` injected function), change the final `return` (line 285). Best-effort `source_url` from whatever apply/posting URL the React data exposes; `""` when absent:

```js
    const source_url = (ji && ji.apply_url) || j.apply_url || v.apply_url || "";
    return { title, company, description: parts.filter(Boolean).join("\n\n"), source: "HiringCafe", source_url };
```

(`ji`, `j`, `v` are already in scope in `mapJob`.)

- [ ] **Step 3: Syntax-check both files**

Run: `node --check extension/content.js && node --check extension/background.js`
Expected: no output, exit 0.

- [ ] **Step 4: Commit**

```bash
git add extension/content.js extension/background.js
git commit -m "feat(extension): tag HiringCafe scraped/instant-read jobs with source"
```

---

## Task 9: Integration verification, docs, and finish

**Files:**
- Modify: `todo.md`, `context.md`

- [ ] **Step 1: Full offline test sweep**

Run: `python -m pytest server/tests -q && cd extension/tests && node extractors.test.cjs && cd ../..`
Expected: pytest all green; `All extractor tests passed`.

- [ ] **Step 2: Syntax-check every changed/added JS file**

Run: `node --check extension/page-extractors.js && node --check extension/sidepanel.js && node --check extension/content.js && node --check extension/background.js`
Expected: no output, exit 0 for all.

- [ ] **Step 3: Manual verification in Chrome (the real gate — per the project's "validate against real data" lesson)**

Load `chrome://extensions` → reload the unpacked extension. Start the server (`uvicorn server.server:app --reload`). Then:

1. Open a real LinkedIn `https://www.linkedin.com/jobs/view/<id>/` page → open the side panel → **+ Scan this page**. Expect: the job appears in **All jobs** with the correct title/company, a `· LinkedIn` chip, and **Copy JD** showing the full description (incl. the end of the posting — confirms no "more" click needed).
2. Open a real Job Bank `https://www.jobbank.gc.ca/jobsearch/jobposting/<id>` posting → **+ Scan this page**. Expect: correct import with a `· Job Bank` chip; description contains the Education/Tasks content.
3. On an unsupported page (any other site) → **+ Scan this page**. Expect: the manual dialog opens pre-filled with the page's hostname as source + a hint; saving lands the job with that source.
4. On hiring.cafe → **+ Scan this page**. Expect: the manual dialog opens with the "use Scan Saved Jobs" hint (the real tracker scan still works via **Scan Saved Jobs**, now tagging jobs `HiringCafe`).
5. Build a batch mixing a LinkedIn + a Job Bank + a HiringCafe job → **Generate** → on the results page each job shows its source in parentheses. Click **Download ZIP** → open `README.md` → each position line ends with `— LinkedIn` / `— [Job Bank](…)` / `— HiringCafe`.

- [ ] **Step 4: Update the cross-session trackers**

In `todo.md`, under **Phase B**, add a sub-entry recording this thread as code-complete and awaiting/after the Chrome click-through (match the style of the existing "Scan reliability/speed" entry): note the new `extension/page-extractors.js` registry, the two host permissions, the `source`/`source_url` field across content/background/sidepanel + server README, the jsdom harness under `extension/tests/`, and the branch name `feature/foreign-page-scan`.

Overwrite `context.md` with a short "resume-here" pointer: this plan's path, that Tasks 1-9 are done, and the next action is the user's live Chrome verification (Step 3).

- [ ] **Step 5: Commit the docs**

```bash
git add todo.md context.md
git commit -m "docs: record foreign-page-scan + source-tracking thread"
```

- [ ] **Step 6: Finish the branch**

Invoke the `superpowers:finishing-a-development-branch` skill to choose how to integrate `feature/foreign-page-scan` (merge to `main` / open a PR / leave for review), following the project's branch convention.

---

## Self-review notes (author)

- **Spec coverage:** "Scan this page" on both screens → Task 5 (two buttons) + Task 6 (wiring). Modular registry → Task 4. LinkedIn + Job Bank extractors → Task 4 (validated Task 3/4 fixtures). Pre-filled-manual fallback → Task 6. `source`/`source_url` field → Tasks 1, 6, 8. Workspace + results display → Task 7. README source → Task 2. Prompt exclusion → Task 1 (`test_jobs_to_text_excludes_source`). Host permissions, no persistent content script → Task 5. Backward-compatible defaults → Tasks 1, 7 (chip/README guard on missing source).
- **No placeholders:** every code step shows complete code; every run step shows the command + expected result.
- **Type/name consistency:** `SITE_ADAPTERS`/`findAdapter`/`adapter.extract`/`adapter.label`/`adapter.id` used identically in Tasks 4 and 6; `build_readme`/`BundleResult` consistent in Task 2; `source`/`source_url` keys identical across client (Tasks 6-8), server model (Task 1), and README (Task 2); `mjSource`/`mjSourceUrl`/`openManualDialogPrefilled` consistent within Task 6.
- **TDD scope:** server (Tasks 1-2) and extractors (Task 4) are test-first; the chrome-API UI wiring (Tasks 5-8) has no JS unit harness in this project, so it is gated by `node --check` + the manual Chrome checklist (Task 9 Step 3), consistent with the repo's established practice.
