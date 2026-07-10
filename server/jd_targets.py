"""Build one cluster's JD-target set: LLM requirements + deterministic terms."""
from __future__ import annotations
from typing import List

from server.coverage import extract_requirements
from server.ontology import find_terms_in_text
from server.packer import _tokens


def _combined_text(jobs: List[dict]) -> str:
    return "\n\n".join(
        f"{j.get('title','')} at {j.get('company','')}\n{j.get('description','')}"
        for j in jobs)


def extract_jd_targets(jobs: List[dict], client) -> dict:
    text = _combined_text(jobs)
    reqs = extract_requirements(text, client)   # gpt-5-nano, no temperature
    return {
        "must_haves": reqs["must_haves"],
        "nice_to_haves": reqs["nice_to_haves"],
        "disqualifiers": reqs["disqualifiers"],
        "ontology_terms": find_terms_in_text(text),
        "raw_tokens": _tokens(text),
    }
