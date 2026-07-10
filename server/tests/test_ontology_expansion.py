"""New families added in Generation Core v2 so the deterministic relevance layer
can prune/recall industrial-automation, web-stack, ERP, Power Platform and
AI-assistant tools that the original ~45-term ontology was blind to."""
from server.ontology import normalize_term, same_family, is_transferable, find_terms_in_text


def test_new_terms_normalize():
    for alias, canon in [
        ("RSLogix", "rslogix"), ("Studio 5000", "studio 5000"), ("Ladder Logic", "ladder logic"),
        ("Allen-Bradley", "allen-bradley"), ("Claude Code", "claude code"),
        ("Claude Cowork", "claude cowork"), ("Power Automate", "power automate"),
        ("SharePoint", "sharepoint"), ("SAP", "sap"), ("Next.js", "next.js"),
        ("Supabase", "supabase"),
    ]:
        assert normalize_term(alias) == canon, alias


def test_industrial_automation_is_one_family():
    assert same_family("studio 5000", "rslogix")
    assert same_family("plc", "ladder logic")
    assert not same_family("studio 5000", "python")


def test_transferable_within_new_families():
    assert is_transferable({"studio 5000"}, "rslogix")
    assert is_transferable({"claude code"}, "claude cowork")
    assert not is_transferable({"python"}, "sap")


def test_find_terms_detects_new_aliases_in_prose():
    found = find_terms_in_text("Programmed an Allen-Bradley PLC in Studio 5000 using Ladder Logic.")
    assert {"allen-bradley", "plc", "studio 5000", "ladder logic"} <= found


def test_no_false_positive_on_common_words():
    # "Flow" alias removed: "control flow" must NOT match power automate.
    found = find_terms_in_text("We value control flow and clean database cursor handling.")
    assert "power automate" not in found


def test_new_families_group_correctly():
    assert same_family("sap", "workday")                 # erp
    assert same_family("power automate", "sharepoint")   # power_platform
    assert same_family("next.js", "supabase")            # web_stack
    assert not same_family("sap", "next.js")             # distinct families
