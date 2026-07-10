"""Confirm gpt-5.1 honors Structured Outputs on Chat Completions. Run manually:
    python tools/probe_structured_outputs.py
Prints OK + parsed JSON, or the API error. Requires a real OPENAI_API_KEY in .env."""
import json
import os
from pathlib import Path

from dotenv import load_dotenv
import openai

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
client = openai.OpenAI(api_key=os.getenv("OPENAI_API_KEY"), timeout=60.0)

schema = {
    "type": "object", "additionalProperties": False,
    "required": ["greeting", "items"],
    "properties": {
        "greeting": {"type": "string"},
        "items": {"type": "array", "items": {"type": "string"}},
    },
}

try:
    resp = client.chat.completions.create(
        model="gpt-5.1",
        messages=[{"role": "user", "content": "Return a greeting and 2 items."}],
        response_format={"type": "json_schema",
                         "json_schema": {"name": "probe", "strict": True, "schema": schema}},
    )
    print("OK:", json.loads(resp.choices[0].message.content))
except Exception as e:
    print("ERROR:", type(e).__name__, str(e))
