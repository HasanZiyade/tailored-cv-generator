from server.cv_schema import build_cv_schema


def _assert_strict(node):
    """Every object must set additionalProperties False and require all its keys."""
    if node.get("type") == "object" or "properties" in node:
        assert node.get("additionalProperties") is False
        assert set(node.get("required", [])) == set(node["properties"].keys())
        for child in node["properties"].values():
            _assert_strict(child)
    if node.get("type") == "array" or "items" in node:
        _assert_strict(node["items"])


def test_schema_is_strict_everywhere():
    _assert_strict(build_cv_schema(projects=True, certifications=True, post_match=True))


def test_optional_sections_are_nullable_when_off():
    s = build_cv_schema(projects=False, certifications=False, post_match=False)
    props = s["properties"]
    assert "null" in props["projects"]["type"]
    assert "null" in props["match_scores"]["type"]
    assert "null" in props["certifications"]["type"]


def test_skills_items_is_array_of_strings():
    s = build_cv_schema(projects=True, certifications=True, post_match=True)
    items = s["properties"]["skills"]["items"]["properties"]["items"]
    assert items["type"] == "array" and items["items"]["type"] == "string"
