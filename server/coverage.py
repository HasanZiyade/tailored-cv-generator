# server/coverage.py
"""JD-coverage scoring helpers.

This module is the analytical core behind the "JD coverage" label (never
"fit"/"match"/"hire probability"). It has three responsibilities:

  1. build_candidate_skills  — what the candidate verifiably owns (from master CV)
  2. extract_requirements    — what a job demands           (LLM, default temp)
  3. evidence_strength /     — how well a tailored CV covers the job, scored in
     score_coverage            Python so the number is auditable, not self-reported.

Tasks 4 (this step), 5 (extract_requirements) and 6 (score_coverage) build it up.
"""
from __future__ import annotations

from server.llm import SMALL_MODEL, OR_EXTRA

import re
from typing import Set

from server.ontology import find_terms_in_text


def build_candidate_skills(master_cv_text: str) -> Set[str]:
    """Return the set of canonical terms the candidate verifiably owns.

    Runs the ontology's alias matcher over the ENTIRE master CV — including
    prose summary, bullets and skills lists — so a tool only mentioned in a
    sentence ("wrote SQL queries") still counts as owned evidence.
    """
    if not master_cv_text:
        return set()
    return find_terms_in_text(master_cv_text)


def evidence_strength(cv_terms: Set[str], candidate_skills: Set[str]) -> float:
    """Share (0..1) of cv_terms verbatim-supported by the master CV.

    cv_terms        — canonical terms the generator placed on the tailored CV.
    candidate_skills — canonical terms actually owned (build_candidate_skills).

    A high value means the CV claims little it cannot back up. Empty cv_terms is
    vacuously perfect (1.0): nothing was claimed, so nothing is unsupported.
    This is computed here in Python — the generator never self-reports it.
    """
    if not cv_terms:
        return 1.0
    supported = sum(1 for t in cv_terms if t in candidate_skills)
    return supported / len(cv_terms)


# --- append to server/coverage.py ---

import json
from typing import Dict

_REQ_KEYS = ("must_haves", "nice_to_haves", "disqualifiers")

_REQ_PROMPT = """You extract structured requirements from a job description.

Return RAW JSON only, no markdown fences, with EXACTLY these three keys:
{{"must_haves": [...], "nice_to_haves": [...], "disqualifiers": [...]}}

- must_haves: hard skills/tools/qualifications the role clearly requires.
- nice_to_haves: skills described as preferred, bonus, or a plus.
- disqualifiers: hard gates that, if unmet, make the candidate ineligible
  (e.g. "10+ years experience", "active security clearance", "on-site only").

Use short canonical names for skills (e.g. "Python", "SQL", "Power BI"),
not full sentences. If a category is empty, return an empty list for it.

JOB DESCRIPTION:
{jd}"""


def _strip_fence(text: str) -> str:
    """Remove a leading/trailing ```json ... ``` fence if the model added one."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1] if "\n" in t else t[3:]
        if t.endswith("```"):
            t = t[: -3]
    return t.strip()


def extract_requirements(jd_text: str, client) -> Dict[str, list]:
    """Ask gpt-5-nano for the JD's must/nice/disqualifier requirements.

    Always returns the three-key contract shape with list values, even if the
    model omits keys or emits unparseable text (then all lists are empty).
    `client` is injected (the sync OpenAI client in production, a fake in tests).
    """
    # NOTE: no `temperature` — GPT-5 models (gpt-5-nano) reject a custom
    # temperature on Chat Completions (400 error), which previously made /match
    # 500 on every call. The strict JSON prompt keeps the output stable enough.
    resp = client.chat.completions.create(
        model=SMALL_MODEL,
        temperature=0,
        extra_body=OR_EXTRA,
        messages=[{"role": "user", "content": _REQ_PROMPT.format(jd=jd_text)}],
    )
    raw = resp.choices[0].message.content or ""
    try:
        data = json.loads(_strip_fence(raw))
    except (json.JSONDecodeError, ValueError):
        data = {}

    out: Dict[str, list] = {}
    for key in _REQ_KEYS:
        val = data.get(key, []) if isinstance(data, dict) else []
        out[key] = list(val) if isinstance(val, (list, tuple)) else []
    return out


# --- append to server/coverage.py ---

from server.ontology import normalize_term, is_transferable

# Component weights for the weighted sum. TBD/tunable.
WEIGHTS = {"must_have": 0.55, "nice_to_have": 0.20, "title": 0.10, "evidence": 0.10}

# One unmet hard requirement caps the final score at this value. TBD/tunable.
# NOTE: the cap is a separate operation from any penalty — here it is applied
# as a hard ceiling via min(), independent of the weighted sum below.
DISQUALIFIER_CAP = 49


def _covered(jd_term: str, cv_terms: Set[str], candidate_skills: Set[str]) -> bool:
    """Is a single JD requirement satisfied by the tailored CV?

    A requirement is covered when its canonical form is present on the CV
    directly, OR is claimable from an owned same-family term (transferable
    tool rule), OR a same-family term actually appears on the CV.
    """
    canon = normalize_term(jd_term)
    if canon is None:
        # Unknown to the ontology: only a literal lower-case match can cover it.
        return jd_term.strip().lower() in cv_terms
    if canon in cv_terms:
        return True
    if is_transferable(candidate_skills, canon):
        return True
    # Same-family term present directly on the CV also covers it.
    return any(
        (cv := normalize_term(t)) is not None and _same_family_safe(cv, canon)
        for t in cv_terms
    )


def _same_family_safe(a: str, b: str) -> bool:
    from server.ontology import same_family
    return same_family(a, b)


def _coverage_ratio(req_terms, cv_terms, candidate_skills):
    """Fraction of a requirement list that is covered. Empty list -> 1.0.

    matched/missing are labelled with the JD's own term (lower-cased) so the
    audit surface mirrors what the job actually asked for — e.g. a "Postgres"
    ask covered via an owned SQL-family term shows up as "postgres", not the
    internal canonical "postgresql". Coverage itself is still decided through
    the ontology in _covered (normalize + same-family + transferable rule).
    """
    if not req_terms:
        return 1.0, [], []
    matched, missing = [], []
    for raw in req_terms:
        label = raw.strip().lower()
        if _covered(raw, cv_terms, candidate_skills):
            matched.append(label)
        else:
            missing.append(label)
    return len(matched) / len(req_terms), matched, missing


def score_coverage(reqs: Dict, cv_terms: Set[str], candidate_skills: Set[str]) -> Dict:
    """Compute the JD-coverage score (0-100) for a tailored CV against a JD.

    Steps, in order:
      1. must_have / nice_to_have coverage ratios via the ontology
         (normalize + same-family + transferable-tool rule).
      2. title component — placeholder 0.0 (JD title not threaded here yet).
      3. evidence component — share of cv_terms backed by the master CV.
      4. weighted sum (WEIGHTS) -> 0-100  (the raw, pre-cap score).
      5. SEPARATELY, if any hard requirement is unmet, apply DISQUALIFIER_CAP
         as a ceiling. (Penalty and cap are intentionally distinct operations;
         only the cap is wired up here — penalty is reserved/tunable.)

    Returns the full contract dict. Label this number "JD coverage" upstream,
    never "fit"/"match"/"hire probability".
    """
    must_ratio, must_matched, must_missing = _coverage_ratio(
        reqs.get("must_haves", []), cv_terms, candidate_skills
    )
    nice_ratio, nice_matched, nice_missing = _coverage_ratio(
        reqs.get("nice_to_haves", []), cv_terms, candidate_skills
    )

    # title: not threaded into this signature yet; 0.0 placeholder is acceptable.
    title_component = 0.0
    # evidence: how much of what the CV claims the master actually supports.
    evidence_component = evidence_strength(cv_terms, candidate_skills)

    components = {
        "must_have": must_ratio,
        "nice_to_have": nice_ratio,
        "title": title_component,
        "evidence": evidence_component,
    }

    # 4. Weighted sum -> raw 0-100 score.
    raw = (
        WEIGHTS["must_have"]    * components["must_have"]
        + WEIGHTS["nice_to_have"] * components["nice_to_have"]
        + WEIGHTS["title"]        * components["title"]
        + WEIGHTS["evidence"]     * components["evidence"]
    )
    score = round(raw * 100)

    # 5. Disqualifier handling — a SEPARATE operation from the weighted sum.
    #    Any hard requirement not covered by the CV is "unmet".
    disq_unmet = [
        (normalize_term(d) or d)
        for d in reqs.get("disqualifiers", [])
        if not _covered(d, cv_terms, candidate_skills)
    ]
    if disq_unmet:
        # CAP: hard ceiling via min(). (A multiplicative PENALTY would be a
        # distinct, additional knob — deliberately not applied here.)
        score = min(score, DISQUALIFIER_CAP)

    return {
        "score": int(max(0, min(100, score))),
        "components": components,
        "matched": must_matched + nice_matched,
        "missing": must_missing + nice_missing,
        "disqualifiers_unmet": disq_unmet,
    }


# ── LLM-judged coverage (CV-grounded) ─────────────────────────────────────────
# The ontology set-matching above only knows ~45 hardcoded tools — it is blind to
# degrees, languages, soft skills, experience level and domain, so real JDs score
# nonsensically (e.g. "no bachelor's degree" for someone with a master's). The
# functions below instead condense the master CV ONCE into a compact profile, then
# judge each JD against that profile with one cheap LLM call, so the score reflects
# the candidate's real qualifications. The number is still computed in Python
# (score_from_assessment) from the model's matched/missing counts, so it stays
# transparent — a genuine unmet hard gate caps it.

_CONDENSE_PROMPT = """Condense this candidate's CV into a compact, factual profile used to judge job fit.
Keep only what's needed to decide whether they meet a job's requirements. Be terse and keyword-ish — short phrases, not sentences. Invent nothing; omit a heading if the CV lacks it.

Use these headings:
Education: degree level(s) + field(s) + institution + grad year/status (+ GPA if notable).
Experience: total years and seniority (e.g. "new grad", "~2 yrs", "intern-level"); roles/titles held.
Skills & tools: languages, frameworks, platforms, software (comma-separated).
Domains: industries / problem areas worked in.
Languages: spoken languages (+ proficiency).
Strengths: methods/soft skills actually evidenced (e.g. data analysis, stakeholder comms).
Work authorization / location: only if the CV states it.

CV:
{cv}"""


def condense_candidate_profile(master_cv: str, client) -> str:
    """One-time: compress the full master CV into a compact match profile.

    Run ONCE and cached — the result is sent with every per-job /match call, so
    keeping it small is what makes per-job scoring cheap. gpt-4.1-mini @ temp 0
    for a stable, factual condensation.
    """
    resp = client.chat.completions.create(
        model=SMALL_MODEL,
        temperature=0,
        extra_body=OR_EXTRA,
        messages=[{"role": "user", "content": _CONDENSE_PROMPT.format(cv=master_cv)}],
    )
    return (resp.choices[0].message.content or "").strip()


_ASSESS_PROMPT = """You judge how well a candidate covers ONE job's requirements, using ONLY the candidate profile provided. Never assume qualifications the profile does not show.

Return RAW JSON only (no markdown), EXACTLY these keys:
{{"matched": [...], "missing": [...], "must_have_total": int, "must_have_met": int, "nice_total": int, "nice_met": int, "hard_gates_unmet": [...]}}

- matched: short labels for requirements the candidate clearly MEETS (evidence in the profile).
- missing: short labels for required/expected things NOT evidenced in the profile.
- must_have_total / must_have_met: number of the job's HARD (required) qualifications, and how many the candidate meets.
- nice_total / nice_met: same counts for PREFERRED/bonus qualifications.
- hard_gates_unmet: ONLY genuine disqualifying gates the candidate ACTUALLY FAILS — e.g. a strict minimum years of experience they do not have, a specific required degree/field they lack, or required clearance / work-authorization / on-site location they do not meet.
  CRITICAL: if the candidate satisfies a qualification (e.g. they HOLD a relevant degree), it is NOT a gate — do not list it. Be conservative: most jobs have zero or one true gate, and an empty list is the common case.

CANDIDATE PROFILE:
{profile}

JOB:
{jd}"""


_ASSESS_KEYS_LIST = ("matched", "missing", "hard_gates_unmet")
_ASSESS_KEYS_INT = ("must_have_total", "must_have_met", "nice_total", "nice_met")


def _normalize_assessment(data) -> Dict:
    """Coerce the model's JSON into the strict assessment shape (defensive)."""
    if not isinstance(data, dict):
        data = {}
    out: Dict = {}
    for k in _ASSESS_KEYS_LIST:
        v = data.get(k, [])
        out[k] = [str(x) for x in v] if isinstance(v, (list, tuple)) else []
    for k in _ASSESS_KEYS_INT:
        v = data.get(k, 0)
        out[k] = v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
    # met can never exceed total.
    if out["must_have_total"]:
        out["must_have_met"] = min(out["must_have_met"], out["must_have_total"])
    if out["nice_total"]:
        out["nice_met"] = min(out["nice_met"], out["nice_total"])
    return out


def assess_coverage(profile: str, jd_text: str, client) -> Dict:
    """One LLM call: judge a JD against the candidate profile (CV-grounded).

    Returns the normalized assessment dict. gpt-4.1-mini @ temp 0 for stable,
    structured output. Unparseable output degrades to an empty assessment.
    """
    resp = client.chat.completions.create(
        model=SMALL_MODEL,
        temperature=0,
        extra_body=OR_EXTRA,
        messages=[{"role": "user",
                   "content": _ASSESS_PROMPT.format(profile=profile, jd=jd_text)}],
    )
    raw = resp.choices[0].message.content or ""
    try:
        data = json.loads(_strip_fence(raw))
    except (json.JSONDecodeError, ValueError):
        data = {}
    return _normalize_assessment(data)


# Weights for the CV-grounded score when BOTH buckets exist. If a job has only
# must-haves (or only nice-to-haves), that bucket's ratio is used directly so an
# empty bucket never inflates or deflates the score.
ASSESS_WEIGHTS = {"must_have": 0.75, "nice_to_have": 0.25}


# A "hard gate" caps the score ONLY if it names a genuine STRUCTURAL disqualifier
# the candidate provably fails — minimum years of experience, work authorization,
# security clearance, a required license/registration, or an on-site/location
# requirement. Models (incl. Qwen3-235B) routinely dump ordinary missing must-haves
# into hard_gates_unmet (e.g. "shift_flexibility", "lab_equipment_experience"),
# which used to slam an otherwise-strong score down to the cap. We only honor gates
# matching one of these structural patterns; soft skill/experience gaps never gate.
# Under-capping is the deliberately-safe direction (a missed gate just leaves a
# higher coverage number; a false gate destroyed a good match).
_GENUINE_GATE_RE = re.compile(
    r"\b\d+\s*\+?\s*(?:years?|yrs?)\b"                      # minimum years of experience
    r"|work\s*(?:authoriz|authoris|permit)|authoriz\w*\s+to\s+work"
    r"|right to work|eligible to work|\bvisa\b|citizenship|\bcitizen\b|permanent resident"
    r"|security clearance|\bclearance\b|top secret"        # clearance
    r"|licen[cs]e[d]?\b|professional engineer|p\.?eng\b|\bregist(?:ration|ered)\b"  # license/registration
    r"|on-?site|in-?person|must reside|must be located|reloca",  # location
    re.IGNORECASE,
)


def _is_genuine_gate(text: str) -> bool:
    """True only for gates that read like a real structural disqualifier; soft
    skill/experience gaps the model mislabels as gates return False."""
    return bool(_GENUINE_GATE_RE.search(text or ""))


def score_from_assessment(a: Dict) -> Dict:
    """Compute the 0-100 JD-coverage score from an LLM assessment, in Python.

    The number is a transparent function of the model's matched/missing counts
    (must-haves weighted above nice-to-haves). A genuine unmet hard gate caps the
    score at DISQUALIFIER_CAP (a real ceiling, applied separately from the sum).
    Returns the same contract dict the badge consumes.
    """
    mt, mm = a["must_have_total"], a["must_have_met"]
    nt, nm = a["nice_total"], a["nice_met"]
    matched, missing = a["matched"], a["missing"]

    must_ratio = (mm / mt) if mt > 0 else None
    nice_ratio = (nm / nt) if nt > 0 else None
    if must_ratio is not None and nice_ratio is not None:
        raw = (ASSESS_WEIGHTS["must_have"] * must_ratio
               + ASSESS_WEIGHTS["nice_to_have"] * nice_ratio)
    elif must_ratio is not None:
        raw = must_ratio
    elif nice_ratio is not None:
        raw = nice_ratio
    else:
        # No counts returned — fall back to the matched/missing list balance.
        total = len(matched) + len(missing)
        raw = (len(matched) / total) if total else 1.0

    score = round(raw * 100)
    # Only GENUINE structural gates cap the score — soft skill/experience gaps the
    # model mislabels as "gates" must not (that bug plummeted good matches to ~49%).
    gates = [g for g in a["hard_gates_unmet"] if _is_genuine_gate(g)]
    if gates:
        score = min(score, DISQUALIFIER_CAP)

    return {
        "score": int(max(0, min(100, score))),
        "components": {
            "must_have": must_ratio if must_ratio is not None else 1.0,
            "nice_to_have": nice_ratio if nice_ratio is not None else 1.0,
        },
        "matched": matched,
        "missing": missing,
        "disqualifiers_unmet": gates,
    }
