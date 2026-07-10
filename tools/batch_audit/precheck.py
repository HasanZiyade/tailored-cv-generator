"""Step 0 — freshness gate. Confirms scan_dump.json actually covers this batch
(its per-group cv_data + JDs). scan_dump.json is a MANUAL export of the extension's
chrome.storage.local and goes stale, so a batch generated after the last export
won't be in it. If stale, the skill must ask the user to click the side panel's
'Export data' button and replace scan_dump.json before continuing.

Exit code 0 = fresh (safe to proceed); 1 = stale/missing (stop and re-export).

Usage:  python -m tools.batch_audit.precheck <batch>
"""
from __future__ import annotations
import json, re, sys

from tools.batch_audit.paths import layout


def main(batch: str) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    L = layout(batch)
    if not L["readme"].exists():
        print(f"STALE/MISSING: Generations/{batch}/README.md not found."); return 1
    if not L["scan"].exists():
        print("STALE/MISSING: scan_dump.json not found at repo root."); return 1
    d = json.loads(L["scan"].read_text(encoding="utf-8"))
    jobs = d.get("jobs", []); results = d.get("results", [])
    by_url = {(j.get("source_url") or "").strip() for j in jobs}
    txt = L["readme"].read_text(encoding="utf-8")
    refs = re.findall(r"^- (.+?) @ (.+?) — \[[^\]]+\]\((.+?)\)\s*$", txt, re.M)
    n_groups = len(re.findall(r"^## Group \d+:", txt, re.M))
    matched = sum(1 for *_, u in refs if u.strip() in by_url)
    frac = matched / len(refs) if refs else 0
    print(f"[{batch}] README groups={n_groups} jobs={len(refs)} | scan_dump results={len(results)} jobs={len(jobs)}")
    print(f"URL coverage: {matched}/{len(refs)} ({frac:.0%}) of this batch's postings are in scan_dump.json")
    if frac >= 0.95 and len(results) >= n_groups:
        print("FRESH ✓ — scan_dump.json covers this batch; safe to proceed.")
        return 0
    print("STALE ✗ — scan_dump.json does NOT cover this batch.")
    print("  → In the extension side panel: expand 'Activity log' → click 'Export data (scan_dump.json)',")
    print("    then replace the repo-root scan_dump.json with the downloaded file and re-run.")
    return 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python -m tools.batch_audit.precheck <batch>"); raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
