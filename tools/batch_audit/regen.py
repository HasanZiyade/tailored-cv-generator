"""Step 4b — execute the workflow's regen_requests: for each job split out of an
incoherent group, regenerate a dedicated single-job CV via the real server
generation core (generate_cv_data) and write it to audit_work/<batch>/regen/NN.json.
A regen_index.json records {k, parent_index, slug, job, settings} for compile/verify/report.

Usage:  python -m tools.batch_audit.regen <batch>
"""
from __future__ import annotations
import asyncio, json, re, sys

from tools.batch_audit.paths import layout
from server.server import Job, Settings, generate_cv_data  # noqa: E402


def _settings(raw: dict) -> Settings:
    fields = set(Settings.model_fields)
    clean = {k: v for k, v in (raw or {}).items() if k in fields}
    clean.setdefault("pages", "1")
    return Settings(**clean)


async def regen_one(L: dict, req: dict) -> dict:
    try:
        L["regen"].mkdir(parents=True, exist_ok=True)
        job = Job(**{k: (req.get("job") or {}).get(k)
                     for k in ("title", "company", "description", "source_url")})
        s = _settings(req.get("settings") or {})
        cv_data = await generate_cv_data([job], s)
    except Exception as ex:
        return {"k": req.get("k"), "ok": False, "error": repr(ex), "slug": req.get("slug")}
    (L["regen"] / f"{req['k']:02d}.json").write_text(
        json.dumps(cv_data, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"k": req["k"], "ok": True, "slug": req["slug"], "parent_index": req["parent_index"],
            "job": req["job"], "settings": req.get("settings") or {}}


def collect_requests(findings: list[dict], bundle_settings: dict | None = None) -> list[dict]:
    """Flatten per-group regen_requests into a numbered list (k = global index).
    Skips requests with no job dict; disambiguates colliding slugs while KEEPING the
    _REGEN suffix (so the bundle glob still matches). settings come from the parent
    group's bundle (bundle_settings[parent_index]), since the model never emits them."""
    bundle_settings = bundle_settings or {}
    reqs, k, seen = [], 0, set()
    for f in findings:
        for r in (f.get("regen_requests") or []):
            job = r.get("job") or {}
            if not job:
                continue
            base = re.sub(r"\W+", "_", (job.get("title") or f"group{f['index']}").strip())
            slug = base + "_REGEN"
            if slug in seen:
                slug = f"{base}_{k}_REGEN"
            seen.add(slug)
            reqs.append({"k": k, "parent_index": f["index"], "slug": slug,
                         "job": job, "settings": bundle_settings.get(f["index"], {})})
            k += 1
    return reqs


async def main_async(batch: str) -> int:
    L = layout(batch)
    if L["regen"].exists():
        for p in L["regen"].glob("*.json"):
            p.unlink()
    findings = json.loads(L["findings"].read_text(encoding="utf-8"))
    if isinstance(findings, dict):
        res = findings.get("results")
        findings = res if res is not None else (findings.get("findings") or [])
    bundle_settings = {}
    for p in L["bundles"].glob("*.json"):
        try:
            b = json.loads(p.read_text(encoding="utf-8"))
            bundle_settings[b["index"]] = b.get("settings") or {}
        except Exception:
            pass
    reqs = collect_requests(findings, bundle_settings)
    print(f"[{batch}] regen requests: {len(reqs)}")
    index = []
    for req in reqs:                      # sequential: each is a heavy gpt-5.1 call
        try:
            r = await regen_one(L, req)
        except Exception as ex:
            r = {"k": req.get("k"), "ok": False, "error": repr(ex), "slug": req.get("slug")}
        print("  ", r)
        if r.get("ok"):
            index.append(r)
    L["regen_index"].write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[{batch}] regenerated CVs: {len(index)}")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python -m tools.batch_audit.regen <batch>"); return 2
    return asyncio.run(main_async(sys.argv[1]))


if __name__ == "__main__":
    raise SystemExit(main())
