"""Provider routing for the CV app — one place to change which model serves what.

Decision (2026-06-17, after a measured A/B across 7 models): CV JSON generation
stays on gpt-5.1 (OpenAI) because it's the only model that reliably emits the
strict schema AND honors the honesty cap (cheaper models stuffed unsupported
skills or fabricated facts). EVERYTHING else — clustering, JD judging, profile
condense, cover letter, proofread, skills reconcile, page-fill — goes to
Qwen3-235B via OpenRouter at ~90% lower cost.

To revert a tier, change SMALL_MODEL / the clients here; nothing else.
See .claude/skills/using-openrouter/ for the verified OpenRouter usage notes.
"""
import os
from pathlib import Path

import openai
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

# CV generation: unchanged. Called with the OpenAI clients in server.py.
CV_MODEL = "gpt-5.1"

# Everything else: one cheap, schema-capable, NON-THINKING model (so temperature=0
# works and there are no reasoning tokens to bill or strip).
SMALL_MODEL = "qwen/qwen3-235b-a22b-2507"

# extra_body for the small calls: only route to a provider that honors every
# parameter we send (so temperature can't be silently dropped). require_parameters
# also future-proofs any later response_format json_schema use. Qwen3-235B is the
# Instruct (non-thinking) variant, so no reasoning control is needed.
OR_EXTRA = {"provider": {"require_parameters": True}}

_OR = dict(
    base_url="https://openrouter.ai/api/v1",
    # Fallback keeps import from crashing offline (tests use a fake client); a real
    # call with a placeholder key fails loudly, which is the intended signal.
    api_key=os.getenv("OPENROUTER_API_KEY") or "OPENROUTER_API_KEY_NOT_SET",
    default_headers={"HTTP-Referer": "http://localhost:8000", "X-Title": "tailored-cv-generator"},
)
or_client = openai.OpenAI(timeout=60.0, **_OR)
or_async = openai.AsyncOpenAI(timeout=600.0, **_OR)
