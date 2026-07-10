"""Compile a patched CV JSON to a fitted PDF using the real server render path.

Usage: python tools/edit_cv.py <patched_cv.json> <out.pdf> [jobs_text.txt] [pages]

The patched JSON must match server/cv_schema.py shape. A `_render` block may be
attached to the JSON to declare which sections are visible:
  {"_render": {"linkedin":true,"github":true,"certifications":true,
               "projects":false,"references_line":false,"pages":"1"}, ...cv...}
Defaults mirror a typical batch13c CV. Set pages to "2"/"auto" to let strategic
additions spill rather than be trimmed.
"""
from __future__ import annotations
import asyncio, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.server import tex_to_pdf_fit, Settings  # noqa: E402

_CONTACT_KEYS = ("name", "location", "email", "phone", "linkedin", "github")


def normalize_cv(cv: dict) -> dict:
    """Fill optional/missing keys so the Jinja template never KeyErrors on a
    slightly-incomplete reconstruction. Required content (contact, summary,
    education, experience, skills) must already be present; this only guards the
    optional sections and contact sub-keys."""
    cv = dict(cv)
    contact = dict(cv.get("contact") or {})
    for k in _CONTACT_KEYS:
        contact.setdefault(k, "")
    cv["contact"] = contact
    cv.setdefault("summary", "")
    cv.setdefault("education", [])
    cv.setdefault("experience", [])
    cv.setdefault("skills", [])
    cv.setdefault("certifications", None)
    cv.setdefault("honors", None)
    cv.setdefault("projects", None)
    cv.setdefault("match_scores", None)
    cv.setdefault("justification", "")
    # skills items may be a list or string; template applies `| tex` to it, so
    # join lists to a comma string for consistent rendering.
    norm_skills = []
    for sk in cv.get("skills") or []:
        sk = dict(sk)
        items = sk.get("items", "")
        if isinstance(items, list):
            items = ", ".join(str(x) for x in items)
        sk["items"] = items
        norm_skills.append(sk)
    cv["skills"] = norm_skills
    return cv


def build_settings(render: dict) -> Settings:
    return Settings(
        linkedin=render.get("linkedin", True),
        github=render.get("github", True),
        certifications=render.get("certifications", True),
        projects=render.get("projects", False),
        references_line=render.get("references_line", False),
        courses=render.get("courses", False),
        pages=str(render.get("pages", "1")),
        # rendering ignores these; set explicitly for clarity:
        keyword_level=2, twist_level=4,
    )


def main() -> int:
    cv = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = Path(sys.argv[2])
    jobs_text = ""
    if len(sys.argv) > 3 and sys.argv[3]:
        jobs_text = Path(sys.argv[3]).read_text(encoding="utf-8")
    render = cv.pop("_render", {})
    if len(sys.argv) > 4 and sys.argv[4]:
        render["pages"] = sys.argv[4]
    s = build_settings(render)
    cv = normalize_cv(cv)  # fill optional keys + join skills.items list -> comma string
    out.parent.mkdir(parents=True, exist_ok=True)
    asyncio.run(tex_to_pdf_fit(cv, s, out, jobs_text))
    ok = out.exists()
    print("wrote", out, "exists:", ok, out.stat().st_size if ok else 0)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
