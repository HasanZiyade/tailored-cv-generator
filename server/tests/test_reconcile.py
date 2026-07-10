from server.reconcile import prune_skills, recall_terms, reconcile_skills

JD = {"must_haves": ["Python", "Power Automate"], "nice_to_haves": ["SQL"],
      "disqualifiers": [], "ontology_terms": {"python", "power automate", "sql"},
      "raw_tokens": {"python", "power", "automate", "sql", "workflow", "automation"}}
CAND = {"python", "sql", "power automate", "opc", "plc", "studio 5000", "claude code"}


def test_prune_drops_gated_foreign_keeps_core_and_relevant():
    skills = [{"category": "Prog", "items": ["Python", "SQL"]},
              {"category": "Automation", "items": ["OPC", "PLC", "Studio 5000", "Power Automate"]}]
    pruned, dropped = prune_skills(skills, JD)
    flat = [i for c in pruned for i in c["items"]]
    assert "OPC" not in flat and "PLC" not in flat and "Studio 5000" not in flat
    assert "Python" in flat and "SQL" in flat and "Power Automate" in flat
    assert {"OPC", "PLC", "Studio 5000"} == set(dropped)


def test_recall_adds_owned_jd_terms_missing_from_cv():
    cv_terms = {"python"}
    adds = [a.lower() for a in recall_terms(JD, cv_terms, CAND)]
    assert "power automate" in adds and "sql" in adds
    assert "python" not in adds


def test_recall_surfaces_owned_ontology_terms_and_dedups():
    jd = {"must_haves": ["Python"], "nice_to_haves": [],
          "ontology_terms": {"python", "sql", "power automate"}, "raw_tokens": set()}
    cand = {"python", "sql", "power automate"}
    adds = [a.lower() for a in recall_terms(jd, {"python"}, cand)]
    assert "sql" in adds and "power automate" in adds   # owned + JD-named, surfaced
    assert "python" not in adds                          # already on CV
    assert len(adds) == len(set(adds))                   # no duplicates


def test_recall_skips_terms_not_owned_or_bridgeable():
    jd = {**JD, "must_haves": ["Kubernetes"], "ontology_terms": {"kubernetes"}}
    adds = recall_terms(jd, {"python"}, {"python"})
    assert adds == []


import json

def test_llm_reconciler_guard_rejects_non_jd_adds(fake_client):
    from server.reconcile import llm_reconcile
    jd = {**JD, "must_haves": ["SAP"], "ontology_terms": {"sap"}, "raw_tokens": {"sap"}}
    fake_client.set_response(json.dumps({
        "add": [{"term": "Snowflake", "bridges_from": "Databricks"},
                {"term": "SAP", "bridges_from": "Salesforce"}],
        "drop": []}))
    cand = {"salesforce"}
    accepted = llm_reconcile(["Salesforce"], jd, "profile text", cand, fake_client)
    assert "sap" in [a.lower() for a in accepted["add"]]
    assert "snowflake" not in [a.lower() for a in accepted["add"]]


def test_reconcile_skills_prunes_and_recalls(fake_client):
    cv = {"skills": [{"category": "Prog", "items": ["Python"]},
                     {"category": "Automation", "items": ["OPC", "PLC"]}]}
    fake_client.set_response(json.dumps({"add": [], "drop": []}))
    out = reconcile_skills(cv, JD, profile="p", candidate_skills=CAND,
                           keyword_level=2, twist_level=3, client=fake_client)
    flat = [i for c in out["skills"] for i in c["items"]]
    assert "OPC" not in flat and "PLC" not in flat
    assert any(t in [x.lower() for x in flat] for t in ("power automate", "sql"))


def test_reconcile_skills_conservative_skips_llm(fake_client):
    cv = {"skills": [{"category": "Prog", "items": ["Python"]}]}
    reconcile_skills(cv, JD, profile="p", candidate_skills=CAND,
                     keyword_level=0, twist_level=0, client=fake_client)
    assert fake_client.call_count == 0


def test_llm_reconcile_handles_list_response(fake_client):
    from server.reconcile import llm_reconcile
    fake_client.set_response("[1, 2, 3]")   # valid JSON, but a list not a dict
    out = llm_reconcile(["Python"], JD, "profile", CAND, fake_client)
    assert out == {"add": [], "drop": []}


def test_llm_reconcile_handles_missing_jd_keys(fake_client):
    from server.reconcile import llm_reconcile
    import json
    fake_client.set_response(json.dumps({"add": [], "drop": []}))
    bare_jd = {"must_haves": ["SAP"], "nice_to_haves": []}   # no ontology_terms / raw_tokens
    out = llm_reconcile(["Salesforce"], bare_jd, "p", {"salesforce"}, fake_client)
    assert out == {"add": [], "drop": []}   # no raise


def test_llm_reconcile_skips_empty_drop_term(fake_client):
    from server.reconcile import llm_reconcile
    import json
    fake_client.set_response(json.dumps({"add": [], "drop": [{}, {"term": "  "}]}))
    out = llm_reconcile(["Python"], JD, "p", CAND, fake_client)
    assert "" not in out["drop"] and out["drop"] == []
