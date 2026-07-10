"""Step 3b — extract a Workflow run's results into audit_work/<batch>/findings.json.

The Workflow tool writes its result to a .output file (a JSON object shaped like
{summary, agentCount, logs, result:{results:[...]}}). Point this at that file; it
unwraps result.results and saves the array the apply step consumes.

Usage:  python -m tools.batch_audit.save_findings <batch> <path-to-workflow-output-file>
"""
from __future__ import annotations
import json, sys
from pathlib import Path

from tools.batch_audit.paths import layout


def main(batch: str, output_file: str) -> int:
    L = layout(batch)
    raw = Path(output_file).read_text(encoding="utf-8", errors="replace")
    d = json.loads(raw)
    # unwrap common shapes: {result:{results:[]}} | {results:[]} | [ ... ]
    res = None
    if isinstance(d, dict):
        if isinstance(d.get("result"), dict):
            res = d["result"].get("results")
        res = res if res is not None else d.get("results")
    elif isinstance(d, list):
        res = d
    if res is None:
        raise SystemExit("could not find a results array in the workflow output")
    L["work"].mkdir(parents=True, exist_ok=True)
    L["findings"].write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    ne = sum(1 for r in res if r.get("needs_edit"))
    kept = sum(len(r.get("kept_edits") or []) for r in res)
    rej = sum(len(r.get("rejected") or []) for r in res)
    regens = sum(len(r.get("regen_requests") or []) for r in res)
    print(f"[{batch}] findings: {len(res)} groups | needs_edit={ne} | kept_edits={kept} | "
          f"rejected={rej} | regen_requests={regens}")
    print(f"wrote {L['findings']}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("usage: python -m tools.batch_audit.save_findings <batch> <workflow-output-file>")
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
