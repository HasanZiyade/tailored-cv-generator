# server/tests/test_ontology_family.py
"""Tests for same_family and is_transferable.

same_family(a, b): both inputs are canonical keys. True when equal, when they
share a non-None family, or when one is the parent/child of the other.

is_transferable(owned, jd_term): jd_term (canonical) is claimable if the
candidate owns SOME canonical term in the same family as jd_term.
"""
import pytest

from server.ontology import same_family, is_transferable


# --- same_family: identity ---------------------------------------------------

def test_same_family_identical_terms():
    assert same_family("python", "python") is True
    # Even a family-less term is the same family as itself.
    assert same_family("git", "git") is True


# --- same_family: shared non-None family -------------------------------------

def test_same_family_shared_rdbms():
    assert same_family("postgresql", "mysql") is True
    assert same_family("mysql", "sql") is True


def test_same_family_shared_bi_tool():
    assert same_family("tableau", "power bi") is True
    assert same_family("looker", "tableau") is True


def test_same_family_shared_cloud():
    assert same_family("aws", "azure") is True
    assert same_family("gcp", "azure") is True


def test_same_family_shared_language():
    assert same_family("python", "java") is True
    assert same_family("c", "c++") is True


# --- same_family: different families ------------------------------------------

def test_different_families_are_false():
    assert same_family("python", "tableau") is False   # language vs bi_tool
    assert same_family("docker", "mysql") is False      # container vs rdbms
    assert same_family("aws", "python") is False        # cloud vs language


def test_none_family_terms_not_grouped_with_each_other():
    # git (family None) and stripe (family None) must NOT be "same family"
    # just because both families are None.
    assert same_family("git", "stripe") is False
    assert same_family("simulink", "git") is False


# --- same_family: parent / child ---------------------------------------------

def test_parent_child_is_same_family():
    # s3's parent is aws; even reasoning purely by lineage they are related.
    assert same_family("aws", "s3") is True
    assert same_family("s3", "aws") is True
    assert same_family("aws", "ec2") is True
    assert same_family("ec2", "aws") is True


def test_pyspark_child_of_spark():
    assert same_family("spark", "pyspark") is True
    assert same_family("pyspark", "spark") is True


def test_siblings_under_same_parent_share_family():
    # s3 and ec2 are both cloud family AND siblings under aws.
    assert same_family("s3", "ec2") is True


# --- is_transferable ---------------------------------------------------------

def test_transferable_directly_owned():
    assert is_transferable({"postgresql"}, "postgresql") is True


def test_transferable_within_rdbms_family():
    # Owns MySQL; JD wants PostgreSQL -> transferable (same rdbms family).
    assert is_transferable({"mysql"}, "postgresql") is True


def test_transferable_within_bi_family():
    # Owns Tableau; JD wants Looker -> transferable (same bi_tool family).
    assert is_transferable({"tableau"}, "looker") is True


def test_transferable_within_cloud_family():
    # Owns AWS; JD wants Azure -> transferable (same cloud family).
    assert is_transferable({"aws"}, "azure") is True


def test_transferable_via_parent_child():
    # Owns AWS; JD wants S3 (a child of AWS) -> transferable.
    assert is_transferable({"aws"}, "s3") is True
    # Owns S3; JD wants AWS -> transferable upward too.
    assert is_transferable({"s3"}, "aws") is True


def test_not_transferable_cross_family():
    # Owns Python; JD wants Tableau -> NOT transferable.
    assert is_transferable({"python"}, "tableau") is False


def test_not_transferable_for_family_none_unless_owned():
    # JD wants git (family None). Only literal ownership counts.
    assert is_transferable({"docker"}, "git") is False
    assert is_transferable({"git"}, "git") is True


def test_transferable_scans_whole_owned_set():
    owned = {"python", "docker", "mysql"}
    # PostgreSQL claimable through mysql buried in the set.
    assert is_transferable(owned, "postgresql") is True
    # Tableau not claimable from any of these.
    assert is_transferable(owned, "tableau") is False


def test_transferable_empty_owned_set():
    assert is_transferable(set(), "postgresql") is False
