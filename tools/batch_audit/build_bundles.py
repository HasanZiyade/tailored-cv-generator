"""Step 1 — build self-contained audit bundles for a batch from scan_dump.json.

scan_dump.json must be a FRESH export (it holds results[].cv_data = the real CV
JSON each PDF was rendered from, plus full JDs + settings). README group order is
verified index-aligned with results, so result[i] -> README group[i] -> CV file.

Usage:  python -m tools.batch_audit.build_bundles <batch>   (e.g. batch15)
"""
from __future__ import annotations
import json, re, sys
from pathlib import Path

from tools.batch_audit.paths import layout

BT = chr(96)
FILE_RE = re.compile(BT + r"([^" + BT + r"]+\.pdf)" + BT)


def surfaced_skills(cv: dict) -> list[str]:
    """The flat list of skill items the CV currently surfaces — the union the
    triage agent checks for relevance against each co-grouped job."""
    out = []
    for c in (cv or {}).get("skills") or []:
        items = c.get("items")
        if isinstance(items, str):
            items = [x.strip() for x in items.split(",") if x.strip()]
        for it in items or []:
            if it and it not in out:
                out.append(it)
    return out


def readme_files(readme: Path) -> list[list[str]]:
    txt = readme.read_text(encoding="utf-8")
    blocks = re.split(r"^## Group \d+:\s*", txt, flags=re.M)[1:]
    out = []
    for b in blocks:
        m = re.search(r"\*\*Files:\*\*(.+)", b)
        out.append(FILE_RE.findall(m.group(1)) if m else [])
    return out


def main(batch: str) -> int:
    L = layout(batch)
    if not L["scan"].exists():
        print(f"ERROR: {L['scan']} missing"); return 1
    if not L["readme"].exists():
        print(f"ERROR: {L['readme']} missing — is Generations/{batch}/ present?"); return 1

    d = json.loads(L["scan"].read_text(encoding="utf-8"))
    results = d.get("results", [])
    gfiles = readme_files(L["readme"])

    # Coverage / freshness guard: every README job URL must be in scan_dump jobs.
    jobs = d.get("jobs", [])
    by_url = {(j.get("source_url") or "").strip() for j in jobs}
    refs = re.findall(r"^- (.+?) @ (.+?) — \[[^\]]+\]\((.+?)\)\s*$",
                      L["readme"].read_text(encoding="utf-8"), re.M)
    miss = [u for *_, u in refs if u.strip() not in by_url]
    if len(gfiles) != len(results):
        print(f"WARN: README groups ({len(gfiles)}) != results ({len(results)}) — "
              f"scan_dump.json may be STALE. Re-export via the side panel 'Export data' button.")
    if miss:
        print(f"WARN: {len(miss)}/{len(refs)} README job URLs are NOT in scan_dump.json — "
              f"the export is likely STALE for {batch}. Re-export and retry. Examples:")
        for u in miss[:3]:
            print("   ", u)

    n = min(len(gfiles), len(results))
    L["bundles"].mkdir(parents=True, exist_ok=True)
    L["jobs_text"].mkdir(parents=True, exist_ok=True)
    index, seen = [], {}
    for i in range(n):
        r = results[i]
        files = gfiles[i]
        orig_pdf = files[0] if files else None
        slug = Path(orig_pdf).stem if orig_pdf else re.sub(r"\W+", "_", r.get("name", f"group_{i}"))
        if slug in seen:
            seen[slug] += 1; slug = f"{slug}__{seen[slug]}"
        else:
            seen[slug] = 0
        jobs_b = [{"title": j.get("title"), "company": j.get("company"),
                   "source_url": j.get("source_url"), "description": j.get("description", "")}
                  for j in (r.get("jobs") or [])]
        bundle = {
            "index": i, "group_name": r.get("name"), "slug": slug, "orig_pdf": orig_pdf,
            "settings": r.get("settings") or {}, "cv_data": r.get("cv_data"),
            "match_scores": r.get("match_scores"), "jobs": jobs_b,
            "surfaced_skills": surfaced_skills(r.get("cv_data") or {}),
        }
        (L["bundles"] / f"{i:02d}.json").write_text(
            json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
        jt = "\n\n".join(f"JOB {k+1}: {j['title']} at {j['company']}\n{j['description']}"
                         for k, j in enumerate(jobs_b))
        (L["jobs_text"] / f"{i:02d}.txt").write_text(jt, encoding="utf-8")
        s = bundle["settings"]
        index.append({
            "index": i, "slug": slug, "group_name": r.get("name"), "orig_pdf": orig_pdf,
            "n_jobs": len(jobs_b), "twist": s.get("twist_level"), "keyword": s.get("keyword_level"),
            "pages": s.get("pages"),
            "bundle": str((L["bundles"] / f"{i:02d}.json")),
            "exists": bool(orig_pdf and (L["gen"] / orig_pdf).exists()),
        })
    L["index"].write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    missing_pdf = [x["slug"] for x in index if not x["exists"]]
    print(f"[{batch}] bundles={len(index)} jobs={sum(x['n_jobs'] for x in index)} "
          f"missing_pdf={missing_pdf or 'none'} twist={sorted({x['twist'] for x in index})} "
          f"keyword={sorted({x['keyword'] for x in index})}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python -m tools.batch_audit.build_bundles <batch>"); raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
