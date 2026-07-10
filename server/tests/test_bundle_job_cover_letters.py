"""Per-job cover letters in the bundle: _bundle_job_cl_entries maps each present
job_cl_urls slot to a sanitised '{Group}_{Title}_CoverLetter.pdf' arcname (deduped
on collision), and build_readme lists those files. Both are pure — no filesystem."""
import importlib

import pytest


@pytest.fixture
def srv(fake_client, monkeypatch):
    import server.server as server_module
    importlib.reload(server_module)
    monkeypatch.setattr(server_module, "client", fake_client)
    monkeypatch.setattr(server_module, "async_client", fake_client)
    return server_module


def test_entries_basic(srv):
    r = srv.BundleResult(
        name="Data & Analytics",
        jobs=[{"title": "Data Analyst"}, {"title": "BI Engineer"}],
        cv_url="/download/cv_x.pdf",
        job_cl_urls=["/download/cl_a.pdf", "/download/cl_b.pdf"],
    )
    assert srv._bundle_job_cl_entries(r) == [
        ("Data__Analytics_Data_Analyst_CoverLetter.pdf", "cl_a.pdf"),
        ("Data__Analytics_BI_Engineer_CoverLetter.pdf", "cl_b.pdf"),
    ]


def test_entries_skip_nulls(srv):
    r = srv.BundleResult(
        name="G", jobs=[{"title": "A"}, {"title": "B"}, {"title": "C"}],
        cv_url="/download/cv.pdf",
        job_cl_urls=[None, "/download/cl_b.pdf", None],
    )
    assert srv._bundle_job_cl_entries(r) == [("G_B_CoverLetter.pdf", "cl_b.pdf")]


def test_entries_dedupe_duplicate_titles(srv):
    r = srv.BundleResult(
        name="G", jobs=[{"title": "Analyst"}, {"title": "Analyst"}],
        cv_url="/download/cv.pdf",
        job_cl_urls=["/download/cl_1.pdf", "/download/cl_2.pdf"],
    )
    assert srv._bundle_job_cl_entries(r) == [
        ("G_Analyst_CoverLetter.pdf", "cl_1.pdf"),
        ("G_Analyst_CoverLetter_2.pdf", "cl_2.pdf"),
    ]


def test_entries_empty_when_no_job_cls(srv):
    r = srv.BundleResult(name="G", jobs=[{"title": "A"}], cv_url="/download/cv.pdf")
    assert srv._bundle_job_cl_entries(r) == []


def test_entries_fallback_when_title_sanitises_away(srv):
    # A title made entirely of punctuation sanitises to "" → fall back to JobN so
    # the arcname is never just the group name (which would collide with the CV).
    r = srv.BundleResult(
        name="G", jobs=[{"title": "@@@"}],
        cv_url="/download/cv.pdf", job_cl_urls=["/download/cl_a.pdf"],
    )
    assert srv._bundle_job_cl_entries(r) == [("G_Job1_CoverLetter.pdf", "cl_a.pdf")]


def test_readme_lists_per_job_letters(srv):
    r = srv.BundleResult(
        name="Data", jobs=[{"title": "Analyst", "company": "Acme"}],
        cv_url="/download/cv.pdf", job_cl_urls=["/download/cl_a.pdf"],
    )
    md = srv.build_readme([r])
    assert "`Data_Analyst_CoverLetter.pdf`" in md
