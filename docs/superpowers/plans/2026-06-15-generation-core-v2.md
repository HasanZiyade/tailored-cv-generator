# Generation Core v2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give `/generate` a relevance + recall layer (prune off-domain skills, surface JD-named + bridgeable skills) plus a reliable Structured-Outputs call and a real-JD evaluation harness — so CVs include only the most relevant content, maximize truthful ATS coverage, and never regress.

**Architecture:** Generate-then-reconcile. `/generate` first extracts each cluster's JD targets, generates the CV via gpt-5.1 with Structured Outputs (strict JSON schema), then runs a hybrid (deterministic ontology + guarded LLM) reconciliation over the **skills** section only, then proofreads and page-fits as today. A network-free evaluation harness scores any run against a `batch13` baseline.

**Tech Stack:** Python 3 / FastAPI, OpenAI Chat Completions (gpt-5.1 / gpt-5-nano / gpt-4.1-mini), pytest with the `fake_client` fixture (`server/tests/conftest.py`), existing `server/ontology.py` + `server/coverage.py` + `server/packer.py`.

**Spec:** `docs/superpowers/specs/2026-06-14-generation-core-v2-design.md`. **Guiding principle:** aggressive-but-bridgeable interpolation, no domain leaps (memory `cv-interpolation-philosophy`).

**Conventions:** Tests live in `server/tests/test_*.py` and use the `fake_client` fixture. GPT-5 models reject a custom `temperature` — never send one to gpt-5.1 / gpt-5-nano. Restart the server after editing `MasterCV.md` / `Guidelines.md`. Run the full suite with `python -m pytest server/tests -q`.

---

## File structure

| File | Responsibility | Action |
|---|---|---|
| `server/ontology.py` | Canonical terms, families, aliases | **Modify** — add 5 families + terms |
| `server/eval_metrics.py` | Pure relevance/recall/over-claim metrics over a `cv_data` dict | **Create** |
| `tools/eval_generation.py` | Run metrics over `audit_work/bundles/*.json`, write baseline/after JSON | **Create** |
| `server/cv_schema.py` | Strict JSON schema for Structured Outputs (settings-aware) | **Create** |
| `server/jd_targets.py` | `extract_jd_targets(jobs, client)` → must/nice/disq + ontology terms + raw tokens | **Create** |
| `server/reconcile.py` | Prune + recall over skills (deterministic + guarded LLM) | **Create** |
| `server/server.py` | Wire extraction + Structured Outputs + reconciliation into `/generate`; rebuild the prompt | **Modify** |
| `server/tests/test_*.py` | Unit tests per module | **Create** |

Each module has one responsibility and is independently unit-testable; `reconcile.py` and `eval_metrics.py` are pure except for one optional LLM call in `reconcile`.

---

## Task 0: Pre-flight — confirm gpt-5.1 Structured Outputs support (real API)

**Files:**
- Create: `tools/probe_structured_outputs.py`

This is a validation gate, not TDD. We know gpt-5.1 rejects `temperature`; we must not assume it accepts `response_format=json_schema`.

- [ ] **Step 1: Write the probe**

```python
# tools/probe_structured_outputs.py
"""Confirm gpt-5.1 honors Structured Outputs on Chat Completions. Run manually:
    python tools/probe_structured_outputs.py
Prints OK + parsed JSON, or the API error. Requires a real OPENAI_API_KEY in .env."""
import json, os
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
resp = client.chat.completions.create(
    model="gpt-5.1",
    messages=[{"role": "user", "content": "Return a greeting and 2 items."}],
    response_format={"type": "json_schema",
                     "json_schema": {"name": "probe", "strict": True, "schema": schema}},
)
print("OK:", json.loads(resp.choices[0].message.content))
```

- [ ] **Step 2: Run it and record the outcome**

Run: `python tools/probe_structured_outputs.py`
Expected (success): `OK: {'greeting': ..., 'items': [...]}`.
If it errors with an unsupported-parameter message, record that in the plan and use the **fallback** noted in Task 6 Step 6 (JSON mode + one strict re-ask) — but keep the schema as the contract everywhere else. Do NOT proceed to Task 6's Structured-Outputs wiring until this is known.

- [ ] **Step 3: Commit**

```bash
git add tools/probe_structured_outputs.py
git commit -m "chore: probe script for gpt-5.1 Structured Outputs support"
```

---

## Task 1: Expand the ontology with the leak-driving families

**Files:**
- Modify: `server/ontology.py:36-102` (the `SKILL_ONTOLOGY` dict)
- Test: `server/tests/test_ontology_expansion.py`

Adds the families the audit found leaking/under-recalled so the deterministic layer covers them: `industrial_automation`, `web_stack`, `erp`, `power_platform`, `ai_assistant`. Example terms (RSLogix, Stripe→already present, Claude Code/Cowork) become first-class.

- [ ] **Step 1: Write the failing test**

```python
# server/tests/test_ontology_expansion.py
"""New families added in Generation Core v2 so the deterministic relevance layer
can prune/recall industrial-automation, web-stack, ERP, Power Platform and
AI-assistant tools that the original ~45-term ontology was blind to."""
from server.ontology import normalize_term, same_family, is_transferable, find_terms_in_text


def test_new_terms_normalize():
    for alias, canon in [
        ("RSLogix", "rslogix"), ("Studio 5000", "studio 5000"), ("Ladder Logic", "ladder logic"),
        ("Allen-Bradley", "allen-bradley"), ("Claude Code", "claude code"),
        ("Claude Cowork", "claude cowork"), ("Power Automate", "power automate"),
        ("SharePoint", "sharepoint"), ("SAP", "sap"), ("Next.js", "next.js"),
        ("Supabase", "supabase"),
    ]:
        assert normalize_term(alias) == canon, alias


def test_industrial_automation_is_one_family():
    assert same_family("studio 5000", "rslogix")          # same industrial_automation family
    assert same_family("plc", "ladder logic")
    assert not same_family("studio 5000", "python")       # not cross-family


def test_transferable_within_new_families():
    # Owns Studio 5000 -> can claim RSLogix (interview-prep bridge, same family).
    assert is_transferable({"studio 5000"}, "rslogix")
    # Owns Claude -> can claim Claude Code / Cowork.
    assert is_transferable({"claude code"}, "claude cowork")
    # No basis -> not transferable.
    assert not is_transferable({"python"}, "sap")


def test_find_terms_detects_new_aliases_in_prose():
    found = find_terms_in_text("Programmed an Allen-Bradley PLC in Studio 5000 using Ladder Logic.")
    assert {"allen-bradley", "plc", "studio 5000", "ladder logic"} <= found
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python -m pytest server/tests/test_ontology_expansion.py -q`
Expected: FAIL (terms normalize to `None`; families missing).

- [ ] **Step 3: Add the terms to `SKILL_ONTOLOGY`**

Insert these entries into the `SKILL_ONTOLOGY` dict in `server/ontology.py` (anywhere before the closing `}` at line ~102). Add a `claude` base term so the Claude→Claude Code bridge has a parent and add `git` already exists.

```python
    # ---- industrial automation / PLC ---------------------------------------
    "plc":           {"aliases": ["PLC", "PLCs", "programmable logic controller"], "family": "industrial_automation", "parent": None},
    "studio 5000":   {"aliases": ["Studio 5000", "Logix Designer"], "family": "industrial_automation", "parent": None},
    "rslogix":       {"aliases": ["RSLogix", "RSLogix 5000"], "family": "industrial_automation", "parent": None},
    "ladder logic":  {"aliases": ["Ladder Logic", "Ladder Diagram"], "family": "industrial_automation", "parent": None},
    "structured text": {"aliases": ["Structured Text"], "family": "industrial_automation", "parent": None},
    "function block": {"aliases": ["Function Block", "Function Block Diagram", "FBD"], "family": "industrial_automation", "parent": None},
    "allen-bradley": {"aliases": ["Allen-Bradley", "Allen Bradley", "Rockwell"], "family": "industrial_automation", "parent": None},
    "modbus":        {"aliases": ["Modbus"], "family": "industrial_automation", "parent": None},
    "ethernet/ip":   {"aliases": ["EtherNet/IP", "EtherNetIP"], "family": "industrial_automation", "parent": None},
    "profinet":      {"aliases": ["Profinet", "PROFINET"], "family": "industrial_automation", "parent": None},

    # ---- web / SaaS app stack ----------------------------------------------
    "next.js":       {"aliases": ["Next.js", "NextJS", "Next js"], "family": "web_stack", "parent": None},
    "supabase":      {"aliases": ["Supabase"], "family": "web_stack", "parent": None},
    "drizzle":       {"aliases": ["Drizzle", "Drizzle ORM"], "family": "web_stack", "parent": None},
    "sentry":        {"aliases": ["Sentry"], "family": "web_stack", "parent": None},
    "resend":        {"aliases": ["Resend"], "family": "web_stack", "parent": None},
    "vitest":        {"aliases": ["Vitest"], "family": "web_stack", "parent": None},
    "playwright":    {"aliases": ["Playwright"], "family": "web_stack", "parent": None},
    "selenium":      {"aliases": ["Selenium"], "family": "web_stack", "parent": None},

    # ---- ERP / business platforms (siblings for the Salesforce->SAP bridge) -
    "sap":           {"aliases": ["SAP"], "family": "erp", "parent": None},
    "oracle erp":    {"aliases": ["Oracle ERP", "Oracle Fusion"], "family": "erp", "parent": None},
    "workday":       {"aliases": ["Workday"], "family": "erp", "parent": None},

    # ---- Microsoft Power Platform ------------------------------------------
    "power automate": {"aliases": ["Power Automate", "Microsoft Power Automate", "Flow"], "family": "power_platform", "parent": None},
    "power apps":    {"aliases": ["Power Apps", "PowerApps"], "family": "power_platform", "parent": None},
    "power platform": {"aliases": ["Power Platform", "Microsoft Power Platform"], "family": "power_platform", "parent": None},
    "sharepoint":    {"aliases": ["SharePoint", "Microsoft SharePoint"], "family": "power_platform", "parent": None},
    "copilot":       {"aliases": ["Microsoft Copilot", "Copilot Studio"], "family": "power_platform", "parent": None},

    # ---- AI coding / agent assistants --------------------------------------
    "claude":        {"aliases": ["Claude", "Anthropic Claude"], "family": "ai_assistant", "parent": None},
    "claude code":   {"aliases": ["Claude Code"], "family": "ai_assistant", "parent": "claude"},
    "claude cowork": {"aliases": ["Claude Cowork"], "family": "ai_assistant", "parent": "claude"},
    "cursor":        {"aliases": ["Cursor"], "family": "ai_assistant", "parent": None},
    "github copilot": {"aliases": ["GitHub Copilot", "Copilot"], "family": "ai_assistant", "parent": None},
    "chatgpt":       {"aliases": ["ChatGPT", "GPT-4", "OpenAI API"], "family": "ai_assistant", "parent": None},
```

Note: `"copilot"` (Microsoft) and `"github copilot"` both alias "Copilot" — `_ALIAS_TO_CANON.setdefault` keeps the FIRST registered. Register `github copilot` with the bare "Copilot" alias and give Microsoft Copilot only explicit aliases ("Microsoft Copilot", "Copilot Studio") to avoid collision, as written above.

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest server/tests/test_ontology_expansion.py server/tests/test_ontology_terms.py server/tests/test_ontology_family.py -q`
Expected: PASS (new + existing ontology tests).

- [ ] **Step 5: Commit**

```bash
git add server/ontology.py server/tests/test_ontology_expansion.py
git commit -m "feat(ontology): add industrial-automation, web-stack, ERP, Power Platform, AI-assistant families"
```

---

## Task 2: Evaluation metrics + harness + batch13 baseline

**Files:**
- Create: `server/eval_metrics.py`
- Create: `tools/eval_generation.py`
- Test: `server/tests/test_eval_metrics.py`

Pure metrics first (unit-tested), then the harness that runs them over the existing per-group bundles to write the baseline.

- [ ] **Step 1: Write the failing test for the metrics**

```python
# server/tests/test_eval_metrics.py
"""Pure, network-free relevance/recall metrics over a cv_data dict + JD targets."""
from server.eval_metrics import skill_items, score_cv

JD_TARGETS = {
    "must_haves": ["Python", "Power Automate"],
    "nice_to_haves": ["SQL"],
    "disqualifiers": [],
    "ontology_terms": {"python", "power automate", "sql"},
    "raw_tokens": {"python", "power", "automate", "sql", "workflow"},
}
CANDIDATE_SKILLS = {"python", "sql", "power automate", "opc", "plc", "studio 5000"}


def test_skill_items_flattens_list_and_string():
    cv = {"skills": [{"category": "Prog", "items": ["Python", "SQL"]},
                     {"category": "Auto", "items": "OPC, PLC"}]}
    assert skill_items(cv) == ["Python", "SQL", "OPC", "PLC"]


def test_irrelevant_count_flags_foreign_family_with_no_jd_overlap():
    cv = {"skills": [{"category": "X", "items": ["Python", "OPC", "PLC", "Studio 5000"]}]}
    m = score_cv(cv, JD_TARGETS, CANDIDATE_SKILLS)
    # OPC (protocol) + PLC + Studio 5000 (industrial_automation) are gated families
    # with zero JD overlap -> irrelevant. Python is JD-named -> relevant.
    assert m["irrelevant_count"] == 3


def test_missing_must_haves_counts_owned_but_absent():
    cv = {"skills": [{"category": "X", "items": ["Python"]}]}   # Power Automate owned but absent
    m = score_cv(cv, JD_TARGETS, CANDIDATE_SKILLS)
    assert m["missing_must_haves"] == 1     # Power Automate
    assert m["must_have_coverage"] == 0.5   # 1 of 2 must-haves present


def test_overclaim_count_zero_when_all_supported_or_jd_named():
    cv = {"skills": [{"category": "X", "items": ["Python", "SQL"]}]}
    m = score_cv(cv, JD_TARGETS, CANDIDATE_SKILLS)
    assert m["overclaim_count"] == 0
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest server/tests/test_eval_metrics.py -q`
Expected: FAIL (`No module named server.eval_metrics`).

- [ ] **Step 3: Implement `server/eval_metrics.py`**

```python
# server/eval_metrics.py
"""Network-free metrics scoring a tailored cv_data against a JD-target set.
Mirrors reconcile.py's relevance rules so eval and behavior stay in sync."""
from __future__ import annotations
from typing import Set

from server.ontology import normalize_term, same_family
from server.coverage import _covered

# Families that should appear ONLY when the JD references them (the audit's leaks).
GATED_FAMILIES = {"industrial_automation", "web_stack", "big_data", "data_platform",
                  "protocol", "cad", "erp"}
# Terms that survive even with no JD support (universal baseline skills).
CORE_IDENTITY = {"python", "sql", "git", "excel", "microsoft excel"}


def skill_items(cv_data: dict) -> list[str]:
    """Flatten cv_data.skills to a list of individual skill strings."""
    out: list[str] = []
    for cat in cv_data.get("skills", []) or []:
        items = cat.get("items", [])
        if isinstance(items, str):
            items = [p.strip() for p in items.split(",")]
        out.extend(i for i in items if i and str(i).strip())
    return [str(i).strip() for i in out]


def _jd_has_family(family: str, jd_terms: Set[str]) -> bool:
    return any((c := normalize_term(t)) is not None and
               SKILL_FAMILY_OF(c) == family for t in jd_terms)


def SKILL_FAMILY_OF(canon: str):
    from server.ontology import SKILL_ONTOLOGY
    e = SKILL_ONTOLOGY.get(canon)
    return e["family"] if e else None


def _is_relevant(item: str, jd: dict) -> bool:
    """A CV skill is relevant if it is JD-named, same-family with a JD term, or a
    raw JD token. Core-identity skills are always relevant."""
    canon = normalize_term(item)
    label = item.strip().lower()
    if (canon or label) in CORE_IDENTITY:
        return True
    if canon and canon in jd["ontology_terms"]:
        return True
    if canon and any(same_family(canon, t) for t in jd["ontology_terms"]):
        return True
    return label in jd["raw_tokens"]


def _is_gated_foreign(item: str, jd: dict) -> bool:
    canon = normalize_term(item)
    fam = SKILL_FAMILY_OF(canon) if canon else None
    return fam in GATED_FAMILIES and not _is_relevant(item, jd)


def score_cv(cv_data: dict, jd: dict, candidate_skills: Set[str]) -> dict:
    items = skill_items(cv_data)
    cv_terms = {normalize_term(i) or i.strip().lower() for i in items}

    irrelevant = [i for i in items if _is_gated_foreign(i, jd)]

    musts = jd.get("must_haves", [])
    must_present = [m for m in musts
                    if _covered(m, cv_terms, candidate_skills) and
                    (normalize_term(m) or m.strip().lower()) in cv_terms]
    missing = [m for m in musts
               if (normalize_term(m) or m.strip().lower()) not in cv_terms
               and _covered(m, cv_terms, candidate_skills)]

    overclaim = [i for i in items
                 if (c := normalize_term(i)) is not None
                 and c not in candidate_skills
                 and not _is_relevant(i, jd)]

    return {
        "irrelevant_count": len(irrelevant),
        "irrelevant": irrelevant,
        "must_have_coverage": (len(must_present) / len(musts)) if musts else 1.0,
        "missing_must_haves": len(missing),
        "missing": missing,
        "overclaim_count": len(overclaim),
        "overclaim": overclaim,
        "skill_count": len(items),
    }
```

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest server/tests/test_eval_metrics.py -q`
Expected: PASS.

- [ ] **Step 5: Implement the harness `tools/eval_generation.py`**

```python
# tools/eval_generation.py
"""Score CVs against their JD targets over the audit bundles. Two modes:
    python tools/eval_generation.py baseline   # score the EXISTING batch13 cv_data
    python tools/eval_generation.py after       # same bundles, after regeneration (Task 8)
Writes audit_work/eval_<mode>.json with per-group + aggregate metrics. Network-free
unless extract is needed (bundles already carry jobs; we extract JD terms locally)."""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.eval_metrics import score_cv
from server.coverage import build_candidate_skills
from server.ontology import find_terms_in_text
from server.packer import _tokens

BUNDLES = ROOT / "audit_work" / "bundles"
MASTER = (ROOT / "MasterCV.md").read_text(encoding="utf-8")
CAND = build_candidate_skills(MASTER)


def jd_targets_offline(jobs: list) -> dict:
    """Build a JD-target set WITHOUT an LLM call: ontology terms + raw tokens over
    the combined JD text, and the same as a proxy must/nice list. (The real
    /generate path uses jd_targets.extract_jd_targets; the baseline only needs the
    deterministic term sets the metrics consume.)"""
    text = "\n".join(f"{j.get('title','')} {j.get('description','')}" for j in jobs)
    onto = find_terms_in_text(text)
    return {"must_haves": sorted(onto), "nice_to_haves": [], "disqualifiers": [],
            "ontology_terms": onto, "raw_tokens": _tokens(text)}


def main(mode: str):
    rows, agg = [], {"irrelevant_count": 0, "missing_must_haves": 0, "overclaim_count": 0}
    for bundle in sorted(BUNDLES.glob("result_*.json")):
        b = json.loads(bundle.read_text(encoding="utf-8"))
        cv = b.get("ai_generated_cv_data") or {}
        jd = jd_targets_offline(b.get("jobs", []))
        m = score_cv(cv, jd, CAND)
        m["group"] = b.get("group_name")
        rows.append(m)
        for k in agg:
            agg[k] += m[k]
    out = {"mode": mode, "groups": rows, "aggregate": agg, "n": len(rows)}
    (ROOT / "audit_work" / f"eval_{mode}.json").write_text(
        json.dumps(out, indent=2), encoding="utf-8")
    print(f"{mode}: n={len(rows)} aggregate={agg}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "baseline")
```

- [ ] **Step 6: Run the baseline and record numbers**

Run: `python tools/eval_generation.py baseline`
Expected: prints `baseline: n=32 aggregate={'irrelevant_count': <N>, 'missing_must_haves': <M>, 'overclaim_count': <~0>}` and writes `audit_work/eval_baseline.json`. Record N and M — Task 8 must reduce both.

- [ ] **Step 7: Commit** (`eval_baseline.json` is under gitignored `audit_work/`, so only code is committed)

```bash
git add server/eval_metrics.py server/tests/test_eval_metrics.py tools/eval_generation.py
git commit -m "feat(eval): network-free relevance/recall metrics + batch13 baseline harness"
```

---

## Task 3: Strict CV JSON schema for Structured Outputs

**Files:**
- Create: `server/cv_schema.py`
- Test: `server/tests/test_cv_schema.py`

Strict mode requires `additionalProperties:false` and every key in `required`; optional/toggled sections are nullable. One schema covers all toggles; the prompt nulls disabled sections.

- [ ] **Step 1: Write the failing test**

```python
# server/tests/test_cv_schema.py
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
    # still present (strict: cannot omit) but nullable
    assert "null" in props["projects"]["type"]
    assert "null" in props["match_scores"]["type"]
    assert "null" in props["certifications"]["type"]


def test_skills_items_is_array_of_strings():
    s = build_cv_schema(projects=True, certifications=True, post_match=True)
    items = s["properties"]["skills"]["items"]["properties"]["items"]
    assert items["type"] == "array" and items["items"]["type"] == "string"
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest server/tests/test_cv_schema.py -q`
Expected: FAIL (`No module named server.cv_schema`).

- [ ] **Step 3: Implement `server/cv_schema.py`**

```python
# server/cv_schema.py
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
```

(`projects`/`certifications`/`post_match` args are accepted for forward-compat / readability; the schema is identical shape with nullable optionals so a single schema serves every toggle combination.)

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest server/tests/test_cv_schema.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/cv_schema.py server/tests/test_cv_schema.py
git commit -m "feat(schema): strict CV JSON schema for Structured Outputs"
```

---

## Task 4: JD-targets extraction

**Files:**
- Create: `server/jd_targets.py`
- Test: `server/tests/test_jd_targets.py`

Combines the existing `extract_requirements` (gpt-5-nano) with deterministic ontology terms + raw tokens into the single object the prompt and reconciler consume.

- [ ] **Step 1: Write the failing test**

```python
# server/tests/test_jd_targets.py
import json
from server.jd_targets import extract_jd_targets


def test_extract_jd_targets_merges_llm_and_deterministic(fake_client):
    fake_client.set_response(json.dumps({
        "must_haves": ["Python", "Power Automate"], "nice_to_haves": ["SQL"],
        "disqualifiers": []}))
    jobs = [{"title": "Automation Engineer", "company": "X",
             "description": "Build Power Automate flows. Python and SQL a plus."}]
    t = extract_jd_targets(jobs, fake_client)
    assert t["must_haves"] == ["Python", "Power Automate"]
    assert "python" in t["ontology_terms"] and "power automate" in t["ontology_terms"]
    assert "flows" in t["raw_tokens"]
    # gpt-5-nano, no temperature (GPT-5 rejects it)
    assert fake_client.last_call["model"] == "gpt-5-nano"
    assert "temperature" not in fake_client.last_call
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest server/tests/test_jd_targets.py -q`
Expected: FAIL (`No module named server.jd_targets`).

- [ ] **Step 3: Implement `server/jd_targets.py`**

```python
# server/jd_targets.py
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
```

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest server/tests/test_jd_targets.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/jd_targets.py server/tests/test_jd_targets.py
git commit -m "feat(jd): extract_jd_targets merges LLM requirements with ontology terms + tokens"
```

---

## Task 5: Reconciliation engine (prune + recall, deterministic + guarded LLM)

**Files:**
- Create: `server/reconcile.py`
- Test: `server/tests/test_reconcile.py`

Operates on `cv_data["skills"]` only. Built in four sub-steps; each has its own test. Reuses `eval_metrics`'s relevance rules to stay in sync — import them.

### Task 5a: Deterministic prune

- [ ] **Step 1: Write the failing test**

```python
# server/tests/test_reconcile.py
from server.reconcile import prune_skills, recall_terms, reconcile_skills

JD = {"must_haves": ["Python", "Power Automate"], "nice_to_haves": ["SQL"],
      "disqualifiers": [], "ontology_terms": {"python", "power automate", "sql"},
      "raw_tokens": {"python", "power", "automate", "sql", "workflow", "automation"}}
CAND = {"python", "sql", "power automate", "opc", "plc", "studio 5000", "claude code"}


def test_prune_drops_gated_foreign_keeps_core_and_relevant():
    skills = [{"category": "Prog", "items": ["Python", "SQL"]},
              {"category": "Automation", "items": ["OPC", "PLC", "Studio 5000", "Power Automate"]}]
    pruned, dropped = prune_skills(skills, JD)
    flat = [i for c in pruned for i in c["items"]]
    assert "OPC" not in flat and "PLC" not in flat and "Studio 5000" not in flat  # gated, no JD overlap
    assert "Python" in flat and "SQL" in flat and "Power Automate" in flat        # relevant / core
    assert {"OPC", "PLC", "Studio 5000"} == set(dropped)
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest server/tests/test_reconcile.py::test_prune_drops_gated_foreign_keeps_core_and_relevant -q`
Expected: FAIL (`No module named server.reconcile`).

- [ ] **Step 3: Implement prune in `server/reconcile.py`**

```python
# server/reconcile.py
"""Relevance + recall reconciliation over cv_data.skills. Deterministic layer is
network-free and cannot fabricate (it only removes gated-foreign skills and adds
skills the candidate already owns). The optional LLM layer (reconcile_skills) is
guarded so it can only ever surface JD-named terms that bridge from real skills."""
from __future__ import annotations
from typing import List, Set, Tuple

from server.ontology import normalize_term, same_family
from server.coverage import _covered
from server.eval_metrics import GATED_FAMILIES, CORE_IDENTITY, SKILL_FAMILY_OF, _is_relevant


def prune_skills(skills: List[dict], jd: dict) -> Tuple[List[dict], List[str]]:
    """Drop gated-foreign skill items with zero JD overlap. Returns (new_skills, dropped)."""
    out, dropped = [], []
    for cat in skills:
        items = cat.get("items", [])
        if isinstance(items, str):
            items = [p.strip() for p in items.split(",") if p.strip()]
        kept = []
        for item in items:
            canon = normalize_term(item)
            fam = SKILL_FAMILY_OF(canon) if canon else None
            if fam in GATED_FAMILIES and not _is_relevant(item, jd):
                dropped.append(item)
            else:
                kept.append(item)
        if kept:
            out.append({**cat, "items": kept})
    return out, dropped
```

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest server/tests/test_reconcile.py::test_prune_drops_gated_foreign_keeps_core_and_relevant -q`
Expected: PASS.

### Task 5b: Deterministic recall

- [ ] **Step 5: Add the recall test**

```python
def test_recall_adds_owned_jd_terms_missing_from_cv():
    cv_terms = {"python"}   # SQL + Power Automate owned but absent
    adds = recall_terms(JD, cv_terms, CAND)
    assert "power automate" in adds and "sql" in adds
    assert "python" not in adds            # already present


def test_recall_skips_terms_not_owned_or_bridgeable():
    jd = {**JD, "must_haves": ["Kubernetes"], "ontology_terms": {"kubernetes"}}
    adds = recall_terms(jd, {"python"}, {"python"})   # no k8s, no sibling
    assert adds == []
```

- [ ] **Step 6: Run to verify it fails**

Run: `python -m pytest server/tests/test_reconcile.py -k recall -q`
Expected: FAIL (`recall_terms` not defined).

- [ ] **Step 7: Implement recall**

```python
def recall_terms(jd: dict, cv_terms: Set[str], candidate_skills: Set[str]) -> List[str]:
    """JD must/nice terms the candidate owns or can bridge to, that are not yet on
    the CV. Returned as canonical lower-case labels to add to the skills section."""
    adds = []
    for term in list(jd.get("must_haves", [])) + list(jd.get("nice_to_haves", [])):
        canon = normalize_term(term) or term.strip().lower()
        if canon in cv_terms:
            continue
        if _covered(term, cv_terms, candidate_skills):   # owned / same-family / transferable
            adds.append(canon)
    # de-dup preserving order
    seen, out = set(), []
    for a in adds:
        if a not in seen:
            seen.add(a); out.append(a)
    return out
```

- [ ] **Step 8: Run to verify it passes**

Run: `python -m pytest server/tests/test_reconcile.py -k recall -q`
Expected: PASS.

### Task 5c: Guarded LLM reconciler

- [ ] **Step 9: Add the LLM-reconciler test**

```python
import json

def test_llm_reconciler_guard_rejects_non_jd_adds(fake_client):
    from server.reconcile import llm_reconcile
    # Model tries to add Snowflake (not in JD) and SAP (in JD here) -> only SAP survives if bridgeable.
    jd = {**JD, "must_haves": ["SAP"], "ontology_terms": {"sap"}, "raw_tokens": {"sap"}}
    fake_client.set_response(json.dumps({
        "add": [{"term": "Snowflake", "bridges_from": "Databricks"},
                {"term": "SAP", "bridges_from": "Salesforce"}],
        "drop": []}))
    cand = {"salesforce"}
    accepted = llm_reconcile(["Salesforce"], jd, "profile text", cand, fake_client)
    assert "sap" in [a.lower() for a in accepted["add"]]        # JD-named + bridges from owned Salesforce
    assert "snowflake" not in [a.lower() for a in accepted["add"]]  # not in JD -> rejected by guard
```

- [ ] **Step 10: Run to verify it fails**

Run: `python -m pytest server/tests/test_reconcile.py -k llm_reconciler -q`
Expected: FAIL (`llm_reconcile` not defined).

- [ ] **Step 11: Implement the guarded LLM reconciler**

```python
import json as _json

_RECONCILE_PROMPT = """You refine a CV skills list for these job requirements, honestly.
You may ADD a skill ONLY if the job asks for it AND the candidate can bridge to it from
real adjacent experience in their profile (the "could ramp up before the interview" test).
You may DROP a skill that is irrelevant to these jobs. Never invent a tool unrelated to
the candidate's real experience.

Return RAW JSON only: {{"add":[{{"term":"...","bridges_from":"..."}}],"drop":[{{"term":"...","reason":"..."}}]}}

JOB REQUIREMENTS (must-haves then nice-to-haves):
{reqs}

CANDIDATE PROFILE (the ONLY source of what is real):
{profile}

CURRENT SKILLS ON THE CV:
{skills}"""


def llm_reconcile(skill_items: List[str], jd: dict, profile: str,
                  candidate_skills: Set[str], client) -> dict:
    """One gpt-4.1-mini call, then DETERMINISTIC guards. Returns {"add":[...], "drop":[...]}.
    Guard on add: term must be in jd targets AND bridges_from must map to a real owned term.
    Guard on drop: term must NOT be JD-relevant and NOT core-identity."""
    reqs = ", ".join(jd.get("must_haves", []) + jd.get("nice_to_haves", [])) or "(none)"
    prompt = _RECONCILE_PROMPT.format(reqs=reqs, profile=profile[:4000],
                                      skills=", ".join(skill_items))
    try:
        resp = client.chat.completions.create(
            model="gpt-4.1-mini", temperature=0,
            messages=[{"role": "user", "content": prompt}])
        data = _json.loads((resp.choices[0].message.content or "").strip()
                           .removeprefix("```json").removeprefix("```").removesuffix("```").strip())
    except Exception:
        return {"add": [], "drop": []}

    jd_terms = {normalize_term(t) or t.strip().lower()
                for t in jd.get("must_haves", []) + jd.get("nice_to_haves", [])} | jd["ontology_terms"]
    accepted_add = []
    for a in (data.get("add") or []):
        term = str(a.get("term", "")).strip()
        bridge = normalize_term(str(a.get("bridges_from", ""))) or str(a.get("bridges_from", "")).strip().lower()
        canon = normalize_term(term) or term.lower()
        if (canon in jd_terms or term.lower() in jd["raw_tokens"]) and bridge in candidate_skills:
            accepted_add.append(term)
    accepted_drop = []
    for d in (data.get("drop") or []):
        term = str(d.get("term", "")).strip()
        canon = normalize_term(term) or term.lower()
        if canon not in jd_terms and canon not in CORE_IDENTITY and term.lower() not in jd["raw_tokens"]:
            accepted_drop.append(term)
    return {"add": accepted_add, "drop": accepted_drop}
```

- [ ] **Step 12: Run to verify it passes**

Run: `python -m pytest server/tests/test_reconcile.py -k llm_reconciler -q`
Expected: PASS.

### Task 5d: Top-level `reconcile_skills`

- [ ] **Step 13: Add the orchestration test**

```python
def test_reconcile_skills_prunes_and_recalls(fake_client):
    cv = {"skills": [{"category": "Prog", "items": ["Python"]},
                     {"category": "Automation", "items": ["OPC", "PLC"]}]}
    # keyword_level 2 -> aggressive; queue an empty LLM add/drop so only deterministic acts
    fake_client.set_response(json.dumps({"add": [], "drop": []}))
    out = reconcile_skills(cv, JD, profile="p", candidate_skills=CAND,
                           keyword_level=2, twist_level=3, client=fake_client)
    flat = [i for c in out["skills"] for i in c["items"]]
    assert "OPC" not in flat and "PLC" not in flat          # pruned (gated, no JD overlap)
    # recalled owned-but-missing JD terms (added into a skills category)
    assert any(t in [x.lower() for x in flat] for t in ("power automate", "sql"))


def test_reconcile_skills_conservative_skips_llm(fake_client):
    cv = {"skills": [{"category": "Prog", "items": ["Python"]}]}
    reconcile_skills(cv, JD, profile="p", candidate_skills=CAND,
                     keyword_level=0, twist_level=0, client=fake_client)
    assert fake_client.call_count == 0     # no LLM reconciler at conservative levels
```

- [ ] **Step 14: Run to verify it fails**

Run: `python -m pytest server/tests/test_reconcile.py -k reconcile_skills -q`
Expected: FAIL (`reconcile_skills` not defined).

- [ ] **Step 15: Implement `reconcile_skills`**

```python
def _cv_terms(skills: List[dict]) -> Set[str]:
    terms = set()
    for cat in skills:
        items = cat.get("items", [])
        if isinstance(items, str):
            items = [p.strip() for p in items.split(",")]
        for i in items:
            if i and str(i).strip():
                terms.add(normalize_term(i) or str(i).strip().lower())
    return terms


def _add_terms_to_skills(skills: List[dict], adds: List[str]) -> List[dict]:
    """Append recalled/accepted terms into a dedicated 'Additional (job-matched)'
    category, preserving the JD's exact label casing where given."""
    if not adds:
        return skills
    skills = [dict(c, items=list(c.get("items", []))) for c in skills]
    skills.append({"category": "Additional", "items": list(dict.fromkeys(adds))})
    return skills


def reconcile_skills(cv_data: dict, jd: dict, profile: str, candidate_skills: Set[str],
                     keyword_level: int, twist_level: int, client) -> dict:
    """Prune gated-foreign skills, recall owned JD terms, and (at aggressive levels)
    run the guarded LLM reconciler. Never mutates input; never raises on LLM failure."""
    cv = dict(cv_data)
    skills = cv.get("skills", []) or []

    # 1. Deterministic prune.
    skills, _dropped = prune_skills(skills, jd)

    # 2. Deterministic recall.
    cv_terms = _cv_terms(skills)
    adds = recall_terms(jd, cv_terms, candidate_skills)

    # 3. Guarded LLM reconciler — only at aggressive levels and only if uncovered must-haves remain.
    aggressive = keyword_level >= 2 or twist_level >= 3
    uncovered = [m for m in jd.get("must_haves", [])
                 if (normalize_term(m) or m.lower()) not in (cv_terms | set(adds))]
    if aggressive and uncovered:
        flat = [i for c in skills for i in c.get("items", [])]
        verdict = llm_reconcile(flat, jd, profile, candidate_skills, client)
        adds += [a for a in verdict["add"] if (normalize_term(a) or a.lower()) not in cv_terms]
        if verdict["drop"]:
            drop_canon = {normalize_term(d) or d.lower() for d in verdict["drop"]}
            skills = [{**c, "items": [i for i in c["items"]
                                      if (normalize_term(i) or i.lower()) not in drop_canon]}
                      for c in skills]
            skills = [c for c in skills if c["items"]]

    cv["skills"] = _add_terms_to_skills(skills, adds)
    return cv
```

- [ ] **Step 16: Run the full reconcile suite to verify it passes**

Run: `python -m pytest server/tests/test_reconcile.py -q`
Expected: PASS (all sub-tests).

- [ ] **Step 17: Commit**

```bash
git add server/reconcile.py server/tests/test_reconcile.py
git commit -m "feat(reconcile): hybrid relevance+recall over skills (deterministic prune/recall + guarded LLM)"
```

---

## Task 6: Wire extraction + Structured Outputs + reconciliation into `/generate`

**Files:**
- Modify: `server/server.py` — imports, and `generate()` at `server.py:701-748`
- Test: `server/tests/test_generate_cv_data.py` (extend), `server/tests/test_generate_reconcile.py` (create)

- [ ] **Step 1: Write the failing test**

```python
# server/tests/test_generate_reconcile.py
"""/generate must extract JD targets, then reconcile skills (prune OPC/PLC noise,
recall owned JD terms). With cover letter + post_match off, the model calls are:
JD extraction (gpt-5-nano) + CV (gpt-5.1) + the guarded reconciler (gpt-4.1-mini)."""
import importlib, json
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def srv(fake_client, monkeypatch):
    import server.server as server_module
    importlib.reload(server_module)
    monkeypatch.setattr(server_module, "client", fake_client)
    monkeypatch.setattr(server_module, "async_client", fake_client)
    monkeypatch.setattr(server_module, "proofread_cv", lambda cv, c: cv)

    async def _no_fit(cv_data, s, out, jobs_text=""):
        return None
    monkeypatch.setattr(server_module, "tex_to_pdf_fit", _no_fit)
    # Candidate owns these so recall can add Power Automate; OPC/PLC are gated-foreign.
    monkeypatch.setattr(server_module, "CANDIDATE_SKILLS",
                        {"python", "sql", "power automate", "opc", "plc"})
    return server_module


CV_JSON = {
    "contact": {"name": "Jane", "location": "", "email": "h@e.com", "phone": "",
                "linkedin": "", "github": ""},
    "summary": "S.", "education": [], "certifications": None, "honors": None,
    "experience": [],
    "skills": [{"category": "Automation", "items": ["OPC", "PLC", "Python"]}],
    "projects": None, "match_scores": None, "justification": "why",
}


def test_generate_reconciles_skills(srv, fake_client):
    fake_client.queue_json({"must_haves": ["Python", "Power Automate"],
                            "nice_to_haves": [], "disqualifiers": []})   # extract_jd_targets
    fake_client.queue_text(json.dumps(CV_JSON))                          # gpt-5.1 CV
    fake_client.queue_json({"add": [], "drop": []})                      # guarded reconciler
    client = TestClient(srv.app)
    resp = client.post("/generate", json={
        "jobs": [{"title": "Automation Engineer", "company": "X",
                  "description": "Power Automate flows, Python."}],
        "settings": {"cover_letter": False, "post_match": False,
                     "keyword_level": 2, "twist_level": 3}})
    assert resp.status_code == 200
    flat = [i for c in resp.json()["cv_data"]["skills"] for i in c["items"]]
    assert "OPC" not in flat and "PLC" not in flat        # pruned
    assert any("power automate" == x.lower() for x in flat)  # recalled
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest server/tests/test_generate_reconcile.py -q`
Expected: FAIL (skills still contain OPC/PLC; reconciliation not wired).

- [ ] **Step 3: Add imports near `server.py:26-30`**

```python
from server.cv_schema import build_cv_schema
from server.jd_targets import extract_jd_targets
from server.reconcile import reconcile_skills
```

- [ ] **Step 4: Replace the generation body in `generate()` (`server.py:712-748`)**

Replace the `resolve_levels`→retry-loop→list-normalize block with:

```python
    keyword_level, twist_level = resolve_levels(s)
    jd_targets = await asyncio.to_thread(extract_jd_targets,
                                         [j.model_dump() for j in req.jobs], client)
    system = build_generation_system(
        s, keyword_level, twist_level, post_match_note, post_match_schema, jd_targets
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": build_jobs_xml(req.jobs)},
    ]
    cv_resp = await async_client.chat.completions.create(
        model="gpt-5.1",
        max_completion_tokens=8192,
        messages=messages,  # type: ignore[arg-type]
        response_format={"type": "json_schema", "json_schema": {
            "name": "tailored_cv", "strict": True,
            "schema": build_cv_schema(s.projects, s.certifications, s.post_match)}},
    )
    cv_data = json.loads(cv_resp.choices[0].message.content or "{}")

    # Relevance + recall reconciliation over the skills section (truthful, guarded).
    profile = await get_candidate_profile()
    cv_data = await asyncio.to_thread(
        reconcile_skills, cv_data, jd_targets, profile, CANDIDATE_SKILLS,
        keyword_level, twist_level, client)

    # Render skills.items (list) -> comma string for the template + cover letter.
    for skill in cv_data.get("skills", []) or []:
        if isinstance(skill.get("items"), list):
            skill["items"] = ", ".join(skill["items"])
```

(Structured Outputs guarantees schema-valid JSON, so the 3-attempt retry loop and regex fence-stripping are removed. `build_jobs_xml` is added in Task 7.)

- [ ] **Step 5: Run the test to verify it passes**

Run: `python -m pytest server/tests/test_generate_reconcile.py server/tests/test_generate_cv_data.py -q`
Expected: PASS. (Update `test_generate_cv_data.py`'s `CV_JSON` to the new schema shape — add `education/certifications/honors/projects/match_scores/location` keys as in this task's `CV_JSON` — and its expected `call_count` to 3, since extraction + reconciler now run; or set `keyword_level:0` there to skip the reconciler and keep it at 2 calls.)

- [ ] **Step 6: (Fallback, only if Task 0 failed) JSON-mode fallback**

If Task 0 proved `response_format=json_schema` unsupported on the pinned snapshot, replace the `response_format` arg with `response_format={"type":"json_object"}` and re-add a single strict re-ask on `json.loads` failure (one retry, not three). Keep `build_cv_schema` rendered into the prompt as the contract. Note the decision inline in `generate()`.

- [ ] **Step 7: Commit**

```bash
git add server/server.py server/tests/test_generate_reconcile.py server/tests/test_generate_cv_data.py
git commit -m "feat(generate): Structured Outputs + JD extraction + skills reconciliation in /generate"
```

---

## Task 7: Rebuild the generation prompt (XML JDs, mirroring, de-conflict, keyword semantics)

**Files:**
- Modify: `server/server.py` — `build_generation_system` (`server.py:603-698`), `KEYWORD_LEVEL_DEFS` (`server.py:549-560`); add `build_jobs_xml`
- Test: `server/tests/test_generate_prompt.py` (extend)

- [ ] **Step 1: Write the failing test**

```python
# add to server/tests/test_generate_prompt.py
from server.server import build_generation_system, build_jobs_xml, Settings, KEYWORD_LEVEL_DEFS


def test_keyword_level_2_is_jd_referenced_not_whole_inventory():
    assert "JD-referenced" in KEYWORD_LEVEL_DEFS[2] or "the jobs" in KEYWORD_LEVEL_DEFS[2].lower()


def test_prompt_mirrors_jd_terms_and_restates_constraints_at_end():
    s = Settings(cover_letter=False)
    jd = {"must_haves": ["Power Automate", "OPC-UA"], "nice_to_haves": [],
          "disqualifiers": [], "ontology_terms": set(), "raw_tokens": set()}
    p = build_generation_system(s, 2, 3, "", "", jd)
    assert "Power Automate" in p and "OPC-UA" in p          # JD terms fed in for exact mirroring
    assert "exact" in p.lower()                              # mirroring instruction present
    # load-bearing reminder restated near the end (last 600 chars)
    assert "honest" in p[-600:].lower() or "do not" in p[-600:].lower()


def test_jobs_xml_wraps_each_job():
    xml = build_jobs_xml([type("J", (), {"title": "T", "company": "C", "description": "D"})()])
    assert "<job id=\"1\">" in xml and "<title>T</title>" in xml and "</job>" in xml
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest server/tests/test_generate_prompt.py -q`
Expected: FAIL (`build_jobs_xml` undefined; signature lacks `jd_targets`; keyword def unchanged).

- [ ] **Step 3: Redefine `KEYWORD_LEVEL_DEFS[2]`** (`server.py:556-559`)

```python
    2: ("Keyword aggressiveness: level 2 (Aggressive). Surface every keyword THE "
        "TARGET JOBS reference that the candidate can honestly claim or bridge to "
        "from adjacent real experience (Transferable-Tool Rule ON). Mirror the "
        "job's exact wording. Do NOT list owned skills the jobs never mention, and "
        "never list a tool with zero basis in the master CV."),
```

- [ ] **Step 4: Add `build_jobs_xml`** (near `jobs_to_text`, `server.py:253`)

```python
def build_jobs_xml(jobs: List[Job]) -> str:
    """Wrap each JD in XML for the generation call. OpenAI long-context guidance:
    XML/pipe delimiting beats JSON for multi-document prompts."""
    def esc(t): return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    parts = ["<jobs>"]
    for i, j in enumerate(jobs, 1):
        parts.append(f'  <job id="{i}"><title>{esc(j.title)}</title>'
                     f'<company>{esc(j.company)}</company>'
                     f'<description>{esc(j.description)}</description></job>')
    parts.append("</jobs>")
    return "\n".join(parts)
```

- [ ] **Step 5: Update `build_generation_system` signature + body**

Change the signature to accept `jd_targets`, add the mirroring block, and append an end-of-prompt reminder. Replace the `return f"""..."""` so it ends with the constraints restated:

```python
def build_generation_system(s, keyword_level, twist_level,
                            post_match_note, post_match_schema, jd_targets=None) -> str:
    ...  # existing kw_def/tw_def/bullets_line/tight_note/projects_*/comments_block unchanged
    jd_targets = jd_targets or {"must_haves": [], "nice_to_haves": []}
    target_terms = ", ".join((jd_targets.get("must_haves") or [])
                             + (jd_targets.get("nice_to_haves") or [])) or "(none extracted)"
    mirror_block = (
        "\n\nKeyword mirroring: the target jobs reference these terms — "
        f"{target_terms}. Where the candidate genuinely holds or can bridge to one "
        "from adjacent real experience, use the job's EXACT wording (e.g. write "
        "'OPC-UA' if the job says 'OPC-UA'). Do not surface owned skills the jobs "
        "never mention."
    )
    end_reminder = (
        "\n\nReminder (applies over everything above): emit every enabled section and "
        "do not truncate; keep the bullet budget stated above; mirror the job's exact "
        "keywords for skills the candidate can honestly claim; never invent tools, "
        "employers, dates, or metrics. Honesty caps every other instruction."
    )
    return f"""{GUIDELINES}

The candidate's master CV:
{MASTER_CV}

User settings for this generation:
- Include LinkedIn: {"yes" if s.linkedin else "no"}
- Include GitHub: {"yes" if s.github else "no"}
- Include relevant courses in education: {"yes" if s.courses else "no"}
- Include projects section: {"yes" if s.projects else "no"}
- Include certifications section: {"yes" if s.certifications else "no"}
- Bullets per experience item: {bullets_line}

Calibration for this run — apply at exactly these levels, never above:
- {kw_def}
- {tw_def}

{INTERVIEW_TEST}

{HARD_NEVER_BLOCK}{projects_note}{tight_note}{post_match_note}{comments_block}{mirror_block}

For toggled-off sections emit null (projects, match_scores, certifications, honors) — the schema requires the keys present.

BULLET SUPPLY FOR THE PACKER: For each experience entry, produce MORE candidate bullets than you will finally use — ranked by relevance to the target jobs, most relevant first.{end_reminder}"""
```

(The JSON-example block at the old `server.py:675-698` is **deleted** — Structured Outputs now defines the shape. The `post_match_schema`/`projects_schema` string args become unused in the prompt; keep the params for signature stability or drop them in a follow-up cleanup.)

- [ ] **Step 6: Run the test to verify it passes**

Run: `python -m pytest server/tests/test_generate_prompt.py -q`
Expected: PASS.

- [ ] **Step 7: Run the FULL suite**

Run: `python -m pytest server/tests -q`
Expected: PASS. Fix any test that asserted on the old JSON-example prompt text or the old `build_generation_system` signature.

- [ ] **Step 8: Commit**

```bash
git add server/server.py server/tests/test_generate_prompt.py
git commit -m "feat(generate): XML JDs, exact-phrase mirroring, end-anchored constraints, keyword_level=JD-referenced"
```

---

## Task 8: Acceptance — regenerate batch13 clusters and compare to baseline

**Files:** none (validation gate). Requires a real `OPENAI_API_KEY`.

- [ ] **Step 1: Regenerate the 32 clusters through the new pipeline**

Write a throwaway runner (or extend `tools/eval_generation.py` with an `--regenerate` path) that, for each `audit_work/bundles/result_*.json`, POSTs its `jobs` + `settings` to a locally running server (`uvicorn server.server:app`) and overwrites `ai_generated_cv_data` in a copy under `audit_work/after_bundles/`. Then point `eval_generation.py after` at that folder.

- [ ] **Step 2: Score after vs baseline**

Run: `python tools/eval_generation.py after`
Expected: `irrelevant_count` and `missing_must_haves` aggregates **substantially lower** than `eval_baseline.json`; `overclaim_count` stays ~0.

- [ ] **Step 3: Spot-check the Level Access CV (group idx 3)**

Confirm the regenerated `AI / Automation / Data Science` CV no longer lists OPC/TCP-IP/MQTT and DOES surface the JD's Power Automate/Power Platform/Copilot family where bridgeable. This is the canonical case from the audit.

- [ ] **Step 4: Record results** in `context.md` and decide go/no-go for SP2.

---

## Self-review (completed by plan author)

**Spec coverage:** A (eval harness) → Task 2 + 8; B (Structured Outputs + schema) → Task 0 + 3 + 6; C (JD extraction + prompt mirroring/XML/de-conflict + keyword semantics) → Task 4 + 7; D (hybrid prune/recall + LLM guard + ontology expansion) → Task 1 + 5; E (errors/fallbacks/testing) → fallbacks in 5/6, units throughout, real-JD gate in 8. No spec section is unmapped.

**Placeholder scan:** No "TBD"/"handle edge cases"; every code step shows code; Task 8's runner is described concretely (POST bundles to the running server).

**Type consistency:** `extract_jd_targets` returns `{must_haves, nice_to_haves, disqualifiers, ontology_terms, raw_tokens}`, consumed identically by `eval_metrics.score_cv`, `reconcile.*`, and `build_generation_system`. `GATED_FAMILIES`/`CORE_IDENTITY`/`SKILL_FAMILY_OF`/`_is_relevant` are defined in `eval_metrics.py` and imported by `reconcile.py` (single source of truth). `skills[].items` is a list inside the pipeline until the final comma-join before templating.
