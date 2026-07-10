"""Score CVs against their JD targets over the audit bundles. Two modes:
    python tools/eval_generation.py baseline   # score the EXISTING batch13 cv_data
    python tools/eval_generation.py after        # same bundles, after regeneration
Writes audit_work/eval_<mode>.json with per-group + aggregate metrics."""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.eval_metrics import score_cv
from server.coverage import build_candidate_skills
from server.ontology import find_terms_in_text
from server.packer import _tokens

BUNDLES = ROOT / "audit_work" / "bundles"
MASTER = (ROOT / "MasterCV.md").read_text(encoding="utf-8")
CAND = build_candidate_skills(MASTER)


def jd_targets_offline(jobs: list) -> dict:
    text = "\n".join(f"{j.get('title','')} {j.get('description','')}" for j in jobs)
    onto = find_terms_in_text(text)
    return {"must_haves": sorted(onto), "nice_to_haves": [], "disqualifiers": [],
            "ontology_terms": onto, "raw_tokens": _tokens(text)}


def main(mode: str):
    rows, agg = [], {"irrelevant_count": 0, "missing_must_haves": 0, "overclaim_count": 0}
    for bundle in sorted(BUNDLES.glob("result_*.json")):
        b = json.loads(bundle.read_text(encoding="utf-8"))
        cv = b.get("ai_generated_cv_data") or {}
        jd = jd_targets_offline(b.get("jobs", []))
        m = score_cv(cv, jd, CAND)
        m["group"] = b.get("group_name")
        rows.append(m)
        for k in agg:
            agg[k] += m[k]
    out = {"mode": mode, "groups": rows, "aggregate": agg, "n": len(rows)}
    (ROOT / "audit_work" / f"eval_{mode}.json").write_text(
        json.dumps(out, indent=2), encoding="utf-8")
    print(f"{mode}: n={len(rows)} aggregate={agg}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "baseline")
