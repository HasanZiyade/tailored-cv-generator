"""Step 6 — verify each <slug>_v2.pdf: (1) page count (should match the original's
pages target), (2) that every APPLIED edit's new text survived the 1-page fit, and
(3) the conservatism guard: contact/education/certs and every experience entry's
title/company/location/dates are byte-identical to the original cv_data.

Usage:  python -m tools.batch_audit.verify <batch>
"""
from __future__ import annotations
import json, re, subprocess, sys

from tools.batch_audit.paths import layout
from tools.pdf_text import extract  # noqa: E402

_STOP = set("the a an and or of to in on for with at by from as is are be this that "
            "you our your using used build built design designed develop developed "
            "work worked data team role job".split())


def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", (t or "").lower())


def pages(pdf) -> int:
    try:
        out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True,
                             encoding="utf-8", errors="replace").stdout
        m = re.search(r"^Pages:\s*(\d+)", out, re.M)
        return int(m.group(1)) if m else -1
    except Exception:
        return -1


def survived(text: str, body: str) -> bool:
    words = [w for w in norm(text).split() if len(w) >= 4 and w not in _STOP]
    if not words:
        return True
    if " ".join(words[:5]) in body:
        return True
    hit = sum(1 for w in set(words) if w in body)
    return hit >= max(2, int(0.6 * len(set(words))))


def immutable_violations(orig: dict, new: dict) -> list[str]:
    out = []
    if orig.get("contact") != new.get("contact"):
        out.append("contact changed")
    if orig.get("education") != new.get("education"):
        out.append("education changed")
    if json.dumps(orig.get("certifications")) != json.dumps(new.get("certifications")):
        out.append("certifications changed")
    oe, ne = orig.get("experience", []), new.get("experience", [])
    if len(oe) != len(ne):
        out.append(f"exp count {len(oe)}->{len(ne)}")
    else:
        for a, b in zip(oe, ne):
            for k in ("title", "company", "location", "dates"):
                if a.get(k) != b.get(k):
                    out.append(f"exp {k}: {a.get(k)!r}->{b.get(k)!r}")
    return out


# Tokens that mark deep web/DB internals — flagged on a regen CV only if the single
# job's text does not reference them at all.
_DEEP_RAW = ["Drizzle", "Supabase", "BCNF", "row-level security", "Sentry", "Recharts", "Next.js", "Vercel"]


def regen_relevance_issue(cv: dict, job_text: str) -> str | None:
    """Return a message if the regenerated CV surfaces a deep-stack skill the job never
    mentions; else None. Heuristic backstop, not a substitute for the agent's judgement."""
    jt = norm(job_text)
    deep = {norm(x) for x in _DEEP_RAW}
    bad = []
    for c in (cv.get("skills") or []):
        items = c.get("items")
        if isinstance(items, str):
            items = [x.strip() for x in items.split(",")]
        for it in items or []:
            n = norm(it)
            if it and n in deep and n not in jt:
                bad.append(it)
    return ("regen surfaces off-domain skill(s) not in JD: " + ", ".join(bad)) if bad else None


def main(batch: str) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    L = layout(batch)
    changelog = json.loads(L["changelog"].read_text(encoding="utf-8"))
    bundles = {int(p.stem): json.loads(p.read_text(encoding="utf-8")) for p in L["bundles"].glob("*.json")}
    reports = []
    for c in changelog:
        if not c["changed"]:
            continue
        i = c["index"]; b = bundles[i]
        target_pages = str((b["settings"] or {}).get("pages", "1"))
        v2 = L["gen"] / f"{c['slug']}_v2.pdf"
        patched_path = L["patched"] / f"{i:02d}.json"
        viol = []
        if patched_path.exists():
            viol = immutable_violations(b["cv_data"], json.loads(patched_path.read_text(encoding="utf-8")))
        if not v2.exists():
            reports.append({"index": i, "slug": c["slug"], "ok": False, "error": "no v2 pdf",
                            "immutable_violations": viol}); continue
        body = norm(extract(v2))
        applied = [a for a in c["applied"] if a.get("type") != "prune_empty_category"]
        surv = [a for a in applied if survived(a.get("new_text", ""), body)]
        trimmed = [a for a in applied if a not in surv]
        pg = pages(v2)
        reports.append({
            "index": i, "slug": c["slug"], "ok": True, "pages": pg,
            "page_ok": (pg == int(target_pages) if target_pages.isdigit() else pg in (1, 2)),
            "edits_applied": len(applied), "edits_survived": len(surv),
            "trimmed_examples": [a.get("new_text", "")[:60] for a in trimmed[:4]],
            "immutable_violations": viol,
        })
    # Regenerated split-out CVs: no immutable guard (they are intentionally new); honesty/relevance check instead.
    if L["regen_index"].exists():
        ridx = json.loads(L["regen_index"].read_text(encoding="utf-8"))
        for r in ridx:
            cv = json.loads((L["regen"] / f"{r['k']:02d}.json").read_text(encoding="utf-8"))
            jt = (r.get("job") or {}).get("description", "")
            issue = regen_relevance_issue(cv, jt)
            pdf = L["gen"] / f"{r['slug']}.pdf"
            reports.append({"index": f"R{r['k']}", "slug": r["slug"], "ok": pdf.exists(),
                            "regen": True, "relevance_issue": issue,
                            "immutable_violations": []})
            mark = "OK" if not issue else f"!! {issue}"
            print(f"  REGEN {r['slug'][:44]:46} {'pdf' if pdf.exists() else 'NO-PDF':6}  {mark}")
    L["verify_report"].write_text(json.dumps(reports, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{'slug':50} pg  edits(surv/appl)  immutable")
    flagged = []
    for r in reports:
        if r.get("regen"):
            if not r.get("ok") or r.get("relevance_issue"):
                flagged.append(r["slug"])
            continue
        if not r.get("ok"):
            print(f"  FAIL {r['slug']}: {r.get('error')}"); flagged.append(r["slug"]); continue
        bad = (not r["page_ok"]) or r["edits_survived"] < r["edits_applied"] or r["immutable_violations"]
        imm = "OK" if not r["immutable_violations"] else f"!! {r['immutable_violations']}"
        print(("  ! " if bad else "    ") + f"{r['slug'][:48]:50} {r['pages']}   "
              f"{r['edits_survived']}/{r['edits_applied']}        {imm}")
        if bad:
            flagged.append(r["slug"])
            if r["trimmed_examples"]:
                print(f"        trimmed: {r['trimmed_examples']}")
    tot_viol = sum(len(r.get("immutable_violations") or []) for r in reports)
    print(f"\n[{batch}] changed CVs verified: {len(reports)} | flagged: {len(flagged)} | "
          f"immutable-field violations: {tot_viol}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python -m tools.batch_audit.verify <batch>"); raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
