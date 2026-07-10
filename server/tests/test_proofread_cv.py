# server/tests/test_proofread_cv.py
"""proofread_cv runs the spell/grammar pass over the summary and every bullet,
returning a new dict. Tested offline with the fake_client (it returns a canned
string for every call, so we assert the call COUNT and that fields were replaced)."""
from server.server import proofread_cv


def test_proofread_cv_processes_summary_and_every_bullet(fake_client):
    fake_client.set_response("CLEAN")
    cv = {
        "summary": "teh summry",
        "experience": [
            {"title": "A", "bullets": ["borwn fox", "lazy dog"]},
            {"title": "B", "bullets": ["one bullet"]},
        ],
        "skills": [{"category": "X", "items": "Python"}],
    }
    out = proofread_cv(cv, fake_client)
    assert out["summary"] == "CLEAN"
    assert out["experience"][0]["bullets"] == ["CLEAN", "CLEAN"]
    assert out["experience"][1]["bullets"] == ["CLEAN"]
    # 1 summary + 3 bullets = 4 model calls
    assert len(fake_client.calls) == 4
    # input dict not mutated
    assert cv["summary"] == "teh summry"


def test_proofread_cv_handles_missing_fields(fake_client):
    fake_client.set_response("CLEAN")
    out = proofread_cv({"experience": []}, fake_client)
    assert out == {"experience": []}
    assert fake_client.calls == []


def test_proofread_cv_also_processes_project_bullets(fake_client):
    fake_client.set_response("CLEAN")
    cv = {
        "summary": "s",
        "experience": [{"title": "A", "bullets": ["b1"]}],
        "projects": [{"name": "P", "tech": "Python", "bullets": ["pb1", "pb2"]}],
    }
    out = proofread_cv(cv, fake_client)
    assert out["projects"][0]["bullets"] == ["CLEAN", "CLEAN"]
    # 1 summary + 1 experience bullet + 2 project bullets = 4 model calls
    assert len(fake_client.calls) == 4
    # input dict not mutated
    assert cv["projects"][0]["bullets"] == ["pb1", "pb2"]


def test_proofread_cv_handles_null_optional_sections(fake_client):
    # Structured Outputs emits projects: null when the section is off — must not crash.
    fake_client.set_response("ok")  # proofread() returns canned text
    cv = {"summary": "S", "experience": [{"title": "T", "bullets": ["b1"]}],
          "projects": None, "certifications": None}
    out = proofread_cv(cv, fake_client)
    assert out["projects"] is None or out["projects"] == []
    assert out["experience"][0]["bullets"]      # experience still proofread, no crash
