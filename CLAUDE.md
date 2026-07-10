# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

A local Chrome extension + local Python server for tailoring job applications on HiringCafe. It scrapes saved job postings, groups similar roles with an LLM, and generates a relevance-tailored CV + optional cover letter PDF for each group.

**Reference files (read-only — do not modify):**
- `MasterCV.md` — the user's master CV; the single source of truth for all CV generation. Not committed (gitignored); copy `examples/MasterCV.template.md` to `MasterCV.md` and fill it in.
- `Guidelines.md` — CV generation rules. Embedded verbatim as the LLM system prompt.
- `examples/SampleCV.tex` + `examples/sample-coverletter.tex` — fictional examples of the output layout and quality.

## Architecture

```
Chrome Extension (extension/)
  content.js    — scrapes saved jobs from HiringCafe tracker page
  background.js — groups jobs via /group, drives generation via /generate
  sidepanel.html/js — UI: scan button, settings toggles, progress, download (opens as a Chrome side panel from the toolbar icon)

        │ HTTP localhost:8000
        ▼

server/server.py (FastAPI)
  POST /group          — Qwen3-235B (OpenRouter): cluster jobs by role type
  POST /generate       — gpt-5.1 (OpenAI): generate tailored CV JSON → pdflatex → PDF
                         Qwen3-235B (OpenRouter): generate cover letter body (if enabled)
  POST /bundle         — zip all PDFs + README.md and return download link
  GET  /download/{f}   — serve a generated PDF
  GET  /download-zip/{f} — serve the bundle ZIP
```

PDF generation: Jinja2 renders `cv_template.tex` / `cl_template.tex` → `pdflatex` → PDF.
LaTeX compilation is handled entirely by the server. MiKTeX must be installed and on PATH.

## Run

Run from the repo root (`server/` is now a package, so absolute `from server.X` imports require the repo root as the import root):

```bash
pip install -r server/requirements.txt
uvicorn server.server:app --reload
```

`.env` in project root:
```
OPENAI_API_KEY=...
OPENROUTER_API_KEY=...
```

Load extension: `chrome://extensions` → Developer Mode → Load Unpacked → `extension/` folder.

## Models

Provider routing lives in **`server/llm.py`** (one place to change it). CV JSON
generation stays on **gpt-5.1 via OpenAI**; EVERY other LLM call routes to
**Qwen3-235B (`qwen/qwen3-235b-a22b-2507`) via OpenRouter** at temperature 0 —
chosen after a measured A/B across 7 models (gpt-5.1 was the only one that
reliably emitted the strict CV schema AND honored the honesty cap; the cheap
alternatives stuffed unsupported skills or broke the schema). See the
`using-openrouter` skill (`.claude/skills/using-openrouter/`) for call patterns.

| Endpoint / call            | Model                       | Client    | Purpose                        |
|----------------------------|-----------------------------|-----------|--------------------------------|
| /generate (CV JSON)        | gpt-5.1                     | OpenAI    | Generate the tailored CV       |
| /group                     | qwen/qwen3-235b-a22b-2507   | OpenRouter| Cluster jobs by role type      |
| /match (condense + judge)  | qwen/qwen3-235b-a22b-2507   | OpenRouter| JD coverage vs `MatchProfile.md` |
| /generate (cover letter)   | qwen/qwen3-235b-a22b-2507   | OpenRouter| Cover letter body              |
| jd-targets, reconcile, proofread, page-fill | qwen/qwen3-235b-a22b-2507 | OpenRouter | In-CV auxiliary steps |

## User-Facing Settings (Chrome side panel)

The UI is a **batch workspace**: scan → all jobs land in a default **"All jobs"** batch → filter (score/location/keyword, on "All jobs" only) + multi-select → **Move selected → new batch** (one batch per job) → each batch generates in parallel.

Per-batch **Options** (each batch carries its own, inherited from the default on creation): section toggles (LinkedIn / GitHub / certifications / courses / projects / cover letter / post-match README / one-CV-per-job), the **two sliders** — `keyword_level` 0–2 (Conservative/Balanced/Aggressive) and `twist_level` 0–3 (level 3 behind an opt-in; level 4 never), `pages` (1/2), references line. Plus a **global** comment + a **per-batch** comment woven into that batch's generation. Scoring is **off by default**: Score all / Score selected / Score this batch.

## Key Implementation Notes

- `MASTER_CV` and `GUIDELINES` are read at **server startup** — restart the server after editing either file.
- Jinja2 uses custom delimiters `(( ))` / `(% %)` to avoid conflicts with LaTeX `{}`.
- `trim_blocks=True` eats the newline after block tags — use explicit `\par` for paragraph breaks in templates.
- Skills: use `skill['items']` subscript notation in templates (not `skill.items`, which resolves to the Python dict method).
- `tex_to_pdf` runs `pdflatex` in a temp directory via `asyncio.to_thread` to avoid blocking the event loop.
- **gpt-5.1 (CV generation) rejects a custom `temperature`** on Chat Completions (400) — do NOT pass one. The Qwen3-235B small-model calls (via OpenRouter) DO accept `temperature=0`, which they now use for determinism. Small OpenRouter calls also send `extra_body=OR_EXTRA` (`provider.require_parameters`) so a provider can't silently drop a parameter. `/group` has a coverage guard: any job the model omits is appended as its own single-job group so a saved job is never silently dropped.
- `/match` scores against **`MatchProfile.md`** — a compact profile condensed once from `MasterCV.md` (gitignored, user-editable; regenerated on first `/match` if missing). It judges the JD against the candidate's REAL profile (degree, languages, experience), not the ~45-term skill ontology. Edit `MatchProfile.md` + restart to refine scoring. The score is still computed in Python from the model's matched/missing counts; a genuine unmet hard gate caps it.
- Client→server settings: the side panel sends explicit `keyword_level`/`twist_level`/`pages`/`references_line`/`comments`; `resolve_levels` uses the int sliders when non-default (legacy `embellishment` is the fallback).

## Development Workflow & Cross-Session Continuity

Non-trivial features use the **superpowers** loop: **brainstorm → spec → plan → build**. Specs live in `docs/superpowers/specs/`, plans in `docs/superpowers/plans/`. Large features are split into independent sub-projects, each with its own spec + plan. Build with `superpowers:subagent-driven-development` (one subagent per plan task, review between).

Because `/compact` and `/clear` discard in-session context, continuity relies on a few on-disk layers — **keep each non-redundant; don't copy facts between them:**

| Layer | Holds | Lifecycle |
|---|---|---|
| `~/.claude/.../memory/` (`MEMORY.md` + files) | **Durable facts** — user profile, project decisions, lessons | Auto-loaded every session; update when a durable fact changes |
| `docs/superpowers/{specs,plans}/` | Approved design + task plan with `- [ ]` checkboxes | Source of truth for *what to build*; progress = checkboxes + `git log` |
| `todo.md` (repo root, tracked) | **Cross-phase tracker** — phases done/next + scope for phases not yet spec'd | Update when a phase starts/finishes |
| `context.md` (repo root, **gitignored**) | **Transient "resume-here" pointer** — current state, read-order, next action | Overwrite freely; not durable |

**Resuming after `/compact` or `/clear`:** read `context.md` → `MEMORY.md` (auto) → the active spec + plan → `todo.md`, then continue from the first unchecked plan task. Don't re-litigate decisions already in the spec/memory. Keep `context.md` and `todo.md` current as work progresses.

