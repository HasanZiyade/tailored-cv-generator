# server/tests/test_match_endpoint.py
"""/match returns a Python-COMPUTED JD-coverage score from a CV-grounded LLM
assessment.

The single LLM call (assess_coverage) judges the job against a compact candidate
PROFILE — so it sees real degree/experience/languages, not a fixed skill list.
The score itself is still computed in Python (score_from_assessment) from the
model's matched/missing counts, so it's transparent and a genuine hard gate caps
it. CANDIDATE_PROFILE is pinned so /match doesn't try to generate one (and so the
test makes exactly one model call).
"""
import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def srv(fake_client, monkeypatch):
    import server.server as server_module
    importlib.reload(server_module)
    monkeypatch.setattr(server_module, "client", fake_client)
    monkeypatch.setattr(server_module, "async_client", fake_client)
    monkeypatch.setattr(server_module, "or_sync", fake_client)
    monkeypatch.setattr(server_module, "or_async", fake_client)
    # Pin the match profile so /match uses it directly (no generation call).
    monkeypatch.setattr(server_module, "CANDIDATE_PROFILE",
                        "Education: M.Eng. Skills: Python, SQL.")
    return server_module


def test_match_returns_contract_shape_and_score(srv, fake_client):
    fake_client.queue_json({
        "matched": ["Python", "SQL"], "missing": ["Terraform"],
        "must_have_total": 3, "must_have_met": 2,
        "nice_total": 0, "nice_met": 0, "hard_gates_unmet": [],
    })
    client = TestClient(srv.app)
    resp = client.post("/match", json={"job": {
        "title": "Data Analyst", "company": "Acme",
        "description": "Need Python and SQL. Terraform a plus.",
    }})
    assert resp.status_code == 200
    body = resp.json()
    assert {"score", "components", "matched", "missing",
            "disqualifiers_unmet"}.issubset(body.keys())
    assert "Python" in body["matched"]
    assert "Terraform" in body["missing"]
    # Only must-haves present: 2/3 -> 67 (transparent, reproducible).
    assert body["score"] == 67


def test_match_uses_exactly_one_llm_call(srv, fake_client):
    # One queued response (assess_coverage). A second model call would consume an
    # empty queue and raise — proving /match makes exactly one call.
    fake_client.queue_json({
        "matched": ["Python"], "missing": [],
        "must_have_total": 1, "must_have_met": 1,
        "nice_total": 0, "nice_met": 0, "hard_gates_unmet": [],
    })
    client = TestClient(srv.app)
    resp = client.post("/match", json={"job": {
        "title": "Engineer", "company": "X", "description": "Python required.",
    }})
    assert resp.status_code == 200
    assert fake_client.call_count == 1


def test_match_hard_gate_caps_score(srv, fake_client):
    from server.coverage import DISQUALIFIER_CAP
    fake_client.queue_json({
        "matched": ["Python"], "missing": ["10+ years experience"],
        "must_have_total": 2, "must_have_met": 1,
        "nice_total": 0, "nice_met": 0,
        "hard_gates_unmet": ["10+ years experience"],
    })
    client = TestClient(srv.app)
    resp = client.post("/match", json={"job": {
        "title": "Principal Engineer", "company": "Y",
        "description": "Python. Requires 10+ years of experience.",
    }})
    body = resp.json()
    assert body["disqualifiers_unmet"]          # at least one unmet gate
    assert body["score"] <= DISQUALIFIER_CAP
