"""Step 7 — write Generations/<batch>/README_v2.md (per-group assessment + exact
conservative edits applied / rejected / failed) and bundle every *_v2.pdf plus
*_REGEN.pdf plus README_v2 into Generations/<batch>/bundle_v2.zip.

Usage:  python -m tools.batch_audit.make_readme <batch>
"""
from __future__ import annotations
import json, sys, zipfile
from pathlib import Path


def bundle_pdfs(gen) -> list:
    """The PDFs to include in bundle_v2.zip: audited (_v2.pdf) + regenerated (_REGEN.pdf)."""
    return sorted(Path(gen).glob("*_v2.pdf")) + sorted(Path(gen).glob("*_REGEN.pdf"))

from tools.batch_audit.paths import layout


def fmt_edit(e: dict) -> str:
    t = e.get("type", "?")
    new = (e.get("new_text") or "").strip()
    tgt = e.get("target", "")
    jd = (e.get("jd_evidence") or "").strip()
    gr = (e.get("master_grounding") or "").strip()
    head = f"  - **{t}**" + (f" → _{tgt}_" if tgt else "")
    body = f"\n    - New: {new}" if new else ""
    if e.get("_old"):
        body = f"\n    - Was: {e['_old']}" + body
    why = f"\n    - JD: {jd}" if jd else ""
    grd = f"\n    - Grounding: {gr}" if gr else ""
    return head + body + why + grd


def fmt_regen_section(regen_index: list[dict]) -> str:
    if not regen_index:
        return ""
    lines = ["## Split-out & Regenerated CVs", "",
             "These jobs were peeled out of an incoherent group (a surfaced skill was "
             "irrelevant to them) and given a fresh dedicated CV:", ""]
    for r in regen_index:
        j = r.get("job") or {}
        parent = r.get("parent_index")
        parent_str = str(parent + 1) if isinstance(parent, int) else "?"
        lines.append(f"- **{j.get('title','?')} @ {j.get('company','?')}** -> `{r['slug']}.pdf` "
                     f"(split from group {parent_str}): _{r.get('why','')}_")
    lines.append("\n---\n")
    return "\n".join(lines)


def main(batch: str) -> int:
    L = layout(batch)
    changelog = json.loads(L["changelog"].read_text(encoding="utf-8"))
    bundles = {int(p.stem): json.loads(p.read_text(encoding="utf-8")) for p in L["bundles"].glob("*.json")}
    n_changed = sum(1 for c in changelog if c["changed"])
    n_edits = sum(len([a for a in c["applied"] if a.get("type") != "prune_empty_category"]) for c in changelog)
    lines = [f"# {batch} — Audit, Edits & Regenerations (v2)", "",
             "Each CV was triaged against its real job posting(s), then improved by a multi-stage, "
             "multi-subagent pipeline: relevance-aligned grouping (a job whose CV carries an irrelevant "
             "skill is split out and given a fresh dedicated CV), four parallel audit lenses "
             "(altitude/relevance, keyword-gap, truth, ATS), and a two-sided jury that rejects fabricated "
             "additions while approving off-domain removals and altitude re-pitches. Originals are "
             "untouched; edited CVs get a `_v2.pdf` and split-out jobs get a `<title>_REGEN.pdf`.", "",
             f"**Summary:** {len(changelog)} CVs audited · {n_changed} changed · "
             f"{len(changelog)-n_changed} left as-is · {n_edits} edits applied.", ""]
    regen_index = json.loads(L["regen_index"].read_text(encoding="utf-8")) if L["regen_index"].exists() else []
    rsec = fmt_regen_section(regen_index)
    if rsec:
        lines.append(rsec)
    for c in sorted(changelog, key=lambda x: x["index"]):
        i = c["index"]; b = bundles[i]
        lines.append(f"## Group {i+1}: {c['group_name']}")
        lines.append("")
        for j in b["jobs"]:
            lines.append(f"- {j['title']} @ {j['company']}")
        orig = b["orig_pdf"]
        if c["changed"]:
            lines.append(f"\n**`{orig}` → `{Path(orig).stem}_v2.pdf`**")
        else:
            lines.append(f"\n**`{orig}` — unchanged** (already well-matched)")
        if c.get("assessment"):
            lines.append(f"\n_Assessment:_ {c['assessment']}")
        tri = (c.get("triage") or {})
        if tri.get("route"):
            lines.append(f"\n_Triage route:_ {tri['route']}")
            for v in (tri.get("coherence") or {}).get("violations", []) or []:
                lines.append(f"  - WARNING surfaced skill **{v.get('skill')}** irrelevant to "
                             f"{v.get('irrelevant_to_title')} @ {v.get('irrelevant_to_company')}: {v.get('explanation')}")
        appl = [a for a in c["applied"] if a.get("type") != "prune_empty_category"]
        if appl:
            lines.append("\n**Edits applied:**")
            lines += [fmt_edit(e) for e in appl]
        if c.get("rejected"):
            lines.append("\n**Rejected by skeptic:**")
            for r in c["rejected"]:
                lines.append(f"  - {r.get('summary','?')} — _{r.get('reason','')}_")
        if c["failed"]:
            lines.append("\n**Proposed but could not auto-apply:**")
            for e in c["failed"]:
                lines.append(f"  - {e.get('type')}: {e.get('_why','?')} ({(e.get('new_text') or '')[:60]})")
        lines.append("\n---\n")

    readme = L["gen"] / "README_v2.md"
    readme.write_text("\n".join(lines), encoding="utf-8")
    pdfs = bundle_pdfs(L["gen"])
    zpath = L["gen"] / "bundle_v2.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(readme, readme.name)
        for p in pdfs:
            z.write(p, p.name)
    print(f"[{batch}] README_v2.md written | PDFs bundled: {len(pdfs)} | bundle: {zpath.name}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python -m tools.batch_audit.make_readme <batch>"); raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
