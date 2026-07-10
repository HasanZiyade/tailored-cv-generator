import json
from tools.batch_audit import gen_workflow as G


def test_schemas_are_valid_json_schema_objects():
    for sch in (G.TRIAGE_SCHEMA, G.AUDIT_SCHEMA, G.VERIFY_SCHEMA):
        assert sch["type"] == "object" and "properties" in sch


def test_triage_schema_has_coherence_and_route():
    props = G.TRIAGE_SCHEMA["properties"]
    assert "coherence" in props and "route" in props and "regen_requests" in props


def test_verify_head_default_approves_removals():
    low = G.VERIFY_HEAD.lower()
    assert "default-approve" in low or "default approve" in low
    assert "removal" in low or "noise" in low


def test_emitted_wf_js_parses_and_has_stages(tmp_path, monkeypatch):
    idx = [{"index": 0, "slug": "x", "group_name": "g", "n_jobs": 1,
            "bundle": str(tmp_path / "0.json")}]
    L = {"index": tmp_path / "index.json", "master": tmp_path / "M.md",
         "guidelines": tmp_path / "G.md", "work": tmp_path, "wf": tmp_path / "_wf.js"}
    (tmp_path / "index.json").write_text(json.dumps(idx), encoding="utf-8")
    (tmp_path / "M.md").write_text("master", encoding="utf-8")
    (tmp_path / "G.md").write_text("guide", encoding="utf-8")
    monkeypatch.setattr(G, "layout", lambda b: L)
    assert G.main("testbatch") == 0
    js = (tmp_path / "_wf.js").read_text(encoding="utf-8")
    for needle in ("phase: 'Triage'", "phase: 'Audit'", "phase: 'Verify'",
                   "phase: 'Completeness'",
                   "parallel(", "regen_requests", "export const meta"):
        assert needle in js
