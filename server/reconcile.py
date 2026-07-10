"""Relevance + recall reconciliation over cv_data.skills. Deterministic layer is
network-free and cannot fabricate (it only removes gated-foreign skills and adds
skills the candidate already owns). The optional LLM layer (reconcile_skills) is
guarded so it can only ever surface JD-named terms that bridge from real skills."""
from __future__ import annotations
from typing import List, Set, Tuple

from server.llm import SMALL_MODEL, OR_EXTRA
from server.ontology import normalize_term, same_family, SKILL_ONTOLOGY
from server.coverage import _covered
from server.eval_metrics import GATED_FAMILIES, CORE_IDENTITY, SKILL_FAMILY_OF, _is_relevant


def prune_skills(skills: List[dict], jd: dict) -> Tuple[List[dict], List[str]]:
    """Drop gated-foreign skill items with zero JD overlap. Returns (new_skills, dropped)."""
    out, dropped = [], []
    for cat in skills:
        items = cat.get("items", [])
        if isinstance(items, str):
            items = [p.strip() for p in items.split(",") if p.strip()]
        kept = []
        for item in items:
            canon = normalize_term(item)
            fam = SKILL_FAMILY_OF(canon) if canon else None
            if fam in GATED_FAMILIES and not _is_relevant(item, jd):
                dropped.append(item)
            else:
                kept.append(item)
        if kept:
            out.append({**cat, "items": kept})
    return out, dropped


def _proper(canon: str, fallback: str) -> str:
    """The ontology's primary (proper-cased) alias for a canonical term, else fallback."""
    e = SKILL_ONTOLOGY.get(canon)
    return e["aliases"][0] if e and e.get("aliases") else fallback


def recall_terms(jd: dict, cv_terms: Set[str], candidate_skills: Set[str]) -> List[str]:
    """Surface — in the JD's own wording where possible — every JD-referenced term the
    candidate owns or can bridge to that isn't already on the CV. Deduped by canonical.
    Sources: LLM must/nice (exact JD surface form) + owned ontology terms the JD names."""
    out: List[str] = []
    seen: Set[str] = set()

    def add(label: str, canon: str):
        if not label or canon in cv_terms or canon in seen:
            return
        seen.add(canon)
        out.append(label)

    # 1) LLM-extracted must/nice — keep the JD's exact surface wording.
    for term in list(jd.get("must_haves", [])) + list(jd.get("nice_to_haves", [])):
        canon = normalize_term(term) or term.strip().lower()
        if _covered(term, cv_terms, candidate_skills):
            add(term, canon)

    # 2) Owned ontology terms the JD names (proper-cased) — broadens recall to the
    #    full owned∩JD set the generator may have skipped.
    for canon in jd.get("ontology_terms", set()) or set():
        if canon in candidate_skills:
            add(_proper(canon, canon), canon)

    return out


import json as _json

_RECONCILE_PROMPT = """You refine a CV skills list for these job requirements, honestly.
You may ADD a skill ONLY if the job asks for it AND the candidate can bridge to it from
real adjacent experience in their profile (the "could ramp up before the interview" test).
You may DROP a skill that is irrelevant to these jobs. Never invent a tool unrelated to
the candidate's real experience.

Return RAW JSON only: {{"add":[{{"term":"...","bridges_from":"..."}}],"drop":[{{"term":"...","reason":"..."}}]}}

JOB REQUIREMENTS (must-haves then nice-to-haves):
{reqs}

CANDIDATE PROFILE (the ONLY source of what is real):
{profile}

CURRENT SKILLS ON THE CV:
{skills}"""


def llm_reconcile(skill_items: List[str], jd: dict, profile: str,
                  candidate_skills: Set[str], client) -> dict:
    """One gpt-4.1-mini call, then DETERMINISTIC guards. Returns {"add":[...], "drop":[...]}.
    Guard on add: term must be in jd targets AND bridges_from must map to a real owned term.
    Guard on drop: term must NOT be JD-relevant and NOT core-identity."""
    reqs = ", ".join(jd.get("must_haves", []) + jd.get("nice_to_haves", [])) or "(none)"
    prompt = _RECONCILE_PROMPT.format(reqs=reqs, profile=profile[:4000],
                                      skills=", ".join(skill_items))
    try:
        resp = client.chat.completions.create(
            model=SMALL_MODEL, temperature=0, extra_body=OR_EXTRA,
            messages=[{"role": "user", "content": prompt}])
        data = _json.loads((resp.choices[0].message.content or "").strip()
                           .removeprefix("```json").removeprefix("```").removesuffix("```").strip())
    except Exception:
        return {"add": [], "drop": []}

    if not isinstance(data, dict):
        return {"add": [], "drop": []}

    jd_terms = {normalize_term(t) or t.strip().lower()
                for t in jd.get("must_haves", []) + jd.get("nice_to_haves", [])} | jd.get("ontology_terms", set())
    accepted_add = []
    for a in (data.get("add") or []):
        term = str(a.get("term", "")).strip()
        bridge = normalize_term(str(a.get("bridges_from", ""))) or str(a.get("bridges_from", "")).strip().lower()
        canon = normalize_term(term) or term.lower()
        # DELIBERATE: bridges_from need only be an OWNED skill, not ontology same-family
        # as `term`. The hard guarantee here is narrow but firm — only ever surface a tool
        # the JOB named (canon in jd_terms / raw_tokens), anchored to a REAL owned skill.
        # The *quality* of the bridge is LLM-judged (the prompt's interview-prep test), per
        # the user's aggressive-bridging policy that intentionally permits cross-family
        # bridges the ontology would veto (e.g. Salesforce->SAP). Do NOT add a same_family
        # gate here without revisiting that policy (memory: cv-interpolation-philosophy).
        if (canon in jd_terms or term.lower() in jd.get("raw_tokens", set())) and bridge in candidate_skills:
            accepted_add.append(term)
    accepted_drop = []
    for d in (data.get("drop") or []):
        term = str(d.get("term", "")).strip()
        if not term:
            continue
        canon = normalize_term(term) or term.lower()
        if canon not in jd_terms and canon not in CORE_IDENTITY and term.lower() not in jd.get("raw_tokens", set()):
            accepted_drop.append(term)
    return {"add": accepted_add, "drop": accepted_drop}


def _cv_terms(skills: List[dict]) -> Set[str]:
    terms = set()
    for cat in skills:
        items = cat.get("items", [])
        if isinstance(items, str):
            items = [p.strip() for p in items.split(",")]
        for i in items:
            if i and str(i).strip():
                terms.add(normalize_term(i) or str(i).strip().lower())
    return terms


def _add_terms_to_skills(skills: List[dict], adds: List[str]) -> List[dict]:
    """Append recalled/accepted terms into a dedicated 'Additional' category."""
    if not adds:
        return skills
    skills = [dict(c, items=list(c.get("items", []))) for c in skills]
    skills.append({"category": "Additional (job-relevant)", "items": list(dict.fromkeys(adds))})
    return skills


def reconcile_skills(cv_data: dict, jd: dict, profile: str, candidate_skills: Set[str],
                     keyword_level: int, twist_level: int, client) -> dict:
    """Prune gated-foreign skills, recall owned JD terms, and (at aggressive levels)
    run the guarded LLM reconciler. Never mutates input; never raises on LLM failure."""
    cv = dict(cv_data)
    skills = cv.get("skills", []) or []

    skills, _dropped = prune_skills(skills, jd)

    cv_terms = _cv_terms(skills)
    adds = recall_terms(jd, cv_terms, candidate_skills)

    aggressive = keyword_level >= 2 or twist_level >= 3
    uncovered = [m for m in jd.get("must_haves", [])
                 if (normalize_term(m) or m.lower()) not in (cv_terms | set(adds))]
    if aggressive and uncovered:
        flat = [i for c in skills for i in c.get("items", [])]
        verdict = llm_reconcile(flat, jd, profile, candidate_skills, client)
        adds += [a for a in verdict["add"] if (normalize_term(a) or a.lower()) not in cv_terms]
        if verdict["drop"]:
            drop_canon = {normalize_term(d) or d.lower() for d in verdict["drop"]}
            skills = [{**c, "items": [i for i in c["items"]
                                      if (normalize_term(i) or i.lower()) not in drop_canon]}
                      for c in skills]
            skills = [c for c in skills if c["items"]]

    cv["skills"] = _add_terms_to_skills(skills, adds)
    return cv
