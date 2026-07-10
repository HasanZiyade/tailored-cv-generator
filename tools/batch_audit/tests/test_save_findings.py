import json
from tools.batch_audit import save_findings as S


def test_save_findings_preserves_regen_and_counts(tmp_path, monkeypatch, capsys):
    out = {"result": {"results": [
        {"index": 0, "slug": "a", "needs_edit": True, "kept_edits": [{"type": "remove_noise"}],
         "rejected": [], "regen_requests": [{"job": {"title": "PC"}, "why": "irrelevant"}]},
        {"index": 1, "slug": "b", "needs_edit": False, "kept_edits": [], "rejected": [],
         "regen_requests": []}]}}
    of = tmp_path / "wf.output"; of.write_text(json.dumps(out), encoding="utf-8")
    findings = tmp_path / "findings.json"
    monkeypatch.setattr(S, "layout", lambda b: {"work": tmp_path, "findings": findings})
    assert S.main("b", str(of)) == 0
    saved = json.loads(findings.read_text(encoding="utf-8"))
    assert saved[0]["regen_requests"][0]["job"]["title"] == "PC"
    assert "regen_requests=1" in capsys.readouterr().out
