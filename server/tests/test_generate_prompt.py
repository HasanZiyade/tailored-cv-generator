# server/tests/test_generate_prompt.py
"""Tests for the /generate system-prompt assembly: it must inject the resolved
keyword_level / twist_level definitions, the interview-defensibility test, and
the inviolable hard-never block — never the bare 'Embellishment level' line."""
import importlib

import pytest

server = importlib.import_module("server.server")
Settings = server.Settings
build_generation_system = server.build_generation_system
resolve_levels = server.resolve_levels


def _build(s: Settings) -> str:
    kw, tw = resolve_levels(s)
    return build_generation_system(s, kw, tw, post_match_note="", post_match_schema="")


def test_hard_never_block_always_present():
    sys_prompt = _build(Settings())
    # The inviolable block and its overriding language must be injected verbatim.
    assert "HARD-NEVER" in sys_prompt.upper()
    assert "Inventing an employer, job title, project, certification, or degree" in sys_prompt
    assert "Inventing metrics, percentages, dollar amounts" in sys_prompt
    assert "Honesty caps every other instruction." in sys_prompt


def test_interview_defensibility_test_present():
    sys_prompt = _build(Settings())
    assert "explain this bullet in an interview" in sys_prompt
    assert "Interview-defensibility test" in sys_prompt


def test_aggressive_defaults_inject_level_2_definitions():
    # Defaults per contract: keyword_level=2, twist_level=2.
    s = Settings()
    kw, tw = resolve_levels(s)
    assert (kw, tw) == (2, 2)
    sys_prompt = build_generation_system(s, kw, tw, post_match_note="", post_match_schema="")
    assert "Keyword aggressiveness: level 2" in sys_prompt
    assert "Surface every target keyword the candidate can honestly claim" in sys_prompt
    assert "Twist level: 2" in sys_prompt
    assert "Describe real work using the target role's vocabulary" in sys_prompt


def test_conservative_legacy_low_injects_level_0_and_1():
    # Legacy mapping: embellishment 'low' with new ints at defaults -> (0, 1).
    s = Settings(embellishment="low", keyword_level=2, twist_level=2)
    kw, tw = resolve_levels(s)
    assert (kw, tw) == (0, 1)
    sys_prompt = build_generation_system(s, kw, tw, post_match_note="", post_match_schema="")
    assert "Keyword aggressiveness: level 0" in sys_prompt
    assert "Only include a tool/skill keyword if the master CV already supports it" in sys_prompt
    assert "Twist level: 1" in sys_prompt
    assert "Reorder and reword to foreground job-relevant facts" in sys_prompt


def test_bare_embellishment_line_is_gone():
    sys_prompt = _build(Settings(embellishment="high"))
    # The old prompt fragment must no longer appear in any form.
    assert "Embellishment level: high" not in sys_prompt
    assert "Embellishment level:" not in sys_prompt


def test_returns_more_candidate_bullets_than_needed():
    sys_prompt = _build(Settings())
    # The generator must over-produce ranked bullets for the downstream packer.
    assert "MORE candidate bullets than you will finally use" in sys_prompt
    assert "ranked by relevance" in sys_prompt


def test_comments_are_injected_into_prompt():
    from server.server import Settings, build_generation_system, resolve_levels
    s = Settings(comments="Emphasize my data-pipeline work for SADAFCO.")
    kw, tw = resolve_levels(s)
    prompt = build_generation_system(s, kw, tw, "", "")
    assert "Emphasize my data-pipeline work for SADAFCO." in prompt


def test_blank_comments_not_injected():
    from server.server import Settings, build_generation_system, resolve_levels
    s = Settings(comments=None)
    kw, tw = resolve_levels(s)
    prompt = build_generation_system(s, kw, tw, "", "")
    assert "notes for this application" not in prompt.lower()


def test_projects_schema_and_guidance_present_when_on():
    s = Settings(projects=True)
    kw, tw = resolve_levels(s)
    p = build_generation_system(s, kw, tw, "", "")
    assert "projects" in p.lower()                  # projects mentioned in prompt
    assert "PROJECTS SELECTION" in p                # selection guidance block
    assert "WITHOUT a URL scheme" in p              # link-scheme instruction


def test_projects_schema_and_guidance_absent_when_off():
    s = Settings(projects=False)
    kw, tw = resolve_levels(s)
    p = build_generation_system(s, kw, tw, "", "")
    assert '"projects":' not in p
    assert "PROJECTS SELECTION" not in p


def test_tight_budget_when_projects_and_one_page():
    s = Settings(projects=True, pages="1")
    kw, tw = resolve_levels(s)
    p = build_generation_system(s, kw, tw, "", "")
    assert "7–9" in p              # tightened experience-bullet band
    assert "PAGE BUDGET" in p      # explicit override clause
    assert "OVERRIDE" in p


def test_no_tightening_when_projects_off():
    s = Settings(projects=False, pages="1")
    kw, tw = resolve_levels(s)
    p = build_generation_system(s, kw, tw, "", "")
    assert "PAGE BUDGET" not in p
    assert "7–9" not in p
    assert "Count before submitting and trim if over." in p  # default band still used


def test_no_tightening_when_projects_on_but_two_pages():
    s = Settings(projects=True, pages="2")
    kw, tw = resolve_levels(s)
    p = build_generation_system(s, kw, tw, "", "")
    assert "PAGE BUDGET" not in p
    assert "7–9" not in p


from server.server import build_generation_system, build_jobs_xml, Settings, KEYWORD_LEVEL_DEFS


def test_keyword_level_2_is_jd_referenced_not_whole_inventory():
    assert "JD-referenced" in KEYWORD_LEVEL_DEFS[2] or "the jobs" in KEYWORD_LEVEL_DEFS[2].lower()


def test_prompt_mirrors_jd_terms_and_restates_constraints_at_end():
    s = Settings(cover_letter=False)
    jd = {"must_haves": ["Power Automate", "OPC-UA"], "nice_to_haves": [],
          "disqualifiers": [], "ontology_terms": set(), "raw_tokens": set()}
    p = build_generation_system(s, 2, 3, "", "", jd)
    assert "Power Automate" in p and "OPC-UA" in p
    assert "exact" in p.lower()
    assert "honest" in p[-600:].lower() or "do not" in p[-600:].lower()


def test_jobs_xml_wraps_each_job():
    xml = build_jobs_xml([type("J", (), {"title": "T", "company": "C", "description": "D"})()])
    assert "<job id=\"1\">" in xml and "<title>T</title>" in xml and "</job>" in xml
