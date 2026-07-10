"""Extract plain text from a generated CV PDF. pdftotext -layout keeps the
visual column/section order; pdfplumber is a pure-Python fallback. Used to give
the Phase-3 agent the original CV content as verbatim ground truth."""
from __future__ import annotations
import subprocess, sys, shutil
from pathlib import Path


def extract(pdf_path: str | Path) -> str:
    pdf_path = str(pdf_path)
    if shutil.which("pdftotext"):
        r = subprocess.run(["pdftotext", "-layout", pdf_path, "-"],
                           capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if r.returncode == 0 and (r.stdout or "").strip():
            return r.stdout
    import pdfplumber  # fallback
    out = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            out.append(page.extract_text() or "")
    return "\n".join(out)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    print(extract(sys.argv[1]))
