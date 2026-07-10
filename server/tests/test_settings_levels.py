# server/tests/test_settings_levels.py
"""Tests for the two-slider Settings fields and resolve_levels() legacy mapping.

Contract:
  Settings ADDS:
    keyword_level: int = 2   (0 Conservative / 1 Balanced / 2 Aggressive; default Aggressive)
    twist_level:   int = 2   (cap 0..3; default 2; level 3 reachable only via explicit control)
    pages: str = "1"         ("1" | "2" | "auto")
    references_line: bool = False
    embellishment: Optional[str] = None   (LEGACY)
  resolve_levels(s) -> (keyword_level, twist_level):
    - If embellishment is set AND new ints are at defaults -> map legacy:
        low->(0,1)  medium->(1,2)  high->(2,2)
    - Legacy NEVER yields twist_level 3.
    - If the new ints are non-default, they WIN over legacy.
"""
from server.server import Settings, resolve_levels


# ---- new field defaults --------------------------------------------------

def test_new_fields_have_contract_defaults():
    s = Settings()
    assert s.keyword_level == 2
    assert s.twist_level == 2
    assert s.pages == "1"
    assert s.references_line is False
    assert s.embellishment is None


def test_existing_fields_still_present():
    s = Settings()
    assert s.linkedin is True
    assert s.github is True
    assert s.courses is False
    assert s.projects is False
    assert s.certifications is True
    assert s.cover_letter is True
    assert s.pre_match is False
    assert s.post_match is False
    assert s.bullets is None


def test_pages_accepts_valid_values():
    assert Settings(pages="1").pages == "1"
    assert Settings(pages="2").pages == "2"
    assert Settings(pages="auto").pages == "auto"


# ---- default (no legacy, new ints untouched) -----------------------------

def test_resolve_default_returns_new_int_defaults():
    # embellishment is None, ints at defaults -> ints pass through unchanged
    s = Settings()
    assert resolve_levels(s) == (2, 2)


# ---- legacy mapping (embellishment set, ints at defaults) ----------------

def test_resolve_legacy_low():
    s = Settings(embellishment="low")
    assert resolve_levels(s) == (0, 1)


def test_resolve_legacy_medium():
    s = Settings(embellishment="medium")
    assert resolve_levels(s) == (1, 2)


def test_resolve_legacy_high():
    s = Settings(embellishment="high")
    assert resolve_levels(s) == (2, 2)


def test_legacy_never_yields_twist_3():
    # No legacy value may produce twist_level 3.
    for level in ("low", "medium", "high"):
        _, twist = resolve_levels(Settings(embellishment=level))
        assert twist != 3


def test_resolve_legacy_unknown_value_falls_back_to_defaults():
    # An unrecognized legacy string must not crash; ints win.
    s = Settings(embellishment="extreme")
    assert resolve_levels(s) == (2, 2)


# ---- new ints win over legacy when non-default ---------------------------

def test_new_ints_win_over_legacy_when_non_default():
    # embellishment="low" would map to (0,1), but explicit ints override it.
    s = Settings(embellishment="low", keyword_level=1, twist_level=3)
    assert resolve_levels(s) == (1, 3)


def test_partial_override_keyword_only_disables_legacy():
    # keyword_level non-default (1) -> "new ints win" path; legacy ignored entirely.
    s = Settings(embellishment="high", keyword_level=1)
    # twist_level stays at its default 2 because we are on the ints-win path.
    assert resolve_levels(s) == (1, 2)


def test_partial_override_twist_only_disables_legacy():
    s = Settings(embellishment="low", twist_level=3)
    assert resolve_levels(s) == (2, 3)


# ---- explicit-control twist 3 reachable via new ints ---------------------

def test_twist_3_reachable_via_explicit_int():
    s = Settings(twist_level=3)
    assert resolve_levels(s) == (2, 3)
