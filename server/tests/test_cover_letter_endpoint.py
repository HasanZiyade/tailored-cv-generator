"""POST /cover-letter generates a cover-letter PDF on demand from an
already-generated CV (its cv_data) + that group's jobs/settings, so the letter
matches the CV the user already downloaded. tex_to_pdf and proofread are stubbed
so no pdflatex runs and the only model call is the cover-letter body."""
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

    async def _no_pdf(tex, out):
        return None

    monkeypatch.setattr(server_module, "tex_to_pdf", _no_pdf)
    monkeypatch.setattr(server_module, "proofread", lambda text, client: text)
    return server_module


CV_DATA = {
    "contact": {
        "name": "Jane Doe", "email": "h@example.com",
        "phone": "+1 555 0100", "location": "Riyadh, SA",
        "github": "github.com/janedoe", "linkedin": "linkedin.com/in/jane-doe",
    },
    "summary": "Recent M.Eng graduate with Python and SQL experience.",
    "experience": [
        {"title": "Analyst", "company": "Acme", "bullets": ["Built dashboards in SQL."]}
    ],
    "skills": [{"category": "Languages", "items": "Python, SQL"}],
    "justification": "x",
}


def test_cover_letter_returns_cl_url(srv, fake_client):
    fake_client.queue_text("Para one.\n\nPara two.")
    client = TestClient(srv.app)
    resp = client.post("/cover-letter", json={
        "cv_data": CV_DATA,
        "jobs": [{"title": "Data Analyst", "company": "Beta",
                  "description": "Need Python and SQL."}],
        "settings": {},
    })
    assert resp.status_code == 200
    cl_url = resp.json()["cl_url"]
    assert cl_url.startswith("/download/cl_") and cl_url.endswith(".pdf")


def test_cover_letter_prompt_uses_supplied_cv(srv, fake_client):
    # The one model call is the cover-letter body; its prompt must be built from
    # the supplied cv_data — proving render_cover_letter used THIS CV.
    fake_client.queue_text("Body.")
    client = TestClient(srv.app)
    resp = client.post("/cover-letter", json={
        "cv_data": CV_DATA,
        "jobs": [{"title": "Data Analyst", "company": "Beta",
                  "description": "Need Python."}],
        "settings": {},
    })
    assert resp.status_code == 200
    prompt = fake_client.last_prompt()
    assert "Recent M.Eng graduate with Python and SQL experience." in prompt
    assert "Built dashboards in SQL." in prompt
    assert fake_client.call_count == 1
