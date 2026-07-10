"""Split scan_dump.json's `results` array into per-group audit bundles.

Each bundle is a self-contained JSON an audit subagent reads: the PURE AI-generated
cv_data, the full job descriptions the CV targets, the comment actually sent, the
generation settings, match scores, and the path to the final (possibly hand-edited)
PDF for reference. Run from repo root:  python tools/build_audit_bundles.py
"""
import json
import re
from pathlib import Path
from difflib import get_close_matches

ROOT = Path(__file__).resolve().parent.parent
DUMP = ROOT / "scan_dump.json"
PDF_DIR = ROOT / "Generations" / "batch13"
OUT = ROOT / "audit_work" / "bundles"
OUT.mkdir(parents=True, exist_ok=True)


def pdf_name(name: str) -> str:
    """Reproduce the server's CV-filename sanitization: keep alnum and '-',
    space -> '_', drop all other punctuation; append '_CV.pdf'."""
    out = []
    for ch in name:
        if ch.isalnum() or ch == "-":
            out.append(ch)
        elif ch == " ":
            out.append("_")
    return "".join(out) + "_CV.pdf"


def main():
    data = json.loads(DUMP.read_text(encoding="utf-8"))
    results = data.get("results", [])
    pdfs = [p.name for p in PDF_DIR.glob("*_CV.pdf")] if PDF_DIR.exists() else []
    index = []

    for i, r in enumerate(results):
        name = r.get("name", f"group_{i}")
        guess = pdf_name(name)
        pdf_path = PDF_DIR / guess
        matched = guess if pdf_path.exists() else None
        if not matched and pdfs:
            close = get_close_matches(guess, pdfs, n=1, cutoff=0.6)
            if close:
                matched = close[0]
                pdf_path = PDF_DIR / matched

        bundle = {
            "index": i,
            "group_name": name,
            "generated_in_batch": r.get("batch"),
            "comment_sent": (r.get("settings") or {}).get("comments", ""),
            "settings": r.get("settings"),
            "pdf_file": str(pdf_path) if matched else None,
            "pdf_exists": bool(matched),
            "justification_notes": r.get("justification"),
            "match_scores": r.get("match_scores"),
            "jobs": [
                {
                    "title": j.get("title"),
                    "company": j.get("company"),
                    "source": j.get("source"),
                    "source_url": j.get("source_url"),
                    "description": j.get("description"),
                }
                for j in (r.get("jobs") or [])
            ],
            "ai_generated_cv_data": r.get("cv_data"),
        }
        fp = OUT / f"result_{i:02d}.json"
        fp.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
        index.append({
            "index": i,
            "group_name": name,
            "n_jobs": len(bundle["jobs"]),
            "comment_sent": bundle["comment_sent"],
            "twist": (r.get("settings") or {}).get("twist_level"),
            "keyword": (r.get("settings") or {}).get("keyword_level"),
            "pages": (r.get("settings") or {}).get("pages"),
            "bundle": str(fp),
            "pdf_file": bundle["pdf_file"],
            "pdf_exists": bundle["pdf_exists"],
        })

    (OUT / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {len(results)} bundles to {OUT}")
    missing = [x for x in index if not x["pdf_exists"]]
    print(f"PDF matched: {len(index) - len(missing)}/{len(index)}")
    if missing:
        print("UNMATCHED PDFs:")
        for x in missing:
            print(f"  [{x['index']:02d}] {x['group_name']}")
    with_comment = [x for x in index if (x["comment_sent"] or "").strip()]
    print(f"Groups generated WITH a non-empty comment: {len(with_comment)}")
    for x in with_comment:
        print(f"  [{x['index']:02d}] {x['group_name']}: {x['comment_sent'][:80]}")


if __name__ == "__main__":
    main()
