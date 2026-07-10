# server/tests/test_cv_template.py
"""The CV template renders a Projects section only when the toggle is on AND the
cv has projects. Rendered output is LaTeX source (\\cvsec{Projects}); the section
header is upper-cased by LaTeX at compile time, not in the template."""
import importlib

server = importlib.import_module("server.server")
Settings = server.Settings


def _base_cv():
    return {
        "contact": {"name": "Jane Doe", "location": "Toronto", "email": "a@b.com",
                    "phone": "+1", "linkedin": "linkedin.com/in/x", "github": "github.com/x"},
        "summary": "A summary.",
        "education": [{"degree": "MEng", "school": "X", "location": "Y", "dates": "2024"}],
        "certifications": [],
        "experience": [{"title": "Eng", "company": "Co", "location": "L",
                        "dates": "2023", "bullets": ["Did relevant things."]}],
        "skills": [{"category": "Languages", "items": "Python"}],
    }


def _render(cv, s):
    return server.get_cv_tex().render(cv=cv, s=s, layout=server.LAYOUT_PRESETS[0])


def test_projects_render_when_on_and_present():
    cv = _base_cv()
    cv["projects"] = [{
        "name": "Self-Driving Robot",
        "tech": "Python, OpenCV",
        "link": "github.com/x/self_driving",
        "bullets": ["Built an autonomous robot."],
    }]
    out = _render(cv, Settings(projects=True))
    assert r"\cvsec{Projects}" in out
    assert "Self-Driving Robot" in out
    assert "Built an autonomous robot." in out
    # link gets the https:// prefix added in the href target, scheme not doubled
    assert "https://github.com/x/self_driving" in out
    assert "https://https://" not in out


def test_projects_absent_when_toggle_off():
    cv = _base_cv()
    cv["projects"] = [{"name": "P", "tech": "T", "link": "github.com/x/p",
                       "bullets": ["b"]}]
    out = _render(cv, Settings(projects=False))
    assert r"\cvsec{Projects}" not in out


def test_projects_absent_when_no_projects_in_cv():
    out = _render(_base_cv(), Settings(projects=True))   # no "projects" key
    assert r"\cvsec{Projects}" not in out
