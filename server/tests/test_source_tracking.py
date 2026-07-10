# server/tests/test_source_tracking.py
"""Source tracking: jobs carry where they came from (source/source_url). The
field is metadata — surfaced in the README (Task 2) but NEVER fed to the model,
so it cannot influence CV generation."""


def test_job_accepts_source_fields():
    from server.server import Job
    j = Job(title="X", company="Acme", description="d",
            source="LinkedIn", source_url="https://www.linkedin.com/jobs/view/1/")
    assert j.source == "LinkedIn"
    assert j.source_url == "https://www.linkedin.com/jobs/view/1/"


def test_job_source_defaults_empty():
    from server.server import Job
    j = Job(title="X")
    assert j.source == ""
    assert j.source_url == ""


def test_jobs_to_text_excludes_source():
    from server.server import Job, jobs_to_text
    text = jobs_to_text([Job(
        title="Data Analyst", company="Acme", description="Need Python and SQL.",
        source="LinkedIn", source_url="https://secret.example/x",
    )])
    assert "Need Python and SQL." in text       # real content survives
    assert "LinkedIn" not in text               # source label not leaked
    assert "secret.example" not in text         # source url not leaked


def test_build_readme_includes_source_label():
    from server.server import build_readme, BundleResult
    md = build_readme([BundleResult(
        name="Data roles",
        jobs=[{"title": "Analyst", "company": "Acme", "source": "LinkedIn"}],
        cv_url="/download/x_CV.pdf",
    )])
    assert "- Analyst @ Acme — LinkedIn" in md


def test_build_readme_links_source_url():
    from server.server import build_readme, BundleResult
    md = build_readme([BundleResult(
        name="Data roles",
        jobs=[{"title": "Clerk", "source": "Job Bank",
               "source_url": "https://www.jobbank.gc.ca/jobsearch/jobposting/49683083"}],
        cv_url="/download/x_CV.pdf",
    )])
    assert "[Job Bank](https://www.jobbank.gc.ca/jobsearch/jobposting/49683083)" in md


def test_build_readme_omits_source_when_absent():
    from server.server import build_readme, BundleResult
    md = build_readme([BundleResult(
        name="Data roles",
        jobs=[{"title": "Analyst", "company": "Acme"}],
        cv_url="/download/x_CV.pdf",
    )])
    positions = md.split("Positions:")[1].split("---")[0]
    assert "- Analyst @ Acme\n" in positions
    assert "—" not in positions          # no dangling em-dash when there's no source
