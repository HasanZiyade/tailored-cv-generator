"""Path layout for a batch CV audit, parameterized by batch name (e.g. 'batch14').

The repo root is found by walking up to the directory that contains server/server.py,
so these scripts work no matter the cwd. Per-batch working files live under
audit_work/<batch>/ (gitignored); the source data is scan_dump.json + the batch's
Generations/<batch>/ folder (CVs + README).
"""
from __future__ import annotations
import sys
from pathlib import Path


def repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in [here, *here.parents]:
        if (parent / "server" / "server.py").exists():
            return parent
    raise RuntimeError("repo root (the dir containing server/server.py) not found")


ROOT = repo_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def layout(batch: str) -> dict:
    gen = ROOT / "Generations" / batch
    work = ROOT / "audit_work" / batch
    return {
        "root": ROOT,
        "batch": batch,
        "gen": gen,
        "readme": gen / "README.md",
        "scan": ROOT / "scan_dump.json",
        "master": ROOT / "MasterCV.md",
        "guidelines": ROOT / "Guidelines.md",
        "work": work,
        "bundles": work / "bundles",
        "jobs_text": work / "jobs_text",
        "patched": work / "patched",
        "index": work / "index.json",
        "findings": work / "findings.json",
        "changelog": work / "changelog.json",
        "wf": work / "_wf.js",
        "compile_report": work / "compile_report.json",
        "verify_report": work / "verify_report.json",
        "regen": work / "regen",
        "regen_index": work / "regen_index.json",
    }
