# Group size cap + per-job cover letters — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cap each generated CV group at a per-batch maximum (default 7) by auto-splitting oversized clusters server-side, and let the user generate a separately-tailored cover letter for any specific job in a group — repeatable per job, without getting stuck.

**Architecture:** Server enforces the cap deterministically in `/group` (a pure `_split_oversized` helper run on the model's output) and bundles per-job letters in `/bundle` (a pure `_bundle_job_cl_entries` helper). The whole-group cover letter and the `/cover-letter` endpoint are unchanged — per-job letters reuse `/cover-letter` with a single-job payload. The client adds a per-batch `max_group_size` number input and a per-job cover-letter row in the results view, storing letters in an index-aligned `job_cl_urls` array on each result.

**Tech Stack:** FastAPI + Pydantic + pytest (`server/`); vanilla JS Chrome extension verified with `node --check` (`extension/`).

**Spec:** `docs/superpowers/specs/2026-06-16-group-cap-and-per-job-cover-letters-design.md`

---

## File Structure

- `server/server.py` — `GroupRequest.max_group_size`, `_split_oversized` + clamp + soft prompt hint in `/group`; `BundleResult.job_cl_urls`, `_bundle_job_cl_entries`, README + zip wiring in `/bundle`.
- `server/tests/test_group_size_cap.py` (new) — `_split_oversized` unit tests + `/group` cap/clamp/default endpoint tests.
- `server/tests/test_bundle_job_cover_letters.py` (new) — `_bundle_job_cl_entries` + README per-job-file tests.
- `extension/sidepanel.js` — `DEFAULT_SETTINGS.max_group_size`; number input in `renderBatchOptions`; clamp-read in `readBatchSettings`; per-job rows in `renderResults`; click-handler branches; new `createCoverLetterForJob`.
- `extension/background.js` — pass `max_group_size` to `/group`; initialise `job_cl_urls` per result.
- `extension/sidepanel.css` — styles for the per-job cover-letter rows.

> **Testing note:** Per repo convention, the extension JS (DOM/chrome-API heavy) is not unit-tested; its automated gate is `node --check`, and behaviour is confirmed by the Chrome click-through in Task 5. All server logic is unit-tested with the existing `fake_client` fixture (no network).

---

## Task 1: Server — group size cap in `/group`

**Files:**
- Modify: `server/server.py` (`GroupRequest` at `server.py:227`; `/group` at `server.py:502-528`)
- Test: `server/tests/test_group_size_cap.py` (new)

- [ ] **Step 1: Write the failing tests**

Create `server/tests/test_group_size_cap.py`:

```python
"""Group size cap: /group auto-splits any cluster larger than max_group_size
into sequential '(1)','(2)' chunks. The split is a pure helper so we test it
directly, plus the endpoint clamp/default behaviour with a faked model."""
import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def srv(fake_client, monkeypatch):
    import server.server as server_module
    importlib.reload(server_module)
    monkeypatch.setattr(server_module, "client", fake_client)
    monkeypatch.setattr(server_module, "async_client", fake_client)
    return server_module


def test_split_oversized_splits_into_chunks(srv):
    out = srv._split_oversized([{"name": "Data", "job_indices": list(range(10))}], 7)
    assert out == [
        {"name": "Data (1)", "job_indices": [0, 1, 2, 3, 4, 5, 6]},
        {"name": "Data (2)", "job_indices": [7, 8, 9]},
    ]


def test_split_oversized_passthrough_within_cap(srv):
    groups = [{"name": "Data", "job_indices": [0, 1, 2, 3, 4, 5, 6]}]
    assert srv._split_oversized(groups, 7) == groups


def test_split_oversized_respects_custom_max(srv):
    out = srv._split_oversized([{"name": "G", "job_indices": [0, 1, 2, 3, 4]}], 2)
    assert out == [
        {"name": "G (1)", "job_indices": [0, 1]},
        {"name": "G (2)", "job_indices": [2, 3]},
        {"name": "G (3)", "job_indices": [4]},
    ]


def test_split_oversized_only_splits_oversized(srv):
    out = srv._split_oversized([
        {"name": "A", "job_indices": [0, 1]},
        {"name": "B", "job_indices": [2, 3, 4, 5, 6, 7, 8, 9]},
    ], 7)
    assert out == [
        {"name": "A", "job_indices": [0, 1]},
        {"name": "B (1)", "job_indices": [2, 3, 4, 5, 6, 7, 8]},
        {"name": "B (2)", "job_indices": [9]},
    ]


def test_group_endpoint_caps_group_size(srv, fake_client):
    fake_client.queue_json({"groups": [{"name": "Data", "job_indices": list(range(8))}]})
    client = TestClient(srv.app)
    jobs = [{"title": f"J{i}", "company": "C", "description": "d"} for i in range(8)]
    resp = client.post("/group", json={"jobs": jobs, "max_group_size": 7})
    assert resp.status_code == 200
    groups = resp.json()["groups"]
    assert [g["name"] for g in groups] == ["Data (1)", "Data (2)"]
    assert all(len(g["job_indices"]) <= 7 for g in groups)


def test_group_endpoint_defaults_max_to_7(srv, fake_client):
    fake_client.queue_json({"groups": [{"name": "Data", "job_indices": list(range(9))}]})
    client = TestClient(srv.app)
    jobs = [{"title": f"J{i}", "company": "C", "description": "d"} for i in range(9)]
    resp = client.post("/group", json={"jobs": jobs})  # no max_group_size field
    assert resp.status_code == 200
    assert max(len(g["job_indices"]) for g in resp.json()["groups"]) == 7


def test_group_endpoint_clamps_out_of_range(srv, fake_client):
    fake_client.queue_json({"groups": [{"name": "Data", "job_indices": list(range(20))}]})
    client = TestClient(srv.app)
    jobs = [{"title": f"J{i}", "company": "C", "description": "d"} for i in range(20)]
    resp = client.post("/group", json={"jobs": jobs, "max_group_size": 999})
    assert resp.status_code == 200
    assert max(len(g["job_indices"]) for g in resp.json()["groups"]) == 10  # clamped to 10
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest server/tests/test_group_size_cap.py -v`
Expected: FAIL — `AttributeError: module 'server.server' has no attribute '_split_oversized'` (and 422/200-shape mismatches on the endpoint tests).

- [ ] **Step 3: Add the `max_group_size` field to `GroupRequest`**

In `server/server.py`, change `GroupRequest` (currently `server.py:227-228`):

```python
class GroupRequest(BaseModel):
    jobs: List[Job]
    max_group_size: int = 7
```

- [ ] **Step 4: Add the `_split_oversized` helper**

In `server/server.py`, add this module-level function just above the `/group` endpoint (`@app.post("/group")` at `server.py:502`):

```python
def _split_oversized(groups: list[dict], max_size: int) -> list[dict]:
    """Split any group with more than max_size job_indices into sequential chunks
    named 'Name (1)', 'Name (2)', …. Groups within the cap pass through unchanged
    (original name kept). Order preserved. Pure — no I/O, so it is unit-testable."""
    out: list[dict] = []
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

- [ ] **Step 5: Clamp the max, add the soft prompt hint, and split the model output in `/group`**

In `server/server.py`, edit `group_jobs` (`server.py:502-528`). Add the clamp at the top of the function body, add the hint sentence into the prompt, and replace the final `return json.loads(...)` with a split-and-return. The full updated function:

```python
@app.post("/group")
async def group_jobs(req: GroupRequest):
    max_size = max(1, min(10, req.max_group_size))
    # Cap each description so a few verbose postings can't blow up the prompt.
    GROUP_DESC_CHARS = 600

    def _job_block(i: int, j: Job) -> str:
        head = f"{i}. {j.title} at {j.company}"
        desc = (j.description or "").strip()
        if not desc:
            return head
        snippet = desc[:GROUP_DESC_CHARS]
        return f"{head}\n   {snippet}"

    job_list = "\n".join(_job_block(i, j) for i, j in enumerate(req.jobs))

    resp = await async_client.chat.completions.create(
        model="gpt-5-nano",
        messages=[{"role": "user", "content": f"""Group these jobs by similar role type. Use both the title and the description — two jobs with the same title can be different roles, and two jobs with different titles can be the same role. Keep each group to at most {max_size} jobs; if a role type has more than that, that is fine — they will be split automatically.

{job_list}

Return raw JSON only, no markdown:
{{"groups": [{{"name": "e.g. Data & Analytics", "job_indices": [0, 1]}}]}}

job_indices are 0-based."""}]
    )
    parsed = json.loads(resp.choices[0].message.content or "{}")
    return {"groups": _split_oversized(parsed.get("groups", []) or [], max_size)}
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `python -m pytest server/tests/test_group_size_cap.py -v`
Expected: PASS (7 passed).

- [ ] **Step 7: Run the existing group test to confirm no regression**

Run: `python -m pytest server/tests/test_group_descriptions.py -v`
Expected: PASS (the response is now wrapped through `_split_oversized`, but small in-cap groups are unchanged).

- [ ] **Step 8: Commit**

```bash
git add server/server.py server/tests/test_group_size_cap.py
git commit -m "feat(group): cap group size (default 7) via deterministic server-side split"
```

---

## Task 2: Server — per-job cover letters in the bundle

**Files:**
- Modify: `server/server.py` (`BundleResult` at `server.py:242-248`; `build_readme` at `server.py:912-951`; `/bundle` at `server.py:954-975`)
- Test: `server/tests/test_bundle_job_cover_letters.py` (new)

- [ ] **Step 1: Write the failing tests**

Create `server/tests/test_bundle_job_cover_letters.py`:

```python
"""Per-job cover letters in the bundle: _bundle_job_cl_entries maps each present
job_cl_urls slot to a sanitised '{Group}_{Title}_CoverLetter.pdf' arcname (deduped
on collision), and build_readme lists those files. Both are pure — no filesystem."""
import importlib

import pytest


@pytest.fixture
def srv(fake_client, monkeypatch):
    import server.server as server_module
    importlib.reload(server_module)
    monkeypatch.setattr(server_module, "client", fake_client)
    monkeypatch.setattr(server_module, "async_client", fake_client)
    return server_module


def test_entries_basic(srv):
    r = srv.BundleResult(
        name="Data & Analytics",
        jobs=[{"title": "Data Analyst"}, {"title": "BI Engineer"}],
        cv_url="/download/cv_x.pdf",
        job_cl_urls=["/download/cl_a.pdf", "/download/cl_b.pdf"],
    )
    assert srv._bundle_job_cl_entries(r) == [
        ("Data__Analytics_Data_Analyst_CoverLetter.pdf", "cl_a.pdf"),
        ("Data__Analytics_BI_Engineer_CoverLetter.pdf", "cl_b.pdf"),
    ]


def test_entries_skip_nulls(srv):
    r = srv.BundleResult(
        name="G", jobs=[{"title": "A"}, {"title": "B"}, {"title": "C"}],
        cv_url="/download/cv.pdf",
        job_cl_urls=[None, "/download/cl_b.pdf", None],
    )
    assert srv._bundle_job_cl_entries(r) == [("G_B_CoverLetter.pdf", "cl_b.pdf")]


def test_entries_dedupe_duplicate_titles(srv):
    r = srv.BundleResult(
        name="G", jobs=[{"title": "Analyst"}, {"title": "Analyst"}],
        cv_url="/download/cv.pdf",
        job_cl_urls=["/download/cl_1.pdf", "/download/cl_2.pdf"],
    )
    assert srv._bundle_job_cl_entries(r) == [
        ("G_Analyst_CoverLetter.pdf", "cl_1.pdf"),
        ("G_Analyst_CoverLetter_2.pdf", "cl_2.pdf"),
    ]


def test_entries_empty_when_no_job_cls(srv):
    r = srv.BundleResult(name="G", jobs=[{"title": "A"}], cv_url="/download/cv.pdf")
    assert srv._bundle_job_cl_entries(r) == []


def test_readme_lists_per_job_letters(srv):
    r = srv.BundleResult(
        name="Data", jobs=[{"title": "Analyst", "company": "Acme"}],
        cv_url="/download/cv.pdf", job_cl_urls=["/download/cl_a.pdf"],
    )
    md = srv.build_readme([r])
    assert "`Data_Analyst_CoverLetter.pdf`" in md
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest server/tests/test_bundle_job_cover_letters.py -v`
Expected: FAIL — `BundleResult` has no `job_cl_urls` field (Pydantic ignores it on construct, so `_bundle_job_cl_entries` is undefined → `AttributeError`).

- [ ] **Step 3: Add `job_cl_urls` to `BundleResult`**

In `server/server.py`, edit `BundleResult` (`server.py:242-248`):

```python
class BundleResult(BaseModel):
    name: str
    jobs: List[dict]
    cv_url: str
    cl_url: Optional[str] = None
    job_cl_urls: Optional[List[Optional[str]]] = None
    justification: Optional[str] = None
    match_scores: Optional[List[dict]] = None
```

- [ ] **Step 4: Add the `_bundle_job_cl_entries` helper**

In `server/server.py`, add this module-level function just above `build_readme` (`server.py:912`):

```python
def _bundle_job_cl_entries(result: BundleResult) -> List[tuple]:
    """Return (zip_arcname, source_filename) for each present per-job cover letter.
    Pure — no filesystem. Sanitises the group name and job title the same way the
    CV file is named, and dedups collisions (duplicate titles) with _2, _3, …."""
    entries: List[tuple] = []
    group_safe = re.sub(r"[^\w\s-]", "", result.name).strip().replace(" ", "_")
    used: set = set()
    for i, url in enumerate(result.job_cl_urls or []):
        if not url:
            continue
        title = (result.jobs[i].get("title") if i < len(result.jobs) else "") or f"Job{i + 1}"
        title_safe = re.sub(r"[^\w\s-]", "", title).strip().replace(" ", "_") or f"Job{i + 1}"
        base = f"{group_safe}_{title_safe}_CoverLetter"
        name, n = base, 2
        while name in used:
            name = f"{base}_{n}"
            n += 1
        used.add(name)
        entries.append((f"{name}.pdf", url.split("/")[-1]))
    return entries
```

- [ ] **Step 5: List per-job letters in `build_readme`**

In `server/server.py`, in `build_readme`, extend the `files_note` block (currently `server.py:931-935`):

```python
        readme += "\n**Files:** "
        files_note = f"`{safe}_CV.pdf`"
        if result.cl_url:
            files_note += f", `{safe}_CoverLetter.pdf`"
        for arc, _src in _bundle_job_cl_entries(result):
            files_note += f", `{arc}`"
        readme += files_note + "\n\n"
```

- [ ] **Step 6: Write per-job letters into the zip in `/bundle`**

In `server/server.py`, in the `bundle` endpoint's per-result loop, add the per-job write after the existing `cl_url` block (currently `server.py:968-972`):

```python
            if result.cl_url:
                cl_file = result.cl_url.split("/")[-1]
                cl_path = OUTPUT_DIR / cl_file
                if cl_path.exists():
                    zf.write(cl_path, f"{safe}_CoverLetter.pdf")
            for arc, src in _bundle_job_cl_entries(result):
                p = OUTPUT_DIR / src
                if p.exists():
                    zf.write(p, arc)
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `python -m pytest server/tests/test_bundle_job_cover_letters.py -v`
Expected: PASS (5 passed).

- [ ] **Step 8: Commit**

```bash
git add server/server.py server/tests/test_bundle_job_cover_letters.py
git commit -m "feat(bundle): include per-job cover letters in zip + README"
```

---

## Task 3: Client — `max_group_size` setting + wire to `/group`

**Files:**
- Modify: `extension/sidepanel.js` (`DEFAULT_SETTINGS` at `:146`; `renderBatchOptions` at `:157`; `readBatchSettings` at `:188`)
- Modify: `extension/background.js` (`/group` call at `:343`)

- [ ] **Step 1: Add `max_group_size` to `DEFAULT_SETTINGS`**

In `extension/sidepanel.js`, edit `DEFAULT_SETTINGS` (`:146-150`) — add the field to the last line:

```javascript
const DEFAULT_SETTINGS = {
  linkedin: true, github: true, certifications: true, courses: false, projects: false,
  cover_letter: true, post_match: true, individual_cvs: false, bullets: null,
  keyword_level: 2, twist_level: 2, pages: "1", references_line: false, max_group_size: 7,
};
```

- [ ] **Step 2: Add the number input to `renderBatchOptions`**

In `extension/sidepanel.js`, in `renderBatchOptions`, insert a new row between the closing `</div>` of `.opt-grid` (`:173`) and the first `<div class="opt-slider">` (`:174`):

```javascript
    </div>
    <div class="opt-num">
      <label>Max jobs per group:
        <input type="number" data-f="max_group_size" data-batch="${esic}" min="1" max="10" value="${s.max_group_size}">
      </label>
    </div>
    <div class="opt-slider">
```

(The first and last lines above are the existing `</div>` and `<div class="opt-slider">`; insert the `.opt-num` block between them.)

- [ ] **Step 3: Read + clamp `max_group_size` in `readBatchSettings`**

In `extension/sidepanel.js`, in `readBatchSettings`'s returned object (`:193-201`), add the field after `twist_level`:

```javascript
    keyword_level: +(f("keyword_level")?.value ?? 2),
    twist_level: +(f("twist_level")?.value ?? 2),
    max_group_size: Math.max(1, Math.min(10, +(f("max_group_size")?.value ?? 7))),
    bullets: null,
```

- [ ] **Step 4: Pass `max_group_size` to `/group` in `background.js`**

In `extension/background.js`, edit the `/group` call (`:343`):

```javascript
        const g = await post("/group", { jobs: bp.jobs, max_group_size: (bp.settings && bp.settings.max_group_size) || 7 });
```

- [ ] **Step 5: Syntax-check both files**

Run: `node --check extension/sidepanel.js && node --check extension/background.js`
Expected: no output, exit 0.

- [ ] **Step 6: Commit**

```bash
git add extension/sidepanel.js extension/background.js
git commit -m "feat(workspace): per-batch Max jobs per group control (default 7)"
```

---

## Task 4: Client — per-job cover letter UI + logic

**Files:**
- Modify: `extension/background.js` (result push at `:354`)
- Modify: `extension/sidepanel.js` (`renderResults` at `:839`; click handler at `:347`; add `createCoverLetterForJob`)
- Modify: `extension/sidepanel.css` (new per-job row styles)

- [ ] **Step 1: Initialise `job_cl_urls` on each result in `background.js`**

In `extension/background.js`, edit the result `out.push(...)` (`:354`) to seed the array:

```javascript
        out.push({ batch: bp.name, name: group.name, jobs: groupJobs, cv_url, cl_url, justification, match_scores, cv_data, settings: bp.settings, job_cl_urls: [] });
```

- [ ] **Step 2: Render per-job cover-letter rows in `renderResults`**

In `extension/sidepanel.js`, in `renderResults`, replace the `.result-group-jobs` summary div (`:849-851`):

```javascript
          <div class="result-group-jobs">${r.jobs.map(j =>
            esc(j.title) + (j.source ? ` <span class="job-source">(${esc(j.source)})</span>` : "")
          ).join(" · ")}</div>
```

with a per-job list (each job gets its own cover-letter control):

```javascript
          <div class="result-job-list">${r.jobs.map((j, ji) => {
            const jcl = (r.job_cl_urls || [])[ji];
            const ctrl = jcl
              ? `<a class="dl-btn cl sm" href="${API}${jcl}" download>Cover letter</a>` +
                `<button class="link-btn btn-regen-cl-job" data-cv="${esc(r.cv_url)}" data-job="${ji}">regenerate</button>`
              : `<button class="dl-btn sm btn-make-cl-job" data-cv="${esc(r.cv_url)}" data-job="${ji}">+ Cover letter</button>`;
            return `<div class="result-job">` +
              `<span class="result-job-title">${esc(j.title)}` +
              `${j.source ? ` <span class="job-source">(${esc(j.source)})</span>` : ""}</span>` +
              `${ctrl}</div>`;
          }).join("")}</div>
```

- [ ] **Step 3: Wire the per-job buttons into the click handler**

In `extension/sidepanel.js`, extend the results click handler (`:347-350`) so it also catches the per-job buttons:

```javascript
  resultList.addEventListener("click", (e) => {
    const mk = e.target.closest(".btn-make-cl");
    if (mk) { createCoverLetter(mk.dataset.cv, mk); return; }
    const mkj = e.target.closest(".btn-make-cl-job, .btn-regen-cl-job");
    if (mkj) { createCoverLetterForJob(mkj.dataset.cv, +mkj.dataset.job, mkj); }
  });
```

- [ ] **Step 4: Add the `createCoverLetterForJob` function**

In `extension/sidepanel.js`, add this function directly after `createCoverLetter` (which ends at `:917`):

```javascript
// Generate a cover letter tailored to ONE job in a group. Sends only that job to
// /cover-letter (so the letter is written for that JD alone) and stores the result
// in the index-aligned job_cl_urls slot on the matching result. Each job owns its
// own slot/button, so creating one never clears another — and any can be regenerated.
async function createCoverLetterForJob(cvUrl, jobIdx, btn) {
  hideError(clError);
  const { results = [] } = await chrome.storage.local.get("results");
  const r = (results || []).find(x => x.cv_url === cvUrl);
  if (!r) return;
  if (!r.cv_data) { showError(clError, "Re-generate this batch to enable cover letters."); return; }
  const job = (r.jobs || [])[jobIdx];
  if (!job) return;
  const orig = btn.textContent;
  btn.disabled = true; btn.textContent = "Writing…";
  try {
    const resp = await fetch(`${API}/cover-letter`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cv_data: r.cv_data, jobs: [job], settings: r.settings || {} }),
    });
    if (!resp.ok) throw new Error(`Server ${resp.status}`);
    const { cl_url } = await resp.json();
    const fresh = (await chrome.storage.local.get("results")).results || [];
    const target = fresh.find(x => x.cv_url === cvUrl);
    if (!target) throw new Error("result no longer present");
    if (!Array.isArray(target.job_cl_urls)) target.job_cl_urls = [];
    target.job_cl_urls[jobIdx] = cl_url;
    await chrome.storage.local.set({ results: fresh });
    // No manual button reset — the storage write re-renders the row as a download link.
  } catch (e) {
    btn.disabled = false; btn.textContent = orig;
    showError(clError, "Couldn't create the cover letter — is the server running?");
  }
}
```

- [ ] **Step 5: Add styles for the per-job rows**

In `extension/sidepanel.css`, add after the `.dl-btn.cl` rule (`:189`):

```css
.result-job-list { padding: 4px 10px 8px; display: flex; flex-direction: column; gap: 6px; }
.result-job { display: flex; align-items: center; gap: 8px; }
.result-job-title { flex: 1; font-size: 11px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dl-btn.sm { flex: 0 0 auto; padding: 4px 10px; font-size: 11px; }
.link-btn { flex: 0 0 auto; background: none; border: none; color: var(--accent); font-size: 11px; cursor: pointer; padding: 2px 4px; text-decoration: underline; }
.link-btn:hover { opacity: 0.8; }
```

- [ ] **Step 6: Syntax-check the JS**

Run: `node --check extension/sidepanel.js && node --check extension/background.js`
Expected: no output, exit 0.

- [ ] **Step 7: Commit**

```bash
git add extension/sidepanel.js extension/background.js extension/sidepanel.css
git commit -m "feat(results): per-job tailored cover letters (repeatable, no getting stuck)"
```

---

## Task 5: End-to-end verification (manual)

**Files:** none (verification only)

- [ ] **Step 1: Run the full server test suite**

Run: `python -m pytest server/tests/ -q`
Expected: all pass (including the two new test files and the pre-existing group/cover-letter/bundle tests).

- [ ] **Step 2: Start the server and reload the extension**

Run: `uvicorn server.server:app --reload` (from repo root). Then in `chrome://extensions`, reload the unpacked extension so the new `sidepanel.js`/`background.js`/`sidepanel.css` load.

- [ ] **Step 3: Verify the group cap (split, no jobs lost)**

In a batch with ≥3 clearly-similar jobs, open Options, set **Max jobs per group = 2**, generate. Confirm: the batch produces multiple groups named `… (1)`, `… (2)`, each with ≤2 jobs, and every job appears across the split groups (none dropped).

- [ ] **Step 4: Verify per-job letters do not get stuck (the core assertion)**

In a result group containing ≥2 jobs: click job 1's **+ Cover letter** → it becomes a `Cover letter` download. Then click job 2's **+ Cover letter** → job 2 gets its download **and job 1's link is still present**. Open both PDFs: each is tailored to its own JD.

- [ ] **Step 5: Verify regenerate + whole-group letter still work**

Click **regenerate** on job 1 → it rewrites and still downloads. Confirm the existing group-level **CV** and whole-group **Cover letter** controls behave exactly as before (toggle on → letter present; toggle off → `+ Create cover letter`).

- [ ] **Step 6: Verify the ZIP bundle**

Click **Download ZIP**. Confirm the archive contains the group CV, the whole-group cover letter (if made), and each per-job letter under a distinct `{Group}_{Title}_CoverLetter.pdf` name, and that `README.md` lists them.

- [ ] **Step 7: Real-API smoke (per "validate against real data")**

With the real `OPENAI_API_KEY` loaded, confirm a single-job `/cover-letter` call (via the per-job button in Step 4) produces a letter whose content is specific to that one JD — not a generic group letter. This is the live-API check the unit tests deliberately skip.

---

## Self-Review

- **Spec coverage:** Part A cap → Task 1 (server split + clamp + hint) + Task 3 (per-batch setting + wiring). Part B per-job letters → Task 4 (UI + `createCoverLetterForJob`, reusing `/cover-letter`). Part C bundle → Task 2. Testing/verification → Tasks 1, 2 (unit) + Task 5 (manual + real-API). All spec sections map to a task.
- **Type/name consistency:** `_split_oversized(groups, max_size)`, `_bundle_job_cl_entries(result)`, `max_group_size`, and `job_cl_urls` are used identically in every task that references them. The result object's `job_cl_urls` is initialised in `background.js` (Task 4 Step 1), read in `renderResults` (Step 2) and `createCoverLetterForJob` (Step 4), and consumed by `BundleResult.job_cl_urls` (Task 2). `data-cv`/`data-job` attributes match the handler in Step 3.
- **Placeholder scan:** none — every code/step is concrete.
