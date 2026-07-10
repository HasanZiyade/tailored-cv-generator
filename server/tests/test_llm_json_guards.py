"""Regression tests for the LLM-output JSON guards.

Both /group and /generate parse model output with json.loads. An unguarded parse
turns one bad response into a 500 that — because background.js generates groups in
a bare loop — aborts the ENTIRE batch. These tests pin the resilient behavior:
  * /group   — strip a ```json fence; degrade a garbage/empty response to one
               single-job group per job (never drop a job, never 500).
  * /generate — a token-cap truncation (finish_reason == "length") returns a clear
               422; a clean-stop-but-malformed body returns 502; neither 500s.
"""
import importlib
import json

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
    monkeypatch.setattr(server_module, "proofread_cv", lambda cv, client: cv)
    monkeypatch.setattr(server_module, "CANDIDATE_PROFILE", "p")

    async def _no_fit(cv_data, s, out, jobs_text=""):
        return None

    monkeypatch.setattr(server_module, "tex_to_pdf_fit", _no_fit)
    return server_module


def _jobs(n):
    return [{"title": f"J{i}", "company": "C", "description": "d"} for i in range(n)]


# ── /group ──────────────────────────────────────────────────────────────────

def test_group_strips_json_fence(srv, fake_client):
    """Qwen wraps the JSON in a ```json fence — it must still parse, not 500."""
    fake_client.queue_text(
        '```json\n{"groups": [{"name": "Data", "job_indices": [0, 1]}]}\n```')
    client = TestClient(srv.app)
    resp = client.post("/group", json={"jobs": _jobs(2)})
    assert resp.status_code == 200
    assert resp.json()["groups"] == [{"name": "Data", "job_indices": [0, 1]}]


def test_group_garbage_degrades_to_singletons(srv, fake_client):
    """Non-JSON prose must not 500 the whole batch — degrade to one group per job
    via the coverage net, dropping nothing."""
    fake_client.queue_text("I'm sorry, I can't help with that.")
    client = TestClient(srv.app)
    resp = client.post("/group", json={"jobs": _jobs(3)})
    assert resp.status_code == 200
    groups = resp.json()["groups"]
    covered = sorted(i for g in groups for i in g["job_indices"])
    assert covered == [0, 1, 2]                       # no job dropped
    assert all(len(g["job_indices"]) == 1 for g in groups)


def test_group_empty_content_degrades(srv, fake_client):
    """Empty/blank content is treated as 'no model groups', not a crash."""
    fake_client.queue_text("")
    client = TestClient(srv.app)
    resp = client.post("/group", json={"jobs": _jobs(2)})
    assert resp.status_code == 200
    assert sorted(i for g in resp.json()["groups"] for i in g["job_indices"]) == [0, 1]


# ── /generate ───────────────────────────────────────────────────────────────

def test_generate_truncation_returns_422(srv, fake_client):
    """gpt-5.1 hit the token cap mid-JSON (finish_reason='length') — surface a
    clear 422, not a JSONDecodeError 500 that kills the batch."""
    fake_client.queue_json({"must_haves": [], "nice_to_haves": [],
                            "disqualifiers": []})           # extract_jd_targets
    fake_client.queue_truncated('{"contact": {"name": "Has')  # CV call, cut off
    client = TestClient(srv.app)
    resp = client.post("/generate", json={
        "jobs": [{"title": "Data Analyst", "company": "Beta", "description": "Python."}],
        "settings": {"cover_letter": False, "post_match": False,
                     "keyword_level": 0, "twist_level": 0},
    })
    assert resp.status_code == 422
    assert "token limit" in resp.json()["detail"].lower()


def test_generate_malformed_json_returns_502(srv, fake_client):
    """A clean stop but non-JSON body returns 502, not a 500."""
    fake_client.queue_json({"must_haves": [], "nice_to_haves": [],
                            "disqualifiers": []})           # extract_jd_targets
    fake_client.queue_text("Here is your CV: not actually json")  # CV call, stop
    client = TestClient(srv.app)
    resp = client.post("/generate", json={
        "jobs": [{"title": "Data Analyst", "company": "Beta", "description": "Python."}],
        "settings": {"cover_letter": False, "post_match": False,
                     "keyword_level": 0, "twist_level": 0},
    })
    assert resp.status_code == 502
