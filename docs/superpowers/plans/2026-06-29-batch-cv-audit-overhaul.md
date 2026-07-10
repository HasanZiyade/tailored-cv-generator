# Batch CV Audit Overhaul — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the `batch-cv-audit` pipeline into a multi-stage, multi-subagent pass that (a) enforces relevance-aligned grouping — splitting a job out and regenerating a dedicated CV when a surfaced skill is even slightly irrelevant to a co-grouped job — and (b) actively re-pitches/removes off-domain content, not just blocks fabricated additions.

**Architecture:** A Workflow (Stages 1–3,5: triage → multi-lens audit → two-sided jury → completeness critic) emits *edits* + *split/regen requests*. Deterministic Python then applies edits to existing CVs (`apply_edits`), executes regen requests by calling a newly-factored `server.server.generate_cv_data` for the split-out single job (`regen.py`), compiles both (`compile_cvs`), verifies (`verify`), and reports (`make_readme`). Originals are never overwritten.

**Tech Stack:** Python 3 (FastAPI server, async OpenAI/OpenRouter clients), pytest + a `fake_client` fixture (`server/tests/conftest.py`), the Workflow tool (JS orchestration string built by `gen_workflow.py`), MiKTeX/pdflatex for render.

**Source of truth:** `docs/superpowers/specs/2026-06-29-batch-cv-audit-overhaul-design.md`.

---

## File Structure

**Server (foundation + prevention):**
- `server/server.py` — extract `generate_cv_data(jobs, s) -> dict` from the `/generate` body (lines ~798–854); `/generate` calls it then renders PDF + cover letter. Add the relevance-aligned grouping rule to the `/group` prompt (~line 572).

**Audit pipeline (`tools/batch_audit/`):**
- `paths.py` — add `regen` + `regen_index` layout keys.
- `build_bundles.py` — add `surfaced_skills` to each bundle.
- `gen_workflow.py` — rewrite: new JSON schemas (triage, lens-edits, jury, regen-request, completeness) + new `_wf.js` orchestration.
- `save_findings.py` — pass through the richer per-group result (kept_edits + triage + regen_requests).
- `apply_edits.py` — no new edit *types* (altitude re-pitch = `bullet_rewrite`, noise = `remove_noise`); add safety so unknown keys are ignored. Tests prove bullet-level noise removal + altitude rewrite already apply.
- `regen.py` — NEW: execute regen requests via `generate_cv_data`.
- `compile_cvs.py` — also compile regenerated CVs.
- `verify.py` — add a regenerated-CV honesty/relevance check (immutable guard stays for edited CVs).
- `make_readme.py` — report triage decisions, splits, and regenerations.
- `tests/` — NEW dir for deterministic-backend tests.
- `SKILL.md` — document the new stages + regen step.

**Wiring:**
- `pytest.ini` — add `tools/batch_audit/tests` to `testpaths`.

---

## Phase A — Server foundation

### Task 1: Factor `generate_cv_data` out of `/generate`

**Files:**
- Modify: `server/server.py:798-878` (the `generate` endpoint)
- Test: `server/tests/test_generate_cv_data.py` (add a direct unit test; keep the existing endpoint test)

- [ ] **Step 1: Write the failing unit test**

Add to `server/tests/test_generate_cv_data.py`:

```python
def test_generate_cv_data_is_pure_json(srv, fake_client):
    """generate_cv_data returns cv_data via jd-targets + CV model only (no PDF/cover letter)."""
    import asyncio
    fake_client.queue_json({"must_haves": [], "nice_to_haves": [], "disqualifiers": []})
    fake_client.queue_text(json.dumps(CV_JSON))
    from server.server import Job, Settings
    jobs = [Job(title="Data Analyst", company="Beta", description="Python.")]
    s = Settings(cover_letter=False, post_match=False, keyword_level=0, twist_level=0)
    cv_data = asyncio.run(srv.generate_cv_data(jobs, s))
    assert cv_data["summary"] == "S."
    assert cv_data["contact"]["name"] == "Jane"
    assert fake_client.call_count == 2          # extract_jd_targets + CV JSON, nothing else
```

- [ ] **Step 2: Run it to confirm it fails**

Run: `python -m pytest server/tests/test_generate_cv_data.py::test_generate_cv_data_is_pure_json -v`
Expected: FAIL — `AttributeError: module 'server.server' has no attribute 'generate_cv_data'`.

- [ ] **Step 3: Extract the function**

In `server/server.py`, add this function immediately ABOVE `async def generate` (line ~797). Move the JD-targets → system → CV-model → reconcile → proofread block out of the endpoint verbatim:

```python
async def generate_cv_data(jobs: List[Job], s: Settings) -> dict:
    """Pure tailored-CV-JSON generation, shared by the /generate endpoint and the
    batch-audit regeneration path so both produce identical cv_data. Returns the
    reconciled, proofread cv_data dict. Does NOT render a PDF or cover letter.
    Raises HTTPException(422/502) on token-cap truncation or malformed JSON, exactly
    as the endpoint did."""
    post_match_note   = ("\n- Post-match scoring: yes — after generating the CV, score each provided job against it "
                         "and return the results in the match_scores array.") if s.post_match else ""
    post_match_schema = (',\n  "match_scores": [\n'
                         '    {"title": "...", "company": "...", "score": 74, "matched": ["Python", "SQL"], "missing": ["Terraform"]}\n'
                         '  ]') if s.post_match else ""
    keyword_level, twist_level = resolve_levels(s)
    jd_targets = await asyncio.to_thread(extract_jd_targets,
                                         [j.model_dump() for j in jobs], or_sync)
    system = build_generation_system(
        s, keyword_level, twist_level, post_match_note, post_match_schema, jd_targets
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": build_jobs_xml(jobs)},
    ]
    cv_resp = await async_client.chat.completions.create(
        model=CV_MODEL,
        max_completion_tokens=16384,
        messages=messages,  # type: ignore[arg-type]
        response_format={"type": "json_schema", "json_schema": {
            "name": "tailored_cv", "strict": True,
            "schema": build_cv_schema(s.projects, s.certifications, s.post_match)}},
    )
    cv_choice = cv_resp.choices[0] if cv_resp.choices else None
    if cv_choice is not None and getattr(cv_choice, "finish_reason", None) == "length":
        raise HTTPException(
            422,
            "CV generation hit the token limit before finishing. Lower 'Max jobs "
            "per group' for this batch (or turn off some sections), then retry.",
        )
    try:
        cv_data = json.loads((cv_choice.message.content if cv_choice else None) or "{}")
    except json.JSONDecodeError:
        raise HTTPException(
            502,
            "The CV model returned malformed JSON for this group — retry, or reduce "
            "the number of jobs in this group.",
        )
    profile = await get_candidate_profile()
    cv_data = await asyncio.to_thread(
        reconcile_skills, cv_data, jd_targets, profile, CANDIDATE_SKILLS,
        keyword_level, twist_level, or_sync)
    cv_data = await asyncio.to_thread(proofread_cv, cv_data, or_sync)
    return cv_data
```

- [ ] **Step 4: Make the endpoint call it**

Replace the body of `async def generate` (everything from `s = req.settings` down to the line before `cv_render = copy.deepcopy(cv_data)`) with:

```python
async def generate(req: GenerateRequest):
    s = req.settings
    jobs_text = jobs_to_text(req.jobs)
    cv_data = await generate_cv_data(req.jobs, s)
```

Leave the rest of the endpoint (the `cv_render` deep-copy + skills-join, `run_id`, `tex_to_pdf_fit`, cover letter, return dict) exactly as-is.

- [ ] **Step 5: Run the new test + the existing endpoint test + full server suite**

Run: `python -m pytest server/tests/test_generate_cv_data.py -v`
Expected: both `test_generate_returns_cv_data` and `test_generate_cv_data_is_pure_json` PASS.

Run: `python -m pytest server/tests -q`
Expected: the whole suite passes (the refactor is behavior-preserving).

- [ ] **Step 6: Commit**

```bash
git add server/server.py server/tests/test_generate_cv_data.py
git commit -m "refactor(server): factor generate_cv_data out of /generate for reuse"
```

### Task 2: Add the relevance-aligned grouping rule to the `/group` prompt

**Files:**
- Modify: `server/server.py:~572` (the `/group` user prompt string)
- Test: `server/tests/test_group_descriptions.py` (add an assertion the rule is present)

- [ ] **Step 1: Write the failing test**

Add to `server/tests/test_group_descriptions.py`:

```python
def test_group_prompt_has_relevance_alignment_rule():
    """The /group prompt must instruct relevance-aligned grouping (split when a
    required skill is even slightly irrelevant to a co-grouped job)."""
    import server.server as S
    src = __import__("inspect").getsource(S.group)
    low = src.lower()
    assert "benefit" in low and "irrelevant" in low and "separate group" in low
```

(If `/group`'s prompt is built in a helper rather than inline in `group`, point `getsource` at that helper instead — grep `def group` / `Group these jobs` to confirm; the assertion content stays the same.)

- [ ] **Step 2: Run it to confirm it fails**

Run: `python -m pytest server/tests/test_group_descriptions.py::test_group_prompt_has_relevance_alignment_rule -v`
Expected: FAIL — the strings are not yet present.

- [ ] **Step 3: Add the rule to the prompt**

In `server/server.py`, find the `/group` prompt (the f-string starting `Group these jobs by similar role type.` ~line 572). Append this paragraph to that prompt text, after the existing anti-catch-all rule:

```
\n\nRELEVANCE-ALIGNED GROUPING: two jobs belong in the same group ONLY if every skill or keyword that one job would force onto the shared CV is at least somewhat relevant to — something the other job would benefit from, use, or value seeing. If a required skill is even slightly irrelevant to a co-grouped job, that is the signal they should NOT share a CV: put them in separate groups. A precise smaller group beats a loose group that drags an irrelevant skill onto a posting that has no use for it.
```

- [ ] **Step 4: Run the test**

Run: `python -m pytest server/tests/test_group_descriptions.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/server.py server/tests/test_group_descriptions.py
git commit -m "feat(group): relevance-aligned grouping rule in /group prompt"
```

---

## Phase B — Audit data + regeneration foundation

### Task 3: Enrich bundles with `surfaced_skills`

**Files:**
- Modify: `tools/batch_audit/build_bundles.py:71-80` (bundle dict assembly)
- Test: `tools/batch_audit/tests/test_build_bundles_enrich.py` (NEW)
- Modify: `pytest.ini` (add tools test path — done once here)

- [ ] **Step 1: Wire the tools test path**

Edit `pytest.ini` so it reads:

```ini
[pytest]
pythonpath = .
testpaths = server/tests tools/batch_audit/tests
python_files = test_*.py
```

Create empty file `tools/batch_audit/tests/__init__.py`.

- [ ] **Step 2: Write the failing test**

Create `tools/batch_audit/tests/test_build_bundles_enrich.py`:

```python
from tools.batch_audit.build_bundles import surfaced_skills


def test_surfaced_skills_flattens_all_skill_items():
    cv = {"skills": [
        {"category": "Languages", "items": ["Python", "SQL"]},
        {"category": "Web", "items": ["TypeScript", "Next.js"]},
    ]}
    assert surfaced_skills(cv) == ["Python", "SQL", "TypeScript", "Next.js"]


def test_surfaced_skills_handles_comma_string_items():
    cv = {"skills": [{"category": "Web", "items": "TypeScript, Next.js"}]}
    assert surfaced_skills(cv) == ["TypeScript", "Next.js"]


def test_surfaced_skills_empty_when_no_skills():
    assert surfaced_skills({}) == []
    assert surfaced_skills({"skills": None}) == []
```

- [ ] **Step 3: Run it to confirm it fails**

Run: `python -m pytest tools/batch_audit/tests/test_build_bundles_enrich.py -v`
Expected: FAIL — `ImportError: cannot import name 'surfaced_skills'`.

- [ ] **Step 4: Implement + wire into the bundle**

In `tools/batch_audit/build_bundles.py`, add near the top (after imports):

```python
def surfaced_skills(cv: dict) -> list[str]:
    """The flat list of skill items the CV currently surfaces — the union the
    triage agent checks for relevance against each co-grouped job."""
    out = []
    for c in (cv or {}).get("skills") or []:
        items = c.get("items")
        if isinstance(items, str):
            items = [x.strip() for x in items.split(",") if x.strip()]
        for it in items or []:
            if it and it not in out:
                out.append(it)
    return out
```

Then in the bundle dict (line ~71), add the key:

```python
        bundle = {
            "index": i, "group_name": r.get("name"), "slug": slug, "orig_pdf": orig_pdf,
            "settings": r.get("settings") or {}, "cv_data": r.get("cv_data"),
            "match_scores": r.get("match_scores"), "jobs": jobs_b,
            "surfaced_skills": surfaced_skills(r.get("cv_data") or {}),
        }
```

- [ ] **Step 5: Run the test**

Run: `python -m pytest tools/batch_audit/tests/test_build_bundles_enrich.py -v`
Expected: PASS (3 tests).

- [ ] **Step 6: Commit**

```bash
git add pytest.ini tools/batch_audit/tests/__init__.py tools/batch_audit/tests/test_build_bundles_enrich.py tools/batch_audit/build_bundles.py
git commit -m "feat(audit): surface CV skills in bundles for relevance triage"
```

### Task 4: Regeneration module (`regen.py`)

**Files:**
- Modify: `tools/batch_audit/paths.py:29-47` (add `regen`, `regen_index` keys)
- Create: `tools/batch_audit/regen.py`
- Test: `tools/batch_audit/tests/test_regen.py` (NEW)

- [ ] **Step 1: Add layout keys**

In `tools/batch_audit/paths.py`, inside the dict returned by `layout`, add:

```python
        "regen": work / "regen",
        "regen_index": work / "regen_index.json",
```

- [ ] **Step 2: Write the failing test**

Create `tools/batch_audit/tests/test_regen.py`:

```python
import asyncio, json
import tools.batch_audit.regen as regen


def test_regen_one_calls_generator_and_writes_file(tmp_path, monkeypatch):
    captured = {}

    async def fake_generate(jobs, s):
        captured["jobs"] = jobs
        captured["pages"] = s.pages
        return {"summary": "Coordinator CV", "skills": [], "experience": [], "contact": {}}

    monkeypatch.setattr(regen, "generate_cv_data", fake_generate)
    L = {"regen": tmp_path / "regen"}
    req = {"k": 0, "parent_index": 17, "slug": "TK_Elevator_Project_Coordinator_REGEN",
           "job": {"title": "Project Coordinator", "company": "Acme Elevator",
                   "description": "Coordinate projects.", "source_url": "http://x"},
           "settings": {"pages": "1", "twist_level": 3, "keyword_level": 2}}
    out = asyncio.run(regen.regen_one(L, req))
    assert out["ok"] is True
    assert captured["jobs"][0].title == "Project Coordinator"
    written = json.loads((tmp_path / "regen" / "00.json").read_text(encoding="utf-8"))
    assert written["summary"] == "Coordinator CV"
```

- [ ] **Step 3: Run it to confirm it fails**

Run: `python -m pytest tools/batch_audit/tests/test_regen.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'tools.batch_audit.regen'`.

- [ ] **Step 4: Implement `regen.py`**

Create `tools/batch_audit/regen.py`:

```python
"""Step 4b — execute the workflow's regen_requests: for each job split out of an
incoherent group, regenerate a dedicated single-job CV via the real server
generation core (generate_cv_data) and write it to audit_work/<batch>/regen/NN.json.
A regen_index.json records {k, parent_index, slug, job, settings} for compile/verify/report.

Usage:  python -m tools.batch_audit.regen <batch>
"""
from __future__ import annotations
import asyncio, json, sys

from tools.batch_audit.paths import layout
from server.server import Job, Settings, generate_cv_data  # noqa: E402


def _settings(raw: dict) -> Settings:
    fields = set(Settings.model_fields)
    clean = {k: v for k, v in (raw or {}).items() if k in fields}
    clean.setdefault("pages", "1")
    return Settings(**clean)


async def regen_one(L: dict, req: dict) -> dict:
    L["regen"].mkdir(parents=True, exist_ok=True)
    job = Job(**{k: req["job"].get(k) for k in ("title", "company", "description", "source_url")})
    s = _settings(req.get("settings") or {})
    try:
        cv_data = await generate_cv_data([job], s)
    except Exception as ex:
        return {"k": req["k"], "ok": False, "error": repr(ex), "slug": req.get("slug")}
    (L["regen"] / f"{req['k']:02d}.json").write_text(
        json.dumps(cv_data, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"k": req["k"], "ok": True, "slug": req["slug"], "parent_index": req["parent_index"],
            "job": req["job"], "settings": req.get("settings") or {}}


def collect_requests(findings: list[dict]) -> list[dict]:
    """Flatten per-group regen_requests into a numbered list (k = global index)."""
    reqs, k = [], 0
    for f in findings:
        for r in (f.get("regen_requests") or []):
            slug_base = (r.get("job", {}).get("title") or f"group{f['index']}").strip()
            slug = __import__("re").sub(r"\W+", "_", slug_base) + "_REGEN"
            reqs.append({"k": k, "parent_index": f["index"], "slug": slug,
                         "job": r["job"], "settings": r.get("settings") or {}})
            k += 1
    return reqs


async def main_async(batch: str) -> int:
    L = layout(batch)
    if L["regen"].exists():
        for p in L["regen"].glob("*.json"):
            p.unlink()
    findings = json.loads(L["findings"].read_text(encoding="utf-8"))
    if isinstance(findings, dict):
        findings = findings.get("results") or findings.get("findings") or []
    reqs = collect_requests(findings)
    print(f"[{batch}] regen requests: {len(reqs)}")
    index = []
    for req in reqs:                      # sequential: each is a heavy gpt-5.1 call
        r = await regen_one(L, req)
        print("  ", r)
        if r.get("ok"):
            index.append(r)
    L["regen_index"].write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[{batch}] regenerated CVs: {len(index)}")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python -m tools.batch_audit.regen <batch>"); return 2
    return asyncio.run(main_async(sys.argv[1]))


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Run the test**

Run: `python -m pytest tools/batch_audit/tests/test_regen.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add tools/batch_audit/paths.py tools/batch_audit/regen.py tools/batch_audit/tests/test_regen.py
git commit -m "feat(audit): regen module — rebuild a dedicated CV for split-out jobs"
```

---

## Phase C — Workflow orchestration

### Task 5: Rewrite `gen_workflow.py` (schemas + multi-stage `_wf.js`)

**Files:**
- Modify: `tools/batch_audit/gen_workflow.py` (full rewrite of schemas, prompts, and the `_wf.js` template)
- Test: `tools/batch_audit/tests/test_gen_workflow.py` (NEW — structural validation)

- [ ] **Step 1: Write the failing structural test**

Create `tools/batch_audit/tests/test_gen_workflow.py`:

```python
import json, re
from tools.batch_audit import gen_workflow as G


def test_schemas_are_valid_json_schema_objects():
    for sch in (G.TRIAGE_SCHEMA, G.AUDIT_SCHEMA, G.VERIFY_SCHEMA):
        assert sch["type"] == "object" and "properties" in sch


def test_triage_schema_has_coherence_and_route():
    props = G.TRIAGE_SCHEMA["properties"]
    assert "coherence" in props and "route" in props and "regen_requests" in props


def test_verify_head_default_approves_removals():
    low = G.VERIFY_HEAD.lower()
    assert "default-approve" in low or "default approve" in low
    assert "removal" in low or "noise" in low


def test_emitted_wf_js_parses_and_has_stages(tmp_path, monkeypatch):
    # Minimal fake index so main() can render _wf.js without a real batch.
    from tools.batch_audit import paths
    idx = [{"index": 0, "slug": "x", "group_name": "g", "n_jobs": 1,
            "bundle": str(tmp_path / "0.json")}]
    L = {"index": tmp_path / "index.json", "master": tmp_path / "M.md",
         "guidelines": tmp_path / "G.md", "work": tmp_path, "wf": tmp_path / "_wf.js"}
    (tmp_path / "index.json").write_text(json.dumps(idx), encoding="utf-8")
    (tmp_path / "M.md").write_text("master", encoding="utf-8")
    (tmp_path / "G.md").write_text("guide", encoding="utf-8")
    monkeypatch.setattr(G, "layout", lambda b: L)
    assert G.main("testbatch") == 0
    js = (tmp_path / "_wf.js").read_text(encoding="utf-8")
    for needle in ("phase: 'Triage'", "phase: 'Audit'", "phase: 'Verify'",
                   "regen_requests", "export const meta"):
        assert needle in js
```

- [ ] **Step 2: Run it to confirm it fails**

Run: `python -m pytest tools/batch_audit/tests/test_gen_workflow.py -v`
Expected: FAIL — `TRIAGE_SCHEMA` does not exist yet / `_wf.js` lacks the stage phases.

- [ ] **Step 3: Add the new schemas**

In `tools/batch_audit/gen_workflow.py`, ADD these schema constants. Keep `EDIT_ITEM`, `AUDIT_SCHEMA`, and `VERIFY_SCHEMA` exactly as they are — the four lenses all return `AUDIT_SCHEMA` (each edit conforms to `EDIT_ITEM`); the lens is tracked by the agent's **label**, not stored inside the edit (`EDIT_ITEM` is `additionalProperties: False`, so no `lens` key may be added to it):

```python
TRIAGE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["index", "slug", "per_job", "surfaced_skills", "coherence", "route", "regen_requests"],
    "properties": {
        "index": {"type": "integer"},
        "slug": {"type": "string"},
        "surfaced_skills": {"type": "array", "items": {"type": "string"}},
        "per_job": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["title", "company", "fit", "reasons"],
            "properties": {
                "title": {"type": "string"}, "company": {"type": "string"},
                "fit": {"type": "string", "enum": ["good", "weak", "wrong_base"]},
                "reasons": {"type": "string"}}}},
        "coherence": {"type": "object", "additionalProperties": False,
            "required": ["coherent", "violations"],
            "properties": {
                "coherent": {"type": "boolean"},
                "violations": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["skill", "irrelevant_to_title", "irrelevant_to_company", "explanation"],
                    "properties": {
                        "skill": {"type": "string"},
                        "irrelevant_to_title": {"type": "string"},
                        "irrelevant_to_company": {"type": "string"},
                        "explanation": {"type": "string"}}}}}},
        "route": {"type": "string", "enum": ["clean", "edit_only", "split_regenerate"]},
        "regen_requests": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["job", "why"],
            "properties": {
                "job": {"type": "object", "additionalProperties": False,
                    "required": ["title", "company", "description", "source_url"],
                    "properties": {
                        "title": {"type": "string"}, "company": {"type": "string"},
                        "description": {"type": "string"}, "source_url": {"type": "string"}}},
                "why": {"type": "string"}}}},
    },
}
```

- [ ] **Step 4: Replace the prompt heads + RULES**

Replace `RULES`, `AUDIT_HEAD`, and `VERIFY_HEAD` with versions that (i) make altitude/relevance a first-class goal, (ii) make the skeptic two-sided, and (iii) add the triage head. Set them to:

```python
RULES = (
    "- TRUTH FLOOR (inviolable): never invent or alter an employer, title, project, degree, "
    "certification, date, duration, metric, percentage, dollar, headcount, or scale. Never claim "
    "seniority/ownership/scope the candidate did not have. Never list a tool with zero basis in MasterCV.\n"
    "- DEFENSIBILITY: the candidate must explain every claim in an interview without backpedalling. "
    "Transferable tools only within the SAME family; entry-level/quickly-learnable same-family tools ARE claimable.\n"
    "- ALTITUDE/RELEVANCE (first-class): pitch each bullet to the dominant role family of THIS posting. On a CV "
    "whose family is NOT software/web/data, deep implementation jargon is noise the same way an off-domain tool is: "
    "database internals (\"BCNF\", table/column/row counts, \"row-level security\", \"ORM\"), web/backend stacks "
    "(Next.js, React, Supabase, Drizzle, Stripe, Sentry, Resend, Vercel), or a Spark/Databricks/warehouse build on a "
    "non-data CV. RE-PITCH the same real work at the role's altitude; do NOT delete the experience. Keep this detail "
    "only when the role family IS software/web/data.\n"
    "- RELEVANCE-ALIGNED GROUPING: a skill that one posting forces onto a shared CV must be at least somewhat relevant "
    "to (benefit/used by/valued-by) every co-grouped job. If a surfaced skill is even slightly irrelevant to a "
    "co-grouped job, that job should not have shared this CV -> propose splitting it out for regeneration.\n"
    "- DESIGN: when the master CV shows genuine hands-on web/product/visual design work, a named design tool in the same family (Figma, UX, "
    "front-end/web design) may be claimed on defensible transfer grounds when the posting touches product, design, web, marketing, or UX work."
)

TRIAGE_HEAD = (
    "You are doing FIT & COHERENCE TRIAGE on ONE already-generated CV that was tailored for a GROUP of job postings. "
    "Read the bundle file (cv_data, jobs[].description, surfaced_skills, match_scores) and MasterCV.md.\n\n"
    "For EACH job in the group, judge fit of the base CV: good / weak / wrong_base.\n"
    "Then apply RELEVANCE-ALIGNED GROUPING: for every skill in surfaced_skills, ask whether each job in the group "
    "would benefit from, use, or value it. A skill even SLIGHTLY irrelevant to a job is a VIOLATION (record skill + "
    "which job + why). If there are no violations, coherence.coherent=true.\n"
    "If a job's fit is wrong_base, OR a violation pins an irrelevant skill to it, that job must be SPLIT OUT: add a "
    "regen_request with the job's full {title, company, description, source_url} (copy description verbatim from the "
    "bundle) and a one-line why. The coherent remainder keeps its CV (it goes to the edit lenses).\n"
    "route = 'clean' (good fit, coherent, no edits obvious), 'edit_only' (coherent but needs altitude/keyword/ATS "
    "edits), or 'split_regenerate' (>=1 regen_request). Honesty caps everything; when unsure whether a skill is "
    "irrelevant, do NOT split (prefer edit)."
)
```

Then update `AUDIT_HEAD` (keep its STEP 1/STEP 3 structure) by REPLACING its STEP 2 with the two-part scan — keyword gaps AND active altitude/noise — i.e. insert this as STEP 2b (the earlier altitude edits to AUDIT_HEAD are superseded by this):

```python
    # (append to AUDIT_HEAD, after the existing STEP 2 paragraph)
    "STEP 2b — ACTIVELY scan for off-domain noise and wrong altitude (this is the axis to be AGGRESSIVE on; a "
    "removal/altitude-fix cannot create an over-claim). On a CV whose dominant family is non-software/web/data, flag "
    "deep web/DB jargon (Acme Docs's '19-table BCNF database', Drizzle, Supabase, row-level security, Stripe, "
    "Next.js) and big-data stacks. Prefer a bullet_rewrite that re-pitches the SAME work at the role's altitude; use "
    "remove_noise only when a bullet has no on-domain value. Never delete the experience; re-describe it. If the role "
    "family IS software/web/data, leave the detail.\n\n"
```

Replace `VERIFY_HEAD` with the two-sided skeptic (this is the version that fixes the "timid" failure):

```python
VERIFY_HEAD = (
    "You are a strict skeptic reviewing proposed edits BEFORE they apply. Posture is TWO-SIDED.\n"
    "DEFAULT-REJECT additions/claim-changes (skill_add, bullet_add, claim-adding bullet_rewrite, summary_edit): "
    "approve only if clearly truthful, interview-defensible, conservative, and match-improving.\n"
    "DEFAULT-APPROVE removals and altitude re-pitches (remove_noise; bullet_rewrite that only strips off-domain "
    "jargon and re-pitches the same real work): they cannot manufacture an over-claim. Reject one ONLY if it (a) "
    "deletes genuinely on-domain, match-relevant content, (b) smuggles in a NEW claim, or (c) removes an "
    "employer/title/date/the experience itself.\n"
    "Read the bundle file + MasterCV.md. Judge each edit on: TRUTH (a removal needs no grounding), HARD-NEVER "
    "(no invented employer/title/project/degree/cert/date/metric/scope/zero-basis tool), DEFENSIBILITY (same-family "
    "transfers only), CONSERVATISM (claim-edits only — never reject a removal for being 'too much'), RELEVANCE "
    "(claim-adds must serve THIS posting; removals must not strip on-domain content).\n"
    "Return kept_edits (you MAY tighten new_text but keep type/target/current_text), rejected=[{summary, reason}], "
    "notes. Default-reject added claims; default-approve noise-removal and altitude rewrites."
)
```

- [ ] **Step 5: Rewrite the `_wf.js` template**

Replace the `js = f"""..."""` block in `main` so the workflow runs Triage → (route) → multi-lens Audit → Jury → Completeness, and carries `regen_requests` straight through from triage to the per-group result. Use this template (note doubled braces for the f-string):

```python
    js = f"""export const meta = {{
  name: 'batch-cv-audit-v2',
  description: 'Triage + relevance-aligned grouping + multi-lens audit + two-sided jury for {batch}',
  phases: [
    {{ title: 'Triage', detail: 'fit + relevance-aligned coherence; emit splits' }},
    {{ title: 'Audit', detail: 'multi-lens edits (altitude, keyword, truth, ATS)' }},
    {{ title: 'Verify', detail: 'two-sided jury: reject fabricated adds, approve noise removal' }},
  ],
}}

const MASTER = {json.dumps(master)};
const GUIDE = {json.dumps(guide)};
const ITEMS = {json.dumps(items, ensure_ascii=False)};
const TRIAGE_SCHEMA = {json.dumps(TRIAGE_SCHEMA)};
const AUDIT_SCHEMA = {json.dumps(AUDIT_SCHEMA)};
const VERIFY_SCHEMA = {json.dumps(VERIFY_SCHEMA)};
const RULES = {json.dumps(RULES, ensure_ascii=False)};
const TRIAGE_HEAD = {json.dumps(TRIAGE_HEAD, ensure_ascii=False)};
const AUDIT_HEAD = {json.dumps(AUDIT_HEAD, ensure_ascii=False)};
const VERIFY_HEAD = {json.dumps(VERIFY_HEAD, ensure_ascii=False)};

const FILES = (it) => "\\n\\nFILES TO READ:\\n- Bundle: " + it.bundle + "\\n- Master CV: " + MASTER;

log('{batch} audit v2: ' + ITEMS.length + ' CVs');

const results = await pipeline(
  ITEMS,
  // Stage 1 — triage
  (it) => agent(TRIAGE_HEAD + FILES(it) + "\\n\\nGROUP: " + it.group_name + "\\n\\nRULES:\\n" + RULES,
                {{ label: 'triage:' + it.slug, phase: 'Triage', schema: TRIAGE_SCHEMA }})
            .then(t => ({{ it, triage: t }})),
  // Stage 2 — multi-lens audit (only if not 'clean'); merge lens edits
  async ({{ it, triage }}) => {{
    const regen = (triage && triage.regen_requests) || [];
    if (triage && triage.route === 'clean') {{
      return {{ index: it.index, slug: it.slug, group_name: it.group_name, needs_edit: false,
               assessment: 'triage: clean', triage, regen_requests: regen, kept_edits: [], rejected: [] }};
    }}
    const LENSES = ['altitude/relevance', 'keyword-gap', 'truth/consistency', 'ATS/recruiter-fit'];
    const lensEdits = await parallel(LENSES.map(lens => () =>
      agent(AUDIT_HEAD + FILES(it) + "\\n\\nLENS FOCUS: " + lens + "\\n\\nGROUP: " + it.group_name +
            "\\n\\nRULES:\\n" + RULES,
            {{ label: 'audit:' + lens.split('/')[0] + ':' + it.slug, phase: 'Audit', schema: AUDIT_SCHEMA }})
        .then(a => (a && a.edits) || [])));
    const edits = lensEdits.filter(Boolean).flat();
    return {{ it, triage, regen, edits }};
  }},
  // Stage 3 — two-sided jury (skip if already finalized or no edits)
  async (prev) => {{
    if (prev.needs_edit === false) return prev;       // clean passthrough
    const {{ it, triage, regen, edits }} = prev;
    if (!edits || edits.length === 0) {{
      return {{ index: it.index, slug: it.slug, group_name: it.group_name, needs_edit: false,
               assessment: 'triage: ' + (triage ? triage.route : '?') + '; no lens edits',
               triage, regen_requests: regen, kept_edits: [], rejected: [] }};
    }}
    const v = await agent(VERIFY_HEAD + FILES(it) + "\\n\\nGROUP: " + it.group_name +
                          "\\n\\nPROPOSED EDITS (JSON):\\n" + JSON.stringify(edits, null, 2) +
                          "\\n\\nRULES:\\n" + RULES,
                          {{ label: 'verify:' + it.slug, phase: 'Verify', schema: VERIFY_SCHEMA }});
    return {{ index: it.index, slug: it.slug, group_name: it.group_name, needs_edit: true,
             assessment: triage ? ('route=' + triage.route) : 'audited',
             triage, regen_requests: regen,
             proposed_count: edits.length,
             kept_edits: (v && v.kept_edits) || [], rejected: (v && v.rejected) || [] }};
  }}
);

return {{ results: results.filter(Boolean) }};
"""
```

(The completeness-critic loop from the spec is deferred to Task 5b below to keep this task reviewable; the core two-sided, multi-lens, triage-driven pipeline lands here.)

- [ ] **Step 6: Run the structural test + confirm JS is parseable**

Run: `python -m pytest tools/batch_audit/tests/test_gen_workflow.py -v`
Expected: PASS (all 4 tests).

- [ ] **Step 7: Commit**

```bash
git add tools/batch_audit/gen_workflow.py tools/batch_audit/tests/test_gen_workflow.py
git commit -m "feat(audit): triage + multi-lens + two-sided jury workflow"
```

### Task 5b: Add the completeness-critic loop

**Files:**
- Modify: `tools/batch_audit/gen_workflow.py` (add a critic stage after the jury)
- Test: `tools/batch_audit/tests/test_gen_workflow.py` (assert the critic phase is present)

- [ ] **Step 1: Add the failing assertion**

Append to `test_emitted_wf_js_parses_and_has_stages` the needle check (add to the loop's tuple):

```python
                   "phase: 'Completeness'",
```

- [ ] **Step 2: Run to confirm it fails**

Run: `python -m pytest tools/batch_audit/tests/test_gen_workflow.py::test_emitted_wf_js_parses_and_has_stages -v`
Expected: FAIL — no `phase('Completeness')` in the emitted JS.

- [ ] **Step 3: Add the critic constant + meta phase + stage**

Add a `COMPLETENESS_HEAD` constant:

```python
COMPLETENESS_HEAD = (
    "You are a completeness critic. Given the bundle (cv_data + JD(s)) and the edits already kept, ask: what did we "
    "MISS — an off-domain bullet still at the wrong altitude, a clear JD must-have not surfaced, an over-claim left "
    "in? Return ONLY genuinely new, defensible findings as edits (same EDIT_ITEM shape). Empty if nothing material. "
    "Honesty caps everything."
)
```

Add `{{ title: 'Completeness', detail: 'critic: what did we miss' }}` to `meta.phases`, add `const COMPLETENESS_HEAD = {json.dumps(COMPLETENESS_HEAD, ensure_ascii=False)};`, and after the jury returns in Stage 3, run one critic pass whose new findings go through the same jury once and merge into `kept_edits`. Implement as a 4th pipeline stage:

```python
  ,
  // Stage 4 — completeness critic (one bounded pass)
  async (prev) => {{
    if (prev.needs_edit === false) return prev;
    const it = {{ index: prev.index, slug: prev.slug, group_name: prev.group_name,
                 bundle: ITEMS.find(x => x.index === prev.index).bundle }};
    const extra = await agent(COMPLETENESS_HEAD + FILES(it) +
        "\\n\\nALREADY KEPT:\\n" + JSON.stringify(prev.kept_edits, null, 2) + "\\n\\nRULES:\\n" + RULES,
        {{ label: 'critic:' + prev.slug, phase: 'Completeness', schema: AUDIT_SCHEMA }});
    const more = (extra && extra.edits) || [];
    if (more.length === 0) return prev;
    const v = await agent(VERIFY_HEAD + FILES(it) + "\\n\\nPROPOSED EDITS (JSON):\\n" +
        JSON.stringify(more, null, 2) + "\\n\\nRULES:\\n" + RULES,
        {{ label: 'verify2:' + prev.slug, phase: 'Verify', schema: VERIFY_SCHEMA }});
    const keptMore = (v && v.kept_edits) || [];
    return {{ ...prev, kept_edits: prev.kept_edits.concat(keptMore),
             rejected: prev.rejected.concat((v && v.rejected) || []) }};
  }}
```

- [ ] **Step 4: Run the test**

Run: `python -m pytest tools/batch_audit/tests/test_gen_workflow.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tools/batch_audit/gen_workflow.py tools/batch_audit/tests/test_gen_workflow.py
git commit -m "feat(audit): completeness-critic pass after the jury"
```

### Task 6: `save_findings` passes through triage + regen_requests

**Files:**
- Modify: `tools/batch_audit/save_findings.py:30-36` (print summary; the array is already saved verbatim)
- Test: `tools/batch_audit/tests/test_save_findings.py` (NEW)

- [ ] **Step 1: Write the failing test**

Create `tools/batch_audit/tests/test_save_findings.py`:

```python
import json
from tools.batch_audit import save_findings as S


def test_save_findings_preserves_regen_and_counts(tmp_path, monkeypatch, capsys):
    out = {"result": {"results": [
        {"index": 0, "slug": "a", "needs_edit": True, "kept_edits": [{"type": "remove_noise"}],
         "rejected": [], "regen_requests": [{"job": {"title": "PC"}, "why": "irrelevant"}]},
        {"index": 1, "slug": "b", "needs_edit": False, "kept_edits": [], "rejected": [],
         "regen_requests": []}]}}
    of = tmp_path / "wf.output"; of.write_text(json.dumps(out), encoding="utf-8")
    findings = tmp_path / "findings.json"
    monkeypatch.setattr(S, "layout", lambda b: {"work": tmp_path, "findings": findings})
    assert S.main("b", str(of)) == 0
    saved = json.loads(findings.read_text(encoding="utf-8"))
    assert saved[0]["regen_requests"][0]["job"]["title"] == "PC"
    assert "regen_requests=1" in capsys.readouterr().out
```

- [ ] **Step 2: Run it to confirm it fails**

Run: `python -m pytest tools/batch_audit/tests/test_save_findings.py -v`
Expected: FAIL — the summary line lacks `regen_requests=`.

- [ ] **Step 3: Add the regen count to the summary**

In `tools/batch_audit/save_findings.py`, after the `rej = ...` line, add and extend the print:

```python
    regens = sum(len(r.get("regen_requests") or []) for r in res)
    print(f"[{batch}] findings: {len(res)} groups | needs_edit={ne} | kept_edits={kept} | "
          f"rejected={rej} | regen_requests={regens}")
```

(Remove the old single `print(f"[{batch}] findings: ...")` line it replaces. The results array is already written verbatim, so triage/regen_requests are preserved automatically.)

- [ ] **Step 4: Run the test**

Run: `python -m pytest tools/batch_audit/tests/test_save_findings.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tools/batch_audit/save_findings.py tools/batch_audit/tests/test_save_findings.py
git commit -m "feat(audit): surface regen_requests count when saving findings"
```

---

## Phase D — Apply / compile / verify / report

### Task 7: Prove `apply_edits` handles bullet-level noise removal + altitude rewrite

**Files:**
- Modify: `tools/batch_audit/apply_edits.py:171-175` (ignore unknown top-level keys defensively — no new types)
- Test: `tools/batch_audit/tests/test_apply_edits_altitude.py` (NEW)

- [ ] **Step 1: Write the failing test**

Create `tools/batch_audit/tests/test_apply_edits_altitude.py`:

```python
from tools.batch_audit.apply_edits import apply_one


def _cv():
    return {"experience": [{"title": "Founder", "company": "Acme Docs", "dates": "2026",
            "bullets": ["Architected a 19-table BCNF PostgreSQL database with Drizzle ORM and Supabase RLS.",
                        "Tracked clients, documents, and billing."]}], "skills": []}


def test_altitude_bullet_rewrite_applies():
    cv = _cv()
    edits = [{"type": "bullet_rewrite", "target": "Founder @ Acme Docs",
              "current_text": "Architected a 19-table BCNF PostgreSQL database with Drizzle ORM and Supabase RLS.",
              "new_text": "Built and ran the system tracking clients, documents, tasks, and billing with audit trails.",
              "lens": "altitude/relevance"}]
    out, applied, failed = apply_one(cv, edits)
    assert failed == []
    assert "19-table" not in out["experience"][0]["bullets"][0]
    assert "audit trails" in out["experience"][0]["bullets"][0]


def test_remove_noise_drops_offdomain_bullet():
    cv = _cv()
    edits = [{"type": "remove_noise", "target": "Founder @ Acme Docs", "new_text": "",
              "current_text": "Architected a 19-table BCNF PostgreSQL database with Drizzle ORM and Supabase RLS."}]
    out, applied, failed = apply_one(cv, edits)
    assert failed == []
    assert len(out["experience"][0]["bullets"]) == 1
    assert "19-table" not in out["experience"][0]["bullets"][0]
```

- [ ] **Step 2: Run it**

Run: `python -m pytest tools/batch_audit/tests/test_apply_edits_altitude.py -v`
Expected: PASS already (the existing `bullet_rewrite` and `remove_noise`-on-bullet paths support this). If both pass, the deterministic backend already supports the new emphasis — no code change needed; proceed to Step 3 only for the defensive guard.

- [ ] **Step 3: Add a defensive guard for unknown keys (lens tag, etc.)**

The lens-tagged edits carry an extra `lens` key. `apply_one` already ignores unknown keys (it reads only known fields), so no change is required for correctness. To make that explicit and future-proof, add a comment at the top of the `for e in edits:` loop in `apply_one`:

```python
    for e in edits:
        # Edits may carry extra metadata keys (e.g. "lens"); only the known fields below are read.
        t = (e.get("type") or "").strip()
```

- [ ] **Step 4: Run the full apply test set**

Run: `python -m pytest tools/batch_audit/tests/test_apply_edits_altitude.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add tools/batch_audit/apply_edits.py tools/batch_audit/tests/test_apply_edits_altitude.py
git commit -m "test(audit): prove altitude rewrite + bullet noise removal apply"
```

### Task 8: `compile_cvs` also compiles regenerated CVs

**Files:**
- Modify: `tools/batch_audit/compile_cvs.py:36-52` (after compiling patched CVs, compile regen CVs)
- Test: `tools/batch_audit/tests/test_compile_regen.py` (NEW — unit-test the regen row builder)

- [ ] **Step 1: Write the failing test**

Create `tools/batch_audit/tests/test_compile_regen.py`:

```python
from tools.batch_audit.compile_cvs import regen_targets


def test_regen_targets_lists_each_regen_cv(tmp_path):
    import json
    (tmp_path / "regen").mkdir()
    (tmp_path / "regen" / "00.json").write_text("{}", encoding="utf-8")
    (tmp_path / "regen_index.json").write_text(json.dumps(
        [{"k": 0, "slug": "PC_REGEN", "parent_index": 17, "settings": {"pages": "1"}}]),
        encoding="utf-8")
    L = {"regen": tmp_path / "regen", "regen_index": tmp_path / "regen_index.json"}
    tg = regen_targets(L)
    assert tg == [{"k": 0, "slug": "PC_REGEN", "settings": {"pages": "1"}}]
```

- [ ] **Step 2: Run it to confirm it fails**

Run: `python -m pytest tools/batch_audit/tests/test_compile_regen.py -v`
Expected: FAIL — `ImportError: cannot import name 'regen_targets'`.

- [ ] **Step 3: Implement the regen compile path**

In `tools/batch_audit/compile_cvs.py`, add:

```python
def regen_targets(L: dict) -> list[dict]:
    """Read regen_index.json -> [{k, slug, settings}] for the regenerated CVs to compile."""
    if not L["regen_index"].exists():
        return []
    idx = json.loads(L["regen_index"].read_text(encoding="utf-8"))
    return [{"k": r["k"], "slug": r["slug"], "settings": r.get("settings") or {}} for r in idx]


async def compile_regen(L: dict, t: dict) -> dict:
    cv = json.loads((L["regen"] / f"{t['k']:02d}.json").read_text(encoding="utf-8"))
    s = settings_from(t["settings"])
    cv = normalize_cv(cv)
    out = L["gen"] / f"{t['slug']}.pdf"
    await tex_to_pdf_fit(cv, s, out, "")
    ok = out.exists()
    return {"k": t["k"], "slug": t["slug"], "out": out.name, "ok": ok,
            "bytes": out.stat().st_size if ok else 0, "regen": True}
```

Then in `main_async`, after the loop that compiles patched CVs (after `rows.append(r); print("  ", r)`), add:

```python
    for t in regen_targets(L):
        try:
            r = await compile_regen(L, t)
        except Exception as ex:
            r = {"k": t["k"], "slug": t["slug"], "ok": False, "error": repr(ex), "regen": True}
        rows.append(r); print("  ", r)
```

- [ ] **Step 4: Run the test**

Run: `python -m pytest tools/batch_audit/tests/test_compile_regen.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tools/batch_audit/compile_cvs.py tools/batch_audit/tests/test_compile_regen.py
git commit -m "feat(audit): compile regenerated split-out CVs"
```

### Task 9: `verify` honesty/relevance check for regenerated CVs

**Files:**
- Modify: `tools/batch_audit/verify.py` (add a regen verification section)
- Test: `tools/batch_audit/tests/test_verify_regen.py` (NEW)

- [ ] **Step 1: Write the failing test**

Create `tools/batch_audit/tests/test_verify_regen.py`:

```python
from tools.batch_audit.verify import regen_relevance_issue


def test_regen_with_only_relevant_skills_passes():
    cv = {"skills": [{"category": "Ops", "items": ["Excel", "Salesforce"]}]}
    # job text mentions both -> no issue
    assert regen_relevance_issue(cv, "coordinate projects in excel and salesforce") is None


def test_regen_flags_clearly_offdomain_skill():
    cv = {"skills": [{"category": "Web", "items": ["Drizzle", "Supabase"]}]}
    issue = regen_relevance_issue(cv, "coordinate office logistics and scheduling")
    assert issue is not None and ("Drizzle" in issue or "Supabase" in issue)
```

- [ ] **Step 2: Run it to confirm it fails**

Run: `python -m pytest tools/batch_audit/tests/test_verify_regen.py -v`
Expected: FAIL — `ImportError: cannot import name 'regen_relevance_issue'`.

- [ ] **Step 3: Implement the regen check + wire it into `main`**

In `tools/batch_audit/verify.py`, add a heuristic check (the deep guard is the agent's job at gen time; this is a deterministic backstop that flags an obviously off-domain skill the JD never references):

```python
# Tokens that mark deep web/DB internals — flagged on a regen CV only if the single
# job's text does not reference them at all.
_DEEP = ["drizzle", "supabase", "bcnf", "row-level", "sentry", "recharts", "next.js"]


def regen_relevance_issue(cv: dict, job_text: str) -> str | None:
    """Return a message if the regenerated CV surfaces a deep-stack skill the job never
    mentions; else None. Heuristic backstop, not a substitute for the agent's judgement."""
    jt = norm(job_text)
    bad = []
    for c in (cv.get("skills") or []):
        items = c.get("items")
        if isinstance(items, str):
            items = [x.strip() for x in items.split(",")]
        for it in items or []:
            if it and norm(it) in _DEEP and norm(it) not in jt:
                bad.append(it)
    return ("regen surfaces off-domain skill(s) not in JD: " + ", ".join(bad)) if bad else None
```

Then, near the end of `main` (before writing `verify_report`), add a regen section:

```python
    # Regenerated split-out CVs: no immutable guard (they are intentionally new); honesty/relevance check instead.
    if L["regen_index"].exists():
        ridx = json.loads(L["regen_index"].read_text(encoding="utf-8"))
        for r in ridx:
            cv = json.loads((L["regen"] / f"{r['k']:02d}.json").read_text(encoding="utf-8"))
            jt = (r.get("job") or {}).get("description", "")
            issue = regen_relevance_issue(cv, jt)
            pdf = L["gen"] / f"{r['slug']}.pdf"
            reports.append({"index": f"R{r['k']}", "slug": r["slug"], "ok": pdf.exists(),
                            "regen": True, "relevance_issue": issue,
                            "immutable_violations": []})
            mark = "OK" if not issue else f"!! {issue}"
            print(f"  REGEN {r['slug'][:44]:46} {'pdf' if pdf.exists() else 'NO-PDF':6}  {mark}")
```

- [ ] **Step 4: Run the test**

Run: `python -m pytest tools/batch_audit/tests/test_verify_regen.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tools/batch_audit/verify.py tools/batch_audit/tests/test_verify_regen.py
git commit -m "feat(audit): honesty/relevance check for regenerated CVs in verify"
```

### Task 10: `make_readme` reports triage, splits, and regenerations

**Files:**
- Modify: `tools/batch_audit/make_readme.py` (read triage from changelog/findings + regen_index)
- Test: `tools/batch_audit/tests/test_make_readme_regen.py` (NEW — unit-test the section formatter)

- [ ] **Step 1: Write the failing test**

Create `tools/batch_audit/tests/test_make_readme_regen.py`:

```python
from tools.batch_audit.make_readme import fmt_regen_section


def test_fmt_regen_section_lists_each_regen():
    regen_index = [{"k": 0, "slug": "Project_Coordinator_REGEN", "parent_index": 17,
                    "job": {"title": "Project Coordinator", "company": "Acme Elevator"},
                    "why": "software stack irrelevant to a coordinator role"}]
    md = fmt_regen_section(regen_index)
    assert "Project Coordinator" in md and "Acme Elevator" in md
    assert "_REGEN" in md and "irrelevant" in md


def test_fmt_regen_section_empty_is_blank():
    assert fmt_regen_section([]) == ""
```

- [ ] **Step 2: Run it to confirm it fails**

Run: `python -m pytest tools/batch_audit/tests/test_make_readme_regen.py -v`
Expected: FAIL — `ImportError: cannot import name 'fmt_regen_section'`.

- [ ] **Step 3: Implement the formatter + include it in the report**

In `tools/batch_audit/make_readme.py`, add:

```python
def fmt_regen_section(regen_index: list[dict]) -> str:
    if not regen_index:
        return ""
    lines = ["## Split-out & Regenerated CVs", "",
             "These jobs were peeled out of an incoherent group (a surfaced skill was "
             "irrelevant to them) and given a fresh dedicated CV:", ""]
    for r in regen_index:
        j = r.get("job") or {}
        lines.append(f"- **{j.get('title','?')} @ {j.get('company','?')}** → `{r['slug']}.pdf` "
                     f"(split from group {r.get('parent_index','?')+1 if isinstance(r.get('parent_index'), int) else '?'}): "
                     f"_{r.get('why','')}_")
    lines.append("\n---\n")
    return "\n".join(lines)
```

Then in `main`, after building the summary header and before the per-group loop, read and insert the section:

```python
    regen_index = json.loads(L["regen_index"].read_text(encoding="utf-8")) if L["regen_index"].exists() else []
    rsec = fmt_regen_section(regen_index)
    if rsec:
        lines.append(rsec)
```

Also add the triage route to each group's block: inside the per-group loop, after the assessment line, add:

```python
        tri = (c.get("triage") or {})
        if tri.get("route"):
            lines.append(f"\n_Triage route:_ {tri['route']}")
            for v in (tri.get("coherence") or {}).get("violations", []) or []:
                lines.append(f"  - ⚠ surfaced skill **{v.get('skill')}** irrelevant to "
                             f"{v.get('irrelevant_to_title')} @ {v.get('irrelevant_to_company')}: {v.get('explanation')}")
```

(For `c.get("triage")` to be present, `apply_edits` must carry `triage` from findings into the changelog — add `"triage": f.get("triage")` to BOTH changelog.append(...) dicts in `apply_edits.py:312` and `:322`. Include that one-line change in this task's commit.)

- [ ] **Step 4: Run the test + the whole tools suite**

Run: `python -m pytest tools/batch_audit/tests/test_make_readme_regen.py -v`
Expected: PASS (2 tests).

Run: `python -m pytest tools/batch_audit/tests -q`
Expected: the whole tools suite passes.

- [ ] **Step 5: Commit**

```bash
git add tools/batch_audit/make_readme.py tools/batch_audit/apply_edits.py tools/batch_audit/tests/test_make_readme_regen.py
git commit -m "feat(audit): report triage routes, coherence violations, and regenerations"
```

---

## Phase E — Docs + final wiring

### Task 11: Update `SKILL.md`

**Files:**
- Modify: `.claude/skills/batch-cv-audit/SKILL.md`

- [ ] **Step 1: Rewrite the pipeline section**

Update the pipeline section so the steps read:

```
Step 0  precheck                          python -m tools.batch_audit.precheck <batch>
Step 1  build_bundles                     python -m tools.batch_audit.build_bundles <batch>
Step 2  gen_workflow                      python -m tools.batch_audit.gen_workflow <batch>
Step 3  Workflow tool (scriptPath=_wf.js) — Triage → multi-lens Audit → two-sided Jury → Completeness
Step 3b save_findings                     python -m tools.batch_audit.save_findings <batch> <output-file>
Step 4  apply_edits                       python -m tools.batch_audit.apply_edits <batch>
Step 4b regen (NEW)                       python -m tools.batch_audit.regen <batch>
Step 5  compile_cvs                       python -m tools.batch_audit.compile_cvs <batch>
Step 6  verify                            python -m tools.batch_audit.verify <batch>
Step 7  make_readme                       python -m tools.batch_audit.make_readme <batch>
```

Add a short "What changed (v2)" paragraph: the audit now (a) triages each group for relevance-aligned grouping and SPLITS a job out + regenerates a dedicated CV when a surfaced skill is even slightly irrelevant to it; (b) runs four parallel lenses (altitude/relevance, keyword-gap, truth, ATS); (c) uses a two-sided jury that approves noise-removal/altitude rewrites by default and rejects fabricated additions by default; (d) runs a completeness critic. Note Step 4b spends gpt-5.1 calls (one per split-out job) and that regenerated CVs land as `<job-title>_REGEN.pdf`.

- [ ] **Step 2: Commit**

```bash
git add .claude/skills/batch-cv-audit/SKILL.md
git commit -m "docs(skill): document the v2 multi-stage audit + regeneration pipeline"
```

### Task 12: Full-suite green + plan/spec checkbox sweep

**Files:**
- Run: the whole test suite

- [ ] **Step 1: Run everything**

Run: `python -m pytest -q`
Expected: all of `server/tests` and `tools/batch_audit/tests` pass.

- [ ] **Step 2: Manual smoke note (no code)**

Document for the user (do NOT run on batch14): the real end-to-end smoke is Step 0→7 on **batch15** with a fresh `scan_dump.json`. The acceptance check: a wrong-base CV (a coordinator role bundled with engineering jobs) is split out and its `_REGEN.pdf` carries no irrelevant software skill; an over-deep-but-relevant bullet is re-pitched, not deleted; edited CVs keep byte-identical contact/education/dates.

- [ ] **Step 3: Commit any checkbox/doc updates**

```bash
git add -A
git commit -m "chore(audit): overhaul complete — full suite green"
```

---

## Self-Review (completed by plan author)

- **Spec coverage:** triage/relevance-aligned grouping (Task 5), split+regenerate (Tasks 4,5,8), multi-lens audit (Task 5), two-sided jury (Task 5), completeness critic (Task 5b), generate_cv_data refactor (Task 1), bundle enrichment (Task 3), compile/verify/report extensions (Tasks 8–10), generator `/group` prevention (Task 2), SKILL.md (Task 11). All spec sections mapped.
- **Out-of-scope honored:** no `reconcile.py` bullet pruning; no clusterer rebuild; no batch14 run (Task 12 explicitly defers the live run to batch15).
- **Type consistency:** `regen_requests[].job` shape `{title,company,description,source_url}` is identical in TRIAGE_SCHEMA (Task 5), `regen.regen_one`/`collect_requests` (Task 4), and `compile`/`verify`/`readme` consumers (Tasks 8–10). `regen_index` rows `{k,slug,parent_index,job,settings}` are written by `regen.main_async` (Task 4) and read by `compile_cvs.regen_targets` (Task 8), `verify` (Task 9), `make_readme` (Task 10). `surfaced_skills` defined once (Task 3) and reused.
- **Placeholders:** none — every step has concrete code/commands.
```
