# server/tests/test_projects_survive_fit.py
"""Page-fit expansion only rewrites the experience array; projects must survive
untouched. _experience_from_llm is the parse/merge helper _llm_expand_cv routes
through. (Trimming is now deterministic via _enforce_budget, which drains
experience before projects — see test_packer's choose_bullet_to_drop tests.)"""
import importlib

server = importlib.import_module("server.server")


def test_experience_from_llm_preserves_projects_on_success():
    cv = {
        "experience": [{"bullets": ["old"]}],
        "projects": [{"name": "Robot", "bullets": ["x"]}],
    }
    raw = '{"experience": [{"bullets": ["new"]}]}'
    out = server._experience_from_llm(raw, cv)
    assert out["experience"] == [{"bullets": ["new"]}]   # experience rewritten
    assert out["projects"] == [{"name": "Robot", "bullets": ["x"]}]  # projects intact


def test_experience_from_llm_preserves_projects_on_bad_json():
    cv = {
        "experience": [{"bullets": ["old"]}],
        "projects": [{"name": "Robot", "bullets": ["x"]}],
    }
    out = server._experience_from_llm("not valid json {", cv)
    assert out is cv   # falls back to original CV, projects untouched
