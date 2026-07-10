# server/tests/test_packer.py
"""Unit tests for the pure relevance-ranking / bullet-selection logic
behind the page-fit packer. No network, no pdflatex here — those are
integration concerns."""
import pytest

from server.packer import (
    bullet_relevance,
    rank_bullets_by_relevance,
    select_bullets_to_keep,
    bears_keyword,
    choose_bullet_to_drop,
)


# ── bullet_relevance ────────────────────────────────────────────────
def test_relevance_counts_jd_keyword_hits_case_insensitive():
    jd = "We need strong Python and Kubernetes and AWS experience."
    high = bullet_relevance("Built Python services deployed on Kubernetes and AWS", jd)
    low = bullet_relevance("Organized the office holiday party each December", jd)
    assert high > low
    assert high == 3   # python, kubernetes, aws
    assert low == 0


def test_relevance_is_word_boundary_not_substring():
    # "java" must NOT match inside "javascript"
    jd = "Java developer role."
    assert bullet_relevance("Wrote javascript on the frontend", jd) == 0
    assert bullet_relevance("Wrote Java on the backend", jd) == 1


def test_relevance_dedupes_repeated_jd_terms():
    jd = "Python python PYTHON everywhere."
    # repeated JD term counts once; bullet mentions it once
    assert bullet_relevance("Shipped a Python tool", jd) == 1


# ── bears_keyword ───────────────────────────────────────────────────
def test_bears_keyword_true_when_jd_term_present():
    jd = "Experience with Terraform required."
    assert bears_keyword("Managed infra with Terraform modules", jd) is True


def test_bears_keyword_false_when_no_jd_term():
    jd = "Experience with Terraform required."
    assert bears_keyword("Mentored two junior teammates", jd) is False


# ── rank_bullets_by_relevance ───────────────────────────────────────
def test_rank_orders_least_relevant_first_stable():
    jd = "React and GraphQL roles."
    bullets = [
        "Built React dashboards with GraphQL APIs",   # 2
        "Wrote internal documentation",               # 0
        "Tuned GraphQL resolvers for speed",          # 1
    ]
    ranked = rank_bullets_by_relevance(bullets, jd)
    # returns (original_index, score) tuples, least-relevant first,
    # ties broken by original order
    assert [idx for idx, _ in ranked] == [1, 2, 0]
    assert [sc for _, sc in ranked] == [0, 1, 2]


def test_rank_empty_list():
    assert rank_bullets_by_relevance([], "anything") == []


# ── select_bullets_to_keep ──────────────────────────────────────────
def test_select_keeps_at_least_one_per_role():
    jd = "Python data engineering."
    bullets = ["Filed expense reports", "Cleaned the kitchen"]  # both score 0
    # asked to drop everything, but >=1 must survive
    keep = select_bullets_to_keep(bullets, jd, target_count=0)
    assert len(keep) == 1
    assert keep == [0]   # first survives on a full tie


def test_select_drops_weakest_first():
    jd = "Python and Kubernetes."
    bullets = [
        "Built Python pipelines",         # 1
        "Watered the office plants",      # 0
        "Ran Kubernetes clusters",        # 1
        "Reorganized the supply closet",  # 0
    ]
    # keep only 2 -> the two weakest (idx 1, 3) are dropped
    keep = select_bullets_to_keep(bullets, jd, target_count=2)
    assert sorted(keep) == [0, 2]


def test_select_protects_keyword_bearing_line_over_count():
    jd = "Rust systems programming."
    bullets = [
        "Optimized Rust memory allocator",   # 1, keyword-bearing
        "Took meeting notes",                # 0
    ]
    # even if target_count says keep 1, the keyword-bearing line wins
    keep = select_bullets_to_keep(bullets, jd, target_count=1)
    assert keep == [0]


def test_select_returns_sorted_original_indices():
    jd = "Go microservices."
    bullets = ["Wrote Go services", "Filed tickets", "Built Go APIs"]
    keep = select_bullets_to_keep(bullets, jd, target_count=2)
    assert keep == sorted(keep)   # ascending original order preserved


# ── choose_bullet_to_drop (page-budget enforcement) ─────────────────
def test_choose_drops_least_relevant_experience_bullet():
    jd = "python sql data"
    cv = {"experience": [
        {"bullets": ["Built Python data pipelines", "Won the office ping pong tournament"]},
    ]}
    assert choose_bullet_to_drop(cv, jd) == ("experience", 0, 1)


def test_choose_never_empties_an_entry():
    jd = "python"
    cv = {"experience": [{"bullets": ["only one bullet"]}]}
    assert choose_bullet_to_drop(cv, jd) is None


def test_choose_drains_experience_before_projects():
    jd = "python sql"
    cv = {
        "experience": [{"bullets": ["a python", "b sql"]}],
        "projects": [{"bullets": ["p1 python", "p2 sql"]}],
    }
    section, _ei, _bi = choose_bullet_to_drop(cv, jd)
    assert section == "experience"


def test_choose_falls_to_projects_when_experience_at_floor():
    jd = "python sql"
    cv = {
        "experience": [{"bullets": ["single python"]}],   # at floor, untouchable
        "projects": [{"bullets": ["proj a python", "proj b sql"]}],
    }
    section, ei, _bi = choose_bullet_to_drop(cv, jd)
    assert section == "projects"
    assert ei == 0


def test_choose_returns_none_when_all_at_floor():
    jd = "python"
    cv = {
        "experience": [{"bullets": ["x"]}],
        "projects": [{"bullets": ["y"]}],
    }
    assert choose_bullet_to_drop(cv, jd) is None


def test_choose_tiebreak_prefers_longest_entry_then_latest_bullet():
    jd = "nothing matches here"   # every bullet has relevance 0 -> pure tie-break
    cv = {"experience": [
        {"bullets": ["e0 b0", "e0 b1"]},            # entry 0: 2 bullets
        {"bullets": ["e1 b0", "e1 b1", "e1 b2"]},   # entry 1: 3 bullets (longer)
    ]}
    # longest entry (1), latest position (2)
    assert choose_bullet_to_drop(cv, jd) == ("experience", 1, 2)
