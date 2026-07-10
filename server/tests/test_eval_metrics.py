"""Pure, network-free relevance/recall metrics over a cv_data dict + JD targets."""
from server.eval_metrics import skill_items, score_cv

JD_TARGETS = {
    "must_haves": ["Python", "Power Automate"],
    "nice_to_haves": ["SQL"],
    "disqualifiers": [],
    "ontology_terms": {"python", "power automate", "sql"},
    "raw_tokens": {"python", "power", "automate", "sql", "workflow"},
}
CANDIDATE_SKILLS = {"python", "sql", "power automate", "opc", "plc", "studio 5000"}


def test_skill_items_flattens_list_and_string():
    cv = {"skills": [{"category": "Prog", "items": ["Python", "SQL"]},
                     {"category": "Auto", "items": "OPC, PLC"}]}
    assert skill_items(cv) == ["Python", "SQL", "OPC", "PLC"]


def test_irrelevant_count_flags_foreign_family_with_no_jd_overlap():
    cv = {"skills": [{"category": "X", "items": ["Python", "OPC", "PLC", "Studio 5000"]}]}
    m = score_cv(cv, JD_TARGETS, CANDIDATE_SKILLS)
    assert m["irrelevant_count"] == 3


def test_missing_must_haves_counts_owned_but_absent():
    cv = {"skills": [{"category": "X", "items": ["Python"]}]}
    m = score_cv(cv, JD_TARGETS, CANDIDATE_SKILLS)
    assert m["missing_must_haves"] == 1
    assert m["must_have_coverage"] == 0.5


def test_overclaim_count_zero_when_all_supported_or_jd_named():
    cv = {"skills": [{"category": "X", "items": ["Python", "SQL"]}]}
    m = score_cv(cv, JD_TARGETS, CANDIDATE_SKILLS)
    assert m["overclaim_count"] == 0
