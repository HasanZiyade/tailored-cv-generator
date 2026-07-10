from tools.batch_audit.build_bundles import surfaced_skills


def test_surfaced_skills_flattens_all_skill_items():
    cv = {"skills": [
        {"category": "Languages", "items": ["Python", "SQL"]},
        {"category": "Web", "items": ["TypeScript", "Next.js"]},
    ]}
    assert surfaced_skills(cv) == ["Python", "SQL", "TypeScript", "Next.js"]


def test_surfaced_skills_handles_comma_string_items():
    cv = {"skills": [{"category": "Web", "items": "TypeScript, Next.js"}]}
    assert surfaced_skills(cv) == ["TypeScript", "Next.js"]


def test_surfaced_skills_empty_when_no_skills():
    assert surfaced_skills({}) == []
    assert surfaced_skills({"skills": None}) == []
