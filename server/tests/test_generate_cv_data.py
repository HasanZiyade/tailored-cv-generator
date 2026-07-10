"""/generate returns the tailored CV JSON (cv_data) so the client can request a
cover letter for it later. proofread_cv and tex_to_pdf_fit are stubbed; with the
cover letter off and conservative levels (0/0), the only model calls are
extract_jd_targets (1) + the CV JSON (1) = 2 total."""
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
    # Pin the candidate profile so get_candidate_profile() makes no LLM call.
    monkeypatch.setattr(server_module, "CANDIDATE_PROFILE", "p")

    async def _no_fit(cv_data, s, out, jobs_text=""):
        return None

    monkeypatch.setattr(server_module, "tex_to_pdf_fit", _no_fit)
    return server_module


CV_JSON = {
    "contact": {"name": "Jane", "location": "", "email": "h@example.com",
                "phone": "", "linkedin": "", "github": ""},
    "summary": "S.",
    "education": [],
    "certifications": None,
    "honors": None,
    "experience": [],
    "skills": [],
    "projects": None,
    "match_scores": None,
    "justification": "why",
}


def test_generate_cv_data_is_pure_json(srv, fake_client):
    """generate_cv_data returns cv_data via jd-targets + CV model only (no PDF/cover letter)."""
    import asyncio
    fake_client.queue_json({"must_haves": [], "nice_to_haves": [], "disqualifiers": []})
    fake_client.queue_text(json.dumps(CV_JSON))
    jobs = [srv.Job(title="Data Analyst", company="Beta", description="Python.")]
    s = srv.Settings(cover_letter=False, post_match=False, keyword_level=0, twist_level=0)
    cv_data = asyncio.run(srv.generate_cv_data(jobs, s))
    assert cv_data["summary"] == "S."
    assert cv_data["contact"]["name"] == "Jane"
    assert fake_client.call_count == 2          # extract_jd_targets + CV JSON, nothing else


def test_generate_returns_cv_data(srv, fake_client):
    fake_client.queue_json({"must_haves": [], "nice_to_haves": [],
                            "disqualifiers": []})      # extract_jd_targets
    fake_client.queue_text(json.dumps(CV_JSON))        # gpt-5.1 CV JSON
    client = TestClient(srv.app)
    resp = client.post("/generate", json={
        "jobs": [{"title": "Data Analyst", "company": "Beta", "description": "Python."}],
        "settings": {"cover_letter": False, "post_match": False,
                     "keyword_level": 0, "twist_level": 0},
    })
    assert resp.status_code == 200
    body = resp.json()
    assert body["cv_data"]["summary"] == "S."
    assert body["cv_data"]["contact"]["name"] == "Jane"
    assert body["cl_url"] is None          # cover letter off
    assert fake_client.call_count == 2     # extract_jd_targets + CV
