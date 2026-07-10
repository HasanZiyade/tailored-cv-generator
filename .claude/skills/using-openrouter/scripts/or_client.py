"""OpenRouter helper for the CV app — verified patterns (2026-06-17).

Why this exists: OpenRouter's default routing can SILENTLY drop your json_schema
(routing to a provider that ignores response_format), gpt-5.1 rejects temperature,
and Qwen/DeepSeek are reasoning-capable models whose thinking tokens hurt JSON.
`chat_json` bakes in the safe combo so callers never re-derive it.

See ../references/openrouter-reference.md for the full rationale + sources.
Slugs/providers verified live 2026-06-17 — re-verify with strict_providers() before
relying on a specific provider list long-term.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx
from openai import OpenAI

OPENROUTER_BASE = "https://openrouter.ai/api/v1"

# Verified OpenRouter slugs (2026-06-17).
MODELS = {
    "gpt-5.1":         "openai/gpt-5.1",            # native strict SO; REJECTS temperature
    "qwen3-235b":      "qwen/qwen3-235b-a22b-2507", # Instruct (non-thinking); accepts temp+seed
    "qwen3.7-max":     "qwen/qwen3.7-max",          # ONLY provider = alibaba; reasoning-capable
    "deepseek-v4-pro": "deepseek/deepseek-v4-pro",  # native endpoint NOT strict — pinning mandatory
}

# Provider tags whose endpoints enforce strict json_schema (verified 2026-06-17).
# require_parameters already restricts routing to these; pass as `only` for extra safety.
STRICT_PROVIDERS = {
    "qwen/qwen3-235b-a22b-2507": ["deepinfra", "novita", "parasail", "wandb", "friendli", "atlas-cloud"],
    "deepseek/deepseek-v4-pro":  ["fireworks", "deepinfra", "together", "baidu", "parasail"],
    "qwen/qwen3.7-max":          ["alibaba"],
    "openai/gpt-5.1":            ["openai", "azure"],
}


def _load_env() -> None:
    """Load the repo-root .env (same file server.py uses)."""
    try:
        from dotenv import load_dotenv
        # this file: <repo>/.claude/skills/using-openrouter/scripts/or_client.py
        load_dotenv(Path(__file__).resolve().parents[4] / ".env")
    except Exception:
        pass


def or_client(timeout: float = 120.0, max_retries: int = 3) -> OpenAI:
    """Official openai SDK pointed at OpenRouter; key from OPENROUTER_API_KEY."""
    _load_env()
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY not set (.env at repo root)")
    return OpenAI(
        base_url=OPENROUTER_BASE,
        api_key=key,
        timeout=timeout,
        max_retries=max_retries,  # SDK honors Retry-After on 429/503
        default_headers={"HTTP-Referer": "http://localhost:8000", "X-Title": "tailored-cv-generator"},
    )


def _strip_fences(s: str) -> str:
    s = (s or "").strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[-1] if "\n" in s else s
        s = s.rsplit("```", 1)[0]
    return s.strip()


def chat_json(
    client: OpenAI,
    model: str,
    messages: list[dict],
    schema: dict,
    *,
    schema_name: str = "result",
    temperature: float | None = None,
    seed: int | None = None,
    max_tokens: int | None = None,
    pin_providers: list[str] | None = None,
    allow_fallbacks: bool = True,
    reasoning_off: bool = True,
    healing: bool = True,
) -> tuple[dict, dict]:
    """One strict json-schema call via OpenRouter. Returns (parsed_dict, meta).

    Always sets provider.require_parameters=True (THE guard against a non-strict
    provider silently dropping the schema). Disables reasoning for clean/cheap JSON.
    Enables Response Healing (non-streaming syntax repair). Omits temperature for
    gpt-5.* (rejected). Fails closed: raises if the content isn't valid JSON.
    """
    provider: dict[str, Any] = {"require_parameters": True}
    if pin_providers:
        provider["only"] = pin_providers
        provider["allow_fallbacks"] = allow_fallbacks
    extra: dict[str, Any] = {"provider": provider}
    if reasoning_off:
        extra["reasoning"] = {"enabled": False, "exclude": True}
    if healing:
        extra["plugins"] = [{"id": "response-healing"}]

    kwargs: dict[str, Any] = dict(
        model=model,
        messages=messages,
        stream=False,
        response_format={
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": schema},
        },
        extra_body=extra,
    )
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens  # headroom matters when a model still reasons
    # gpt-5.x rejects a custom temperature; every other target accepts temp=0 + seed.
    if temperature is not None and not model.startswith("openai/gpt-5"):
        kwargs["temperature"] = temperature
        if seed is not None:
            kwargs["seed"] = seed

    try:
        resp = client.chat.completions.create(**kwargs)
    except Exception as e:  # noqa: BLE001
        msg = str(e).lower()
        # Some endpoints (e.g. Gemini 2.5 Pro) REQUIRE reasoning and reject enabled:false.
        # Keep thinking ON but hidden (exclude) so it can't pollute the JSON content.
        if reasoning_off and "reasoning" in msg and ("mandator" in msg or "cannot be disabled" in msg):
            extra["reasoning"] = {"exclude": True}
            kwargs["extra_body"] = extra
            resp = client.chat.completions.create(**kwargs)
        else:
            raise
    data = resp.model_dump()
    content = _strip_fences(resp.choices[0].message.content or "")
    parsed = json.loads(content)  # raises on invalid output — do not ship junk

    usage = data.get("usage") or {}
    meta = {
        "served_by": data.get("model"),
        "provider": data.get("provider"),
        "cost_usd": usage.get("cost"),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
        "id": data.get("id"),
    }
    return parsed, meta


def strict_providers(slug: str, api_key: str | None = None) -> list[str]:
    """Provider tags whose endpoints currently enforce strict json_schema for `slug`.
    Use the returned tags in chat_json(pin_providers=...)."""
    _load_env()
    key = api_key or os.getenv("OPENROUTER_API_KEY")
    r = httpx.get(
        f"{OPENROUTER_BASE}/models/{slug}/endpoints",
        headers={"Authorization": f"Bearer {key}"},
        timeout=30,
    )
    r.raise_for_status()
    eps = r.json()["data"]["endpoints"]
    return sorted({
        (e.get("tag") or e.get("provider_name"))
        for e in eps
        if "structured_outputs" in (e.get("supported_parameters") or [])
    })


def check_key(api_key: str | None = None) -> dict:
    """GET /api/v1/key — balance/limits. limit/limit_remaining are None for paid keys."""
    _load_env()
    key = api_key or os.getenv("OPENROUTER_API_KEY")
    r = httpx.get(f"{OPENROUTER_BASE}/key", headers={"Authorization": f"Bearer {key}"}, timeout=20)
    r.raise_for_status()
    return r.json()["data"]


if __name__ == "__main__":
    # Smoke check: prints credit status + live strict-provider lists for our models.
    print("key:", check_key())
    for s in MODELS.values():
        try:
            print(s, "->", strict_providers(s))
        except Exception as e:  # noqa: BLE001
            print(s, "-> ERROR", e)
