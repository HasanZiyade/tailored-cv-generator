import asyncio, json
import tools.batch_audit.regen as regen


def test_regen_one_calls_generator_and_writes_file(tmp_path, monkeypatch):
    captured = {}

    async def fake_generate(jobs, s):
        captured["jobs"] = jobs
        captured["pages"] = s.pages
        return {"summary": "Coordinator CV", "skills": [], "experience": [], "contact": {}}

    monkeypatch.setattr(regen, "generate_cv_data", fake_generate)
    L = {"regen": tmp_path / "regen"}
    req = {"k": 0, "parent_index": 17, "slug": "TK_Elevator_Project_Coordinator_REGEN",
           "job": {"title": "Project Coordinator", "company": "Acme Elevator",
                   "description": "Coordinate projects.", "source_url": "http://x"},
           "settings": {"pages": "1", "twist_level": 3, "keyword_level": 2}}
    out = asyncio.run(regen.regen_one(L, req))
    assert out["ok"] is True
    assert captured["jobs"][0].title == "Project Coordinator"
    written = json.loads((tmp_path / "regen" / "00.json").read_text(encoding="utf-8"))
    assert written["summary"] == "Coordinator CV"


def test_regen_one_records_failure_without_crashing(tmp_path, monkeypatch):
    async def boom(jobs, s):
        raise RuntimeError("model down")
    monkeypatch.setattr(regen, "generate_cv_data", boom)
    L = {"regen": tmp_path / "regen"}
    req = {"k": 1, "parent_index": 3, "slug": "X_REGEN",
           "job": {"title": "X", "company": "Y", "description": "d", "source_url": "u"},
           "settings": {"pages": "1"}}
    out = asyncio.run(regen.regen_one(L, req))
    assert out["ok"] is False and "model down" in out["error"]


def test_collect_requests_skips_missing_job_and_disambiguates_slugs():
    findings = [
        {"index": 0, "regen_requests": [{"job": {"title": "PC"}, "why": "x"}]},
        {"index": 1, "regen_requests": [{"why": "no job key"}]},
        {"index": 2, "regen_requests": [{"job": {"title": "PC"}, "why": "dup title"}]},
    ]
    reqs = regen.collect_requests(findings)
    assert [r["k"] for r in reqs] == [0, 1]            # the no-job item is skipped; k stays global
    assert [r["parent_index"] for r in reqs] == [0, 2]
    assert reqs[0]["slug"] == "PC_REGEN"
    assert reqs[1]["slug"] != reqs[0]["slug"]          # collision disambiguated
    # disambiguated slug still ends in _REGEN (new form: <base>_<k>_REGEN)
    assert reqs[1]["slug"].endswith("_REGEN")


def test_collect_requests_uses_bundle_settings_and_keeps_regen_suffix():
    findings = [
        {"index": 0, "regen_requests": [{"job": {"title": "PC"}, "why": "x"}]},
        {"index": 2, "regen_requests": [{"job": {"title": "PC"}, "why": "dup"}]},
    ]
    bundle_settings = {0: {"twist_level": 3, "pages": "1"}, 2: {"twist_level": 4}}
    reqs = regen.collect_requests(findings, bundle_settings)
    # settings pulled from the parent group's bundle, not defaults / not the model
    assert reqs[0]["settings"] == {"twist_level": 3, "pages": "1"}
    assert reqs[1]["settings"] == {"twist_level": 4}
    # disambiguated slug still ends in _REGEN so the bundle glob matches it
    assert reqs[0]["slug"].endswith("_REGEN") and reqs[1]["slug"].endswith("_REGEN")
    assert reqs[0]["slug"] != reqs[1]["slug"]
