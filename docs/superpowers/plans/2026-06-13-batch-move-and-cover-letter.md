# Batch move-to-destination + on-demand cover letter — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let users move selected jobs to any batch (new, existing, or back to "All jobs") from one dropdown, and generate a cover letter on demand for an already-generated CV from the results page.

**Architecture:** Part A is client-only (one generalized move function + a `<select>` dropdown). Part B exposes the tailored CV JSON from `/generate`, stores it per-result client-side, and adds a stateless `POST /cover-letter` endpoint that re-uses the existing cover-letter render path so the letter matches the CV the user already has.

**Tech Stack:** Chrome MV3 extension (vanilla JS, `chrome.storage.local`), FastAPI + Pydantic server, Jinja2 + `pdflatex`, pytest with the `fake_client` fixture (`server/tests/conftest.py`).

**Spec:** `docs/superpowers/specs/2026-06-13-batch-move-and-cover-letter-design.md`

---

## File structure

- `server/server.py` — extract `render_cover_letter` helper; `/generate` returns `cv_data`; new `/cover-letter` endpoint + `CoverLetterRequest`.
- `server/tests/test_cover_letter_endpoint.py` — **new** — `/cover-letter` behavior.
- `server/tests/test_generate_cv_data.py` — **new** — `/generate` returns `cv_data`.
- `extension/background.js` — store `cv_data` + `settings` in each result.
- `extension/sidepanel.html` — swap the move button for the `move-dest` dropdown; add a results-page error slot.
- `extension/sidepanel.js` — `renderMoveDest`, `moveSelectionToBatch`, dropdown handler, results-page `+ Create cover letter` button + `createCoverLetter` handler.

---

## Task 1: Server — `render_cover_letter` helper + `POST /cover-letter` endpoint

**Files:**
- Create: `server/tests/test_cover_letter_endpoint.py`
- Modify: `server/server.py` (extract helper from `/generate` block at lines ~752–768; add endpoint + request model)

- [ ] **Step 1: Write the failing test**

Create `server/tests/test_cover_letter_endpoint.py`:

```python
"""POST /cover-letter generates a cover-letter PDF on demand from an
already-generated CV (its cv_data) + that group's jobs/settings, so the letter
matches the CV the user already downloaded. tex_to_pdf and proofread are stubbed
so no pdflatex runs and the only model call is the cover-letter body."""
import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def srv(fake_client, monkeypatch):
    import server.server as server_module
    importlib.reload(server_module)
    monkeypatch.setattr(server_module, "client", fake_client)
    monkeypatch.setattr(server_module, "async_client", fake_client)

    async def _no_pdf(tex, out):
        return None

    monkeypatch.setattr(server_module, "tex_to_pdf", _no_pdf)
    monkeypatch.setattr(server_module, "proofread", lambda text, client: text)
    return server_module


CV_DATA = {
    "contact": {
        "name": "Jane Doe", "email": "h@example.com",
        "phone": "+1 555 0100", "location": "Riyadh, SA",
        "github": "github.com/janedoe", "linkedin": "linkedin.com/in/jane-doe",
    },
    "summary": "Recent M.Eng graduate with Python and SQL experience.",
    "experience": [
        {"title": "Analyst", "company": "Acme", "bullets": ["Built dashboards in SQL."]}
    ],
    "skills": [{"category": "Languages", "items": "Python, SQL"}],
    "justification": "x",
}


def test_cover_letter_returns_cl_url(srv, fake_client):
    fake_client.queue_text("Para one.\n\nPara two.")
    client = TestClient(srv.app)
    resp = client.post("/cover-letter", json={
        "cv_data": CV_DATA,
        "jobs": [{"title": "Data Analyst", "company": "Beta",
                  "description": "Need Python and SQL."}],
        "settings": {},
    })
    assert resp.status_code == 200
    cl_url = resp.json()["cl_url"]
    assert cl_url.startswith("/download/cl_") and cl_url.endswith(".pdf")


def test_cover_letter_prompt_uses_supplied_cv(srv, fake_client):
    # The one model call is the cover-letter body; its prompt must be built from
    # the supplied cv_data — proving render_cover_letter used THIS CV.
    fake_client.queue_text("Body.")
    client = TestClient(srv.app)
    resp = client.post("/cover-letter", json={
        "cv_data": CV_DATA,
        "jobs": [{"title": "Data Analyst", "company": "Beta",
                  "description": "Need Python."}],
        "settings": {},
    })
    assert resp.status_code == 200
    prompt = fake_client.last_prompt()
    assert "Recent M.Eng graduate with Python and SQL experience." in prompt
    assert "Built dashboards in SQL." in prompt
    assert fake_client.call_count == 1
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest server/tests/test_cover_letter_endpoint.py -v`
Expected: FAIL — `/cover-letter` returns 404 (endpoint not defined).

- [ ] **Step 3: Add the helper, request model, and endpoint**

In `server/server.py`, **replace** the inline cover-letter block in `generate()` (currently lines ~752–768):

```python
    cl_url = None
    if s.cover_letter:
        # twist_level was already resolved above for the CV prompt; reuse it.
        cl_resp = await async_client.chat.completions.create(
            model="gpt-4.1-mini",
            messages=[{"role": "user", "content": build_cover_letter_prompt(cv_data, jobs_text, twist_level)}]
        )
        cl_body = (cl_resp.choices[0].message.content or "").strip()
        cl_body = await asyncio.to_thread(proofread, cl_body, client)
        cl_path = OUTPUT_DIR / f"cl_{run_id}.pdf"
        await tex_to_pdf(get_cl_tex().render(
            contact=cv_data["contact"],
            paragraphs=[p.strip() for p in cl_body.split("\n\n") if p.strip()],
            today=date.today().strftime("%B %d, %Y"),
            s=s,
        ), cl_path)
        cl_url = f"/download/cl_{run_id}.pdf"
```

with a call to the new helper:

```python
    cl_url = None
    if s.cover_letter:
        cl_url = await render_cover_letter(cv_data, jobs_text, s, run_id)
```

Then add the helper **above** `build_cover_letter_prompt` (anywhere after `tex_to_pdf` and `get_cl_tex` are defined — e.g. just before `@app.post("/generate")`):

```python
async def render_cover_letter(cv_data: dict, jobs_text: str, s: Settings, run_id: str) -> str:
    """Render the cover-letter PDF from an already-generated CV and return its
    /download URL. Shared by /generate (inline) and /cover-letter (on demand) so
    the letter is always written from the exact CV the user has. Self-contained:
    re-resolves twist_level from settings so it works without /generate's locals."""
    _, twist_level = resolve_levels(s)
    cl_resp = await async_client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": build_cover_letter_prompt(cv_data, jobs_text, twist_level)}],
    )
    cl_body = (cl_resp.choices[0].message.content or "").strip()
    cl_body = await asyncio.to_thread(proofread, cl_body, client)
    cl_path = OUTPUT_DIR / f"cl_{run_id}.pdf"
    await tex_to_pdf(get_cl_tex().render(
        contact=cv_data["contact"],
        paragraphs=[p.strip() for p in cl_body.split("\n\n") if p.strip()],
        today=date.today().strftime("%B %d, %Y"),
        s=s,
    ), cl_path)
    return f"/download/cl_{run_id}.pdf"
```

Add the request model next to the other request models (after `GenerateRequest`, ~line 229):

```python
class CoverLetterRequest(BaseModel):
    cv_data: dict
    jobs: List[Job]
    settings: Settings
```

Add the endpoint after the `generate()` function (after line ~775):

```python
@app.post("/cover-letter")
async def cover_letter(req: CoverLetterRequest):
    """On-demand cover letter for a CV that was generated without one. Writes from
    the supplied cv_data (the exact tailored CV the client already has) + that
    group's jobs. A fresh run_id names the PDF; the CV PDF is untouched."""
    jobs_text = jobs_to_text(req.jobs)
    run_id = str(uuid.uuid4())[:8]
    cl_url = await render_cover_letter(req.cv_data, jobs_text, req.settings, run_id)
    return {"cl_url": cl_url}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest server/tests/test_cover_letter_endpoint.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Run the existing cover-letter test to confirm the refactor is clean**

Run: `python -m pytest server/tests/test_cover_letter_prompt.py -v`
Expected: PASS (the prompt builder is unchanged).

- [ ] **Step 6: Commit**

```bash
git add server/server.py server/tests/test_cover_letter_endpoint.py
git commit -m "feat(server): extract render_cover_letter + add /cover-letter endpoint"
```

---

## Task 2: Server — `/generate` returns `cv_data`

**Files:**
- Create: `server/tests/test_generate_cv_data.py`
- Modify: `server/server.py` (the `/generate` return dict, ~line 770)

- [ ] **Step 1: Write the failing test**

Create `server/tests/test_generate_cv_data.py`:

```python
"""/generate returns the tailored CV JSON (cv_data) so the client can request a
cover letter for it later. proofread_cv and tex_to_pdf_fit are stubbed; with the
cover letter off, the only model call is the CV JSON."""
import importlib
import json

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def srv(fake_client, monkeypatch):
    import server.server as server_module
    importlib.reload(server_module)
    monkeypatch.setattr(server_module, "client", fake_client)
    monkeypatch.setattr(server_module, "async_client", fake_client)
    monkeypatch.setattr(server_module, "proofread_cv", lambda cv, client: cv)

    async def _no_fit(cv_data, s, out, jobs_text=""):
        return None

    monkeypatch.setattr(server_module, "tex_to_pdf_fit", _no_fit)
    return server_module


CV_JSON = {
    "contact": {"name": "Jane", "email": "h@example.com"},
    "summary": "S.",
    "experience": [],
    "skills": [],
    "justification": "why",
    "match_scores": [],
}


def test_generate_returns_cv_data(srv, fake_client):
    fake_client.queue_text(json.dumps(CV_JSON))   # the gpt-5.1 CV JSON
    client = TestClient(srv.app)
    resp = client.post("/generate", json={
        "jobs": [{"title": "Data Analyst", "company": "Beta", "description": "Python."}],
        "settings": {"cover_letter": False, "post_match": False},
    })
    assert resp.status_code == 200
    body = resp.json()
    assert body["cv_data"]["summary"] == "S."
    assert body["cv_data"]["contact"]["name"] == "Jane"
    assert body["cl_url"] is None          # cover letter off
    assert fake_client.call_count == 1     # exactly one model call (the CV)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest server/tests/test_generate_cv_data.py -v`
Expected: FAIL — `KeyError: 'cv_data'` (the response has no `cv_data` key).

- [ ] **Step 3: Add `cv_data` to the `/generate` return dict**

In `server/server.py`, change the `generate()` return (currently ~lines 770–775):

```python
    return {
        "cv_url": f"/download/cv_{run_id}.pdf",
        "cl_url": cl_url,
        "justification": cv_data.get("justification", ""),
        "match_scores": cv_data.get("match_scores", []),
    }
```

to:

```python
    return {
        "cv_url": f"/download/cv_{run_id}.pdf",
        "cl_url": cl_url,
        "justification": cv_data.get("justification", ""),
        "match_scores": cv_data.get("match_scores", []),
        "cv_data": cv_data,
    }
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest server/tests/test_generate_cv_data.py -v`
Expected: PASS.

- [ ] **Step 5: Run the full server suite to confirm no regressions**

Run: `python -m pytest server/tests/ -q`
Expected: PASS (all prior tests + the 3 new ones).

- [ ] **Step 6: Commit**

```bash
git add server/server.py server/tests/test_generate_cv_data.py
git commit -m "feat(server): return cv_data from /generate for on-demand cover letters"
```

---

## Task 3: Client — store `cv_data` + `settings` per result (background)

**Files:**
- Modify: `extension/background.js` (the `/generate` call + `out.push` in `runGenerationAll`, lines ~353–354)

- [ ] **Step 1: Capture `cv_data` from the response and store it + settings**

In `extension/background.js`, change these two lines inside `runGenerationAll` (currently ~353–354):

```javascript
        const { cv_url, cl_url, justification, match_scores } = await post("/generate", { jobs: groupJobs, settings: bp.settings });
        out.push({ batch: bp.name, name: group.name, jobs: groupJobs, cv_url, cl_url, justification, match_scores });
```

to:

```javascript
        const { cv_url, cl_url, justification, match_scores, cv_data } = await post("/generate", { jobs: groupJobs, settings: bp.settings });
        out.push({ batch: bp.name, name: group.name, jobs: groupJobs, cv_url, cl_url, justification, match_scores, cv_data, settings: bp.settings });
```

- [ ] **Step 2: Syntax-check**

Run: `node --check extension/background.js`
Expected: no output (exit 0).

- [ ] **Step 3: Commit**

```bash
git add extension/background.js
git commit -m "feat(extension): store cv_data + settings per result for on-demand cover letters"
```

---

## Task 4: Client — move-to-destination dropdown (Part A)

**Files:**
- Modify: `extension/sidepanel.html` (`.batch-actions`, lines ~51–53)
- Modify: `extension/sidepanel.js` (replace `moveSelectionToNewBatch` usage with a generalized helper + dropdown; add `renderMoveDest`; call it from `renderWorkspace`)

- [ ] **Step 1: Swap the button for the dropdown in HTML**

In `extension/sidepanel.html`, replace:

```html
      <div class="batch-actions">
        <button id="btn-add-to-batch" class="btn-secondary">Move selected &rarr; new batch</button>
      </div>
```

with:

```html
      <div class="batch-actions">
        <label class="move-dest-lbl" for="move-dest">Move selected:</label>
        <select id="move-dest" class="move-dest">
          <option value="" disabled selected>Move selected to…</option>
        </select>
      </div>
```

- [ ] **Step 2: Add the `moveSelectionToBatch` helper**

In `extension/sidepanel.js`, add this function immediately after `moveSelectionToNewBatch` (after line ~238):

```javascript
// Move all selected jobs to an existing destination batch (by id). destId "all"
// is the default "All jobs" batch (the "move back" path). New-batch creation goes
// through moveSelectionToNewBatch. A non-default batch emptied by the move is pruned;
// ensureDefaultBatch keeps the single-membership invariant.
async function moveSelectionToBatch(destId) {
  if (!selection.size) return;
  const { batches = [] } = await chrome.storage.local.get("batches");
  for (const b of batches) b.jobIndices = b.jobIndices.filter(i => !selection.has(i));
  const dest = batches.find(b => b.id === destId);
  if (dest) dest.jobIndices.push(...selection);
  await chrome.storage.local.set({ batches: batches.filter(b => b.isDefault || b.jobIndices.length) });
  await ensureDefaultBatch();
  selection.clear(); saveSelection();
}
```

- [ ] **Step 3: Add the `renderMoveDest` populator**

In `extension/sidepanel.js`, add this function just above `renderWorkspace` (before line ~711):

```javascript
// Populate the "Move selected to…" dropdown: + New batch…, All jobs, then each
// user batch. Skipped while the dropdown is focused so it never redraws mid-open.
function renderMoveDest(batches) {
  const sel = document.getElementById("move-dest");
  if (!sel || document.activeElement === sel) return;
  const opts = ['<option value="" disabled selected>Move selected to…</option>',
                '<option value="__new__">+ New batch…</option>'];
  for (const b of (batches || [])) {
    const text = b.isDefault ? "All jobs" : `→ ${b.name}`;
    opts.push(`<option value="${esc(b.id)}">${esc(text)}</option>`);
  }
  sel.innerHTML = opts.join("");
  sel.value = "";
}
```

- [ ] **Step 4: Call `renderMoveDest` from `renderWorkspace`**

In `extension/sidepanel.js`, in `renderWorkspace`, immediately after the `host.innerHTML = batches.map(...).join("");` assignment (the statement ending at line ~758), add:

```javascript
  renderMoveDest(batches);
```

- [ ] **Step 5: Replace the old button handler with the dropdown handler**

In `extension/sidepanel.js`, replace the `btn-add-to-batch` listener (lines ~362–367):

```javascript
  document.getElementById("btn-add-to-batch").addEventListener("click", async () => {
    if (!selection.size) { showError(genError, "Select at least one job first (checkboxes)."); return; }
    const name = prompt("New batch name:", "Batch");
    if (name === null) return;
    await moveSelectionToNewBatch(name.trim() || undefined);
  });
```

with:

```javascript
  document.getElementById("move-dest").addEventListener("change", async function () {
    const dest = this.value;
    if (!dest) return;
    if (!selection.size) { showError(genError, "Select at least one job first (checkboxes)."); this.value = ""; return; }
    if (dest === "__new__") {
      const name = prompt("New batch name:", "Batch");
      if (name !== null) await moveSelectionToNewBatch(name.trim() || undefined);
    } else {
      await moveSelectionToBatch(dest);
    }
    this.value = "";   // reset to placeholder (storage.onChanged re-renders the list)
  });
```

- [ ] **Step 6: Syntax-check**

Run: `node --check extension/sidepanel.js`
Expected: no output (exit 0).

- [ ] **Step 7: Manual verification in Chrome** (record outcome; do not auto-pass)

Reload the unpacked extension, scan/add ≥3 jobs, then verify:
1. Select 2 jobs in "All jobs" → dropdown → `+ New batch…` → name it → both jobs move into the new batch; "All jobs" count drops.
2. Select 1 job in the new batch → dropdown → an existing batch → it moves there.
3. Select that job → dropdown → `All jobs` → it returns to the default batch.
4. Empty a user batch via moves → the batch disappears; no job is lost (total count steady).

- [ ] **Step 8: Commit**

```bash
git add extension/sidepanel.html extension/sidepanel.js
git commit -m "feat(extension): move selected jobs to any batch (new/existing/All jobs) via dropdown"
```

---

## Task 5: Client — "Create cover letter" on the results page (Part B)

**Files:**
- Modify: `extension/sidepanel.html` (add a results-page error slot in `#step-results`)
- Modify: `extension/sidepanel.js` (DOM ref `clError`; `.result-dl` button when no `cl_url`; delegated `resultList` click handler; `createCoverLetter`)

- [ ] **Step 1: Add a results-page error slot in HTML**

In `extension/sidepanel.html`, inside `<section id="step-results">`, add an error div right after `<div id="results-list"></div>`:

```html
      <div id="results-list"></div>
      <div id="cl-error" class="error hidden"></div>
```

- [ ] **Step 2: Add the `clError` DOM ref**

In `extension/sidepanel.js`, add to the DOM refs block (after `const genError ...`, ~line 12):

```javascript
const clError      = document.getElementById("cl-error");
```

- [ ] **Step 3: Render the button when a result has no cover letter**

In `extension/sidepanel.js`, in `renderResults`, replace the `.result-dl` block (lines ~808–811):

```javascript
          <div class="result-dl">
            <a class="dl-btn" href="${API}${r.cv_url}" download>CV</a>
            ${r.cl_url ? `<a class="dl-btn cl" href="${API}${r.cl_url}" download>Cover letter</a>` : ""}
          </div>
```

with:

```javascript
          <div class="result-dl">
            <a class="dl-btn" href="${API}${r.cv_url}" download>CV</a>
            ${r.cl_url
              ? `<a class="dl-btn cl" href="${API}${r.cl_url}" download>Cover letter</a>`
              : `<button class="dl-btn btn-make-cl" data-cv="${esc(r.cv_url)}">+ Create cover letter</button>`}
          </div>
```

- [ ] **Step 4: Add the delegated click handler in the init IIFE**

In `extension/sidepanel.js`, inside the init IIFE near the other listeners (e.g. after the `btn-generate-all` listener, ~line 328), add:

```javascript
  // On-demand cover letter for a single already-generated CV (results page).
  resultList.addEventListener("click", (e) => {
    const mk = e.target.closest(".btn-make-cl");
    if (mk) { createCoverLetter(mk.dataset.cv, mk); }
  });
```

- [ ] **Step 5: Add the `createCoverLetter` function**

In `extension/sidepanel.js`, add this function just after `downloadZip` (after line ~839):

```javascript
// Generate a cover letter on demand for one already-generated CV. Writes from the
// exact CV that produced cvUrl (its cv_data + that group's jobs/settings, stored at
// generation time), so the letter matches the CV the user has. On success we write
// cl_url back into the stored result; storage.onChanged re-renders the row into a
// Cover letter download link. The CV PDF is never touched.
async function createCoverLetter(cvUrl, btn) {
  hideError(clError);
  const { results = [] } = await chrome.storage.local.get("results");
  const r = (results || []).find(x => x.cv_url === cvUrl);
  if (!r) return;
  if (!r.cv_data) { showError(clError, "Re-generate this batch to enable cover letters."); return; }
  btn.disabled = true; btn.textContent = "Writing…";
  try {
    const resp = await fetch(`${API}/cover-letter`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cv_data: r.cv_data, jobs: r.jobs, settings: r.settings || {} }),
    });
    if (!resp.ok) throw new Error(`Server ${resp.status}`);
    const { cl_url } = await resp.json();
    const fresh = (await chrome.storage.local.get("results")).results || [];
    const target = fresh.find(x => x.cv_url === cvUrl);
    if (target) { target.cl_url = cl_url; await chrome.storage.local.set({ results: fresh }); }
    // No manual button reset — the storage write re-renders the row as a download link.
  } catch (e) {
    btn.disabled = false; btn.textContent = "+ Create cover letter";
    showError(clError, "Couldn't create the cover letter — is the server running?");
  }
}
```

- [ ] **Step 6: Syntax-check**

Run: `node --check extension/sidepanel.js`
Expected: no output (exit 0).

- [ ] **Step 7: Manual verification in Chrome** (record outcome; do not auto-pass)

With the server running (`uvicorn server.server:app --reload`) and a real OpenAI key:
1. Make a batch with the **Cover letter** option OFF; Generate → results row shows `[ CV ]` and `[ + Create cover letter ]` (no Cover letter link).
2. Click `+ Create cover letter` → button shows "Writing…" → within a few seconds the row shows `[ Cover letter ]`; downloading it opens a letter whose claims match the CV.
3. A group generated WITH a cover letter shows the `Cover letter` link and no button.
4. Stop the server, click the button on another row → button restores and `#cl-error` shows the "is the server running?" message.

- [ ] **Step 8: Commit**

```bash
git add extension/sidepanel.html extension/sidepanel.js
git commit -m "feat(extension): + Create cover letter on the results page for CVs generated without one"
```

---

## Task 6: Whole-feature verification

**Files:** none (verification only)

- [ ] **Step 1: Server suite green**

Run: `python -m pytest server/tests/ -q`
Expected: PASS (all tests, including the 3 new ones).

- [ ] **Step 2: Client syntax clean**

Run: `node --check extension/sidepanel.js && node --check extension/background.js`
Expected: no output (exit 0).

- [ ] **Step 3: End-to-end click-through** (record outcome)

With server running + key, in Chrome: scan jobs → move jobs across new/existing/All-jobs batches (Task 4 checklist) → generate a batch with cover letter off → add a cover letter from the results page (Task 5 checklist) → confirm the CV PDF is unchanged and the new letter matches it.

- [ ] **Step 4: Update trackers**

Update `todo.md` (note this feature CODE DONE, awaiting Chrome click-through) and overwrite `context.md` with the resume pointer. Commit:

```bash
git add todo.md context.md
git commit -m "docs: record batch-move + on-demand cover-letter feature"
```

---

## Notes for the implementer

- **No JS unit harness for `sidepanel.js`.** It's an IIFE with DOM/`chrome.*` globals (the jsdom tests under `extension/tests/` cover only `page-extractors.js`). Client tasks are verified by `node --check` + the manual checklists, matching every prior extension phase in `todo.md`. Do not invent a harness.
- **GPT-5 models reject `temperature`** — the cover letter uses `gpt-4.1-mini`, which is fine; don't add `temperature` anywhere near `gpt-5.1`/`gpt-5-nano`.
- **`render_cover_letter` re-resolves `twist_level`** from settings on purpose, so `/cover-letter` doesn't depend on `/generate`'s locals. In `/generate` this recomputes the same value already in scope — harmless and keeps the helper standalone.
- **Stateless server.** `cv_data` lives client-side in `chrome.storage.local` and is POSTed back, exactly like `results` → `/bundle`. No server-side run storage is introduced.
