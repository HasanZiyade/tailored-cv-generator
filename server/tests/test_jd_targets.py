import json
from server.jd_targets import extract_jd_targets
from server.llm import SMALL_MODEL


def test_extract_jd_targets_merges_llm_and_deterministic(fake_client):
    fake_client.set_response(json.dumps({
        "must_haves": ["Python", "Power Automate"], "nice_to_haves": ["SQL"],
        "disqualifiers": []}))
    jobs = [{"title": "Automation Engineer", "company": "X",
             "description": "Build Power Automate flows. Python and SQL a plus."}]
    t = extract_jd_targets(jobs, fake_client)
    assert t["must_haves"] == ["Python", "Power Automate"]
    assert "python" in t["ontology_terms"] and "power automate" in t["ontology_terms"]
    assert "flows" in t["raw_tokens"]
    assert fake_client.last_call["model"] == SMALL_MODEL
    assert fake_client.last_call["temperature"] == 0
