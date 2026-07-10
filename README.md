# tailored-cv-generator

A local Chrome extension **+** local Python server that turns a pile of saved job postings into a batch of **relevance‑tailored CVs** (and optional cover letters) as ready‑to‑send PDFs.

You keep one **master CV** as the single source of truth. The tool scrapes the jobs you've saved, clusters similar roles together, scores how well each cluster fits your real profile, and — for each cluster — generates a CV that emphasizes the genuinely relevant and transferable parts of your experience, compiled to PDF with LaTeX. Everything runs on your own machine; your CV data never leaves it.

> **Honesty by design.** Tailoring here means *emphasis and reframing of real experience*, bounded by an explicit hard "never" list (see [Guidelines.md](Guidelines.md)): it never invents employers, degrees, dates, or tools you have no basis for. The controls adjust how strongly relevant experience is surfaced — not whether the underlying facts are true.

---

## Table of contents

- [Features](#features)
- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Models & provider routing](#models--provider-routing)
- [Setup](#setup)
- [Usage](#usage)
- [Settings reference](#settings-reference)
- [Privacy & data handling](#privacy--data-handling)
- [Project structure](#project-structure)
- [Development](#development)
- [Limitations](#limitations)
- [License](#license)

---

## Features

- **Scrape saved jobs** from the HiringCafe tracker in one click; also reads individual postings on other sites (e.g. LinkedIn, Job Bank) via dedicated page extractors.
- **Batch workspace UI** (Chrome side panel): everything lands in an "All jobs" batch, then you filter (by score / location / keyword) and multi‑select jobs into their own batches. Each batch generates in parallel.
- **Automatic role clustering** — an LLM groups similar postings so one tailored CV can serve a family of near‑identical roles, with a guard that guarantees no saved job is ever silently dropped.
- **Fit scoring** — each cluster is scored against your *real* condensed profile (degree, languages, experience), not a keyword bag. Scoring is opt‑in.
- **Tailored CV generation** — per cluster, a CV JSON is generated against your master CV and rules, then rendered to PDF via Jinja2 → `pdflatex`.
- **Optional cover letters** — a short, per‑role letter body, rendered with a matching header.
- **Tunable emphasis** — two sliders (keyword/ATS aggressiveness and experience‑emphasis level) plus section toggles, page count, and free‑text notes woven into generation.
- **One‑click bundle** — zip every generated PDF plus a summary README for download.

## How it works

```
saved jobs ──▶ /group ──▶ clusters ──▶ (optional) /match ──▶ fit score
                                          │
                                          ▼
                                     /generate ──▶ CV JSON ──▶ pdflatex ──▶ CV.pdf
                                          │                                  (+ cover letter)
                                          ▼
                                      /bundle ──▶ all_pdfs.zip
```

1. **Scan** — the extension reads your saved postings (title, company, full description) directly from the page.
2. **Group** — postings are clustered by role type so similar jobs share one CV.
3. **Match** *(optional)* — each cluster's JD coverage is judged against a compact profile condensed from your master CV; the score is computed in Python from the model's matched/missing counts, and a genuine unmet hard requirement caps it.
4. **Generate** — for each cluster the server produces a strict CV JSON (tailored to that cluster's requirements and your settings), runs auxiliary passes (JD‑target extraction, reconciliation, proofread, page‑fill), and compiles it to PDF.
5. **Bundle** — all PDFs are zipped with a summary for download.

## Architecture

```
Chrome Extension (extension/)
  content.js         — scrapes saved jobs from the HiringCafe tracker page
  page-extractors.js — reads individual postings on other job sites
  background.js      — orchestrates grouping (/group) and generation (/generate)
  sidepanel.html/js  — side‑panel UI: scan, batch workspace, settings, progress, download

        │ HTTP localhost:8000
        ▼

server/server.py (FastAPI)
  POST /group            — cluster jobs by role type
  POST /match            — JD coverage vs. your condensed profile
  POST /generate         — tailored CV JSON → pdflatex → PDF (+ cover letter)
  POST /bundle           — zip all PDFs + summary
  GET  /download/{f}     — serve a generated PDF
  GET  /download-zip/{f} — serve the bundle ZIP
```

PDF generation uses Jinja2 to render `server/cv_template.tex` / `server/cl_template.tex`, then `pdflatex`. LaTeX compilation is handled entirely by the server, off the event loop, in a temporary directory.

## Models & provider routing

Provider routing lives in one place — **`server/llm.py`**. CV JSON generation runs on **gpt-5.1 via OpenAI**; **every other LLM call** routes to **Qwen3‑235B (`qwen/qwen3-235b-a22b-2507`) via OpenRouter** at `temperature=0`, chosen after a measured A/B across several models (gpt‑5.1 was the only one that reliably emitted the strict CV schema *and* honored the honesty cap).

| Call                                         | Model                       | Provider   | Purpose                          |
|----------------------------------------------|-----------------------------|------------|----------------------------------|
| `/generate` (CV JSON)                        | gpt-5.1                     | OpenAI     | Generate the tailored CV         |
| `/group`                                     | qwen/qwen3-235b-a22b-2507   | OpenRouter | Cluster jobs by role type        |
| `/match` (condense + judge)                  | qwen/qwen3-235b-a22b-2507   | OpenRouter | JD coverage vs. your profile     |
| `/generate` (cover letter)                   | qwen/qwen3-235b-a22b-2507   | OpenRouter | Cover letter body                |
| jd‑targets, reconcile, proofread, page‑fill  | qwen/qwen3-235b-a22b-2507   | OpenRouter | In‑CV auxiliary steps            |

Both providers are called through the standard `openai` SDK — OpenRouter simply swaps the `base_url`. See `.claude/skills/using-openrouter/` for the call patterns.

## Setup

### Prerequisites

- **Python 3.11+**
- **MiKTeX** (or another TeX distribution) with `pdflatex` on your `PATH`
- **Google Chrome**
- API keys for **OpenAI** and **OpenRouter**

### 1. Server

Run from the repo root (`server/` is a package, so absolute `from server.X` imports need the repo root as the import root):

```bash
pip install -r server/requirements.txt
uvicorn server.server:app --reload
```

The server listens on `http://localhost:8000`.

### 2. Environment

Copy `.env.example` to `.env` in the repo root and fill in your keys:

```
OPENAI_API_KEY=...
OPENROUTER_API_KEY=...
```

### 3. Your master CV

Copy the template and fill it in with your real experience — this is the source of truth for every generated CV:

```bash
cp examples/MasterCV.template.md MasterCV.md
```

`MasterCV.md` is **gitignored** and read at server startup, so **restart the server after editing it** (same for `Guidelines.md`).

### 4. Extension

`chrome://extensions` → enable **Developer mode** → **Load unpacked** → select the `extension/` folder. Open it from the toolbar icon as a side panel.

## Usage

1. Save jobs on HiringCafe (or open a posting on a supported site).
2. Open the side panel and click **Scan** — jobs land in the **All jobs** batch.
3. *(Optional)* Filter by score, location, or keyword; **Score** all or selected jobs.
4. Select the jobs you want and **Move selected → new batch** (one batch per job‑family).
5. Adjust each batch's **Options** if needed (see below).
6. **Generate** — batches run in parallel; watch progress in the panel.
7. **Download** individual PDFs or the full **bundle** ZIP.

## Settings reference

Each batch carries its own options (inherited from the default when created):

- **Section toggles** — LinkedIn, GitHub, certifications, courses, projects, cover letter, post‑match summary, one‑CV‑per‑job.
- **Keyword / ATS** (`keyword_level`, 0–2 — *Conservative / Balanced / Aggressive*) — how many target keywords to surface, limited to ones you can honestly claim.
- **Experience emphasis** (`twist_level`, 0–3) — how strongly to reframe genuinely adjacent experience toward the target role. Higher levels are gated behind an explicit opt‑in and still bound by the hard "never" list.
- **Pages** (1 or 2), **references line**, **max jobs per group**.
- **Notes** — a global note and a per‑batch note woven into that batch's generation.

All emphasis controls are bounded by the anti‑fabrication rules in [Guidelines.md](Guidelines.md); no setting can cause a fabricated employer, degree, date, or an unsupported tool claim.

## Privacy & data handling

This tool is **local‑first** and designed to keep personal data on your machine:

- The server runs on `localhost`; the extension talks only to it.
- Your master CV, condensed match profile, generated CVs, and raw scraped job data are all **gitignored** and never committed:
  - `MasterCV.md`, `MatchProfile.md`, `Generations/`, `scan_dump.json`, `audit_work/`, `.env`
- The only data sent to third parties is what's required for generation: job descriptions and the relevant slices of your master CV are sent to the configured LLM providers (OpenAI / OpenRouter) at request time. Review their data policies before use.
- The committed `examples/` are **fictional**.

## Project structure

```
extension/          Chrome extension (content script, page extractors, background, side panel)
server/             FastAPI server, LaTeX templates, LLM routing, scoring, tests
tools/              Batch CV audit pipeline + evaluation/probe scripts
docs/               Design specs, implementation plans, and research notes
examples/           Fictional sample CV, cover letter, and MasterCV template
ab_test/            Model A/B evaluation harness
Guidelines.md       CV generation rules (embedded as the LLM system prompt)
CLAUDE.md           Repo guidance for Claude Code
```

## Development

- **Python tests:** `pytest` (from the repo root; config in `pytest.ini`).
- **Extension extractor tests:** `cd extension/tests && npm install && npm test`.
- **Workflow:** non‑trivial features follow a *brainstorm → spec → plan → build* loop; specs live in `docs/superpowers/specs/`, plans in `docs/superpowers/plans/`.

## Limitations

- Built and tuned for one person's workflow; scraping selectors target HiringCafe and a few job sites and may need updating if those pages change.
- Windows‑oriented (paths, MiKTeX), though the server is cross‑platform.
- Requires paid API access to OpenAI and OpenRouter; generation cost scales with the number of batches.
- CV quality depends heavily on the detail in your `MasterCV.md`.

## License

[MIT](LICENSE).
