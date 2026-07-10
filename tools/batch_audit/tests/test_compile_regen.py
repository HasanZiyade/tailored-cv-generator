from tools.batch_audit.compile_cvs import regen_targets


def test_regen_targets_lists_each_regen_cv(tmp_path):
    import json
    (tmp_path / "regen").mkdir()
    (tmp_path / "regen" / "00.json").write_text("{}", encoding="utf-8")
    (tmp_path / "regen_index.json").write_text(json.dumps(
        [{"k": 0, "slug": "PC_REGEN", "parent_index": 17, "settings": {"pages": "1"}}]),
        encoding="utf-8")
    L = {"regen": tmp_path / "regen", "regen_index": tmp_path / "regen_index.json"}
    tg = regen_targets(L)
    assert tg == [{"k": 0, "slug": "PC_REGEN", "settings": {"pages": "1"}}]
