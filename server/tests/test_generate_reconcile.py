"""/generate must extract JD targets, then reconcile skills (prune OPC/PLC noise,
recall owned JD terms)."""
import importlib, json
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
    monkeypatch.setattr(server_module, "proofread_cv", lambda cv, c: cv)
    # Avoid the lazy profile-condensation LLM call so the call sequence is deterministic.
    monkeypatch.setattr(server_module, "CANDIDATE_PROFILE", "profile text")
    monkeypatch.setattr(server_module, "CANDIDATE_SKILLS",
                        {"python", "sql", "power automate", "opc", "plc"})

    async def _no_fit(cv_data, s, out, jobs_text=""):
        return None
    monkeypatch.setattr(server_module, "tex_to_pdf_fit", _no_fit)
    return server_module


CV_JSON = {
    "contact": {"name": "Jane", "location": "", "email": "h@e.com", "phone": "",
                "linkedin": "", "github": ""},
    "summary": "S.", "education": [], "certifications": None, "honors": None,
    "experience": [],
    "skills": [{"category": "Automation", "items": ["OPC", "PLC", "Python"]}],
    "projects": None, "match_scores": None, "justification": "why",
}


def test_generate_reconciles_skills(srv, fake_client):
    fake_client.queue_json({"must_haves": ["Python", "Power Automate"],
                            "nice_to_haves": [], "disqualifiers": []})   # extract_jd_targets
    fake_client.queue_text(json.dumps(CV_JSON))                          # gpt-5.1 CV
    fake_client.queue_json({"add": [], "drop": []})                      # guarded reconciler (if called)
    client = TestClient(srv.app)
    resp = client.post("/generate", json={
        "jobs": [{"title": "Automation Engineer", "company": "X",
                  "description": "Power Automate flows, Python."}],
        "settings": {"cover_letter": False, "post_match": False,
                     "keyword_level": 2, "twist_level": 3}})
    assert resp.status_code == 200
    flat = [i for c in resp.json()["cv_data"]["skills"] for i in c["items"]]
    assert "OPC" not in flat and "PLC" not in flat        # pruned
    assert any("power automate" == x.lower() for x in flat)  # recalled
