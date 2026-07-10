import asyncio
import copy
import os
import json
import re
import shutil
import subprocess
import uuid
import zipfile
import tempfile
from datetime import date
from pathlib import Path
from typing import List, Optional, Tuple

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import openai
from jinja2 import Environment, FileSystemLoader
from server.coverage import (
    build_candidate_skills, extract_requirements, score_coverage,
    condense_candidate_profile, assess_coverage, score_from_assessment,
    _strip_fence,
)
from dotenv import load_dotenv
from server.packer import (
    choose_bullet_to_drop,
    decide_fit_action, normalize_pages_target,
)
from server.text_filters import proofread
from server.cv_schema import build_cv_schema
from server.jd_targets import extract_jd_targets
from server.reconcile import reconcile_skills

load_dotenv(Path(__file__).parent.parent / ".env")

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

client       = openai.OpenAI(api_key=os.getenv("OPENAI_API_KEY"), timeout=60.0)
async_client = openai.AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"), timeout=600.0)

# CV generation stays on async_client + gpt-5.1 (CV_MODEL). Every other LLM call
# routes to Qwen3-235B via OpenRouter (see server/llm.py for the why). or_sync is
# for the asyncio.to_thread helper calls; or_async for inline awaits.
from server.llm import or_client as or_sync, or_async, SMALL_MODEL, OR_EXTRA, CV_MODEL

BASE = Path(__file__).parent.parent
# MasterCV.md is the user's real CV (gitignored). On a fresh checkout it won't
# exist yet, so fall back to the committed template so the server and tests can
# still start. Copy examples/MasterCV.template.md to MasterCV.md and fill it in.
_MASTER_CV_PATH = BASE / "MasterCV.md"
if not _MASTER_CV_PATH.exists():
    _MASTER_CV_PATH = BASE / "examples" / "MasterCV.template.md"
MASTER_CV = _MASTER_CV_PATH.read_text(encoding="utf-8")
GUIDELINES = (BASE / "Guidelines.md").read_text(encoding="utf-8")

# Candidate's verbatim, ontology-normalized skill set, computed once at startup
# from the FULL master CV (prose included). Grounds JD-coverage scoring so the
# reported number reflects what the master CV actually supports — never a
# self-reported number from the generator. Restart the server after editing
# MasterCV.md (same lifecycle as MASTER_CV / GUIDELINES).
CANDIDATE_SKILLS = build_candidate_skills(MASTER_CV)

# Compact, CV-grounded match profile (Education / Experience / Skills / Languages /
# Domains / …) condensed ONCE from the master CV and cached to MatchProfile.md
# (gitignored, user-editable). It is sent with every /match call so JD coverage is
# judged against the candidate's REAL qualifications — degree, languages, years,
# domains — which the ontology skill set alone cannot see. Generated LAZILY on the
# first /match (never at import, so offline tests don't hit the network). Edit
# MatchProfile.md and restart to hand-refine it.
PROFILE_PATH = BASE / "MatchProfile.md"


def _read_candidate_profile() -> Optional[str]:
    try:
        if PROFILE_PATH.exists():
            return (PROFILE_PATH.read_text(encoding="utf-8").strip() or None)
    except OSError:
        pass
    return None


CANDIDATE_PROFILE: Optional[str] = _read_candidate_profile()
_profile_lock = asyncio.Lock()


def _build_candidate_profile() -> str:
    """Condense the master CV to a compact profile and cache it to disk. Falls
    back to the full master CV if the LLM condensation fails (larger per-call but
    still correct)."""
    try:
        prof = condense_candidate_profile(MASTER_CV, or_sync)
    except Exception:
        prof = ""
    if not prof:
        prof = MASTER_CV
    try:
        PROFILE_PATH.write_text(prof, encoding="utf-8")
    except OSError:
        pass
    return prof


async def get_candidate_profile() -> str:
    """Return the cached match profile, generating it once (lock-guarded so the
    concurrent scoring queue triggers only a single condensation) on first use."""
    global CANDIDATE_PROFILE
    if CANDIDATE_PROFILE:
        return CANDIDATE_PROFILE
    async with _profile_lock:
        if CANDIDATE_PROFILE:
            return CANDIDATE_PROFILE
        CANDIDATE_PROFILE = await asyncio.to_thread(_build_candidate_profile)
        return CANDIDATE_PROFILE


OUTPUT_DIR = Path(tempfile.gettempdir()) / "cv_tailor"
OUTPUT_DIR.mkdir(exist_ok=True)

# ── Layout presets: index 0 = most spacious, 7 = most compact ─────────────────
# The auto-fit loop binary-searches these to fill exactly one page.
LAYOUT_PRESETS = [
    {"fontsize": "11pt",   "vmargin": "0.70in", "hmargin": "0.72in", "sec_space": "8pt",  "item_sep": "3pt", "exp_space": "7pt", "edu_space": "4pt", "summary_space": "4pt"},
    {"fontsize": "11pt",   "vmargin": "0.60in", "hmargin": "0.68in", "sec_space": "6pt",  "item_sep": "2pt", "exp_space": "6pt", "edu_space": "3pt", "summary_space": "3pt"},
    {"fontsize": "11pt",   "vmargin": "0.50in", "hmargin": "0.65in", "sec_space": "5pt",  "item_sep": "1pt", "exp_space": "5pt", "edu_space": "3pt", "summary_space": "3pt"},
    {"fontsize": "10.5pt", "vmargin": "0.45in", "hmargin": "0.62in", "sec_space": "4pt",  "item_sep": "1pt", "exp_space": "4pt", "edu_space": "2pt", "summary_space": "3pt"},
    {"fontsize": "10.5pt", "vmargin": "0.40in", "hmargin": "0.58in", "sec_space": "3pt",  "item_sep": "0pt", "exp_space": "3pt", "edu_space": "2pt", "summary_space": "2pt"},
    {"fontsize": "10.5pt", "vmargin": "0.35in", "hmargin": "0.55in", "sec_space": "2pt",  "item_sep": "0pt", "exp_space": "2pt", "edu_space": "1pt", "summary_space": "2pt"},
    {"fontsize": "10pt",   "vmargin": "0.32in", "hmargin": "0.52in", "sec_space": "2pt",  "item_sep": "0pt", "exp_space": "2pt", "edu_space": "1pt", "summary_space": "2pt"},
    {"fontsize": "10pt",   "vmargin": "0.28in", "hmargin": "0.50in", "sec_space": "1pt",  "item_sep": "0pt", "exp_space": "1pt", "edu_space": "0pt", "summary_space": "1pt"},
]
MIN_PAGE_FILL = 0.93  # page must be at least 93% full to be considered well-fitted

# ── LaTeX Jinja2 environment (custom delimiters avoid conflicts with LaTeX {}) ──
def esc_md(text) -> str:
    """Escape pipe characters so they don't break Markdown tables."""
    return str(text).replace("|", "\\|")


def _tex_escape(text) -> str:
    """Escape LaTeX special characters in AI-generated text."""
    if text is None:
        return ""
    text = str(text)
    _SPECIAL = re.compile(r'([\\&%$#_{}~^])')
    _MAP = {
        '\\': r'\textbackslash{}',
        '&':  r'\&',  '%':  r'\%',  '$':  r'\$',  '#':  r'\#',
        '_':  r'\_',  '{':  r'\{',  '}':  r'\}',
        '~':  r'\textasciitilde{}',  '^':  r'\textasciicircum{}',
    }
    text = _SPECIAL.sub(lambda m: _MAP[m.group(1)], text)
    text = text.replace('\u2014', '---').replace('\u2013', '--')
    return text

_latex_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent),
    block_start_string="(%", block_end_string="%)",
    variable_start_string="((", variable_end_string="))",
    comment_start_string="(#", comment_end_string="#)",
    trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True,
)
_latex_env.filters["tex"] = _tex_escape

def get_cv_tex():  return _latex_env.get_template("cv_template.tex")
def get_cl_tex():  return _latex_env.get_template("cl_template.tex")


# ── Models ────────────────────────────────────────────────────────────────────

class Job(BaseModel):
    title: str
    company: str = ""
    description: str = ""
    source: str = ""        # where this job came from: HiringCafe | LinkedIn | Job Bank | Manual
    source_url: str = ""     # the posting URL when known; metadata only — excluded from jobs_to_text

class Settings(BaseModel):
    linkedin: bool = True
    github: bool = True
    courses: bool = False
    projects: bool = False
    certifications: bool = True
    cover_letter: bool = True
    pre_match: bool = False
    post_match: bool = False
    bullets: Optional[int] = None
    # Two-slider model (Spec A-series). keyword_level: 0 Conservative / 1 Balanced /
    # 2 Aggressive. twist_level: 0..4; levels 3 and 4 are explicit-operator-only and
    # are never produced by the legacy mapping. Level 4 is an authorable working
    # level (mine the whole posting + author defensible bridges). pages: "1"/"2"/"auto".
    keyword_level: int = 2
    twist_level: int = 2
    pages: str = "1"
    references_line: bool = False
    embellishment: Optional[str] = None  # LEGACY: low | medium | high (mapped by resolve_levels)
    comments: Optional[str] = None  # global+batch freeform notes, woven into the prompt


# Default values for the new two-slider ints. If a request leaves BOTH of these
# at their defaults while supplying the legacy `embellishment` string, we honor
# the legacy mapping. If either int is non-default, the ints win and legacy is
# ignored entirely.
_KEYWORD_DEFAULT = 2
_TWIST_DEFAULT = 2

# Legacy embellishment -> (keyword_level, twist_level). Legacy NEVER yields
# twist_level 3 (the explicit-only ceiling).
_LEGACY_LEVEL_MAP = {
    "low": (0, 1),
    "medium": (1, 2),
    "high": (2, 2),
}


def resolve_levels(s: Settings) -> Tuple[int, int]:
    """Resolve the effective (keyword_level, twist_level) for a request.

    Precedence:
      1. If the new int sliders are non-default, they win outright and the legacy
         `embellishment` field is ignored.
      2. Otherwise, if `embellishment` is set, map it via _LEGACY_LEVEL_MAP.
         An unrecognized legacy string falls back to the int defaults.
      3. Otherwise, return the int values as-is (the defaults).

    The legacy path can never produce twist_level 3 by construction.
    """
    ints_at_default = (
        s.keyword_level == _KEYWORD_DEFAULT and s.twist_level == _TWIST_DEFAULT
    )
    if s.embellishment is not None and ints_at_default:
        return _LEGACY_LEVEL_MAP.get(
            s.embellishment.lower(), (_KEYWORD_DEFAULT, _TWIST_DEFAULT)
        )
    return (s.keyword_level, s.twist_level)


# Group-size cap: each clustered group becomes one tailored CV, so cap how many
# jobs one CV must serve. Default 7; client requests are clamped to [MIN, CAP].
MAX_GROUP_SIZE_DEFAULT = 7
MAX_GROUP_SIZE_MIN = 1
MAX_GROUP_SIZE_CAP = 10


class GroupRequest(BaseModel):
    jobs: List[Job]
    max_group_size: int = MAX_GROUP_SIZE_DEFAULT

class GenerateRequest(BaseModel):
    jobs: List[Job]
    settings: Settings

class MatchRequest(BaseModel):
    job: Job

class CoverLetterRequest(BaseModel):
    cv_data: dict
    jobs: List[Job]
    settings: Settings

class BundleResult(BaseModel):
    name: str
    jobs: List[dict]
    cv_url: str
    cl_url: Optional[str] = None
    job_cl_urls: Optional[List[Optional[str]]] = None
    justification: Optional[str] = None
    match_scores: Optional[List[dict]] = None

class BundleRequest(BaseModel):
    results: List[BundleResult]


# ── Helpers ───────────────────────────────────────────────────────────────────

def jobs_to_text(jobs: List[Job]) -> str:
    return "\n\n".join(
        f"JOB {i+1}: {j.title} at {j.company}\n{j.description}"
        for i, j in enumerate(jobs)
    )


def build_jobs_xml(jobs: List[Job]) -> str:
    """Wrap each JD in XML for the generation call. OpenAI long-context guidance:
    XML/pipe delimiting beats JSON for multi-document prompts."""
    def esc(t): return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    parts = ["<jobs>"]
    for i, j in enumerate(jobs, 1):
        parts.append(f'  <job id="{i}"><title>{esc(j.title)}</title>'
                     f'<company>{esc(j.company)}</company>'
                     f'<description>{esc(j.description)}</description></job>')
    parts.append("</jobs>")
    return "\n".join(parts)


def _run_pdflatex(src: Path, tmp: str, halt_on_error: bool = True) -> subprocess.CompletedProcess:
    """Run pdflatex on `src`, writing output into `tmp`.

    Decodes the log as UTF-8 with `errors="replace"` instead of the Windows
    locale default (cp1252): MiKTeX font/package messages can contain bytes that
    aren't valid cp1252 (e.g. 0x8f), which crashes subprocess's reader thread and
    leaves `.stdout`/`.stderr` as None — then any `stdout[-3000:]` or
    `stdout + stderr` downstream blows up with a TypeError. We only regex ASCII
    markers out of the log, so lossy replacement of stray bytes is harmless.
    The `or ""` guards are belt-and-suspenders so a None can never reach a caller."""
    cmd = ["pdflatex", "-interaction=nonstopmode"]
    if halt_on_error:
        cmd.append("-halt-on-error")
    cmd += ["-output-directory", tmp, str(src)]
    result = subprocess.run(
        cmd, capture_output=True, text=True,
        encoding="utf-8", errors="replace", cwd=tmp,
    )
    result.stdout = result.stdout or ""
    result.stderr = result.stderr or ""
    return result


async def tex_to_pdf(tex: str, out: Path):
    """Compile a LaTeX string to PDF (used for cover letter)."""
    def _compile():
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "output.tex"
            src.write_text(tex, encoding="utf-8")
            result = _run_pdflatex(src, tmp)
            pdf = Path(tmp) / "output.pdf"
            if not pdf.exists():
                raise RuntimeError(f"pdflatex failed:\n{result.stdout[-3000:]}")
            shutil.copy(str(pdf), str(out))
    await asyncio.to_thread(_compile)


def _measure_tex(tex: str) -> tuple:
    """Compile LaTeX without saving PDF; return (page_count, fill_ratio).
    fill_ratio is pagetotal/pagegoal on the last page — parsed from \\typeout output."""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "doc.tex"
        src.write_text(tex, encoding="utf-8")
        result = _run_pdflatex(src, tmp, halt_on_error=False)
        combined = result.stdout + result.stderr
        # Page count from pdflatex summary line
        pages = 1
        m = re.search(r"Output written on[^(]+\((\d+) page", combined)
        if m:
            pages = int(m.group(1))
        # Fill ratio from \typeout{CVFill:Xpt/Ypt}
        fill = 1.0
        m2 = re.search(r"CVFill:([\d.]+)pt/([\d.]+)pt", combined)
        if m2:
            pt = float(m2.group(1))
            pg = float(m2.group(2))
            fill = min(pt / pg, 1.0) if pg > 0 else 1.0
        return pages, fill


async def _fit_search(cv: dict, s) -> tuple:
    """Binary-search layout presets. Returns (best_preset_index, pages, fill)."""
    lo, hi = 0, len(LAYOUT_PRESETS) - 1
    probe = 3
    result_probe = 3
    last_one_page = None

    for _ in range(7):
        tex = get_cv_tex().render(cv=cv, s=s, layout=LAYOUT_PRESETS[probe])
        pages, fill = await asyncio.to_thread(_measure_tex, tex)

        if pages > 1:
            lo = probe + 1
        elif fill < MIN_PAGE_FILL:
            last_one_page = probe
            hi = probe - 1
        else:
            result_probe = probe
            return result_probe, pages, fill

        if lo > hi:
            result_probe = last_one_page if last_one_page is not None else min(lo, len(LAYOUT_PRESETS) - 1)
            break
        probe = (lo + hi) // 2

    # Measure the chosen preset so we can return accurate pages/fill
    tex = get_cv_tex().render(cv=cv, s=s, layout=LAYOUT_PRESETS[result_probe])
    pages, fill = await asyncio.to_thread(_measure_tex, tex)
    return result_probe, pages, fill


def _experience_from_llm(raw: str, cv: dict) -> dict:
    """Merge an LLM trim/expand response's experience array into `cv`.

    The page-fit adjustment is an optimization, not load-bearing: if the model
    returns malformed JSON, keep the original (already laid-out) CV rather than
    500-ing the whole generation. A slightly off-page CV beats a failed job."""
    parsed = None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        # Salvage: grab the outermost {...} and retry once. Won't fix errors
        # *inside* the object (e.g. a missing comma) — those fall back below.
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            try:
                parsed = json.loads(m.group(0))
            except json.JSONDecodeError:
                parsed = None
    exp = parsed.get("experience") if isinstance(parsed, dict) else None
    if not isinstance(exp, list) or not exp:
        print("[fit] trim/expand returned unusable JSON — keeping original CV", flush=True)
        return cv
    return {**cv, "experience": exp}


async def _enforce_budget(cv: dict, s, jobs_text: str, pages_target: int) -> dict:
    """Drop the least-relevant bullets until the CV fits `pages_target` at the
    tightest layout, or no bullet can be removed without emptying an entry.

    Deterministic and network-free: relevance ranking is pure Python, so this
    always terminates and never crashes on a bad model response (unlike the old
    LLM trim, which both protected every keyword-bearing line — making it a
    no-op on tailored CVs — and could 500 on malformed JSON). Experience is
    drained before projects so the featured projects survive longest."""
    cv = copy.deepcopy(cv)
    tightest = LAYOUT_PRESETS[-1]
    # Upper bound on iterations: one per existing bullet. Guarantees termination.
    max_drops = sum(len(e.get("bullets", []) or [])
                    for sec in ("experience", "projects")
                    for e in (cv.get(sec) or []))
    for _ in range(max_drops + 1):
        tex = get_cv_tex().render(cv=cv, s=s, layout=tightest)
        pages, _fill = await asyncio.to_thread(_measure_tex, tex)
        if pages <= pages_target:
            return cv
        choice = choose_bullet_to_drop(cv, jobs_text)
        if choice is None:
            return cv  # every entry at the 1-bullet floor — cannot shrink further
        section, ei, bi = choice
        cv[section][ei]["bullets"].pop(bi)
    return cv


async def _llm_expand_cv(cv: dict, fill: float, jobs_text: str) -> dict:
    """Add the next-most-relevant REAL bullets toward the target fill when the
    CV is too sparse. Bullets must be genuine, job-relevant content drawn from
    the candidate's real experience — never padding or generic filler. Targets
    the entries most relevant to the jobs first."""
    pct = int(fill * 100)
    target_pct = int(MIN_PAGE_FILL * 100)
    prompt = f"""This CV is only {pct}% full and should reach about {target_pct}% to fill one page properly.
Add the next-most-relevant REAL bullets, 1–2 at a time, to the experience
entries MOST relevant to the jobs below. Each new bullet must be exactly
10–12 words, must describe genuine relevant work for these jobs, and must
contain a job-relevant keyword. No padding, no generic filler — if there is
no genuine relevant content to add to an entry, leave it unchanged.

Jobs being applied to:
{jobs_text[:2000]}

Return ONLY the experience array as raw JSON — no other fields, no markdown:
{{"experience": [...]}}

Current experience:
{json.dumps(cv.get("experience", []), indent=2)}"""

    resp = await or_async.chat.completions.create(
        model=SMALL_MODEL,
        temperature=0,
        extra_body=OR_EXTRA,
        messages=[{"role": "user", "content": prompt}]
    )
    raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', (resp.choices[0].message.content or "").strip())
    return _experience_from_llm(raw, cv)


async def tex_to_pdf_fit(cv_data: dict, s, out: Path, jobs_text: str = ""):
    """Fit the CV per settings.pages: "1" (default) forces a single page by
    deterministically dropping the weakest bullets; "2"/"auto" allow a second
    page only when page 1 overflows AND content warrants it. Layout binary
    search first, then content adjust (deterministic trim / LLM expand)."""
    cv = dict(cv_data)
    pages_target = normalize_pages_target(getattr(s, "pages", "1"))

    # Phase 1 — layout binary search
    result_probe, pages, fill = await _fit_search(cv, s)

    # Phase 2 — content adjust, routed by the pure decision helper
    action = decide_fit_action(pages, fill, result_probe, pages_target, MIN_PAGE_FILL)
    if action == "trim":
        # Deterministic enforcement: drop least-relevant bullets until it fits.
        cv = await _enforce_budget(cv, s, jobs_text, pages_target)
        result_probe, pages, fill = await _fit_search(cv, s)
    elif action == "expand":
        cv = await _llm_expand_cv(cv, fill, jobs_text)
        result_probe, pages, fill = await _fit_search(cv, s)

    # Phase 3 — final compile with the chosen preset
    tex = get_cv_tex().render(cv=cv, s=s, layout=LAYOUT_PRESETS[result_probe])

    def _final():
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "doc.tex"
            src.write_text(tex, encoding="utf-8")
            r = _run_pdflatex(src, tmp)
            pdf = Path(tmp) / "doc.pdf"
            if not pdf.exists():
                raise RuntimeError(f"pdflatex failed:\n{r.stdout[-3000:]}")
            shutil.copy(str(pdf), str(out))

    await asyncio.to_thread(_final)


def proofread_cv(cv_data: dict, client) -> dict:
    """Spell/grammar-correct the summary and every bullet (Sterkens et al. 2023:
    the strongest causal lever). Pure-dict transform so it is unit-testable; never
    mutates the input. proofread() preserves tool names, numbers, dates, keywords."""
    cv = dict(cv_data)
    if cv.get("summary"):
        cv["summary"] = proofread(cv["summary"], client)
    if cv.get("experience"):
        new_exp = []
        for exp in (cv.get("experience") or []):
            e = dict(exp)
            e["bullets"] = [proofread(b, client) for b in e.get("bullets", [])]
            new_exp.append(e)
        cv["experience"] = new_exp
    if cv.get("projects"):
        new_proj = []
        for proj in (cv.get("projects") or []):
            p = dict(proj)
            p["bullets"] = [proofread(b, client) for b in p.get("bullets", [])]
            new_proj.append(p)
        cv["projects"] = new_proj
    return cv


# ── Routes ────────────────────────────────────────────────────────────────────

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


@app.post("/group")
async def group_jobs(req: GroupRequest):
    max_size = max(MAX_GROUP_SIZE_MIN, min(MAX_GROUP_SIZE_CAP, req.max_group_size))
    # Cap each description so a few verbose postings can't blow up the prompt.
    # 2000 (raised from 600): the clusterer needs more of each JD to place a job
    # correctly — too-short snippets caused mis-grouping (e.g. a factory-assembly
    # job landing in a software cluster).
    GROUP_DESC_CHARS = 2000

    def _job_block(i: int, j: Job) -> str:
        head = f"{i}. {j.title} at {j.company}"
        desc = (j.description or "").strip()
        if not desc:
            return head
        snippet = desc[:GROUP_DESC_CHARS]
        return f"{head}\n   {snippet}"

    job_list = "\n".join(_job_block(i, j) for i, j in enumerate(req.jobs))

    resp = await or_async.chat.completions.create(
        model=SMALL_MODEL,
        temperature=0,
        extra_body=OR_EXTRA,
        messages=[{"role": "user", "content": f"""Group these jobs by similar role type. Use both the title and the description — two jobs with the same title can be different roles, and two jobs with different titles can be the same role. Keep each group to at most {max_size} jobs; if a role type has more than that, that is fine — they will be split automatically.

Every group MUST be ONE COHERENT role family — the jobs in it must be close enough that a SINGLE tailored CV serves all of them well. Do NOT create catch-all, "miscellaneous", "other", "general", or "non-technical" buckets that lump unrelated roles together just to place leftovers. Never group by a loose negative trait ("non-technical") or by seniority alone — group by the actual role and domain (e.g. a Mechatronics Engineer co-op is hands-on mechanical/robotics design, NOT "non-technical"; a Business Analyst and a Lab Technician are different families and must not share a group). A precise single-job group is ALWAYS better than a vague mixed bucket.

RELEVANCE-ALIGNED GROUPING: two jobs belong in the same group ONLY if every skill or keyword that one job would force onto the shared CV is at least somewhat relevant to — something the other job would benefit from, use, or value seeing. If a required skill is even slightly irrelevant to a co-grouped job, that is the signal they should NOT share a CV: put them in separate groups. A precise smaller group beats a loose group that drags an irrelevant skill onto a posting that has no use for it.

EVERY job index MUST appear in exactly one group: if a job has no coherent peer, give it its OWN single-job group — never omit a job, and never force it into an unrelated group to avoid a singleton.

{job_list}

Return raw JSON only, no markdown:
{{"groups": [{{"name": "e.g. Data & Analytics", "job_indices": [0, 1]}}]}}

job_indices are 0-based."""}]
    )
    # Qwen (via OpenRouter) is prompted for raw JSON but can fence it (```json …```)
    # or prepend prose, and this call sends no strict json_schema. A bad parse here
    # would 500 the ONE /group call and kill grouping for every job in the batch, so
    # strip fences and degrade to "no model groups" — the coverage net below then
    # makes every job its own single-job group rather than failing the whole run.
    content = (resp.choices[0].message.content if resp.choices else None) or ""
    try:
        parsed = json.loads(_strip_fence(content))
    except (json.JSONDecodeError, ValueError):
        parsed = {}
    if not isinstance(parsed, dict):
        parsed = {}
    groups = _split_oversized(parsed.get("groups", []) or [], max_size)
    # Safety net: never silently drop a job. Some models (observed with Qwen3-235B)
    # omit a posting that has no similar peer; append any uncovered job as its own
    # single-job group so every saved job still gets a CV.
    covered = {i for g in groups for i in (g.get("job_indices") or [])}
    for i, j in enumerate(req.jobs):
        if i not in covered:
            groups.append({"name": j.title or f"Job {i + 1}", "job_indices": [i]})
    return {"groups": groups}


@app.post("/match")
async def match_job(req: MatchRequest):
    """Compute JD coverage for one job against the candidate's REAL CV.

    JD coverage = how much of the job's stated requirements the candidate can
    back up. It is NOT a "fit"/"match"/"hire probability" estimate (Sackett 2022:
    resume cues are low-to-moderate validity). A single LLM call (assess_coverage,
    temp 0) judges the job's requirements against a compact, CV-grounded profile —
    so it sees the candidate's degree, languages, experience and domains, not a
    fixed skill list. The score is then computed in Python (score_from_assessment)
    from the model's matched/missing counts, so it stays transparent: a genuine
    unmet hard gate caps it. Runs server-side from the background queue, fixing
    the old orphan-fetch "score never appears" bug.
    """
    profile = await get_candidate_profile()
    jd_text = f"{req.job.title} at {req.job.company}\n{req.job.description}"

    # One LLM call judges this JD against the candidate's real (condensed) CV.
    assessment = await asyncio.to_thread(assess_coverage, profile, jd_text, or_sync)

    # Score is computed in Python from the assessment, so it's transparent and
    # capped on genuine hard-gate misses. The badge reads score/matched/missing.
    result = score_from_assessment(assessment)
    return {
        "score": result["score"],
        "components": result["components"],
        "matched": result["matched"],
        "missing": result["missing"],
        "disqualifiers_unmet": result["disqualifiers_unmet"],
    }


# ── Generation prompt assembly ─────────────────────────────────────────────────

KEYWORD_LEVEL_DEFS = {
    0: ("Keyword aggressiveness: level 0 (Conservative). Only include a "
        "tool/skill keyword if the master CV already supports it directly. "
        "No reaching, and the Transferable-Tool Rule is OFF at this level."),
    1: ("Keyword aggressiveness: level 1 (Balanced). Include directly-supported "
        "keywords, plus keywords the master CV clearly implies (a parent platform "
        "when a sub-service is shown, a language when its use is described)."),
    2: ("Keyword aggressiveness: level 2 (Aggressive). Surface every keyword THE "
        "TARGET JOBS reference that the candidate can honestly claim or bridge to "
        "from adjacent real experience (Transferable-Tool Rule ON). Mine the "
        "Preferred / Nice-to-have / Bonus lines too — those are the cheapest, "
        "highest-leverage matches. Mirror the job's exact wording. Do NOT list "
        "owned skills the jobs never mention, and never list a tool with zero "
        "basis in the master CV."),
}

TWIST_LEVEL_DEFS = {
    0: ("Twist level: 0 (Verbatim). Restate master-CV facts, lightly reworded. "
        "No reframing and no keyword that is not already present."),
    1: ("Twist level: 1 (Aligned). Reorder and reword to foreground job-relevant "
        "facts; choose which real bullets to show. Do not re-label a task as a "
        "different task."),
    2: ("Twist level: 2 (Reframed). Describe real work using the target role's "
        "vocabulary and emphasise the transferable angle of genuine experience. "
        "Never claim tools or outcomes that did not occur."),
    3: ("Twist level: 3 (Stretched). Present adjacent real experience as directly "
        "applicable and lead with the strongest honest interpretation. Never "
        "invent projects, employers, dates, or metrics."),
    4: ("Twist level: 4 (Maxed). Maximum honest reframing, and a WORKING level: "
        "actively MINE every posting (Responsibilities, Required, Preferred, and "
        "Bonus / nice-to-have) and, for each unmet item, author a specific, "
        "interview-defensible bullet that bridges a real master-CV fact to that "
        "requirement. Claim fast-learnable, same-family tools the candidate could "
        "pick up quickly for an entry-level role (e.g. a named design tool, given "
        "the candidate's real shipped design work). The Hard-Never list still "
        "applies without exception — bridge from something real, never invent."),
}

INTERVIEW_TEST = (
    "Interview-defensibility test: before keeping any bullet, ask whether the "
    "candidate could explain this bullet in an interview without hesitation or "
    "backpedalling. If the honest answer is no, rewrite it to what actually "
    "happened or remove it."
)

HARD_NEVER_BLOCK = (
    "HARD-NEVER LIST (inviolable — overrides the level settings and every other "
    "instruction above). No keyword or twist level may ever cause any of the "
    "following:\n"
    "- Inventing an employer, job title, project, certification, or degree that "
    "the master CV does not contain.\n"
    "- Inventing or altering dates, durations, or employment timelines.\n"
    "- Inventing metrics, percentages, dollar amounts, headcounts, or scale "
    "figures.\n"
    "- Listing a tool, language, or platform with no basis at all in the master CV.\n"
    "- Claiming seniority, ownership, or scope the candidate did not have.\n"
    "- Restating a competency the candidate never demonstrated as if it were "
    "experience.\n"
    "If a target keyword requires crossing any line above, leave it out. "
    "Honesty caps every other instruction."
)


def build_generation_system(s, keyword_level: int, twist_level: int,
                            post_match_note: str, post_match_schema: str,
                            jd_targets=None) -> str:
    """Assemble the /generate system prompt. Pure string assembly so it can be
    unit-tested without any network call."""
    kw_def = KEYWORD_LEVEL_DEFS[keyword_level]
    tw_def = TWIST_LEVEL_DEFS[twist_level]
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
    comments_block = (
        f"\n\nCandidate's notes for this application (honor where reasonable; "
        f"never fabricate to satisfy them):\n{s.comments.strip()}"
        if s.comments and s.comments.strip() else ""
    )
    jd_targets = jd_targets or {"must_haves": [], "nice_to_haves": []}
    target_terms = ", ".join((jd_targets.get("must_haves") or [])
                             + (jd_targets.get("nice_to_haves") or [])) or "(none extracted)"
    mirror_block = (
        "\n\nKeyword mirroring: the target jobs reference these terms — "
        f"{target_terms}. Where the candidate genuinely holds or can bridge to one "
        "from adjacent real experience, use the job's EXACT wording (e.g. write "
        "'OPC-UA' if the job says 'OPC-UA'). Do not surface owned skills the jobs "
        "never mention."
    )
    end_reminder = (
        "\n\nReminder (applies over everything above): emit every enabled section and "
        "do not truncate; keep the bullet budget stated above; mirror the job's exact "
        "keywords for skills the candidate can honestly claim; never invent tools, "
        "employers, dates, or metrics. Honesty caps every other instruction."
    )
    return f"""{GUIDELINES}

The candidate's master CV:
{MASTER_CV}

User settings for this generation:
- Include LinkedIn: {"yes" if s.linkedin else "no"}
- Include GitHub: {"yes" if s.github else "no"}
- Include relevant courses in education: {"yes" if s.courses else "no"}
- Include projects section: {"yes" if s.projects else "no"}
- Include certifications section: {"yes" if s.certifications else "no"}
- Bullets per experience item: {bullets_line}

Calibration for this run — apply at exactly these levels, never above:
- {kw_def}
- {tw_def}

{INTERVIEW_TEST}

{HARD_NEVER_BLOCK}{projects_note}{tight_note}{post_match_note}{comments_block}{mirror_block}

For toggled-off sections emit null (projects, match_scores, certifications, honors) — the schema requires the keys present.

BULLET SUPPLY FOR THE PACKER: For each experience entry, produce MORE candidate bullets than you will finally use — ranked by relevance to the target jobs, most relevant first.{end_reminder}"""


async def generate_cv_data(jobs: List[Job], s: Settings) -> dict:
    """Extract JD targets, call the CV model, reconcile skills, and proofread.
    Returns the raw cv_data dict. Does NOT render a PDF or cover letter."""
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
    # gpt-5.1 is a reasoning model, so reasoning tokens also draw down the cap. If
    # generation stops at the cap (finish_reason == "length") the JSON is truncated
    # mid-string — strict-schema validity is only guaranteed on a clean stop — and
    # json.loads would raise, 500-ing this job and (background.js generates groups
    # in a bare loop) aborting the whole batch. Surface a clear, actionable error.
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

    # Relevance + recall reconciliation over the skills section (truthful, guarded).
    profile = await get_candidate_profile()
    cv_data = await asyncio.to_thread(
        reconcile_skills, cv_data, jd_targets, profile, CANDIDATE_SKILLS,
        keyword_level, twist_level, or_sync)

    # Spell/grammar pass over the finalized CV text (strongest causal lever).
    cv_data = await asyncio.to_thread(proofread_cv, cv_data, or_sync)

    return cv_data


@app.post("/generate")
async def generate(req: GenerateRequest):
    s = req.settings
    jobs_text = jobs_to_text(req.jobs)
    cv_data = await generate_cv_data(req.jobs, s)

    # Render skills.items (list) -> comma string for the template + cover letter.
    # Deep-copy so the cv_data returned to the client retains list items for
    # on-demand cover-letter requests.
    cv_render = copy.deepcopy(cv_data)
    for skill in cv_render.get("skills", []) or []:
        if isinstance(skill.get("items"), list):
            skill["items"] = ", ".join(skill["items"])

    run_id = str(uuid.uuid4())[:8]
    cv_path = OUTPUT_DIR / f"cv_{run_id}.pdf"
    await tex_to_pdf_fit(cv_render, s, cv_path, jobs_text)

    cl_url = None
    if s.cover_letter:
        cl_url = await render_cover_letter(cv_render, jobs_text, s, run_id)

    return {
        "cv_url": f"/download/cv_{run_id}.pdf",
        "cl_url": cl_url,
        "justification": cv_data.get("justification", ""),
        "match_scores": cv_data.get("match_scores", []),
        "cv_data": cv_data,
    }


async def render_cover_letter(cv_data: dict, jobs_text: str, s: Settings, run_id: str) -> str:
    """Render the cover-letter PDF from an already-generated CV and return its
    /download URL. Shared by /generate (inline) and /cover-letter (on demand) so
    the letter is always written from the exact CV the user has. Self-contained:
    re-resolves twist_level from settings so it works without /generate's locals."""
    _, twist_level = resolve_levels(s)
    cl_resp = await or_async.chat.completions.create(
        model=SMALL_MODEL,
        temperature=0,
        extra_body=OR_EXTRA,
        messages=[{"role": "user", "content": build_cover_letter_prompt(cv_data, jobs_text, twist_level)}],
    )
    cl_body = (cl_resp.choices[0].message.content or "").strip()
    cl_body = await asyncio.to_thread(proofread, cl_body, or_sync)
    cl_path = OUTPUT_DIR / f"cl_{run_id}.pdf"
    await tex_to_pdf(get_cl_tex().render(
        contact=cv_data.get("contact") or {},
        paragraphs=[p.strip() for p in cl_body.split("\n\n") if p.strip()],
        today=date.today().strftime("%B %d, %Y"),
        s=s,
    ), cl_path)
    return f"/download/cl_{run_id}.pdf"


@app.post("/cover-letter")
async def cover_letter(req: CoverLetterRequest):
    """On-demand cover letter for a CV that was generated without one. Writes from
    the supplied cv_data (the exact tailored CV the client already has) + that
    group's jobs. A fresh run_id names the PDF; the CV PDF is untouched."""
    jobs_text = jobs_to_text(req.jobs)
    run_id = str(uuid.uuid4())[:8]
    cl_url = await render_cover_letter(req.cv_data, jobs_text, req.settings, run_id)
    return {"cl_url": cl_url}


# ── Cover letter prompt builder ────────────────────────────────────────────────

# Buzzword ban carried verbatim from Guidelines.md rule 12 so the cover letter
# obeys the same tone rules as the CV. Kept as a module constant for testability.
COVER_LETTER_BANNED = (
    "results-driven, passionate team player, leveraged, spearheaded, "
    "dynamic, proactive, synergies, proven track record, cutting-edge"
)

# Hard-never guardrails (spec hard-never list, decision A-series). These are the
# same factual-integrity rules enforced in /generate: nothing fabricated.
COVER_LETTER_HARD_NEVER = (
    "HARD RULES — these override everything else:\n"
    "- Do not invent employers, job titles, dates, degrees, certifications, or "
    "credentials. Use only what appears in the CV content below.\n"
    "- Do not claim years of experience, seniority, or ownership beyond what a "
    "recent graduate could defend in an interview.\n"
    "- Do not state metrics, numbers, or outcomes that are not present in the CV "
    "bullets below.\n"
    f"- Never use buzzwords or filler: {COVER_LETTER_BANNED}. Write plainly, like a human."
)

# Twist-level descriptions. Index = twist_level (0..4). Levels 3-4 are reachable
# only via explicit control (see resolve_levels). Strictness decreases as the level
# rises: 0 sticks to CV wording, 4 allows the most reframing.
_TWIST_GUIDANCE = {
    0: ("Conservative reframing only. Stay close to the wording and claims in the "
        "CV below. Do not introduce framing or emphasis the CV does not already support."),
    1: ("Light reframing. You may rephrase CV content to connect it to the jobs, but "
        "every claim must trace directly back to a CV bullet."),
    2: ("Moderate reframing. You may emphasise the most job-relevant CV content and "
        "draw reasonable connections, while keeping every claim grounded in the CV."),
    3: ("Strong reframing. You may foreground transferable angles aggressively, but "
        "you still may not introduce facts, tools, or outcomes absent from the CV."),
    4: ("Maximum reframing. Foreground transferable angles as strongly as the CV "
        "honestly allows and connect the candidate's real experience to every "
        "requirement the jobs raise. You still may not introduce employers, dates, "
        "metrics, or facts absent from the CV — bridge from real content only."),
}


def build_cover_letter_prompt(cv_data: dict, jobs_text: str, twist_level: int) -> str:
    """Build the gpt-4.1-mini cover-letter prompt from the FULL tailored CV.

    Feeds the summary, every experience bullet, and the skills items into the
    prompt, then injects the shared hard-never + twist-level guardrails. There is
    deliberately NO "echo N keywords" instruction — keyword coverage is handled
    upstream in CV generation, not by the cover letter.
    """
    twist_level = max(0, min(4, int(twist_level)))

    exp_lines = []
    for entry in cv_data.get("experience", []) or []:
        title = entry.get("title", "")
        company = entry.get("company", "")
        header = " at ".join(p for p in (title, company) if p) or "(role)"
        exp_lines.append(f"{header}:")
        for bullet in entry.get("bullets", []) or []:
            exp_lines.append(f"  - {bullet}")
    experience_block = "\n".join(exp_lines) if exp_lines else "(no experience entries)"

    skill_lines = []
    for skill in cv_data.get("skills", []) or []:
        category = skill.get("category", "")
        items = skill.get("items", "")
        if isinstance(items, list):
            items = ", ".join(items)
        skill_lines.append(f"{category}: {items}".strip(": ").strip())
    skills_block = "\n".join(skill_lines) if skill_lines else "(no skills listed)"

    return f"""Write a concise tailored cover letter body for these jobs.

The candidate is a recent graduate. Use ONLY the tailored CV content below as the
source of facts. Connect the candidate's real experience to what the jobs ask for.

CANDIDATE SUMMARY:
{cv_data.get('summary', '')}

CANDIDATE EXPERIENCE (every tailored bullet — draw the letter's evidence from these):
{experience_block}

CANDIDATE SKILLS:
{skills_block}

TARGET JOBS:
{jobs_text}

Reframing latitude — Twist level: {twist_level}.
{_TWIST_GUIDANCE[twist_level]}

{COVER_LETTER_HARD_NEVER}

Return only the body paragraphs (3 short paragraphs max). No greeting, no sign-off, no JSON."""


@app.get("/download/{filename}")
async def download(filename: str):
    # Sanitize — only allow our generated files
    if not filename.startswith(("cv_", "cl_")) or not filename.endswith(".pdf"):
        raise HTTPException(400, "Invalid filename")
    path = OUTPUT_DIR / filename
    if not path.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(path, media_type="application/pdf", filename=filename)


def _safe_name(text: str) -> str:
    """Sanitise a string into a safe bundle-file stem: drop punctuation (keeping
    word chars, whitespace and hyphens), trim, and turn spaces into underscores.
    Single source of truth for how CV / cover-letter files are named in the zip."""
    return re.sub(r"[^\w\s-]", "", text).strip().replace(" ", "_")


def _bundle_job_cl_entries(result: BundleResult) -> List[Tuple[str, str]]:
    """Return (zip_arcname, source_filename) for each present per-job cover letter.
    Pure — no filesystem. Sanitises the group name and job title the same way the
    CV file is named, and dedups collisions (duplicate titles) with _2, _3, …."""
    entries: List[Tuple[str, str]] = []
    group_safe = _safe_name(result.name)
    used: set = set()
    for i, url in enumerate(result.job_cl_urls or []):
        if not url:
            continue
        title = (result.jobs[i].get("title") if i < len(result.jobs) else "") or f"Job{i + 1}"
        title_safe = _safe_name(title) or f"Job{i + 1}"
        base = f"{group_safe}_{title_safe}_CoverLetter"
        name, n = base, 2
        while name in used:
            name = f"{base}_{n}"
            n += 1
        used.add(name)
        entries.append((f"{name}.pdf", url.split("/")[-1]))
    return entries


def build_readme(results: List[BundleResult]) -> str:
    """Render the bundle README markdown. Pure (no filesystem) so it is unit-
    testable. Each position line shows the job's source when present, linked to
    source_url when we have it."""
    readme = f"# CV Bundle\n\n**Generated:** {date.today().strftime('%B %d, %Y')}\n\n---\n\n"
    for i, result in enumerate(results, 1):
        safe = _safe_name(result.name)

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
        for arc, _src in _bundle_job_cl_entries(result):
            files_note += f", `{arc}`"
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


@app.post("/bundle")
async def bundle(req: BundleRequest):
    run_id = str(uuid.uuid4())[:8]
    zip_path = OUTPUT_DIR / f"bundle_{run_id}.zip"

    readme = build_readme(req.results)

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for result in req.results:
            safe = _safe_name(result.name)
            cv_file = result.cv_url.split("/")[-1]
            cv_path = OUTPUT_DIR / cv_file
            if cv_path.exists():
                zf.write(cv_path, f"{safe}_CV.pdf")
            if result.cl_url:
                cl_file = result.cl_url.split("/")[-1]
                cl_path = OUTPUT_DIR / cl_file
                if cl_path.exists():
                    zf.write(cl_path, f"{safe}_CoverLetter.pdf")
            for arc, src in _bundle_job_cl_entries(result):
                p = OUTPUT_DIR / src
                if p.exists():
                    zf.write(p, arc)
        zf.writestr("README.md", readme)

    return {"zip_url": f"/download-zip/bundle_{run_id}.zip"}


@app.get("/download-zip/{filename}")
async def download_zip(filename: str):
    if not filename.startswith("bundle_") or not filename.endswith(".zip"):
        raise HTTPException(400, "Invalid filename")
    path = OUTPUT_DIR / filename
    if not path.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(path, media_type="application/zip", filename=filename)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
