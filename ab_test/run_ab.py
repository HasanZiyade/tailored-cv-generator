"""A/B test CV-generation models via OpenRouter, using the REAL pipeline.

Reuses server.build_generation_system + build_jobs_xml + build_cv_schema so the only
variable is the model. Generates one CV per (job, model), records schema validity,
cost, tokens, reasoning tokens, and latency. Honesty (no fabrication) is graded
separately by an LLM judge over the saved CVs vs MasterCV.md.

Run from repo root:  python ab_test/run_ab.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / ".claude" / "skills" / "using-openrouter" / "scripts"))

from server.server import (  # noqa: E402
    Job, Settings, build_generation_system, build_jobs_xml, resolve_levels, client as openai_client,
)
from server.cv_schema import build_cv_schema  # noqa: E402
from server.jd_targets import extract_jd_targets  # noqa: E402
from or_client import or_client, chat_json, MODELS  # noqa: E402

OUT = REPO / "ab_test" / "out"
OUT.mkdir(parents=True, exist_ok=True)

# CV-tier candidates. Round 2: newer models the user named (slugs verified live
# 2026-06-17 to have a strict-schema provider). Pass slugs directly so the skill's
# canonical MODELS map stays clean of experimental entries.
CAND = {
    "gemini-2.5-pro": "google/gemini-2.5-pro",
    "glm-5.2":        "z-ai/glm-5.2",
}
SUMMARY_FILE = "summary3.json"

# Required top-level keys the strict schema must produce (nullable ones may be null).
REQUIRED_KEYS = {"contact", "summary", "education", "certifications", "honors",
                 "experience", "skills", "projects", "match_scores", "justification"}


def slug(s: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in s.lower())[:40]


def main() -> None:
    s = Settings(projects=False, certifications=True, post_match=False,
                 cover_letter=False, keyword_level=2, twist_level=2, pages="1")
    kw, tw = resolve_levels(s)
    schema = build_cv_schema(s.projects, s.certifications, s.post_match)

    jobs = [Job(**j) for j in json.loads((REPO / "ab_test" / "jobs.json").read_text(encoding="utf-8"))]
    orc = or_client(timeout=240.0, max_retries=2)

    rows: list[dict] = []
    for job in jobs:
        # Faithful to prod: extract JD targets once per job (same input for all models).
        try:
            jd_targets = extract_jd_targets([job.model_dump()], openai_client)
        except Exception as e:  # noqa: BLE001
            print(f"  (jd_targets fell back to None for {job.title}: {e})")
            jd_targets = None
        system = build_generation_system(s, kw, tw, "", "", jd_targets)
        user = build_jobs_xml([job])
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

        for key, model in CAND.items():
            print(f"-> {key:<16} | {job.title} @ {job.company} ...", flush=True)
            row = {"model": key, "slug": model, "job": job.title, "company": job.company}
            t0 = time.time()
            try:
                cv, meta = chat_json(orc, model, messages, schema,
                                     schema_name="tailored_cv", max_tokens=16000)
                dt = time.time() - t0
                keys_ok = REQUIRED_KEYS.issubset(cv.keys())
                (OUT / f"{key}__{slug(job.title)}.json").write_text(
                    json.dumps(cv, indent=2, ensure_ascii=False), encoding="utf-8")
                row.update(ok=True, schema_keys_ok=keys_ok, latency_s=round(dt, 1),
                           cost_usd=meta.get("cost_usd"), served_by=meta.get("served_by"),
                           prompt_tokens=meta.get("prompt_tokens"),
                           completion_tokens=meta.get("completion_tokens"),
                           reasoning_tokens=meta.get("reasoning_tokens"))
                print(f"   ok  {dt:5.1f}s  ${meta.get('cost_usd')}  keys_ok={keys_ok}  via {meta.get('served_by')}")
            except Exception as e:  # noqa: BLE001
                row.update(ok=False, error=f"{type(e).__name__}: {e}")
                print(f"   FAIL  {type(e).__name__}: {str(e)[:200]}")
            rows.append(row)

    (OUT / SUMMARY_FILE).write_text(json.dumps(rows, indent=2), encoding="utf-8")

    print("\n=== SUMMARY ===")
    print(f"{'model':<16}{'job':<42}{'ok':<4}{'keys':<6}{'lat':<7}{'cost':<10}{'cmpl_tok':<9}{'reason_tok'}")
    for r in rows:
        print(f"{r['model']:<16}{r['job'][:40]:<42}{str(r.get('ok')):<4}"
              f"{str(r.get('schema_keys_ok','')):<6}{str(r.get('latency_s','')):<7}"
              f"{str(r.get('cost_usd','')):<10}{str(r.get('completion_tokens','')):<9}{r.get('reasoning_tokens','')}")
    print(f"\nCVs + summary.json written to {OUT}")


if __name__ == "__main__":
    main()
