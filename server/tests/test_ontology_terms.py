# server/tests/test_ontology_terms.py
"""Tests for SKILL_ONTOLOGY data, normalize_term, and find_terms_in_text.

Focus: every seeded tool must round-trip, aliases must normalize, and
word-boundary matching must NOT produce false positives on short/embedded
tokens (the classic "C", "Git", "REST", "can" traps).
"""
import pytest

from server.ontology import (
    SKILL_ONTOLOGY,
    normalize_term,
    find_terms_in_text,
)


# --- SKILL_ONTOLOGY structural integrity -------------------------------------

def test_ontology_is_nonempty_dict():
    assert isinstance(SKILL_ONTOLOGY, dict)
    assert len(SKILL_ONTOLOGY) > 30


def test_every_entry_has_required_shape():
    for canon, entry in SKILL_ONTOLOGY.items():
        assert canon == canon.lower(), f"key {canon!r} must be lowercase"
        assert isinstance(entry, dict)
        assert set(entry.keys()) == {"aliases", "family", "parent"}, canon
        assert isinstance(entry["aliases"], list), canon
        assert all(isinstance(a, str) for a in entry["aliases"]), canon
        assert entry["family"] is None or isinstance(entry["family"], str), canon
        assert entry["parent"] is None or isinstance(entry["parent"], str), canon


def test_parents_reference_existing_canonical_keys():
    for canon, entry in SKILL_ONTOLOGY.items():
        if entry["parent"] is not None:
            assert entry["parent"] in SKILL_ONTOLOGY, (
                f"{canon!r} parent {entry['parent']!r} is not a canonical key"
            )
            # parent must itself be a canonical lowercase key
            assert entry["parent"] == entry["parent"].lower()


def test_canonical_key_is_present_in_its_own_aliases():
    # Every canonical term must be self-normalizing.
    for canon, entry in SKILL_ONTOLOGY.items():
        lowered = [a.lower() for a in entry["aliases"]]
        assert canon in lowered, f"{canon!r} missing from its own aliases"


def test_seeded_candidate_tools_present():
    expected = {
        "python", "sql", "postgresql", "mysql", "matlab", "simulink",
        "power bi", "tableau", "databricks", "pyspark", "aws", "s3", "ec2",
        "azure", "gcp", "bubble.io", "stripe", "sendgrid", "rest", "mqtt",
        "opc", "i2c", "tcp/ip", "autocad", "solidworks", "siemens nx",
        "salesforce", "visio", "scikit-learn", "c", "c++", "git", "docker",
    }
    missing = expected - set(SKILL_ONTOLOGY)
    assert not missing, f"missing seeded candidate tools: {sorted(missing)}"


def test_seeded_common_jd_tools_present():
    expected = {
        "terraform", "kubernetes", "snowflake", "airflow", "spark",
        "react", "java", "javascript", "looker",
    }
    missing = expected - set(SKILL_ONTOLOGY)
    assert not missing, f"missing seeded JD tools: {sorted(missing)}"


def test_aws_owns_s3_and_ec2():
    assert SKILL_ONTOLOGY["s3"]["parent"] == "aws"
    assert SKILL_ONTOLOGY["ec2"]["parent"] == "aws"


# --- normalize_term ----------------------------------------------------------

def test_normalize_canonical_passthrough():
    assert normalize_term("python") == "python"
    assert normalize_term("docker") == "docker"


def test_normalize_is_case_insensitive():
    assert normalize_term("Python") == "python"
    assert normalize_term("PYTHON") == "python"
    assert normalize_term("PostgreSQL") == "postgresql"


def test_normalize_aliases_to_canonical():
    assert normalize_term("postgres") == "postgresql"
    assert normalize_term("Postgres") == "postgresql"
    assert normalize_term("k8s") == "kubernetes"
    assert normalize_term("google cloud") == "gcp"
    assert normalize_term("google cloud platform") == "gcp"
    assert normalize_term("js") == "javascript"
    assert normalize_term("sklearn") == "scikit-learn"


def test_normalize_strips_surrounding_whitespace():
    assert normalize_term("  python  ") == "python"


def test_normalize_unknown_returns_none():
    assert normalize_term("cobol") is None
    assert normalize_term("") is None
    assert normalize_term("   ") is None


# --- find_terms_in_text: positive matches ------------------------------------

def test_find_simple_terms():
    found = find_terms_in_text("We use Python and Docker daily.")
    assert "python" in found
    assert "docker" in found


def test_find_via_alias_resolves_to_canonical():
    found = find_terms_in_text("Experience with Postgres and k8s required.")
    assert "postgresql" in found
    assert "kubernetes" in found


def test_find_multiword_term():
    found = find_terms_in_text("Dashboards built in Power BI.")
    assert "power bi" in found


def test_find_cpp_with_plus_signs():
    found = find_terms_in_text("Strong C++ background.")
    assert "c++" in found


def test_find_c_as_standalone_word():
    found = find_terms_in_text("Wrote firmware in C and assembly.")
    assert "c" in found


def test_find_rest_as_standalone_word():
    found = find_terms_in_text("Designed a REST API.")
    assert "rest" in found


def test_find_git_as_standalone_word():
    found = find_terms_in_text("Version control with Git.")
    assert "git" in found


def test_find_tcpip_with_slash():
    found = find_terms_in_text("Networking over TCP/IP stacks.")
    assert "tcp/ip" in found


def test_find_dotted_term_bubble_io():
    found = find_terms_in_text("Built an MVP on Bubble.io.")
    assert "bubble.io" in found


def test_find_returns_set_of_canonical_terms():
    found = find_terms_in_text("python PYTHON Python")
    assert found == {"python"}  # deduped + canonical


# --- find_terms_in_text: word-boundary FALSE-POSITIVE traps ------------------

def test_no_match_c_inside_word():
    # "C" must not match inside ordinary words.
    found = find_terms_in_text("Communication, collaboration, and curiosity.")
    assert "c" not in found
    assert "c++" not in found


def test_no_match_git_inside_digit_or_github():
    found = find_terms_in_text("A 7-digit number on GitHub legitimacy.")
    assert "git" not in found


def test_no_match_rest_inside_interest():
    found = find_terms_in_text("We have a strong interest in your background.")
    assert "rest" not in found


def test_no_match_can_is_not_a_term():
    # "can"/"CAN" is not in the ontology; ensure no stray bus/protocol match.
    found = find_terms_in_text("You CAN do this if you can commit.")
    assert "can" not in found


def test_no_match_java_inside_javascript():
    # "JavaScript" must yield javascript, NOT java.
    found = find_terms_in_text("Frontend in JavaScript only.")
    assert "javascript" in found
    assert "java" not in found


def test_java_matches_when_standalone():
    found = find_terms_in_text("Backend services in Java.")
    assert "java" in found
    assert "javascript" not in found


def test_no_match_aws_inside_word():
    found = find_terms_in_text("The lawsuit was awesome and awkward.")
    assert "aws" not in found


def test_no_match_go_like_short_tokens_guarded():
    # Sanity: ordinary prose with no tools yields empty set.
    found = find_terms_in_text("The team values clear communication above all.")
    assert found == set()


def test_punctuation_adjacent_terms_match():
    found = find_terms_in_text("Stack: Python, SQL; Docker.")
    assert {"python", "sql", "docker"} <= found


def test_newline_and_bullet_separated_terms_match():
    text = "Skills:\n- Tableau\n- Snowflake\n- Airflow\n"
    found = find_terms_in_text(text)
    assert {"tableau", "snowflake", "airflow"} <= found
