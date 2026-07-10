# Projects Section Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire the CV "projects" toggle end-to-end so a real project from `MasterCV.md` appears on the generated CV, with the one-page budget tightened when projects are on.

**Architecture:** Projects live in `MasterCV.md` (single source of truth). The generation prompt gains a conditional `projects` JSON field + selection guidance; the LaTeX template gains a Projects section (after Experience, before Skills); generation is tightened (7–9 experience bullets, explicit override of the guidelines' 10–12) when projects are on AND the target is one page; `proofread_cv` is extended to project bullets; and the existing page-fit trimmer already preserves projects (guarded by a test).

**Tech Stack:** Python 3.11, FastAPI, Jinja2 (custom `(( ))`/`(% %)` delimiters), pytest, pdflatex.

**Conventions (read before starting):**
- Run all tests from the **repo root**: `python -m pytest <path> -v`.
- Tests import the app via `importlib.import_module("server.server")` and never hit the network (the `fake_client` fixture in `server/tests/conftest.py` stands in for the OpenAI client; it sets `OPENAI_API_KEY=sk-test` on import).
- `MASTER_CV` and `GUIDELINES` are read at **server startup** — restart `uvicorn` after editing `MasterCV.md`.
- Source files use the **en-dash** `–` (U+2013) in bullet-count ranges (e.g. `10–12`). Match it exactly — copy/paste the dash from this plan; do not substitute a hyphen `-`.
- Each task is TDD: write the failing test, run it red, implement, run it green, commit.

---

### Task 1: Add the self-driving robot project to MasterCV.md

**Files:**
- Modify: `MasterCV.md` (the `# Projects` section near end of file)

`MasterCV.md` is normally a read-only reference file; the user explicitly authorized this edit. Content is taken verbatim from the repo README (fetched 2026-06-08) — do not embellish.

- [ ] **Step 1: Edit the Projects section**

Replace this exact current block:

```markdown
# Projects

You can access my projects on GitHub at:  
**https://github.com/janedoe**

---
```

with:

```markdown
# Projects

You can access my projects on GitHub at:  
**https://github.com/janedoe**

### Autonomous Self-Driving Wheeled Robot
**Python, C++, TensorFlow, OpenCV, PyQt5, Raspberry Pi, Arduino** · https://github.com/janedoe/self-driving-robot
Built an autonomous four-wheeled (Mecanum) robot that navigates indoor
environments. Implemented RRT path planning for optimal routes, Bug2 real-time
obstacle avoidance with IR sensors, PI motor control with encoder feedback, and
IMU+encoder sensor fusion (complementary filter). Built a PyQt5 control GUI and a
TensorFlow/OpenCV object-detection module; derived forward/inverse kinematics for
Mecanum control, running master-slave Arduino Mega firmware under a Raspberry Pi.

---
```

- [ ] **Step 2: Verify the entry is present**

Run: `python -c "print('Autonomous Self-Driving Wheeled Robot' in open('MasterCV.md', encoding='utf-8').read())"`
Expected: `True`

- [ ] **Step 3: Commit**

```bash
git add MasterCV.md
git commit -m "$(cat <<'EOF'
feat(projects): add self-driving robot project to MasterCV

Master CV's Projects section was just a GitHub profile link with no named
projects, so the generator had no honest content to write from. Add the
self-driving autonomous robot (content drawn from its repo README).

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
EOF
)"
```

---

### Task 2: Add `projects` to the generation schema + selection guidance

**Files:**
- Modify: `server/server.py` (`build_generation_system`, ~lines 608–670)
- Test: `server/tests/test_generate_prompt.py`

- [ ] **Step 1: Write the failing tests**

Append to `server/tests/test_generate_prompt.py`:

```python
def test_projects_schema_and_guidance_present_when_on():
    s = Settings(projects=True)
    kw, tw = resolve_levels(s)
    p = build_generation_system(s, kw, tw, "", "")
    assert '"projects":' in p                       # JSON schema field
    assert "PROJECTS SELECTION" in p                # selection guidance block
    assert "WITHOUT a URL scheme" in p              # link-scheme instruction


def test_projects_schema_and_guidance_absent_when_off():
    s = Settings(projects=False)
    kw, tw = resolve_levels(s)
    p = build_generation_system(s, kw, tw, "", "")
    assert '"projects":' not in p
    assert "PROJECTS SELECTION" not in p
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest server/tests/test_generate_prompt.py -k projects -v`
Expected: FAIL (`'"projects":'` not found / `PROJECTS SELECTION` not found).

- [ ] **Step 3: Implement the schema + guidance**

In `server/server.py`, inside `build_generation_system`, add these two variables next to the existing `comments_block` definition (after the `bullets_line` assignment):

```python
    projects_schema = (
        ',\n  "projects": [\n'
        '    {"name": "...", "tech": "Python, OpenCV, ...", "link": "github.com/user/repo", "bullets": ["...", "..."]}\n'
        '  ]'
        if s.projects else ""
    )
    projects_note = (
        "\n\nPROJECTS SELECTION: Pick the 1–2 MOST job-relevant project(s) from the "
        "master CV's Projects section and write honest, keyword-aligned bullets under "
        "the same honesty rules as experience. Feature any project the candidate's "
        "notes ask for. If no project is relevant to these jobs, return an empty "
        "\"projects\" array. Emit each project's \"link\" WITHOUT a URL scheme "
        "(e.g. github.com/user/repo, not https://...)."
        if s.projects else ""
    )
```

Then change the hard-never line in the returned f-string from:

```python
{HARD_NEVER_BLOCK}{post_match_note}{comments_block}
```

to:

```python
{HARD_NEVER_BLOCK}{projects_note}{post_match_note}{comments_block}
```

And change the skills/justification line in the JSON schema from:

```python
  ]{post_match_schema},
  "justification": "2-3 sentences explaining the key tailoring decisions: which experiences were prioritised and why, which skills were selected, and how the summary was positioned for these specific jobs."
```

to:

```python
  ]{post_match_schema}{projects_schema},
  "justification": "2-3 sentences explaining the key tailoring decisions: which experiences were prioritised and why, which skills were selected, and how the summary was positioned for these specific jobs."
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest server/tests/test_generate_prompt.py -v`
Expected: PASS (new tests + all pre-existing prompt tests still green).

- [ ] **Step 5: Commit**

```bash
git add server/server.py server/tests/test_generate_prompt.py
git commit -m "$(cat <<'EOF'
feat(projects): add projects field + selection guidance to /generate prompt

Conditionally inject a "projects" array into the output JSON schema and a
PROJECTS SELECTION block (honest, job-relevant, link without scheme) only
when the projects toggle is on.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
EOF
)"
```

---

### Task 3: Tighten the one-page budget when projects are on

**Files:**
- Modify: `server/server.py` (`build_generation_system`, the `bullets_line` definition + return f-string)
- Test: `server/tests/test_generate_prompt.py`

Note: `normalize_pages_target` is already imported into `server.server` (used by `tex_to_pdf_fit`), so it is callable here without a new import.

- [ ] **Step 1: Write the failing tests**

Append to `server/tests/test_generate_prompt.py`:

```python
def test_tight_budget_when_projects_and_one_page():
    s = Settings(projects=True, pages="1")
    kw, tw = resolve_levels(s)
    p = build_generation_system(s, kw, tw, "", "")
    assert "7–9" in p              # tightened experience-bullet band
    assert "PAGE BUDGET" in p      # explicit override clause
    assert "OVERRIDE" in p


def test_no_tightening_when_projects_off():
    s = Settings(projects=False, pages="1")
    kw, tw = resolve_levels(s)
    p = build_generation_system(s, kw, tw, "", "")
    assert "PAGE BUDGET" not in p
    assert "7–9" not in p
    assert "Count before submitting and trim if over." in p  # default band still used


def test_no_tightening_when_projects_on_but_two_pages():
    s = Settings(projects=True, pages="2")
    kw, tw = resolve_levels(s)
    p = build_generation_system(s, kw, tw, "", "")
    assert "PAGE BUDGET" not in p
    assert "7–9" not in p
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest server/tests/test_generate_prompt.py -k "tight or tightening" -v`
Expected: FAIL (`7–9` / `PAGE BUDGET` not found).

- [ ] **Step 3: Implement projects-aware bullets_line + tightness clause**

In `build_generation_system`, replace the existing `bullets_line` assignment:

```python
    bullets_line = (
        "DYNAMIC — most relevant roles get 3–4 bullets, all others get 1–2. "
        "Total across ALL entries must be 10–12. Count before submitting and trim if over."
        if s.bullets is None else f"STATIC — exactly {s.bullets} bullets per entry"
    )
```

with:

```python
    one_page = normalize_pages_target(getattr(s, "pages", "1")) == 1
    tight = bool(s.projects and one_page)
    if s.bullets is not None:
        bullets_line = f"STATIC — exactly {s.bullets} bullets per entry"
    elif tight:
        bullets_line = (
            "DYNAMIC — leaner because a Projects section also appears: most relevant "
            "roles get 2–3 bullets, all others get 1. Total across ALL experience "
            "entries must be 7–9. Count before submitting and trim if over."
        )
    else:
        bullets_line = (
            "DYNAMIC — most relevant roles get 3–4 bullets, all others get 1–2. "
            "Total across ALL entries must be 10–12. Count before submitting and trim if over."
        )
    tight_note = (
        "\n\nPAGE BUDGET (one page WITH projects): A Projects section appears on this "
        "single-page CV and takes real space. OVERRIDE the '10–12 total bullets' target "
        "from the guidelines above: aim for 7–9 total experience bullets to leave room "
        "for projects. Be more selective — keep only the most job-relevant experience "
        "bullets, a leaner skills list (fewer categories/items), and a tighter summary."
        if tight else ""
    )
```

Then add `{tight_note}` to the hard-never line in the returned f-string. It should now read (building on Task 2):

```python
{HARD_NEVER_BLOCK}{projects_note}{tight_note}{post_match_note}{comments_block}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest server/tests/test_generate_prompt.py -v`
Expected: PASS (all prompt tests).

- [ ] **Step 5: Commit**

```bash
git add server/server.py server/tests/test_generate_prompt.py
git commit -m "$(cat <<'EOF'
feat(projects): tighten one-page budget when projects are on

When projects + 1-page target, drop the experience-bullet band to 7-9 and
add a PAGE BUDGET clause that explicitly overrides the guidelines' 10-12
target so the CV still fits one page with a projects section.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
EOF
)"
```

---

### Task 4: Proofread project bullets too

**Files:**
- Modify: `server/server.py` (`proofread_cv`, ~lines 472–486)
- Test: `server/tests/test_proofread_cv.py`

- [ ] **Step 1: Write the failing test**

Append to `server/tests/test_proofread_cv.py`:

```python
def test_proofread_cv_also_processes_project_bullets(fake_client):
    fake_client.set_response("CLEAN")
    cv = {
        "summary": "s",
        "experience": [{"title": "A", "bullets": ["b1"]}],
        "projects": [{"name": "P", "tech": "Python", "bullets": ["pb1", "pb2"]}],
    }
    out = proofread_cv(cv, fake_client)
    assert out["projects"][0]["bullets"] == ["CLEAN", "CLEAN"]
    # 1 summary + 1 experience bullet + 2 project bullets = 4 model calls
    assert len(fake_client.calls) == 4
    # input dict not mutated
    assert cv["projects"][0]["bullets"] == ["pb1", "pb2"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest server/tests/test_proofread_cv.py::test_proofread_cv_also_processes_project_bullets -v`
Expected: FAIL (`len(fake_client.calls)` is 2, not 4; `out["projects"]` bullets unchanged).

- [ ] **Step 3: Implement the projects proofreading loop**

In `proofread_cv`, add this block immediately before the final `return cv`:

```python
    if "projects" in cv:
        new_proj = []
        for proj in cv["projects"]:
            p = dict(proj)
            p["bullets"] = [proofread(b, client) for b in p.get("bullets", [])]
            new_proj.append(p)
        cv["projects"] = new_proj
    return cv
```

(Remove the old standalone `return cv` so there is exactly one return at the end.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest server/tests/test_proofread_cv.py -v`
Expected: PASS (new test + the two existing proofread tests).

- [ ] **Step 5: Commit**

```bash
git add server/server.py server/tests/test_proofread_cv.py
git commit -m "$(cat <<'EOF'
feat(projects): proofread project bullets like experience bullets

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
EOF
)"
```

---

### Task 5: Guard that page-fit preserves projects

**Files:**
- Create: `server/tests/test_projects_survive_fit.py`

`_experience_from_llm` (used by `_llm_trim_cv` / `_llm_expand_cv`) already merges via
`{**cv, "experience": exp}` and returns the original `cv` on bad JSON — so it preserves
a `projects` key untouched. This task adds a regression guard for that design property.
**These tests should pass on first run (no production change needed)** — they lock in
behavior that Tasks elsewhere must not break.

- [ ] **Step 1: Write the guard tests**

Create `server/tests/test_projects_survive_fit.py`:

```python
# server/tests/test_projects_survive_fit.py
"""Page-fit trimming/expansion only rewrites the experience array; projects must
survive untouched. _experience_from_llm is the shared parse/merge helper both
_llm_trim_cv and _llm_expand_cv route through."""
import importlib

server = importlib.import_module("server.server")


def test_experience_from_llm_preserves_projects_on_success():
    cv = {
        "experience": [{"bullets": ["old"]}],
        "projects": [{"name": "Robot", "bullets": ["x"]}],
    }
    raw = '{"experience": [{"bullets": ["new"]}]}'
    out = server._experience_from_llm(raw, cv)
    assert out["experience"] == [{"bullets": ["new"]}]   # experience rewritten
    assert out["projects"] == [{"name": "Robot", "bullets": ["x"]}]  # projects intact


def test_experience_from_llm_preserves_projects_on_bad_json():
    cv = {
        "experience": [{"bullets": ["old"]}],
        "projects": [{"name": "Robot", "bullets": ["x"]}],
    }
    out = server._experience_from_llm("not valid json {", cv)
    assert out is cv   # falls back to original CV, projects untouched
```

- [ ] **Step 2: Run tests (expected to pass immediately)**

Run: `python -m pytest server/tests/test_projects_survive_fit.py -v`
Expected: PASS (guard test for existing behavior).

- [ ] **Step 3: Commit**

```bash
git add server/tests/test_projects_survive_fit.py
git commit -m "$(cat <<'EOF'
test(projects): guard that page-fit trim/expand preserves the projects array

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
EOF
)"
```

---

### Task 6: Render a Projects section in the CV template

**Files:**
- Modify: `server/cv_template.tex` (between the Experience `(% endfor %)` and `%% SKILLS`)
- Create: `server/tests/test_cv_template.py`

- [ ] **Step 1: Write the failing tests**

Create `server/tests/test_cv_template.py`:

```python
# server/tests/test_cv_template.py
"""The CV template renders a Projects section only when the toggle is on AND the
cv has projects. Rendered output is LaTeX source (\\cvsec{Projects}); the section
header is upper-cased by LaTeX at compile time, not in the template."""
import importlib

server = importlib.import_module("server.server")
Settings = server.Settings


def _base_cv():
    return {
        "contact": {"name": "Jane Doe", "location": "Toronto", "email": "a@b.com",
                    "phone": "+1", "linkedin": "linkedin.com/in/x", "github": "github.com/x"},
        "summary": "A summary.",
        "education": [{"degree": "MEng", "school": "X", "location": "Y", "dates": "2024"}],
        "certifications": [],
        "experience": [{"title": "Eng", "company": "Co", "location": "L",
                        "dates": "2023", "bullets": ["Did relevant things."]}],
        "skills": [{"category": "Languages", "items": "Python"}],
    }


def _render(cv, s):
    return server.get_cv_tex().render(cv=cv, s=s, layout=server.LAYOUT_PRESETS[0])


def test_projects_render_when_on_and_present():
    cv = _base_cv()
    cv["projects"] = [{
        "name": "Self-Driving Robot",
        "tech": "Python, OpenCV",
        "link": "github.com/x/self_driving",
        "bullets": ["Built an autonomous robot."],
    }]
    out = _render(cv, Settings(projects=True))
    assert r"\cvsec{Projects}" in out
    assert "Self-Driving Robot" in out
    assert "Built an autonomous robot." in out
    # link gets the https:// prefix added in the href target, scheme not doubled
    assert "https://github.com/x/self_driving" in out
    assert "https://https://" not in out


def test_projects_absent_when_toggle_off():
    cv = _base_cv()
    cv["projects"] = [{"name": "P", "tech": "T", "link": "github.com/x/p",
                       "bullets": ["b"]}]
    out = _render(cv, Settings(projects=False))
    assert r"\cvsec{Projects}" not in out


def test_projects_absent_when_no_projects_in_cv():
    out = _render(_base_cv(), Settings(projects=True))   # no "projects" key
    assert r"\cvsec{Projects}" not in out
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest server/tests/test_cv_template.py -v`
Expected: `test_projects_render_when_on_and_present` FAILS (`\cvsec{Projects}` not in output); the two "absent" tests pass.

- [ ] **Step 3: Add the Projects section to the template**

In `server/cv_template.tex`, locate the end of the Experience loop and the Skills header:

```latex
(% endfor %)

%% SKILLS
\cvsec{Technical Skills}
```

Insert the Projects block between them so it reads:

```latex
(% endfor %)

(% if s.projects and cv.projects %)
%% PROJECTS
\cvsec{Projects}
(% for proj in cv.projects %)
(% if not loop.first %)
\vspace{(( layout.exp_space ))}
(% endif %)
\noindent\textbf{(( proj.name | tex ))}(% if proj.tech %) \,\textbar\, \textit{(( proj.tech | tex ))}(% endif %)(% if proj.link %)\hfill{\small\href{https://(( proj.link ))}{(( proj.link | tex ))}}(% endif %)\par\nopagebreak
\vspace{-1pt}
\begin{itemize}
(% for bullet in proj.bullets %)
  \item (( bullet | tex ))
(% endfor %)
\end{itemize}
(% endfor %)
(% endif %)

%% SKILLS
\cvsec{Technical Skills}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest server/tests/test_cv_template.py -v`
Expected: PASS (all three).

- [ ] **Step 5: Commit**

```bash
git add server/cv_template.tex server/tests/test_cv_template.py
git commit -m "$(cat <<'EOF'
feat(projects): render a Projects section in the CV template

Section appears after Experience and before Skills, only when the toggle is
on and the cv has projects. Link gets a single https:// prefix; display text
is tex-escaped.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
EOF
)"
```

---

### Task 7: Full-suite verification + manual smoke

**Files:** none (verification only)

- [ ] **Step 1: Run the entire test suite**

Run: `python -m pytest server/tests -q`
Expected: all tests pass (no regressions).

- [ ] **Step 2: Compile-check the server module**

Run: `python -m py_compile server/server.py`
Expected: exit 0, no output.

- [ ] **Step 3: Manual smoke (per the "validate against real data" lesson)**

This step needs a real OpenAI key + MiKTeX and is done by the user, not automated:

1. Restart the server (`MasterCV.md` is read at startup): `uvicorn server.server:app --reload`.
2. In the side panel, scan/add a robotics-relevant job into a batch.
3. In that batch's Options, turn **Include projects** ON, set pages = 1.
4. (Optional) Add a batch comment: "feature the self-driving robot".
5. Generate, open the CV, and confirm:
   - a **Projects** section appears with the self-driving robot,
   - its link renders once as `https://github.com/janedoe/self-driving-robot`,
   - the CV still fits **one page**,
   - generating the *same* batch with projects OFF shows no Projects section.

- [ ] **Step 4: Final note**

No commit (verification only). If the manual smoke reveals the one-page fit is still
tight in practice, the spec's out-of-scope item (project-aware / iterative trimmer)
is the follow-up.

---

## Self-Review (completed by plan author)

- **Spec coverage:** §1 master-CV entry → Task 1. §2 schema field → Task 2. §3 template
  section → Task 6. §4 selection guidance + link-scheme → Task 2. §4b proofreading
  parity → Task 4. §5 lever 1 (tightening + guidelines override) → Task 3. §5 lever 2
  (trimmer protects projects) → Task 5 guard. All spec sections covered.
- **Placeholder scan:** the `"..."` strings in the JSON schema (Task 2) and template
  (Task 6) are the literal example values the model/template expect, not unfinished
  content. No TBD/TODO steps; every code step shows full code.
- **Type/name consistency:** project object keys (`name`, `tech`, `link`, `bullets`)
  are identical across the schema (Task 2), template (Task 6), proofread loop (Task 4),
  and tests. The prompt variable names (`projects_schema`, `projects_note`,
  `tight_note`, `one_page`, `tight`) are consistent between Tasks 2 and 3.
