# server/tests/test_assess_coverage.py
"""Tests for the CV-grounded coverage path: assess_coverage (LLM judgment of a JD
against the candidate profile) and score_from_assessment (Python score from that
judgment). No network — the fake_client stands in for the OpenAI client.
"""
import json

from server.coverage import (
    assess_coverage, score_from_assessment, DISQUALIFIER_CAP,
)
from server.llm import SMALL_MODEL


def test_assess_coverage_parses_and_normalizes(fake_client):
    fake_client.set_response(json.dumps({
        "matched": ["Python"], "missing": ["Go"],
        "must_have_total": 2, "must_have_met": 1,
        "nice_total": 1, "nice_met": 0, "hard_gates_unmet": [],
    }))
    a = assess_coverage("profile text", "jd text", fake_client)
    assert a["matched"] == ["Python"]
    assert a["missing"] == ["Go"]
    assert a["must_have_total"] == 2 and a["must_have_met"] == 1
    assert a["nice_total"] == 1 and a["nice_met"] == 0
    assert a["hard_gates_unmet"] == []


def test_assess_coverage_uses_mini_temp_zero_with_inputs(fake_client):
    fake_client.set_response("{}")
    assess_coverage("PROFILE_MARKER", "JD_MARKER", fake_client)
    call = fake_client.last_call
    assert call["model"] == SMALL_MODEL
    assert call["temperature"] == 0
    sent = json.dumps(call["messages"])
    assert "PROFILE_MARKER" in sent and "JD_MARKER" in sent


def test_assess_coverage_bad_json_degrades_to_empty(fake_client):
    fake_client.set_response("sorry, no JSON here")
    a = assess_coverage("p", "jd", fake_client)
    assert a == {
        "matched": [], "missing": [], "hard_gates_unmet": [],
        "must_have_total": 0, "must_have_met": 0, "nice_total": 0, "nice_met": 0,
    }


def test_assess_coverage_clamps_met_above_total(fake_client):
    fake_client.set_response(json.dumps({
        "must_have_total": 2, "must_have_met": 9,  # nonsense from the model
    }))
    a = assess_coverage("p", "jd", fake_client)
    assert a["must_have_met"] == 2  # clamped to total


def test_score_full_coverage_is_100():
    a = {"matched": ["a", "b"], "missing": [], "must_have_total": 2,
         "must_have_met": 2, "nice_total": 0, "nice_met": 0, "hard_gates_unmet": []}
    assert score_from_assessment(a)["score"] == 100


def test_score_partial_must_only():
    a = {"matched": ["a"], "missing": ["b", "c"], "must_have_total": 3,
         "must_have_met": 1, "nice_total": 0, "nice_met": 0, "hard_gates_unmet": []}
    assert score_from_assessment(a)["score"] == 33  # round(1/3 * 100)


def test_score_must_and_nice_weighted():
    a = {"matched": [], "missing": [], "must_have_total": 4, "must_have_met": 2,
         "nice_total": 2, "nice_met": 1, "hard_gates_unmet": []}
    # 0.75*0.5 + 0.25*0.5 = 0.5 -> 50
    assert score_from_assessment(a)["score"] == 50


def test_score_hard_gate_caps():
    a = {"matched": ["a", "b"], "missing": [], "must_have_total": 2,
         "must_have_met": 2, "nice_total": 0, "nice_met": 0,
         "hard_gates_unmet": ["10+ yrs experience"]}
    out = score_from_assessment(a)
    assert out["score"] <= DISQUALIFIER_CAP
    assert out["disqualifiers_unmet"] == ["10+ yrs experience"]


def test_soft_skill_gaps_do_not_cap_score():
    # Regression: the model often dumps soft skill/experience gaps into
    # hard_gates_unmet (the Vital Bio 49% bug). These must NOT cap the score.
    a = {"matched": ["a", "b"], "missing": [], "must_have_total": 2,
         "must_have_met": 2, "nice_total": 0, "nice_met": 0,
         "hard_gates_unmet": ["shift_flexibility", "lab_equipment_experience",
                              "fluidics_experience", "electromechanical_assembly"]}
    out = score_from_assessment(a)
    assert out["score"] == 100                  # not capped
    assert out["disqualifiers_unmet"] == []     # no genuine gate survived the filter


def test_only_genuine_gate_caps_and_is_reported():
    # A mix: the soft gap is dropped; only the real "years of experience" gate caps.
    a = {"matched": ["a"], "missing": [], "must_have_total": 1, "must_have_met": 1,
         "nice_total": 0, "nice_met": 0,
         "hard_gates_unmet": ["shift_flexibility", "5+ years of experience"]}
    out = score_from_assessment(a)
    assert out["score"] <= DISQUALIFIER_CAP
    assert out["disqualifiers_unmet"] == ["5+ years of experience"]


def test_score_no_counts_falls_back_to_list_balance():
    a = {"matched": ["a", "b", "c"], "missing": ["d"], "must_have_total": 0,
         "must_have_met": 0, "nice_total": 0, "nice_met": 0, "hard_gates_unmet": []}
    # 3 matched / 4 total -> 75
    assert score_from_assessment(a)["score"] == 75
