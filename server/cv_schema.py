"""Strict JSON Schema for the tailored CV, for OpenAI Structured Outputs.
Strict mode: additionalProperties=False, ALL keys required; optionality is
expressed as a nullable type, never an omitted key. The prompt instructs the
model to emit null/[] for toggled-off sections."""


def _obj(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False,
            "required": list(props.keys()), "properties": props}


def _nullable_array(items: dict) -> dict:
    return {"type": ["array", "null"], "items": items}


def build_cv_schema(projects: bool, certifications: bool, post_match: bool) -> dict:
    str_t = {"type": "string"}
    contact = _obj({k: str_t for k in
                    ("name", "location", "email", "phone", "linkedin", "github")})
    education = {"type": "array", "items": _obj(
        {"degree": str_t, "school": str_t, "location": str_t, "dates": str_t})}
    experience = {"type": "array", "items": _obj({
        "title": str_t, "company": str_t, "location": str_t, "dates": str_t,
        "bullets": {"type": "array", "items": str_t}})}
    skills = {"type": "array", "items": _obj({
        "category": str_t, "items": {"type": "array", "items": str_t}})}
    projects_node = _nullable_array(_obj({
        "name": str_t, "tech": str_t, "link": str_t,
        "bullets": {"type": "array", "items": str_t}}))
    match_scores_node = _nullable_array(_obj({
        "title": str_t, "company": str_t, "score": {"type": "integer"},
        "matched": {"type": "array", "items": str_t},
        "missing": {"type": "array", "items": str_t}}))
    certs_node = {"type": ["array", "null"], "items": str_t}
    honors_node = {"type": ["array", "null"], "items": str_t}

    return _obj({
        "contact": contact,
        "summary": str_t,
        "education": education,
        "certifications": certs_node,
        "honors": honors_node,
        "experience": experience,
        "skills": skills,
        "projects": projects_node,
        "match_scores": match_scores_node,
        "justification": str_t,
    })
