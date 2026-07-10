"""Shared pytest fixtures. `fake_client` stands in for the OpenAI client so tests
never hit the network. It mimics `client.chat.completions.create(...)`, records
every call in `.calls` (last in `.last_call`), and returns a canned response.

The response object is usable BOTH ways:
  * sync client:  resp = client.chat.completions.create(...); resp.choices[0]...
  * async client: resp = await async_client.chat.completions.create(...)
(`await resp` returns the same object without suspending.)

Response content modes:
  * set_response(text)  — every create() returns the same canned content (default).
  * queue_json(obj) / queue_text(s) — FIFO queue; each create() pops the next
    queued response. Once queue mode is used, a create() with an exhausted queue
    raises (so a test can prove an endpoint made no EXTRA model calls).

Helpers: .call_count (number of create calls), .last_prompt() (concatenated
message contents of the most recent call).
"""
import json
import os

# Importing server.server constructs OpenAI clients at import time; give it a
# dummy key so offline tests can import it. A real .env key (if present) wins.
os.environ.setdefault("OPENAI_API_KEY", "sk-test")
os.environ.setdefault("OPENROUTER_API_KEY", "sk-or-test")  # small-model calls route here

import pytest


class _AwaitableResp:
    """Fake OpenAI response usable by the sync client (read .choices directly)
    and the async client (await the create(...) result). `await resp` returns
    the same object without suspending."""

    def __init__(self, content, finish_reason="stop"):
        message = type("Msg", (), {"content": content})()
        self.choices = [type("Choice", (), {"message": message,
                                             "finish_reason": finish_reason})()]

    def __await__(self):
        yield from ()
        return self


class _FakeClient:
    def __init__(self):
        self._response = ""
        self._queue = []
        self._queue_mode = False
        self.calls = []
        self.chat = self          # client.chat.completions.create(...) -> self.create(...)
        self.completions = self

    def set_response(self, content):
        self._response = content

    def queue_json(self, obj):
        """Queue one JSON response (FIFO). Switches the client into queue mode."""
        self._queue_mode = True
        self._queue.append((json.dumps(obj), "stop"))

    def queue_text(self, text):
        """Queue one raw-text response (FIFO). Switches the client into queue mode."""
        self._queue_mode = True
        self._queue.append((text, "stop"))

    def queue_truncated(self, text=""):
        """Queue a response that stopped at the token cap (finish_reason='length'),
        i.e. truncated/invalid output — for exercising the truncation guards."""
        self._queue_mode = True
        self._queue.append((text, "length"))

    @property
    def last_call(self):
        return self.calls[-1] if self.calls else None

    @property
    def call_count(self):
        return len(self.calls)

    def last_prompt(self):
        """Concatenated text of the messages in the most recent create() call."""
        call = self.last_call
        if not call:
            return ""
        return " ".join(str(m.get("content", "")) for m in call.get("messages", []))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self._queue_mode:
            if not self._queue:
                raise AssertionError(
                    "FakeClient: create() called with an exhausted response queue "
                    "(unexpected extra model call)"
                )
            content, finish_reason = self._queue.pop(0)
        else:
            content, finish_reason = self._response, "stop"
        return _AwaitableResp(content, finish_reason)


@pytest.fixture
def fake_client():
    return _FakeClient()
