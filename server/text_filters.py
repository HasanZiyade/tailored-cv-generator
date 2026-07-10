# server/text_filters.py
"""Resume booster-word detection and LLM proofreading.

`find_banned` is a *prompt-assist + post-check* helper: the generator is told
to avoid these tokens, and after generation we surface any that slipped through.
It deliberately does NOT trigger an unbounded regenerate loop — the caller
decides what to do with the returned list (e.g. one targeted rewrite pass).
"""
import re
from typing import List

from server.llm import SMALL_MODEL, OR_EXTRA

# Booster words / inflated verbs / cliché phrases banned from CV + cover-letter
# copy. Stored lowercase; matching is case-insensitive. Multi-word entries are
# matched as whole phrases.
BANNED_TOKENS: List[str] = [
    # inflated action verbs
    "spearheaded",
    "leveraged",
    "leverage",
    "utilize",
    "utilized",
    "utilizing",
    "orchestrated",
    "orchestrate",
    "spearhead",
    "championed",
    "pioneered",
    "drove",
    "empowered",
    "facilitated",
    "architected",
    # inflated adjectives
    "robust",
    "dynamic",
    "seamless",
    "cutting-edge",
    "world-class",
    "best-in-class",
    "state-of-the-art",
    "innovative",
    "synergistic",
    "scalable",  # flagged as filler unless backed by evidence in domain prose
    # adverbs
    "seamlessly",
    "synergistically",
    # personality clichés
    "proactive",
    "passionate",
    "self-starter",
    "go-getter",
    "team player",
    "detail-oriented",
    "hardworking",
    "motivated",
    # noun clichés / phrases
    "synergy",
    "synergies",
    "results-driven",
    "results-oriented",
    "proven track record",
    "track record of success",
    "go-to person",
    "value add",
    "value-add",
    "think outside the box",
    "thought leader",
    "game-changer",
    "game changer",
]

# Legitimate domain uses that share a surface form with a banned token but must
# NOT be flagged. Matched as whole words, case-insensitive. Because matching is
# word-boundary based, "robustness" never matches the banned word "robust";
# this list is the authoritative allow-list for borderline / longer forms.
TOKEN_EXCEPTIONS: List[str] = [
    "robustness",          # statistical / ML robustness testing
    "scalability",         # legitimate non-functional requirement noun
    "dynamics",            # e.g. system dynamics, fluid dynamics
    "dynamically",         # legitimate technical usage (e.g. dynamically typed)
    "synergy testing",     # contrived but reserved as a domain phrase slot
]


def _build_pattern(tokens: List[str]) -> "re.Pattern[str]":
    """Compile a single case-insensitive, word-boundary alternation.

    Longer phrases are placed first so the alternation prefers the longest
    match (e.g. "proven track record" before any single word inside it).
    Spaces in a token are made flexible to tolerate runs of whitespace.
    """
    ordered = sorted(tokens, key=len, reverse=True)
    parts = []
    for tok in ordered:
        # Escape regex metacharacters, then allow flexible internal whitespace.
        escaped = re.escape(tok).replace(r"\ ", r"\s+")
        parts.append(escaped)
    return re.compile(r"\b(?:" + "|".join(parts) + r")\b", re.IGNORECASE)


_BANNED_RE = _build_pattern(BANNED_TOKENS)
_EXCEPTION_LOWER = {e.lower() for e in TOKEN_EXCEPTIONS}


def find_banned(text: str) -> List[str]:
    """Return banned tokens present in `text`, case-insensitive, word-boundary.

    - Matches are normalized to their lowercase canonical form.
    - Each distinct banned token is returned at most once, in order of first
      appearance.
    - Tokens whose matched span is itself an explicit exception are skipped.
      (Word boundaries already prevent matching banned tokens as substrings of
      longer words, e.g. "robust" inside "robustness" or "dynamic" inside
      "aerodynamics".)
    """
    if not text:
        return []

    seen = set()
    found: List[str] = []
    for m in _BANNED_RE.finditer(text):
        matched = m.group(0).lower()
        # Collapse internal whitespace runs so "proven  track record" -> phrase.
        matched = re.sub(r"\s+", " ", matched)
        if matched in _EXCEPTION_LOWER:
            continue
        if matched in seen:
            continue
        seen.add(matched)
        found.append(matched)
    return found


# Append to server/text_filters.py

_PROOFREAD_SYSTEM = (
    "You are a strict copy editor for a resume and cover letter. "
    "Fix ONLY real spelling and grammar mistakes. "
    "Do NOT rephrase, reword, restructure, shorten, or 'improve' anything. "
    "Preserve the exact meaning. Preserve ALL keywords, technical terms, "
    "tool names, acronyms, numbers, dates, and proper nouns verbatim — never "
    "translate, expand, or substitute them. "
    "Do not add or remove sentences. If the text is already correct, return it "
    "unchanged. Return ONLY the corrected text, with no commentary, no quotes, "
    "and no markdown fences."
)


def proofread(text: str, client) -> str:
    """Run a conservative LLM proofreading pass over `text`.

    Uses gpt-4.1-mini at temperature 0 and is instructed to fix only genuine
    spelling/grammar errors while preserving meaning and keywords. Returns the
    corrected (and stripped) text. Falls back to the original input when the
    model returns nothing usable, so CV content is never silently dropped.

    `client` is a synchronous OpenAI-style client (the module-level `client`
    in server.py); in tests it is monkeypatched to a fake — no network.
    """
    if not text:
        return ""

    resp = client.chat.completions.create(
        model=SMALL_MODEL,
        temperature=0,
        extra_body=OR_EXTRA,
        messages=[
            {"role": "system", "content": _PROOFREAD_SYSTEM},
            {
                "role": "user",
                "content": (
                    "Proofread the following text. Fix only spelling and "
                    "grammar; preserve meaning and every keyword exactly.\n\n"
                    f"{text}"
                ),
            },
        ],
    )

    corrected = (resp.choices[0].message.content or "").strip()
    return corrected or text
