# server/tests/test_extract_requirements.py
"""Tests for coverage.extract_requirements.

The function asks gpt-5-nano to read a JD and return a strict JSON object:
{"must_haves":[...], "nice_to_haves":[...], "disqualifiers":[...]}.

No network: the conftest `fake_client` fixture stands in for the OpenAI client.
We program its canned response and then assert the function parses it into the
exact contract shape and forwards the right call kwargs (model, no temperature —
GPT-5 models reject a custom temperature).
"""
import json

import pytest

from server.coverage import extract_requirements
from server.llm import SMALL_MODEL


CANNED = {
    "must_haves": ["Python", "SQL"],
    "nice_to_haves": ["Power BI"],
    "disqualifiers": ["10+ years experience"],
}


def test_extract_requirements_parses_strict_json(fake_client):
    fake_client.set_response(json.dumps(CANNED))
    reqs = extract_requirements("Need Python and SQL. 10+ years required.", fake_client)
    assert reqs == CANNED


def test_extract_requirements_uses_nano_without_temperature(fake_client):
    fake_client.set_response(json.dumps(CANNED))
    extract_requirements("some jd", fake_client)
    call = fake_client.last_call
    assert call["model"] == SMALL_MODEL
    # Now routed to Qwen3-235B via OpenRouter, which (unlike the old gpt-5-nano)
    # accepts a custom temperature — so we send temperature=0 for determinism.
    assert call["temperature"] == 0
    # The JD text must be included in the prompt sent to the model.
    sent = json.dumps(call["messages"])
    assert "some jd" in sent


def test_extract_requirements_always_returns_three_lists(fake_client):
    # Model omits keys -> we still return all three keys as lists.
    fake_client.set_response(json.dumps({"must_haves": ["Go"]}))
    reqs = extract_requirements("Go shop", fake_client)
    assert set(reqs.keys()) == {"must_haves", "nice_to_haves", "disqualifiers"}
    assert reqs["must_haves"] == ["Go"]
    assert reqs["nice_to_haves"] == []
    assert reqs["disqualifiers"] == []


def test_extract_requirements_strips_markdown_fence(fake_client):
    fenced = "```json\n" + json.dumps(CANNED) + "\n```"
    fake_client.set_response(fenced)
    reqs = extract_requirements("jd", fake_client)
    assert reqs == CANNED


def test_extract_requirements_bad_json_returns_empty_lists(fake_client):
    fake_client.set_response("sorry I cannot do that")
    reqs = extract_requirements("jd", fake_client)
    assert reqs == {"must_haves": [], "nice_to_haves": [], "disqualifiers": []}
