from tools.batch_audit.verify import regen_relevance_issue


def test_regen_with_only_relevant_skills_passes():
    cv = {"skills": [{"category": "Ops", "items": ["Excel", "Salesforce"]}]}
    # job text mentions both -> no issue
    assert regen_relevance_issue(cv, "coordinate projects in excel and salesforce") is None


def test_regen_flags_clearly_offdomain_skill():
    cv = {"skills": [{"category": "Web", "items": ["Drizzle", "Supabase"]}]}
    issue = regen_relevance_issue(cv, "coordinate office logistics and scheduling")
    assert issue is not None and ("Drizzle" in issue or "Supabase" in issue)
