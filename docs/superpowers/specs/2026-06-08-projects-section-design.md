# Projects Section — Design

**Date:** 2026-06-08
**Status:** Approved (pending spec review)

## Problem

The side panel exposes an "Include projects" toggle and `CVSettings.projects` flows
into the generation prompt as `Include projects section: yes`. But the feature is a
dead end:

1. The output JSON schema in `build_generation_system` (`server/server.py`) has **no
   `projects` field**, so the model has nowhere to emit projects.
2. `server/cv_template.tex` has **no projects section**, so even an emitted field
   would never render.
3. `MasterCV.md`'s `# Projects` section is empty — just a GitHub *profile* link
   (`github.com/janedoe`), no named projects. So there is no honest content to
   write from.

A user toggled projects on and pasted a repo URL into the batch comment expecting the
project to appear. It did not, because (a) the toggle is unwired end-to-end, and (b)
the generation model uses the OpenAI **Chat Completions API with no tools/browsing** —
a URL in the prompt is opaque text it cannot fetch, and the HARD-NEVER rule correctly
forbids inventing a project not in the master CV.

## Decision

Projects live in **`MasterCV.md`** as the single source of truth (consistent with the
rest of the system). The generator selects the most job-relevant project(s) per batch
and writes honest bullets. No per-batch URL fetching, no network calls.

`MasterCV.md` is normally a read-only reference file; the user has explicitly
authorized editing it to add projects.

## Design

### 1. Master CV — projects format + seed entry

Under the existing `# Projects` heading in `MasterCV.md`, keep the GitHub-profile line
and add structured entries. Format is plain markdown (the whole file is fed to the
model as text, so it only needs to be clear — no machine parsing):

```markdown
### Autonomous Self-Driving Wheeled Robot
**Python, C++, TensorFlow, OpenCV, PyQt5, Raspberry Pi, Arduino** · https://github.com/janedoe/self-driving-robot
Built an autonomous four-wheeled (Mecanum) robot that navigates indoor
environments. Implemented RRT path planning for optimal routes, Bug2 real-time
obstacle avoidance with IR sensors, PI motor control with encoder feedback, and
IMU+encoder sensor fusion (complementary filter). Built a PyQt5 control GUI and a
TensorFlow/OpenCV object-detection module; derived forward/inverse kinematics for
Mecanum control, running master-slave Arduino Mega firmware under a Raspberry Pi.
```

Content is drawn verbatim from the repo README (fetched 2026-06-08) — nothing invented.
Adding future projects is just another `###` block; no code change required.

### 2. Output JSON schema (`server/server.py`, `build_generation_system`)

Add a `projects` array to the schema the model is told to return:

```json
"projects": [
  {"name": "...", "tech": "...", "link": "...", "bullets": ["...", "..."]}
]
```

### 3. PDF template (`server/cv_template.tex`)

Add a **Projects** section placed **after Experience, before Skills**, rendered only
when the toggle is on and projects exist:

```latex
(% if s.projects and cv.projects %)
%% PROJECTS
\cvsec{Projects}
(% for proj in cv.projects %)
(% if not loop.first %)\vspace{(( layout.exp_space ))}(% endif %)
\noindent\textbf{(( proj.name | tex ))}(% if proj.tech %) \,\textbar\, \textit{(( proj.tech | tex ))}(% endif %)(% if proj.link %)\hfill{\small\href{https://(( proj.link ))}{(( proj.link | tex ))}}(% endif %)\par
\begin{itemize}
(% for bullet in proj.bullets %)
  \item (( bullet | tex ))
(% endfor %)
\end{itemize}
(% endfor %)
(% endif %)
```

(Exact LaTeX finalized during implementation; styled to match existing sections.
`cv.projects` is falsy when absent — default Jinja `Undefined` — so the guard is safe.
`s.projects` is already available in the template, like `s.certifications`.)

**Link scheme consistency:** the template prepends `https://`, so the model must emit
`link` **without** a scheme (e.g. `github.com/janedoe/self-driving-robot`),
matching the existing `contact.github` pattern — otherwise the href doubles to
`https://https://…`. The schema guidance (§4) states this explicitly.

### 4. Prompt wiring (`server/server.py`, `build_generation_system`)

When `s.projects` is on, add guidance: select the most job-relevant project(s) from
the master CV's Projects section, write honest keyword-aligned bullets, honor the
per-batch comment (e.g. "feature the self-driving robot") and the keyword/twist
levels, and return `[]` if none are relevant. Emit `link` **without** a URL scheme
(e.g. `github.com/janedoe/...`) to match `contact.github` and the template's
`https://` prefix. The HARD-NEVER list is unchanged — the project now exists in the
master CV, so including it is no longer "inventing."

### 4b. Proofreading parity (`server.py`, `proofread_cv`)

`proofread_cv` currently spell/grammar-corrects the summary and every *experience*
bullet but not project bullets. Extend it to also proofread each project's bullets so
projects are not lower-quality than experience. Pure-dict transform, same pattern as
the experience loop — unit-testable with no network (matches `test_proofread_cv.py`).

### 5. Page-budget handling (the tightness concern)

A projects section competes with experience and skills for the one-page budget. Two
levers, applied only when `s.projects` is on **and** the resolved pages target is 1
(`normalize_pages_target` == 1):

1. **Stricter generation up front (primary).** Add a conditional prompt clause: a
   Projects section will occupy page space, so be more selective — only the most
   job-relevant experience bullets, a leaner skills list, tighter summary. The
   dynamic experience-bullet total band drops from 10–12 to **7–9** in `bullets_line`.

   **Guidelines conflict:** `Guidelines.md:21` (embedded verbatim earlier in the same
   prompt) mandates "total across all entries must be 10–12 bullets." `Guidelines.md`
   is read-only and out of scope to edit, so the tightening clause must **explicitly
   override** that target by name (e.g. "OVERRIDE the 10–12 total above: aim for 7–9
   … to leave room for projects"), not silently contradict it.

2. **Trimmer protects projects (safety net).** The page-fit trimmer (`_llm_trim_cv`,
   driven by `tex_to_pdf_fit` / `decide_fit_action`) only shaves *experience* bullets.
   So when tight, experience yields space first and the featured projects stay. This
   already matches the intent ("scrutinize experience/skills harder to fit projects").
   Document that projects are intentionally excluded from trimming.

## Out of scope

- Making the page-fit trimmer itself project-aware or iterative (multi-pass) if
  overflow ever persists. The two levers above should cover the common case.
- Per-batch project notes or auto-fetching a repo URL at generation time.
- Trimming the skills list during page-fit.

## Files touched

- `MasterCV.md` — add structured project entry(ies) under `# Projects`.
- `server/server.py` — `projects` field in the output JSON schema; projects selection
  guidance; projects-aware `bullets_line` + tightness clause when projects + 1-page;
  extend `proofread_cv` to project bullets.
- `server/cv_template.tex` — Projects section (after Experience, before Skills).

## Testing

- Unit: `build_generation_system` includes a `projects` schema field and the tightness
  clause/lower bullet band only when `projects` on + 1-page target; omits them
  otherwise. Pure string assembly — testable with no network (matches existing tests).
- Template: rendering a `cv` with a `projects` list produces a Projects section;
  rendering with `s.projects=False` or empty/absent `projects` produces none.
- Manual smoke (per "validate scoring against real data" lesson): generate one CV with
  projects on against a real robotics-relevant job and confirm the robot project
  appears, the comment can feature it, and the result fits one page.
