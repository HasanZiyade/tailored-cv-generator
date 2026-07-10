# server/tests/test_fit_decision.py
"""Unit tests for the pure trim-vs-expand-vs-accept decision the page-fit
packer makes from a measured layout and the `pages` setting.

INTEGRATION NOTE: tex_to_pdf_fit / _fit_search / _llm_* / _measure_tex
call OpenAI and pdflatex and are NOT unit-tested here. They consume
decide_fit_action (tested below) for the routing decision."""
import pytest

from server.packer import decide_fit_action, normalize_pages_target

MIN_FILL = 0.93


# ── normalize_pages_target ──────────────────────────────────────────
def test_normalize_pages_one():
    assert normalize_pages_target("1") == 1

def test_normalize_pages_two():
    assert normalize_pages_target("2") == 2

def test_normalize_pages_auto_returns_none():
    assert normalize_pages_target("auto") is None

def test_normalize_pages_defaults_to_one_on_garbage():
    assert normalize_pages_target("") == 1
    assert normalize_pages_target("banana") == 1
    assert normalize_pages_target(None) == 1


# ── decide_fit_action: pages="1" (target == 1) ──────────────────────
def test_pages1_overflow_triggers_trim():
    act = decide_fit_action(pages=2, fill=0.40, result_probe=3,
                            pages_target=1, min_fill=MIN_FILL)
    assert act == "trim"

def test_pages1_sparse_at_loosest_triggers_expand():
    act = decide_fit_action(pages=1, fill=0.80, result_probe=0,
                            pages_target=1, min_fill=MIN_FILL)
    assert act == "expand"

def test_pages1_sparse_but_tighter_preset_available_is_accept():
    act = decide_fit_action(pages=1, fill=0.80, result_probe=3,
                            pages_target=1, min_fill=MIN_FILL)
    assert act == "accept"

def test_pages1_well_filled_is_accept():
    act = decide_fit_action(pages=1, fill=0.96, result_probe=2,
                            pages_target=1, min_fill=MIN_FILL)
    assert act == "accept"


# ── decide_fit_action: pages="2" (target == 2) ──────────────────────
def test_pages2_single_page_overflow_allowed_is_accept():
    act = decide_fit_action(pages=2, fill=0.55, result_probe=3,
                            pages_target=2, min_fill=MIN_FILL)
    assert act == "accept"

def test_pages2_three_pages_still_trims():
    act = decide_fit_action(pages=3, fill=0.30, result_probe=3,
                            pages_target=2, min_fill=MIN_FILL)
    assert act == "trim"

def test_pages2_sparse_single_page_at_loosest_expands():
    act = decide_fit_action(pages=1, fill=0.70, result_probe=0,
                            pages_target=2, min_fill=MIN_FILL)
    assert act == "expand"


# ── decide_fit_action: pages="auto" (target == None) ────────────────
def test_auto_two_pages_accepted_no_trim():
    act = decide_fit_action(pages=2, fill=0.55, result_probe=3,
                            pages_target=None, min_fill=MIN_FILL)
    assert act == "accept"

def test_auto_one_sparse_page_at_loosest_expands():
    act = decide_fit_action(pages=1, fill=0.80, result_probe=0,
                            pages_target=None, min_fill=MIN_FILL)
    assert act == "expand"

def test_auto_well_filled_single_page_accepts():
    act = decide_fit_action(pages=1, fill=0.95, result_probe=1,
                            pages_target=None, min_fill=MIN_FILL)
    assert act == "accept"
