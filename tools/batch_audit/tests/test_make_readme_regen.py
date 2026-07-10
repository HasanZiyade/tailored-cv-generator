from tools.batch_audit.make_readme import fmt_regen_section


def test_fmt_regen_section_lists_each_regen():
    regen_index = [{"k": 0, "slug": "Project_Coordinator_REGEN", "parent_index": 17,
                    "job": {"title": "Project Coordinator", "company": "Acme Elevator"},
                    "why": "software stack irrelevant to a coordinator role"}]
    md = fmt_regen_section(regen_index)
    assert "Project Coordinator" in md and "Acme Elevator" in md
    assert "_REGEN" in md and "irrelevant" in md


def test_fmt_regen_section_empty_is_blank():
    assert fmt_regen_section([]) == ""


def test_bundle_pdfs_includes_v2_and_regen(tmp_path):
    from tools.batch_audit.make_readme import bundle_pdfs
    (tmp_path / "A_v2.pdf").write_bytes(b"x")
    (tmp_path / "B_REGEN.pdf").write_bytes(b"x")
    (tmp_path / "C.pdf").write_bytes(b"x")          # neither -> excluded
    names = [p.name for p in bundle_pdfs(tmp_path)]
    assert "A_v2.pdf" in names and "B_REGEN.pdf" in names
    assert "C.pdf" not in names
