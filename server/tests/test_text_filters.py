# server/tests/test_text_filters.py
import pytest

from server.text_filters import (
    BANNED_TOKENS,
    TOKEN_EXCEPTIONS,
    find_banned,
)


def test_banned_tokens_contains_core_boosters():
    # The contract requires these booster words/phrases to be in the list.
    lowered = {t.lower() for t in BANNED_TOKENS}
    for required in [
        "spearheaded", "leveraged", "utilize", "orchestrated", "robust",
        "dynamic", "results-driven", "proven track record", "synergies",
        "seamlessly", "cutting-edge", "proactive", "passionate",
    ]:
        assert required in lowered, f"missing banned token: {required}"


def test_find_banned_flags_simple_verb():
    assert find_banned("I utilize Python daily.") == ["utilize"]


def test_find_banned_is_case_insensitive():
    assert find_banned("Spearheaded the migration.") == ["spearheaded"]


def test_find_banned_word_boundary_robust_pipeline_is_flagged():
    # "robust" as a standalone word IS a banned booster.
    assert find_banned("Built a robust pipeline for ingestion.") == ["robust"]


def test_find_banned_exception_robustness_testing_not_flagged():
    # "robustness" is a legitimate domain term and must NOT be flagged,
    # even though it shares the "robust" prefix. Word-boundary + exceptions.
    assert "robustness" in TOKEN_EXCEPTIONS
    assert find_banned("Performed robustness testing on the model.") == []


def test_find_banned_multiword_phrase():
    found = find_banned("A results-driven engineer with a proven track record.")
    assert "results-driven" in found
    assert "proven track record" in found


def test_find_banned_substring_inside_word_not_flagged():
    # "dynamic" must not match inside "aerodynamics".
    assert find_banned("Studied aerodynamics in school.") == []


def test_find_banned_returns_each_unique_token_once_in_order():
    text = "Leveraged synergies; then leveraged more synergies."
    found = find_banned(text)
    assert found == ["leveraged", "synergies"]


def test_find_banned_clean_text_returns_empty():
    assert find_banned("Wrote SQL queries and built ETL jobs.") == []


def test_find_banned_handles_empty_and_none_safely():
    assert find_banned("") == []
    assert find_banned(None) == []


# Append to server/tests/test_text_filters.py

from server.text_filters import proofread
from server.llm import SMALL_MODEL


def test_proofread_calls_gpt_4_1_mini_temp_0(fake_client):
    # fake_client (from conftest.py) records the last call and returns a
    # canned completion. We assert model + temperature wiring, not content.
    fake_client.set_response("Corrected text.")

    out = proofread("teh quick borwn fox", fake_client)

    assert out == "Corrected text."
    call = fake_client.last_call
    assert call["model"] == SMALL_MODEL
    assert call["temperature"] == 0


def test_proofread_prompt_instructs_grammar_only_and_keyword_preservation(fake_client):
    fake_client.set_response("anything")

    proofread("Built ETL pipelines in Python and Airflow.", fake_client)

    # The combined message text sent to the model must constrain the edit.
    prompt = " ".join(
        m["content"] for m in fake_client.last_call["messages"]
    ).lower()
    assert "spelling" in prompt
    assert "grammar" in prompt
    # Must not invent / rephrase: meaning + keywords preserved.
    assert "meaning" in prompt
    assert "keyword" in prompt
    # The original text must be embedded so the model knows what to fix.
    assert "built etl pipelines in python and airflow." in prompt


def test_proofread_returns_stripped_model_output(fake_client):
    fake_client.set_response("   Clean sentence.   \n")

    out = proofread("clena sentence", fake_client)

    assert out == "Clean sentence."


def test_proofread_empty_text_short_circuits_without_calling_model(fake_client):
    fake_client.calls.clear()

    assert proofread("", fake_client) == ""
    assert proofread(None, fake_client) == ""
    # No network/model call should be made for empty input.
    assert fake_client.calls == []


def test_proofread_falls_back_to_input_on_empty_completion(fake_client):
    # If the model returns nothing usable, keep the original text rather than
    # silently destroying CV content.
    fake_client.set_response("")

    original = "Designed schema for the data warehouse."
    assert proofread(original, fake_client) == original
