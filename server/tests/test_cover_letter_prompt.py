# server/tests/test_cover_letter_prompt.py
"""Unit tests for the cover-letter prompt builder (Task 17).

The builder must:
  * include the candidate summary,
  * include EVERY experience bullet from the tailored cv_data,
  * include the skills items,
  * inject the shared hard-never + twist-level guardrail text,
  * scale the guardrail strictness with twist_level,
  * NOT contain any 'echo N keywords' / keyword-count instruction.
"""
import re

import pytest

from server.server import build_cover_letter_prompt


CV_DATA = {
    "contact": {"name": "Jane Doe"},
    "summary": "Recent MEng grad looking to break into data engineering with Python and SQL.",
    "experience": [
        {
            "title": "Data Intern",
            "company": "Acme",
            "bullets": [
                "Built ETL pipelines moving sensor data into Azure SQL.",
                "Automated reporting with Power BI for plant managers.",
            ],
        },
        {
            "title": "Research Assistant",
            "company": "UofT",
            "bullets": [
                "Analysed embedded telemetry using Python and pandas dashboards.",
            ],
        },
    ],
    "skills": [
        {"category": "Languages", "items": "Python, SQL"},
        {"category": "Cloud", "items": "Azure"},
    ],
}

JOBS_TEXT = "Data Engineer at Globex\nBuild pipelines on Azure with Python and SQL."


def _all_bullets(cv):
    out = []
    for e in cv.get("experience", []):
        out.extend(e.get("bullets", []))
    return out


def test_prompt_includes_summary():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2)
    assert CV_DATA["summary"] in p


def test_prompt_includes_every_experience_bullet():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2)
    for bullet in _all_bullets(CV_DATA):
        assert bullet in p, f"missing bullet: {bullet}"


def test_prompt_includes_skill_items():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2)
    assert "Python, SQL" in p
    assert "Azure" in p


def test_prompt_includes_jobs_text():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2)
    assert JOBS_TEXT in p


def test_prompt_injects_hard_never_guardrails():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2)
    low = p.lower()
    # Hard-never list: no fabricated employers/titles/dates/credentials.
    assert "do not invent" in low or "never invent" in low or "never claim" in low
    assert "employer" in low or "title" in low or "credential" in low
    # Buzzword ban carried over from Guidelines rule 12.
    assert "leveraged" in low
    assert "spearheaded" in low
    assert "results-driven" in low


def test_prompt_has_no_keyword_echo_instruction():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2).lower()
    assert "echo" not in p
    assert "keywords" not in p
    # Reject any "include N keywords" / "mention N keywords" phrasing.
    assert re.search(r"\b\d+\s+keyword", p) is None


def test_prompt_strictness_scales_with_twist_level():
    strict = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=0)
    loose = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=3)
    # The twist level must be surfaced verbatim so the model knows the ceiling.
    assert "twist level: 0" in strict.lower()
    assert "twist level: 3" in loose.lower()
    # Conservative (0) must explicitly forbid reframing/new framing;
    # higher levels relax it. The two prompts must differ.
    assert strict != loose
    assert "stay close to the wording" in strict.lower()


def test_prompt_handles_missing_sections_gracefully():
    minimal = {"summary": "Recent grad.", "experience": [], "skills": []}
    p = build_cover_letter_prompt(minimal, "Some job", twist_level=1)
    assert "Recent grad." in p
    assert isinstance(p, str) and len(p) > 0
