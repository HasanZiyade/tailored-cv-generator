"""Regenerate batch13 clusters through the NEW Generation Core v2 pipeline (real API)
and score them with the same metrics as the baseline. No PDF/MiKTeX — we only need
cv_data to evaluate relevance/recall.

Usage:
    python tools/regen_after.py 3          # one cluster (validate end-to-end first)
    python tools/regen_after.py all        # all 32 -> writes audit_work/eval_after.json

For each cluster: extract_jd_targets (gpt-5-nano) -> CV via gpt-5.1 Structured Outputs
-> reconcile_skills (prune + recall + guarded LLM). Cover letter / post-match / PDF are
intentionally skipped. Scored with eval_metrics.score_cv on the SAME offline JD-target
basis used for the baseline, so the before/after delta is apples-to-apples.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server.server as S
from server.jd_targets import extract_jd_targets
from server.cv_schema import build_cv_schema
from server.reconcile import reconcile_skills
from server.eval_metrics import score_cv
from server.ontology import find_terms_in_text
from server.packer import _tokens

BUNDLES = ROOT / "audit_work" / "bundles"
AFTER = ROOT / "audit_work" / "after_bundles"
AFTER.mkdir(parents=True, exist_ok=True)

try:                                   # Windows console is cp1252; CV text has unicode.
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

PROFILE = S.CANDIDATE_PROFILE or S.MASTER_CV
CAND = S.CANDIDATE_SKILLS


def offline_jd(jobs):
    text = "\n".join(f"{j.get('title','')} {j.get('description','')}" for j in jobs)
    return {"must_haves": sorted(find_terms_in_text(text)), "nice_to_haves": [],
            "disqualifiers": [], "ontology_terms": find_terms_in_text(text),
            "raw_tokens": _tokens(text)}


def gen_cv(jobs, settings):
    kw, tw = S.resolve_levels(settings)
    jd = extract_jd_targets(jobs, S.client)
    system = S.build_generation_system(settings, kw, tw, "", "", jd)
    job_objs = [S.Job(**{k: j.get(k, "") for k in ("title", "company", "description")}) for j in jobs]
    resp = S.client.chat.completions.create(
        model="gpt-5.1", max_completion_tokens=8192,
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": S.build_jobs_xml(job_objs)}],
        response_format={"type": "json_schema", "json_schema": {
            "name": "tailored_cv", "strict": True,
            "schema": build_cv_schema(settings.projects, settings.certifications, settings.post_match)}},
    )
    cv = json.loads(resp.choices[0].message.content or "{}")
    cv = reconcile_skills(cv, jd, PROFILE, CAND, kw, tw, S.client)
    return cv


def run_one(path):
    """Generate (real API) or REUSE an already-generated after-CV. Resume-safe:
    if audit_work/after_bundles/<name> exists, reuse it (no API call). Returns
    (cv, jobs, group)."""
    after_p = AFTER / path.name
    if after_p.exists():
        b = json.loads(after_p.read_text(encoding="utf-8"))
        return b.get("ai_generated_cv_data") or {}, b.get("jobs", []), b.get("group_name")
    b = json.loads(path.read_text(encoding="utf-8"))
    raw = b.get("settings") or {}
    settings = S.Settings(**{**raw, "cover_letter": False, "post_match": False})
    jobs = b.get("jobs", [])
    cv = gen_cv(jobs, settings)
    (after_p).write_text(json.dumps({**b, "ai_generated_cv_data": cv}, indent=2,
                                    ensure_ascii=False), encoding="utf-8")
    return cv, jobs, b.get("group_name")


def main(arg):
    paths = sorted(BUNDLES.glob("result_*.json"))
    if arg != "all":
        idxs = {int(x) for x in arg.split(",")}
        paths = [p for p in paths if int(p.stem.split("_")[1]) in idxs]
    rows, agg = [], {"irrelevant_count": 0, "missing_must_haves": 0, "overclaim_count": 0}
    for p in paths:
        cv, jobs, group = run_one(p)
        m = score_cv(cv, offline_jd(jobs), CAND)
        m["group"] = group
        rows.append(m)
        for k in agg:
            agg[k] += m[k]
        print(f"[{p.stem}] {group}: irrelevant={m['irrelevant_count']} "
              f"missing={m['missing_must_haves']} overclaim={m['overclaim_count']}")
    if arg == "all":
        (ROOT / "audit_work" / "eval_after.json").write_text(
            json.dumps({"mode": "after", "groups": rows, "aggregate": agg, "n": len(rows)},
                       indent=2), encoding="utf-8")
    print(f"\nAGGREGATE over {len(rows)}: {agg}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "all")
