# server/tests/test_coverage_evidence.py
"""Tests for the pure-Python evidence functions in coverage.py.

build_candidate_skills delegates to ontology.find_terms_in_text over the
WHOLE master CV (prose included), so it must surface every canonical term
whose alias appears anywhere in the text.

evidence_strength is the share of cv_terms (the terms the generator put on the
tailored CV) that are verbatim-supported by the candidate's master CV. It is
computed in Python here, NOT self-reported by the generator.
"""
import math

from server.coverage import build_candidate_skills, evidence_strength


def test_build_candidate_skills_finds_terms_across_prose():
    master = (
        "# Jane Doe\n"
        "Recent statistics grad. Built dashboards in Power BI and wrote "
        "SQL queries against Postgres. Comfortable with Python for analysis.\n"
        "Hobbies: hiking."
    )
    skills = build_candidate_skills(master)
    assert isinstance(skills, set)
    # Every returned term is a canonical key (lower-case, normalized).
    assert all(t == t.lower() for t in skills)
    # Terms whose aliases appear in the prose are surfaced.
    assert {"python", "sql", "power bi"}.issubset(skills)
    # A tool never mentioned is absent.
    assert "terraform" not in skills


def test_build_candidate_skills_empty_text_is_empty_set():
    assert build_candidate_skills("") == set()


def test_evidence_strength_full_support_is_one():
    candidate = {"python", "sql", "power bi"}
    cv_terms = {"python", "sql"}
    assert evidence_strength(cv_terms, candidate) == 1.0


def test_evidence_strength_partial_support():
    candidate = {"python", "sql"}
    cv_terms = {"python", "sql", "terraform", "go"}
    # 2 of 4 cv_terms are backed by the master CV.
    assert math.isclose(evidence_strength(cv_terms, candidate), 0.5)


def test_evidence_strength_no_support_is_zero():
    candidate = {"python"}
    cv_terms = {"terraform", "go"}
    assert evidence_strength(cv_terms, candidate) == 0.0


def test_evidence_strength_empty_cv_terms_is_one():
    # Nothing claimed => nothing unsupported => perfect (vacuous) evidence.
    assert evidence_strength(set(), {"python"}) == 1.0


def test_evidence_strength_return_type_is_float_in_unit_interval():
    val = evidence_strength({"python", "go"}, {"python"})
    assert isinstance(val, float)
    assert 0.0 <= val <= 1.0
