"""Step 5 — compile each CHANGED patched cv_data into <slug>_v2.pdf using the real
server render path and each group's ORIGINAL settings (section visibility / page
target match the original). Originals are left untouched.

Usage:  python -m tools.batch_audit.compile_cvs <batch> [index ...]
"""
from __future__ import annotations
import asyncio, json, sys

from tools.batch_audit.paths import layout
from server.server import tex_to_pdf_fit, Settings  # noqa: E402
from tools.edit_cv import normalize_cv  # noqa: E402


def settings_from(orig: dict) -> Settings:
    fields = set(Settings.model_fields)
    clean = {k: v for k, v in (orig or {}).items() if k in fields}
    clean.setdefault("pages", "1")
    return Settings(**clean)


async def compile_one(L: dict, i: int) -> dict:
    bundle = json.loads((L["bundles"] / f"{i:02d}.json").read_text(encoding="utf-8"))
    cv = json.loads((L["patched"] / f"{i:02d}.json").read_text(encoding="utf-8"))
    s = settings_from(bundle["settings"])
    cv = normalize_cv(cv)
    jt = L["jobs_text"] / f"{i:02d}.txt"
    jobs_text = jt.read_text(encoding="utf-8") if jt.exists() else ""
    out = L["gen"] / f"{bundle['slug']}_v2.pdf"
    await tex_to_pdf_fit(cv, s, out, jobs_text)
    ok = out.exists()
    return {"index": i, "slug": bundle["slug"], "out": out.name, "ok": ok,
            "bytes": out.stat().st_size if ok else 0, "pages": s.pages}


def regen_targets(L: dict) -> list[dict]:
    """Read regen_index.json -> [{k, slug, settings}] for the regenerated CVs to compile."""
    if not L["regen_index"].exists():
        return []
    idx = json.loads(L["regen_index"].read_text(encoding="utf-8"))
    return [{"k": r["k"], "slug": r["slug"], "settings": r.get("settings") or {}} for r in idx]


async def compile_regen(L: dict, t: dict) -> dict:
    cv = json.loads((L["regen"] / f"{t['k']:02d}.json").read_text(encoding="utf-8"))
    s = settings_from(t["settings"])
    cv = normalize_cv(cv)
    out = L["gen"] / f"{t['slug']}.pdf"
    await tex_to_pdf_fit(cv, s, out, "")
    ok = out.exists()
    return {"k": t["k"], "slug": t["slug"], "out": out.name, "ok": ok,
            "bytes": out.stat().st_size if ok else 0, "regen": True}


async def main_async(batch: str, only: list[int] | None) -> int:
    L = layout(batch)
    ids = sorted(int(p.stem) for p in L["patched"].glob("*.json"))
    if only:
        ids = [i for i in ids if i in only]
    print(f"[{batch}] compiling {len(ids)} changed CV(s) -> *_v2.pdf")
    rows = []
    for i in ids:  # sequential: pdflatex + LLM-fit are heavy
        try:
            r = await compile_one(L, i)
        except Exception as ex:
            r = {"index": i, "ok": False, "error": repr(ex)}
        rows.append(r); print("  ", r)
    for t in regen_targets(L):
        try:
            r = await compile_regen(L, t)
        except Exception as ex:
            r = {"k": t["k"], "slug": t["slug"], "ok": False, "error": repr(ex), "regen": True}
        rows.append(r); print("  ", r)
    L["compile_report"].write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    bad = [r for r in rows if not r.get("ok")]
    print(f"done ok={len(rows)-len(bad)} fail={len(bad)}")
    return 1 if bad else 0


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python -m tools.batch_audit.compile_cvs <batch> [index ...]"); return 2
    batch = sys.argv[1]
    only = [int(x) for x in sys.argv[2:]] if len(sys.argv) > 2 else None
    return asyncio.run(main_async(batch, only))


if __name__ == "__main__":
    raise SystemExit(main())
