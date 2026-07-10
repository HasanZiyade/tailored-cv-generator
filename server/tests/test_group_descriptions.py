# server/tests/test_group_descriptions.py
"""Task 16 — /group prompt includes job DESCRIPTIONS, not just titles.

We capture the prompt text sent to the (faked) LLM and assert that distinctive
words from each job's description appear in it. The LLM response itself is
faked, so no network call occurs.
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
    return server_module


def test_group_prompt_includes_descriptions(srv, fake_client):
    # Queue a valid grouping response so the endpoint returns cleanly.
    fake_client.queue_json({"groups": [{"name": "Data", "job_indices": [0, 1]}]})

    client = TestClient(srv.app)
    resp = client.post("/group", json={"jobs": [
        {"title": "Analyst", "company": "Acme",
         "description": "Build dashboards in Tableau and write SQL pipelines."},
        {"title": "Analyst", "company": "Beta",
         "description": "Forecast revenue using Python and statistical models."},
    ]})
    assert resp.status_code == 200
    assert resp.json() == {"groups": [{"name": "Data", "job_indices": [0, 1]}]}

    # The prompt actually sent to the model must contain description content,
    # not just the (identical) titles. fake_client records the last messages.
    prompt = fake_client.last_prompt()
    assert "Tableau" in prompt
    assert "Forecast revenue" in prompt
    # Titles/companies still present so the model has full context.
    assert "Analyst" in prompt and "Acme" in prompt and "Beta" in prompt


def test_group_prompt_truncates_long_descriptions(srv, fake_client):
    # A very long description must be truncated so the prompt stays bounded.
    long_tail = "X" * 5000
    fake_client.queue_json({"groups": [{"name": "G", "job_indices": [0]}]})

    client = TestClient(srv.app)
    resp = client.post("/group", json={"jobs": [
        {"title": "Engineer", "company": "Acme",
         "description": "Kubernetes platform work. " + long_tail},
    ]})
    assert resp.status_code == 200

    prompt = fake_client.last_prompt()
    # The leading, meaningful part survives ...
    assert "Kubernetes platform work" in prompt
    # ... but the full 5000-char tail does NOT (per-job description is capped).
    assert long_tail not in prompt


def test_group_handles_empty_descriptions(srv, fake_client):
    # Jobs with no description must not break the prompt (regression guard).
    fake_client.queue_json({"groups": [{"name": "G", "job_indices": [0]}]})
    client = TestClient(srv.app)
    resp = client.post("/group", json={"jobs": [
        {"title": "Manager", "company": "Acme", "description": ""},
    ]})
    assert resp.status_code == 200
    prompt = fake_client.last_prompt()
    assert "Manager" in prompt and "Acme" in prompt


def test_group_prompt_has_relevance_alignment_rule():
    """The /group prompt must instruct relevance-aligned grouping (split when a
    required skill is even slightly irrelevant to a co-grouped job)."""
    import inspect
    import server.server as S
    src = inspect.getsource(S.group_jobs)
    low = src.lower()
    assert "benefit" in low and "irrelevant" in low and "separate group" in low
