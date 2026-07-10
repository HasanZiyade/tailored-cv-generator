"""Network-free metrics scoring a tailored cv_data against a JD-target set.
Mirrors reconcile.py's relevance rules so eval and behavior stay in sync."""
from __future__ import annotations
from typing import Set

from server.ontology import normalize_term, same_family
from server.coverage import _covered

# Families that should appear ONLY when the JD references them (the audit's leaks).
GATED_FAMILIES = {"industrial_automation", "web_stack", "big_data", "data_platform",
                  "protocol", "cad", "erp"}
# Terms that survive even with no JD support (universal baseline skills).
CORE_IDENTITY = {"python", "sql", "git", "excel", "microsoft excel"}


def skill_items(cv_data: dict) -> list[str]:
    out: list[str] = []
    for cat in cv_data.get("skills", []) or []:
        items = cat.get("items", [])
        if isinstance(items, str):
            items = [p.strip() for p in items.split(",")]
        out.extend(i for i in items if i and str(i).strip())
    return [str(i).strip() for i in out]


def SKILL_FAMILY_OF(canon: str):
    from server.ontology import SKILL_ONTOLOGY
    e = SKILL_ONTOLOGY.get(canon)
    return e["family"] if e else None


def _is_relevant(item: str, jd: dict) -> bool:
    canon = normalize_term(item)
    label = item.strip().lower()
    if (canon or label) in CORE_IDENTITY:
        return True
    if canon and canon in jd["ontology_terms"]:
        return True
    if canon and any(same_family(canon, t) for t in jd["ontology_terms"]):
        return True
    return label in jd["raw_tokens"]


def _is_gated_foreign(item: str, jd: dict) -> bool:
    canon = normalize_term(item)
    fam = SKILL_FAMILY_OF(canon) if canon else None
    return fam in GATED_FAMILIES and not _is_relevant(item, jd)


def score_cv(cv_data: dict, jd: dict, candidate_skills: Set[str]) -> dict:
    items = skill_items(cv_data)
    cv_terms = {normalize_term(i) or i.strip().lower() for i in items}

    irrelevant = [i for i in items if _is_gated_foreign(i, jd)]

    musts = jd.get("must_haves", [])
    must_present = [m for m in musts
                    if _covered(m, cv_terms, candidate_skills) and
                    (normalize_term(m) or m.strip().lower()) in cv_terms]
    missing = [m for m in musts
               if (normalize_term(m) or m.strip().lower()) not in cv_terms
               and _covered(m, cv_terms, candidate_skills)]

    overclaim = [i for i in items
                 if (c := normalize_term(i)) is not None
                 and c not in candidate_skills
                 and not _is_relevant(i, jd)]

    return {
        "irrelevant_count": len(irrelevant),
        "irrelevant": irrelevant,
        "must_have_coverage": (len(must_present) / len(musts)) if musts else 1.0,
        "missing_must_haves": len(missing),
        "missing": missing,
        "overclaim_count": len(overclaim),
        "overclaim": overclaim,
        "skill_count": len(items),
    }
