# server/tests/test_score_coverage.py
"""Tests for coverage.score_coverage — the pure-Python JD-coverage scorer.

Contract:
  score_coverage(reqs, cv_terms, candidate_skills) ->
    {"score": int 0-100,
     "components": {"must_have":float,"nice_to_have":float,"title":float,"evidence":float},
     "matched":[...], "missing":[...], "disqualifiers_unmet":[...]}

Coverage of must/nice requirements is decided through the ontology
(normalize + same-family), so a JD asking for "Postgres" is satisfied by an
owned "SQL"-family term, but a Terraform/Go JD against a Python/SQL CV is not.

The weighted sum (WEIGHTS) yields 0-100. THEN, separately, an unmet hard
requirement applies the DISQUALIFIER_CAP. We assert a sensible spread:
a Python/SQL/Power BI JD scores high, a Terraform/Go JD scores low, and an
unmet disqualifier caps the score at DISQUALIFIER_CAP.
"""
from server.coverage import score_coverage, WEIGHTS, DISQUALIFIER_CAP


# Candidate genuinely owns these (would come from build_candidate_skills).
OWNED = {"python", "sql", "power bi", "excel", "statistics"}


def _reqs(must, nice=None, disq=None):
    return {
        "must_haves": must,
        "nice_to_haves": nice or [],
        "disqualifiers": disq or [],
    }


def test_weights_and_cap_constants():
    assert WEIGHTS == {
        "must_have": 0.55, "nice_to_have": 0.20, "title": 0.10, "evidence": 0.10
    }
    assert DISQUALIFIER_CAP == 49


def test_return_shape_is_complete():
    reqs = _reqs(["Python", "SQL"])
    res = score_coverage(reqs, {"python", "sql"}, OWNED)
    assert set(res.keys()) == {
        "score", "components", "matched", "missing", "disqualifiers_unmet"
    }
    assert set(res["components"].keys()) == {
        "must_have", "nice_to_have", "title", "evidence"
    }
    assert isinstance(res["score"], int)
    assert 0 <= res["score"] <= 100


def test_high_coverage_python_sql_powerbi_scores_high():
    reqs = _reqs(["Python", "SQL", "Power BI"], nice=["Excel"])
    cv_terms = {"python", "sql", "power bi", "excel"}
    res = score_coverage(reqs, cv_terms, OWNED)
    assert res["score"] >= 80
    assert res["components"]["must_have"] == 1.0
    assert set(res["matched"]) >= {"python", "sql", "power bi"}
    assert res["missing"] == []
    assert res["disqualifiers_unmet"] == []


def test_low_coverage_terraform_go_scores_low():
    reqs = _reqs(["Terraform", "Go", "Kubernetes"])
    # CV claims nothing relevant; candidate owns none of these either.
    res = score_coverage(reqs, set(), OWNED)
    assert res["score"] <= 30
    assert res["components"]["must_have"] == 0.0
    assert set(res["missing"]) == {"terraform", "go", "kubernetes"}
    assert res["matched"] == []


def test_high_beats_low_spread():
    high = score_coverage(
        _reqs(["Python", "SQL", "Power BI"]),
        {"python", "sql", "power bi"}, OWNED,
    )["score"]
    low = score_coverage(
        _reqs(["Terraform", "Go", "Kubernetes"]),
        set(), OWNED,
    )["score"]
    assert high - low >= 40


def test_transferable_family_term_counts_as_covered():
    # JD wants "Postgres"; ontology puts Postgres in the SQL family, which the
    # candidate owns -> must_have coverage should credit it.
    reqs = _reqs(["Postgres"])
    res = score_coverage(reqs, {"sql"}, OWNED)
    assert res["components"]["must_have"] == 1.0
    assert "postgres" in res["matched"]


def test_unmet_disqualifier_caps_score():
    # Strong coverage that would otherwise score high...
    reqs = _reqs(
        ["Python", "SQL", "Power BI"],
        disq=["active security clearance"],
    )
    cv_terms = {"python", "sql", "power bi"}
    res = score_coverage(reqs, cv_terms, OWNED)
    # ...is capped because the hard requirement is unmet.
    assert res["disqualifiers_unmet"] == ["active security clearance"]
    assert res["score"] <= DISQUALIFIER_CAP


def test_no_disqualifiers_means_no_cap():
    reqs = _reqs(["Python", "SQL", "Power BI"])
    res = score_coverage(reqs, {"python", "sql", "power bi"}, OWNED)
    assert res["disqualifiers_unmet"] == []
    assert res["score"] > DISQUALIFIER_CAP


def test_empty_must_haves_does_not_crash():
    # No must-haves -> must_have component is treated as fully covered (1.0),
    # so an empty-requirement JD does not divide by zero.
    reqs = _reqs([], nice=["Excel"])
    res = score_coverage(reqs, {"excel"}, OWNED)
    assert res["components"]["must_have"] == 1.0
    assert 0 <= res["score"] <= 100
