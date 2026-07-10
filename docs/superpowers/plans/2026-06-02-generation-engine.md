# Generation Engine & CV Quality — Implementation Plan (Sub-project A)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the CV generator's self-sabotaging rules with evidence-grounded ones, and add two objective sliders (keyword aggressiveness + experience twisting), a real JD-coverage score, a one-page relevance packer, and a spell/grammar pass — all server-side, behind the existing FastAPI endpoints.

**Architecture:** New pure-Python modules under `server/` (`ontology.py`, `coverage.py`, `text_filters.py`) provide deterministic skill matching, JD-coverage scoring, and text hygiene. `server.py` consumes them in `/generate`, `/match`, `/group`, and the cover-letter branch. Prompt behavior is built from testable helpers. `Guidelines.md` and `cv_template.tex` are edited for human-tone rules, the twist framework, and an ATS-safe single-column layout. The LLM is used only for generation/extraction/proofreading; all scoring arithmetic and term matching are pure Python.

**Tech Stack:** Python 3 · FastAPI · OpenAI SDK (sync + async) · Jinja2 → pdflatex (MiKTeX) · pytest.

**Spec:** `docs/superpowers/specs/2026-06-02-generation-engine-design.md`

---

## Conventions (read first)

- **Package + import root:** `server/` is a Python package (`server/__init__.py`). ALL intra-project imports use absolute `from server.X import ...` (this includes `server.py` importing its siblings — do **not** use bare `from coverage import ...`). Tests import the same way. Run the app from the **repo root**: `uvicorn server.server:app --reload` (NOT `cd server && uvicorn server:app`).
- **Tests** live in `server/tests/`, run from the repo root via `python -m pytest`. `pytest.ini` sets `pythonpath = .` so `from server.X` resolves. No test hits the network: the `fake_client` fixture (in `server/tests/conftest.py`) stands in for the OpenAI client.
- **TDD loop** per code task: write failing test → run (fails) → minimal implementation → run (passes) → commit.
- **Commits:** end every message with the project trailer. On Windows PowerShell use two `-m` flags rather than a heredoc:
  `git commit -m "subject" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"`
- **Pure-text edits** (`Guidelines.md`, `cv_template.tex`) are verified by grep/render, not pytest.

## File structure

| File | Status | Responsibility |
|---|---|---|
| `server/__init__.py` | create | makes `server` an importable package |
| `server/ontology.py` | create | skill/tool ontology + `normalize_term` / `find_terms_in_text` / `same_family` / `is_transferable` |
| `server/coverage.py` | create | `build_candidate_skills` / `extract_requirements` / `evidence_strength` / `score_coverage` (deterministic JD-coverage) |
| `server/text_filters.py` | create | `BANNED_TOKENS` / `find_banned` + `proofread` |
| `server/server.py` | modify | Settings + `resolve_levels`; `/generate` prompt + CV proofread; one-page packer; `/match` coverage; `/group` descriptions; cover letter |
| `Guidelines.md` | modify | human-tone rules, summary, twist ladder, hard-never, transferable rule, skills rules |
| `server/cv_template.tex` | modify | single-column ATS-safe header + References line |
| `pytest.ini` | create | pytest pythonpath / testpaths |
| `server/tests/*` | create | unit tests + `conftest.py` (`fake_client`) |

---

### ✅ Task 1: Test harness, `server` package, and run-command standard — DONE (commit 53c451a)

**Files:**
- Create: `server/__init__.py`
- Create: `server/tests/__init__.py`
- Create: `server/tests/conftest.py`
- Create: `pytest.ini`
- Create: `server/tests/test_smoke.py`
- Modify: `server/requirements.txt`
- Modify: `CLAUDE.md` (run command)

- [ ] **Step 1: Make `server/` and `server/tests/` packages**

Create `server/__init__.py`:
```python
# Marks server/ as an importable package so `from server.X import ...` resolves from the repo root.
```
Create `server/tests/__init__.py` (empty file).

- [ ] **Step 2: Add pytest to requirements and install**

Append `pytest` and `httpx` to `server/requirements.txt` (one per line; `httpx` backs FastAPI's `TestClient`, used by the endpoint tests), then:
Run: `pip install -r server/requirements.txt`
Expected: pytest and httpx are installed.

- [ ] **Step 3: Create `pytest.ini` at the repo root**

```ini
[pytest]
pythonpath = .
testpaths = server/tests
python_files = test_*.py
```

- [ ] **Step 4: Create the network-free fake OpenAI client fixture**

`server/tests/conftest.py`:
```python
"""Shared pytest fixtures. `fake_client` stands in for the OpenAI client so tests
never hit the network. It mimics `client.chat.completions.create(...)`, records
every call in `.calls` (last in `.last_call`), and returns a canned
`.choices[0].message.content` set via `.set_response(...)`.
"""
import os

# Importing server.server constructs OpenAI clients at import time; give it a
# dummy key so offline tests can import it. A real .env key (if present) wins.
os.environ.setdefault("OPENAI_API_KEY", "sk-test")

import pytest


class _FakeClient:
    def __init__(self):
        self._response = ""
        self.calls = []
        self.chat = self          # client.chat.completions.create(...) -> self.create(...)
        self.completions = self

    def set_response(self, content):
        self._response = content

    @property
    def last_call(self):
        return self.calls[-1] if self.calls else None

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = type("Msg", (), {"content": self._response})()
        choice = type("Choice", (), {"message": message})()
        return type("Resp", (), {"choices": [choice]})()


@pytest.fixture
def fake_client():
    return _FakeClient()
```

- [ ] **Step 5: Write a smoke test**

`server/tests/test_smoke.py`:
```python
def test_truth():
    assert True


def test_fake_client_records_and_responds(fake_client):
    fake_client.set_response("hello")
    resp = fake_client.chat.completions.create(
        model="m", temperature=0, messages=[{"role": "user", "content": "hi"}]
    )
    assert resp.choices[0].message.content == "hello"
    assert fake_client.last_call["model"] == "m"
    assert fake_client.last_call["temperature"] == 0
    assert fake_client.last_call["messages"][0]["content"] == "hi"
```

- [ ] **Step 6: Run the smoke test**

Run: `python -m pytest server/tests/test_smoke.py -q`
Expected: PASS (2 passed).

- [ ] **Step 7: Update the run command in `CLAUDE.md`**

In the `## Run` section of `CLAUDE.md`, replace the `cd server` + `uvicorn server:app --reload` instructions with running from the repo root:
```
uvicorn server.server:app --reload
```
(Reason: `server/` is now a package; absolute `from server.X` imports require the repo root as the import root.)

- [ ] **Step 8: Commit**

```
git add server/__init__.py server/tests/__init__.py server/tests/conftest.py pytest.ini server/tests/test_smoke.py server/requirements.txt CLAUDE.md
git commit -m "test: add pytest harness, server package, fake OpenAI client" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 2: Build SKILL_ONTOLOGY data + `normalize_term` + `find_terms_in_text` — DONE (commit a62f4dc; boundary regex corrected vs plan to allow sentence-final terms / slash-separated lists)

**Files:**
- Create: `server/ontology.py`
- Create: `server/tests/__init__.py` (empty package marker)
- Test: `server/tests/test_ontology_terms.py`

- [ ] **Step 1: Write the failing test**

```python
# server/tests/test_ontology_terms.py
"""Tests for SKILL_ONTOLOGY data, normalize_term, and find_terms_in_text.

Focus: every seeded tool must round-trip, aliases must normalize, and
word-boundary matching must NOT produce false positives on short/embedded
tokens (the classic "C", "Git", "REST", "can" traps).
"""
import pytest

from server.ontology import (
    SKILL_ONTOLOGY,
    normalize_term,
    find_terms_in_text,
)


# --- SKILL_ONTOLOGY structural integrity -------------------------------------

def test_ontology_is_nonempty_dict():
    assert isinstance(SKILL_ONTOLOGY, dict)
    assert len(SKILL_ONTOLOGY) > 30


def test_every_entry_has_required_shape():
    for canon, entry in SKILL_ONTOLOGY.items():
        assert canon == canon.lower(), f"key {canon!r} must be lowercase"
        assert isinstance(entry, dict)
        assert set(entry.keys()) == {"aliases", "family", "parent"}, canon
        assert isinstance(entry["aliases"], list), canon
        assert all(isinstance(a, str) for a in entry["aliases"]), canon
        assert entry["family"] is None or isinstance(entry["family"], str), canon
        assert entry["parent"] is None or isinstance(entry["parent"], str), canon


def test_parents_reference_existing_canonical_keys():
    for canon, entry in SKILL_ONTOLOGY.items():
        if entry["parent"] is not None:
            assert entry["parent"] in SKILL_ONTOLOGY, (
                f"{canon!r} parent {entry['parent']!r} is not a canonical key"
            )
            # parent must itself be a canonical lowercase key
            assert entry["parent"] == entry["parent"].lower()


def test_canonical_key_is_present_in_its_own_aliases():
    # Every canonical term must be self-normalizing.
    for canon, entry in SKILL_ONTOLOGY.items():
        lowered = [a.lower() for a in entry["aliases"]]
        assert canon in lowered, f"{canon!r} missing from its own aliases"


def test_seeded_candidate_tools_present():
    expected = {
        "python", "sql", "postgresql", "mysql", "matlab", "simulink",
        "power bi", "tableau", "databricks", "pyspark", "aws", "s3", "ec2",
        "azure", "gcp", "bubble.io", "stripe", "sendgrid", "rest", "mqtt",
        "opc", "i2c", "tcp/ip", "autocad", "solidworks", "siemens nx",
        "salesforce", "visio", "scikit-learn", "c", "c++", "git", "docker",
    }
    missing = expected - set(SKILL_ONTOLOGY)
    assert not missing, f"missing seeded candidate tools: {sorted(missing)}"


def test_seeded_common_jd_tools_present():
    expected = {
        "terraform", "kubernetes", "snowflake", "airflow", "spark",
        "react", "java", "javascript", "looker",
    }
    missing = expected - set(SKILL_ONTOLOGY)
    assert not missing, f"missing seeded JD tools: {sorted(missing)}"


def test_aws_owns_s3_and_ec2():
    assert SKILL_ONTOLOGY["s3"]["parent"] == "aws"
    assert SKILL_ONTOLOGY["ec2"]["parent"] == "aws"


# --- normalize_term ----------------------------------------------------------

def test_normalize_canonical_passthrough():
    assert normalize_term("python") == "python"
    assert normalize_term("docker") == "docker"


def test_normalize_is_case_insensitive():
    assert normalize_term("Python") == "python"
    assert normalize_term("PYTHON") == "python"
    assert normalize_term("PostgreSQL") == "postgresql"


def test_normalize_aliases_to_canonical():
    assert normalize_term("postgres") == "postgresql"
    assert normalize_term("Postgres") == "postgresql"
    assert normalize_term("k8s") == "kubernetes"
    assert normalize_term("google cloud") == "gcp"
    assert normalize_term("google cloud platform") == "gcp"
    assert normalize_term("js") == "javascript"
    assert normalize_term("sklearn") == "scikit-learn"


def test_normalize_strips_surrounding_whitespace():
    assert normalize_term("  python  ") == "python"


def test_normalize_unknown_returns_none():
    assert normalize_term("cobol") is None
    assert normalize_term("") is None
    assert normalize_term("   ") is None


# --- find_terms_in_text: positive matches ------------------------------------

def test_find_simple_terms():
    found = find_terms_in_text("We use Python and Docker daily.")
    assert "python" in found
    assert "docker" in found


def test_find_via_alias_resolves_to_canonical():
    found = find_terms_in_text("Experience with Postgres and k8s required.")
    assert "postgresql" in found
    assert "kubernetes" in found


def test_find_multiword_term():
    found = find_terms_in_text("Dashboards built in Power BI.")
    assert "power bi" in found


def test_find_cpp_with_plus_signs():
    found = find_terms_in_text("Strong C++ background.")
    assert "c++" in found


def test_find_c_as_standalone_word():
    found = find_terms_in_text("Wrote firmware in C and assembly.")
    assert "c" in found


def test_find_rest_as_standalone_word():
    found = find_terms_in_text("Designed a REST API.")
    assert "rest" in found


def test_find_git_as_standalone_word():
    found = find_terms_in_text("Version control with Git.")
    assert "git" in found


def test_find_tcpip_with_slash():
    found = find_terms_in_text("Networking over TCP/IP stacks.")
    assert "tcp/ip" in found


def test_find_dotted_term_bubble_io():
    found = find_terms_in_text("Built an MVP on Bubble.io.")
    assert "bubble.io" in found


def test_find_returns_set_of_canonical_terms():
    found = find_terms_in_text("python PYTHON Python")
    assert found == {"python"}  # deduped + canonical


# --- find_terms_in_text: word-boundary FALSE-POSITIVE traps ------------------

def test_no_match_c_inside_word():
    # "C" must not match inside ordinary words.
    found = find_terms_in_text("Communication, collaboration, and curiosity.")
    assert "c" not in found
    assert "c++" not in found


def test_no_match_git_inside_digit_or_github():
    found = find_terms_in_text("A 7-digit number on GitHub legitimacy.")
    assert "git" not in found


def test_no_match_rest_inside_interest():
    found = find_terms_in_text("We have a strong interest in your background.")
    assert "rest" not in found


def test_no_match_can_is_not_a_term():
    # "can"/"CAN" is not in the ontology; ensure no stray bus/protocol match.
    found = find_terms_in_text("You CAN do this if you can commit.")
    assert "can" not in found


def test_no_match_java_inside_javascript():
    # "JavaScript" must yield javascript, NOT java.
    found = find_terms_in_text("Frontend in JavaScript only.")
    assert "javascript" in found
    assert "java" not in found


def test_java_matches_when_standalone():
    found = find_terms_in_text("Backend services in Java.")
    assert "java" in found
    assert "javascript" not in found


def test_no_match_aws_inside_word():
    found = find_terms_in_text("The lawsuit was awesome and awkward.")
    assert "aws" not in found


def test_no_match_go_like_short_tokens_guarded():
    # Sanity: ordinary prose with no tools yields empty set.
    found = find_terms_in_text("The team values clear communication above all.")
    assert found == set()


def test_punctuation_adjacent_terms_match():
    found = find_terms_in_text("Stack: Python, SQL; Docker.")
    assert {"python", "sql", "docker"} <= found


def test_newline_and_bullet_separated_terms_match():
    text = "Skills:\n- Tableau\n- Snowflake\n- Airflow\n"
    found = find_terms_in_text(text)
    assert {"tableau", "snowflake", "airflow"} <= found
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest server/tests/test_ontology_terms.py -q`  Expected: FAIL with `ModuleNotFoundError: No module named 'server.ontology'` (the module and its `__init__.py` package markers do not exist yet).

- [ ] **Step 3: Implement `server/ontology.py` (data + `normalize_term` + `find_terms_in_text`)**

First create the test package marker so `server.ontology` imports resolve and tests are collectible:

```python
# server/tests/__init__.py
```

Then create the module. Note the matching strategy: tokens are matched with explicit boundary lookarounds (not `\b`, which mishandles `+`, `/`, `.` such as `c++`, `tcp/ip`, `bubble.io`). Longer aliases are tried first so `JavaScript` never resolves to `java`.

```python
# server/ontology.py
"""Skill/tool ontology: canonical terms, aliases, families, and parent links.

Public surface (per the shared interface contract):
    SKILL_ONTOLOGY: dict[str, dict]   canonical_lower -> {"aliases", "family", "parent"}
    normalize_term(term)  -> canonical key | None
    find_terms_in_text(t) -> set[canonical keys] (word-boundary, case-insensitive)

Matching deliberately avoids regex ``\\b`` because several real tool names
contain non-word characters (``c++``, ``tcp/ip``, ``bubble.io``, ``.net``).
``\\b`` would split on those characters and misbehave. Instead we anchor each
alias between custom boundaries: the char before/after a match must not be a
"continuation" character (alphanumeric, ``+``, ``#``, ``.``, ``/`` or ``-``).
This blocks the classic false positives: ``C`` inside "communication",
``Git`` inside "digit"/"GitHub", ``REST`` inside "interest", ``Java`` inside
"JavaScript", ``aws`` inside "lawsuit".
"""
from __future__ import annotations

import re

# --- Families (string tags grouping interchangeable-ish tools) ---------------
#   rdbms        relational databases
#   bi_tool      business-intelligence / dashboard tools
#   cloud        cloud platforms
#   language     general-purpose programming languages
#   big_data     distributed data processing
#   iac          infrastructure-as-code / orchestration
#   protocol     wire/bus/network protocols
#   cad          mechanical/electrical CAD
#   container    containerization / orchestration runtime
#   crm          customer-relationship platforms
#   ml           machine-learning libraries
#   data_platform unified analytics/lakehouse platforms

SKILL_ONTOLOGY: dict[str, dict] = {
    # ---- languages ----------------------------------------------------------
    "python":      {"aliases": ["Python"], "family": "language", "parent": None},
    "c":           {"aliases": ["C"], "family": "language", "parent": None},
    "c++":         {"aliases": ["C++", "Cpp", "CPP"], "family": "language", "parent": None},
    "java":        {"aliases": ["Java"], "family": "language", "parent": None},
    "javascript":  {"aliases": ["JavaScript", "JS", "ECMAScript"], "family": "language", "parent": None},
    "matlab":      {"aliases": ["MATLAB", "Matlab"], "family": "language", "parent": None},

    # ---- relational databases ----------------------------------------------
    "sql":         {"aliases": ["SQL"], "family": "rdbms", "parent": None},
    "postgresql":  {"aliases": ["PostgreSQL", "Postgres", "PostgreSQLDB", "psql"], "family": "rdbms", "parent": None},
    "mysql":       {"aliases": ["MySQL"], "family": "rdbms", "parent": None},

    # ---- BI / dashboards ----------------------------------------------------
    "power bi":    {"aliases": ["Power BI", "PowerBI", "Power-BI"], "family": "bi_tool", "parent": None},
    "tableau":     {"aliases": ["Tableau"], "family": "bi_tool", "parent": None},
    "looker":      {"aliases": ["Looker"], "family": "bi_tool", "parent": None},

    # ---- cloud platforms ----------------------------------------------------
    "aws":         {"aliases": ["AWS", "Amazon Web Services"], "family": "cloud", "parent": None},
    "s3":          {"aliases": ["S3", "Amazon S3"], "family": "cloud", "parent": "aws"},
    "ec2":         {"aliases": ["EC2", "Amazon EC2"], "family": "cloud", "parent": "aws"},
    "azure":       {"aliases": ["Azure", "Microsoft Azure"], "family": "cloud", "parent": None},
    "gcp":         {"aliases": ["GCP", "Google Cloud", "Google Cloud Platform"], "family": "cloud", "parent": None},

    # ---- big data / distributed processing ----------------------------------
    "spark":       {"aliases": ["Spark", "Apache Spark"], "family": "big_data", "parent": None},
    "pyspark":     {"aliases": ["PySpark"], "family": "big_data", "parent": "spark"},
    "databricks":  {"aliases": ["Databricks"], "family": "data_platform", "parent": None},
    "snowflake":   {"aliases": ["Snowflake"], "family": "data_platform", "parent": None},
    "airflow":     {"aliases": ["Airflow", "Apache Airflow"], "family": "iac", "parent": None},

    # ---- iac / orchestration / containers -----------------------------------
    "terraform":   {"aliases": ["Terraform"], "family": "iac", "parent": None},
    "kubernetes":  {"aliases": ["Kubernetes", "k8s", "K8S"], "family": "container", "parent": None},
    "docker":      {"aliases": ["Docker"], "family": "container", "parent": None},

    # ---- ML libraries -------------------------------------------------------
    "scikit-learn": {"aliases": ["scikit-learn", "sklearn", "scikit learn"], "family": "ml", "parent": None},

    # ---- protocols ----------------------------------------------------------
    "rest":        {"aliases": ["REST", "RESTful"], "family": "protocol", "parent": None},
    "mqtt":        {"aliases": ["MQTT"], "family": "protocol", "parent": None},
    "opc":         {"aliases": ["OPC", "OPC-UA", "OPC UA"], "family": "protocol", "parent": None},
    "i2c":         {"aliases": ["I2C", "I²C"], "family": "protocol", "parent": None},
    "tcp/ip":      {"aliases": ["TCP/IP", "TCPIP"], "family": "protocol", "parent": None},

    # ---- CAD / engineering tools --------------------------------------------
    "autocad":     {"aliases": ["AutoCAD"], "family": "cad", "parent": None},
    "solidworks":  {"aliases": ["SolidWorks", "Solid Works"], "family": "cad", "parent": None},
    "siemens nx":  {"aliases": ["Siemens NX", "NX"], "family": "cad", "parent": None},
    "visio":       {"aliases": ["Visio", "Microsoft Visio"], "family": "cad", "parent": None},

    # ---- SaaS / platforms / CRM ---------------------------------------------
    "salesforce":  {"aliases": ["Salesforce"], "family": "crm", "parent": None},
    "bubble.io":   {"aliases": ["Bubble.io", "Bubble"], "family": None, "parent": None},
    "stripe":      {"aliases": ["Stripe"], "family": None, "parent": None},
    "sendgrid":    {"aliases": ["SendGrid"], "family": None, "parent": None},
    "simulink":    {"aliases": ["Simulink"], "family": None, "parent": None},

    # ---- frontend -----------------------------------------------------------
    "react":       {"aliases": ["React", "React.js", "ReactJS"], "family": None, "parent": None},

    # ---- version control ----------------------------------------------------
    "git":         {"aliases": ["Git"], "family": None, "parent": None},
}


# --- alias -> canonical lookup (lowercased) ----------------------------------
# Built once at import. Longest aliases first so multi-word / superset aliases
# win over short embedded ones during text scanning (e.g. "JavaScript" before
# "Java", "Google Cloud Platform" before "Google Cloud").
_ALIAS_TO_CANON: dict[str, str] = {}
for _canon, _entry in SKILL_ONTOLOGY.items():
    _ALIAS_TO_CANON.setdefault(_canon, _canon)
    for _alias in _entry["aliases"]:
        _ALIAS_TO_CANON.setdefault(_alias.lower(), _canon)

# Aliases sorted longest-first for greedy, non-overlapping text scanning.
_ALIASES_BY_LEN: list[str] = sorted(_ALIAS_TO_CANON, key=len, reverse=True)

# A "continuation" char: if one of these sits immediately before or after a
# matched alias, the match is part of a larger token and must be rejected.
# We treat letters, digits, and the symbols that appear *inside* tool names
# (+ # . / -) as continuation characters.
_BOUNDARY = r"(?<![A-Za-z0-9+#./\-])(?:%s)(?![A-Za-z0-9+#./\-])"

# Single combined, case-insensitive pattern. Alternatives are pre-sorted
# longest-first so the regex engine prefers the longer match at each position.
_TERM_PATTERN = re.compile(
    _BOUNDARY % "|".join(re.escape(a) for a in _ALIASES_BY_LEN),
    re.IGNORECASE,
)


def normalize_term(term: str) -> str | None:
    """Map any-case alias or canonical term to its canonical key, else None."""
    if not term:
        return None
    return _ALIAS_TO_CANON.get(term.strip().lower())


def find_terms_in_text(text: str) -> set[str]:
    """Return the set of canonical terms whose alias appears in ``text``.

    Matching is case-insensitive and boundary-aware: a tool name only counts
    when it is not embedded inside a larger token. This blocks false positives
    like ``C`` in "communication", ``Git`` in "digit"/"GitHub", ``REST`` in
    "interest", ``Java`` in "JavaScript", and ``aws`` in "lawsuit".
    """
    if not text:
        return set()
    found: set[str] = set()
    for match in _TERM_PATTERN.finditer(text):
        canon = _ALIAS_TO_CANON.get(match.group(0).lower())
        if canon is not None:
            found.add(canon)
    return found
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest server/tests/test_ontology_terms.py -q`  Expected: PASS (all tests green; word-boundary traps confirmed by `test_no_match_*`).

- [ ] **Step 5: Commit**

```bash
git add server/ontology.py server/tests/__init__.py server/tests/test_ontology_terms.py
git commit -m "$(cat <<'EOF'
Add SKILL_ONTOLOGY with normalize_term and find_terms_in_text

Seed the ontology with the candidate's real tools plus common JD tools,
with families and AWS->S3/EC2 parent links. Boundary-aware matching avoids
false positives on C/Git/REST/Java/aws embedded in larger tokens.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>
EOF
)"
```

### ✅ Task 3: Add `same_family` + `is_transferable` to `server/ontology.py` — DONE (commit b7051a9)

**Files:**
- Modify: `server/ontology.py` (append two functions)
- Test: `server/tests/test_ontology_family.py`

- [ ] **Step 1: Write the failing test**

```python
# server/tests/test_ontology_family.py
"""Tests for same_family and is_transferable.

same_family(a, b): both inputs are canonical keys. True when equal, when they
share a non-None family, or when one is the parent/child of the other.

is_transferable(owned, jd_term): jd_term (canonical) is claimable if the
candidate owns SOME canonical term in the same family as jd_term.
"""
import pytest

from server.ontology import same_family, is_transferable


# --- same_family: identity ---------------------------------------------------

def test_same_family_identical_terms():
    assert same_family("python", "python") is True
    # Even a family-less term is the same family as itself.
    assert same_family("git", "git") is True


# --- same_family: shared non-None family -------------------------------------

def test_same_family_shared_rdbms():
    assert same_family("postgresql", "mysql") is True
    assert same_family("mysql", "sql") is True


def test_same_family_shared_bi_tool():
    assert same_family("tableau", "power bi") is True
    assert same_family("looker", "tableau") is True


def test_same_family_shared_cloud():
    assert same_family("aws", "azure") is True
    assert same_family("gcp", "azure") is True


def test_same_family_shared_language():
    assert same_family("python", "java") is True
    assert same_family("c", "c++") is True


# --- same_family: different families ------------------------------------------

def test_different_families_are_false():
    assert same_family("python", "tableau") is False   # language vs bi_tool
    assert same_family("docker", "mysql") is False      # container vs rdbms
    assert same_family("aws", "python") is False        # cloud vs language


def test_none_family_terms_not_grouped_with_each_other():
    # git (family None) and stripe (family None) must NOT be "same family"
    # just because both families are None.
    assert same_family("git", "stripe") is False
    assert same_family("simulink", "git") is False


# --- same_family: parent / child ---------------------------------------------

def test_parent_child_is_same_family():
    # s3's parent is aws; even reasoning purely by lineage they are related.
    assert same_family("aws", "s3") is True
    assert same_family("s3", "aws") is True
    assert same_family("aws", "ec2") is True
    assert same_family("ec2", "aws") is True


def test_pyspark_child_of_spark():
    assert same_family("spark", "pyspark") is True
    assert same_family("pyspark", "spark") is True


def test_siblings_under_same_parent_share_family():
    # s3 and ec2 are both cloud family AND siblings under aws.
    assert same_family("s3", "ec2") is True


# --- is_transferable ---------------------------------------------------------

def test_transferable_directly_owned():
    assert is_transferable({"postgresql"}, "postgresql") is True


def test_transferable_within_rdbms_family():
    # Owns MySQL; JD wants PostgreSQL -> transferable (same rdbms family).
    assert is_transferable({"mysql"}, "postgresql") is True


def test_transferable_within_bi_family():
    # Owns Tableau; JD wants Looker -> transferable (same bi_tool family).
    assert is_transferable({"tableau"}, "looker") is True


def test_transferable_within_cloud_family():
    # Owns AWS; JD wants Azure -> transferable (same cloud family).
    assert is_transferable({"aws"}, "azure") is True


def test_transferable_via_parent_child():
    # Owns AWS; JD wants S3 (a child of AWS) -> transferable.
    assert is_transferable({"aws"}, "s3") is True
    # Owns S3; JD wants AWS -> transferable upward too.
    assert is_transferable({"s3"}, "aws") is True


def test_not_transferable_cross_family():
    # Owns Python; JD wants Tableau -> NOT transferable.
    assert is_transferable({"python"}, "tableau") is False


def test_not_transferable_for_family_none_unless_owned():
    # JD wants git (family None). Only literal ownership counts.
    assert is_transferable({"docker"}, "git") is False
    assert is_transferable({"git"}, "git") is True


def test_transferable_scans_whole_owned_set():
    owned = {"python", "docker", "mysql"}
    # PostgreSQL claimable through mysql buried in the set.
    assert is_transferable(owned, "postgresql") is True
    # Tableau not claimable from any of these.
    assert is_transferable(owned, "tableau") is False


def test_transferable_empty_owned_set():
    assert is_transferable(set(), "postgresql") is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest server/tests/test_ontology_family.py -q`  Expected: FAIL with `ImportError: cannot import name 'same_family' from 'server.ontology'` (functions not yet defined).

- [ ] **Step 3: Append `same_family` and `is_transferable` to `server/ontology.py`**

Add at the end of `server/ontology.py`:

```python
def same_family(a: str, b: str) -> bool:
    """True if two canonical terms are related.

    Related means any of:
      * identical terms;
      * they share the same non-None ``family``;
      * one is the direct ``parent`` of the other.

    Two terms whose families are both ``None`` are NOT grouped together (a
    shared ``None`` is the absence of a family, not a shared family). Unknown
    terms (not in the ontology) are only ever equal to themselves.
    """
    if a == b:
        return True

    ea = SKILL_ONTOLOGY.get(a)
    eb = SKILL_ONTOLOGY.get(b)
    if ea is None or eb is None:
        return False

    fam_a = ea["family"]
    fam_b = eb["family"]
    if fam_a is not None and fam_a == fam_b:
        return True

    # Direct parent/child link in either direction.
    if ea["parent"] == b or eb["parent"] == a:
        return True

    return False


def is_transferable(owned: set[str], jd_term: str) -> bool:
    """True if ``jd_term`` (canonical) is claimable from the ``owned`` set.

    A JD requirement is transferable when the candidate owns at least one
    canonical term in the same family (per :func:`same_family`) as the JD
    term. Direct ownership is the trivial case (``same_family(x, x)``), so a
    literally-owned term always returns True.
    """
    return any(same_family(o, jd_term) for o in owned)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest server/tests/test_ontology_family.py server/tests/test_ontology_terms.py -q`  Expected: PASS (both files green; Task 2 still passes after the append).

- [ ] **Step 5: Commit**

```bash
git add server/ontology.py server/tests/test_ontology_family.py
git commit -m "$(cat <<'EOF'
Add same_family and is_transferable to ontology

same_family relates terms by identity, shared non-None family, or
parent/child link; None families are never grouped. is_transferable lets a
JD requirement be claimed via any same-family owned tool (e.g. MySQL->Postgres,
Tableau->Looker, AWS->Azure, AWS->S3).

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### ✅ Task 4: `build_candidate_skills` + `evidence_strength` (pure Python) — DONE (commit f3fa761)

**Files:**
- Create: `C:\Users\you\Desktop\tailored-cv-generator\server\coverage.py`
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_coverage_evidence.py`

- [ ] **Step 1: Write the failing test**
```python
# server/tests/test_coverage_evidence.py
"""Tests for the pure-Python evidence functions in coverage.py.

build_candidate_skills delegates to ontology.find_terms_in_text over the
WHOLE master CV (prose included), so it must surface every canonical term
whose alias appears anywhere in the text.

evidence_strength is the share of cv_terms (the terms the generator put on the
tailored CV) that are verbatim-supported by the candidate's master CV. It is
computed in Python here, NOT self-reported by the generator.
"""
import math

from server.coverage import build_candidate_skills, evidence_strength


def test_build_candidate_skills_finds_terms_across_prose():
    master = (
        "# Jane Doe\n"
        "Recent statistics grad. Built dashboards in Power BI and wrote "
        "SQL queries against Postgres. Comfortable with Python for analysis.\n"
        "Hobbies: hiking."
    )
    skills = build_candidate_skills(master)
    assert isinstance(skills, set)
    # Every returned term is a canonical key (lower-case, normalized).
    assert all(t == t.lower() for t in skills)
    # Terms whose aliases appear in the prose are surfaced.
    assert {"python", "sql", "power bi"}.issubset(skills)
    # A tool never mentioned is absent.
    assert "terraform" not in skills


def test_build_candidate_skills_empty_text_is_empty_set():
    assert build_candidate_skills("") == set()


def test_evidence_strength_full_support_is_one():
    candidate = {"python", "sql", "power bi"}
    cv_terms = {"python", "sql"}
    assert evidence_strength(cv_terms, candidate) == 1.0


def test_evidence_strength_partial_support():
    candidate = {"python", "sql"}
    cv_terms = {"python", "sql", "terraform", "go"}
    # 2 of 4 cv_terms are backed by the master CV.
    assert math.isclose(evidence_strength(cv_terms, candidate), 0.5)


def test_evidence_strength_no_support_is_zero():
    candidate = {"python"}
    cv_terms = {"terraform", "go"}
    assert evidence_strength(cv_terms, candidate) == 0.0


def test_evidence_strength_empty_cv_terms_is_one():
    # Nothing claimed => nothing unsupported => perfect (vacuous) evidence.
    assert evidence_strength(set(), {"python"}) == 1.0


def test_evidence_strength_return_type_is_float_in_unit_interval():
    val = evidence_strength({"python", "go"}, {"python"})
    assert isinstance(val, float)
    assert 0.0 <= val <= 1.0
```
- [ ] **Step 2: Run test to verify it fails**
Run: `cd C:\Users\you\Desktop\tailored-cv-generator && python -m pytest server/tests/test_coverage_evidence.py -q`  Expected: FAIL with `ModuleNotFoundError: No module named 'server.coverage'` (the module does not exist yet).

- [ ] **Step 3: Create `server/coverage.py` with the two pure-Python functions**
```python
# server/coverage.py
"""JD-coverage scoring helpers.

This module is the analytical core behind the "JD coverage" label (never
"fit"/"match"/"hire probability"). It has three responsibilities:

  1. build_candidate_skills  — what the candidate verifiably owns (from master CV)
  2. extract_requirements    — what a job demands           (LLM, temp 0)
  3. evidence_strength /     — how well a tailored CV covers the job, scored in
     score_coverage            Python so the number is auditable, not self-reported.

Tasks 4 (this step), 5 (extract_requirements) and 6 (score_coverage) build it up.
"""
from __future__ import annotations

from typing import Set

from server.ontology import find_terms_in_text


def build_candidate_skills(master_cv_text: str) -> Set[str]:
    """Return the set of canonical terms the candidate verifiably owns.

    Runs the ontology's alias matcher over the ENTIRE master CV — including
    prose summary, bullets and skills lists — so a tool only mentioned in a
    sentence ("wrote SQL queries") still counts as owned evidence.
    """
    if not master_cv_text:
        return set()
    return find_terms_in_text(master_cv_text)


def evidence_strength(cv_terms: Set[str], candidate_skills: Set[str]) -> float:
    """Share (0..1) of cv_terms verbatim-supported by the master CV.

    cv_terms        — canonical terms the generator placed on the tailored CV.
    candidate_skills — canonical terms actually owned (build_candidate_skills).

    A high value means the CV claims little it cannot back up. Empty cv_terms is
    vacuously perfect (1.0): nothing was claimed, so nothing is unsupported.
    This is computed here in Python — the generator never self-reports it.
    """
    if not cv_terms:
        return 1.0
    supported = sum(1 for t in cv_terms if t in candidate_skills)
    return supported / len(cv_terms)
```
- [ ] **Step 4: Run test to verify it passes**
Run: `cd C:\Users\you\Desktop\tailored-cv-generator && python -m pytest server/tests/test_coverage_evidence.py -q`  Expected: PASS (6 passed).

- [ ] **Step 5: Commit**
```bash
git add server/coverage.py server/tests/test_coverage_evidence.py
git commit -m "$(cat <<'EOF'
Add coverage.build_candidate_skills + evidence_strength

Pure-Python evidence layer for JD-coverage scoring. Candidate skills are
derived from the full master CV via the ontology matcher; evidence_strength
is the auditable share of claimed CV terms the master actually supports.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### ✅ Task 5: `extract_requirements` (gpt-5-nano, temp 0, strict JSON) — DONE (commit 381d74a)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\coverage.py`
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_extract_requirements.py`

- [ ] **Step 1: Write the failing test**
```python
# server/tests/test_extract_requirements.py
"""Tests for coverage.extract_requirements.

The function asks gpt-5-nano (temperature 0) to read a JD and return a strict
JSON object: {"must_haves":[...], "nice_to_haves":[...], "disqualifiers":[...]}.

No network: the conftest `fake_client` fixture stands in for the OpenAI client.
We program its canned response and then assert the function parses it into the
exact contract shape and forwards the right call kwargs (model + temp 0).
"""
import json

import pytest

from server.coverage import extract_requirements


CANNED = {
    "must_haves": ["Python", "SQL"],
    "nice_to_haves": ["Power BI"],
    "disqualifiers": ["10+ years experience"],
}


def test_extract_requirements_parses_strict_json(fake_client):
    fake_client.set_response(json.dumps(CANNED))
    reqs = extract_requirements("Need Python and SQL. 10+ years required.", fake_client)
    assert reqs == CANNED


def test_extract_requirements_uses_nano_at_temp_zero(fake_client):
    fake_client.set_response(json.dumps(CANNED))
    extract_requirements("some jd", fake_client)
    call = fake_client.last_call
    assert call["model"] == "gpt-5-nano"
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
```
- [ ] **Step 2: Run test to verify it fails**
Run: `cd C:\Users\you\Desktop\tailored-cv-generator && python -m pytest server/tests/test_extract_requirements.py -q`  Expected: FAIL with `ImportError: cannot import name 'extract_requirements' from 'server.coverage'` (function not defined yet).

- [ ] **Step 3: Add `extract_requirements` to `server/coverage.py`**
```python
# --- append to server/coverage.py ---

import json
from typing import Dict

_REQ_KEYS = ("must_haves", "nice_to_haves", "disqualifiers")

_REQ_PROMPT = """You extract structured requirements from a job description.

Return RAW JSON only, no markdown fences, with EXACTLY these three keys:
{{"must_haves": [...], "nice_to_haves": [...], "disqualifiers": [...]}}

- must_haves: hard skills/tools/qualifications the role clearly requires.
- nice_to_haves: skills described as preferred, bonus, or a plus.
- disqualifiers: hard gates that, if unmet, make the candidate ineligible
  (e.g. "10+ years experience", "active security clearance", "on-site only").

Use short canonical names for skills (e.g. "Python", "SQL", "Power BI"),
not full sentences. If a category is empty, return an empty list for it.

JOB DESCRIPTION:
{jd}"""


def _strip_fence(text: str) -> str:
    """Remove a leading/trailing ```json ... ``` fence if the model added one."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1] if "\n" in t else t[3:]
        if t.endswith("```"):
            t = t[: -3]
    return t.strip()


def extract_requirements(jd_text: str, client) -> Dict[str, list]:
    """Ask gpt-5-nano (temp 0) for the JD's must/nice/disqualifier requirements.

    Always returns the three-key contract shape with list values, even if the
    model omits keys or emits unparseable text (then all lists are empty).
    `client` is injected (the sync OpenAI client in production, a fake in tests).
    """
    resp = client.chat.completions.create(
        model="gpt-5-nano",
        temperature=0,
        messages=[{"role": "user", "content": _REQ_PROMPT.format(jd=jd_text)}],
    )
    raw = resp.choices[0].message.content or ""
    try:
        data = json.loads(_strip_fence(raw))
    except (json.JSONDecodeError, ValueError):
        data = {}

    out: Dict[str, list] = {}
    for key in _REQ_KEYS:
        val = data.get(key, []) if isinstance(data, dict) else []
        out[key] = list(val) if isinstance(val, (list, tuple)) else []
    return out
```
- [ ] **Step 4: Run test to verify it passes**
Run: `cd C:\Users\you\Desktop\tailored-cv-generator && python -m pytest server/tests/test_extract_requirements.py -q`  Expected: PASS (5 passed).

- [ ] **Step 5: Commit**
```bash
git add server/coverage.py server/tests/test_extract_requirements.py
git commit -m "$(cat <<'EOF'
Add coverage.extract_requirements (gpt-5-nano, temp 0)

Parses a JD into strict {must_haves, nice_to_haves, disqualifiers} JSON.
Defensive: strips markdown fences, tolerates missing keys and unparseable
output by always returning the three-key contract shape with list values.
Client is injected so tests run fully offline via the fake_client fixture.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### ✅ Task 6: `score_coverage` + `WEIGHTS` + `DISQUALIFIER_CAP` (pure Python) — DONE (commit e2c3573; `_coverage_ratio` corrected vs plan to label matched/missing with the JD's own term so the "postgres" test passes)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\coverage.py`
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_score_coverage.py`

- [ ] **Step 1: Write the failing test**
```python
# server/tests/test_score_coverage.py
"""Tests for coverage.score_coverage — the pure-Python JD-coverage scorer.

Contract:
  score_coverage(reqs, cv_terms, candidate_skills) ->
    {"score": int 0-100,
     "components": {"must_have":float,"nice_to_have":float,"title":float,"evidence":float},
     "matched":[...], "missing":[...], "disqualifiers_unmet":[...]}

Coverage of must/nice requirements is decided through the ontology
(normalize + same-family), so a JD asking for "Postgres" is satisfied by an
owned "SQL"-family term, but a Terraform/Go JD against a Python/SQL CV is not.

The weighted sum (WEIGHTS) yields 0-100. THEN, separately, an unmet hard
requirement applies the DISQUALIFIER_CAP. We assert a sensible spread:
a Python/SQL/Power BI JD scores high, a Terraform/Go JD scores low, and an
unmet disqualifier caps the score at DISQUALIFIER_CAP.
"""
from server.coverage import score_coverage, WEIGHTS, DISQUALIFIER_CAP


# Candidate genuinely owns these (would come from build_candidate_skills).
OWNED = {"python", "sql", "power bi", "excel", "statistics"}


def _reqs(must, nice=None, disq=None):
    return {
        "must_haves": must,
        "nice_to_haves": nice or [],
        "disqualifiers": disq or [],
    }


def test_weights_and_cap_constants():
    assert WEIGHTS == {
        "must_have": 0.55, "nice_to_have": 0.20, "title": 0.10, "evidence": 0.10
    }
    assert DISQUALIFIER_CAP == 49


def test_return_shape_is_complete():
    reqs = _reqs(["Python", "SQL"])
    res = score_coverage(reqs, {"python", "sql"}, OWNED)
    assert set(res.keys()) == {
        "score", "components", "matched", "missing", "disqualifiers_unmet"
    }
    assert set(res["components"].keys()) == {
        "must_have", "nice_to_have", "title", "evidence"
    }
    assert isinstance(res["score"], int)
    assert 0 <= res["score"] <= 100


def test_high_coverage_python_sql_powerbi_scores_high():
    reqs = _reqs(["Python", "SQL", "Power BI"], nice=["Excel"])
    cv_terms = {"python", "sql", "power bi", "excel"}
    res = score_coverage(reqs, cv_terms, OWNED)
    assert res["score"] >= 80
    assert res["components"]["must_have"] == 1.0
    assert set(res["matched"]) >= {"python", "sql", "power bi"}
    assert res["missing"] == []
    assert res["disqualifiers_unmet"] == []


def test_low_coverage_terraform_go_scores_low():
    reqs = _reqs(["Terraform", "Go", "Kubernetes"])
    # CV claims nothing relevant; candidate owns none of these either.
    res = score_coverage(reqs, set(), OWNED)
    assert res["score"] <= 30
    assert res["components"]["must_have"] == 0.0
    assert set(res["missing"]) == {"terraform", "go", "kubernetes"}
    assert res["matched"] == []


def test_high_beats_low_spread():
    high = score_coverage(
        _reqs(["Python", "SQL", "Power BI"]),
        {"python", "sql", "power bi"}, OWNED,
    )["score"]
    low = score_coverage(
        _reqs(["Terraform", "Go", "Kubernetes"]),
        set(), OWNED,
    )["score"]
    assert high - low >= 40


def test_transferable_family_term_counts_as_covered():
    # JD wants "Postgres"; ontology puts Postgres in the SQL family, which the
    # candidate owns -> must_have coverage should credit it.
    reqs = _reqs(["Postgres"])
    res = score_coverage(reqs, {"sql"}, OWNED)
    assert res["components"]["must_have"] == 1.0
    assert "postgres" in res["matched"]


def test_unmet_disqualifier_caps_score():
    # Strong coverage that would otherwise score high...
    reqs = _reqs(
        ["Python", "SQL", "Power BI"],
        disq=["active security clearance"],
    )
    cv_terms = {"python", "sql", "power bi"}
    res = score_coverage(reqs, cv_terms, OWNED)
    # ...is capped because the hard requirement is unmet.
    assert res["disqualifiers_unmet"] == ["active security clearance"]
    assert res["score"] <= DISQUALIFIER_CAP


def test_no_disqualifiers_means_no_cap():
    reqs = _reqs(["Python", "SQL", "Power BI"])
    res = score_coverage(reqs, {"python", "sql", "power bi"}, OWNED)
    assert res["disqualifiers_unmet"] == []
    assert res["score"] > DISQUALIFIER_CAP


def test_empty_must_haves_does_not_crash():
    # No must-haves -> must_have component is treated as fully covered (1.0),
    # so an empty-requirement JD does not divide by zero.
    reqs = _reqs([], nice=["Excel"])
    res = score_coverage(reqs, {"excel"}, OWNED)
    assert res["components"]["must_have"] == 1.0
    assert 0 <= res["score"] <= 100
```
- [ ] **Step 2: Run test to verify it fails**
Run: `cd C:\Users\you\Desktop\tailored-cv-generator && python -m pytest server/tests/test_score_coverage.py -q`  Expected: FAIL with `ImportError: cannot import name 'score_coverage' from 'server.coverage'` (function and constants not defined yet).

- [ ] **Step 3: Add `WEIGHTS`, `DISQUALIFIER_CAP`, and `score_coverage` to `server/coverage.py`**
```python
# --- append to server/coverage.py ---

from server.ontology import normalize_term, is_transferable

# Component weights for the weighted sum. TBD/tunable.
WEIGHTS = {"must_have": 0.55, "nice_to_have": 0.20, "title": 0.10, "evidence": 0.10}

# One unmet hard requirement caps the final score at this value. TBD/tunable.
# NOTE: the cap is a separate operation from any penalty — here it is applied
# as a hard ceiling via min(), independent of the weighted sum below.
DISQUALIFIER_CAP = 49


def _covered(jd_term: str, cv_terms: Set[str], candidate_skills: Set[str]) -> bool:
    """Is a single JD requirement satisfied by the tailored CV?

    A requirement is covered when its canonical form is present on the CV
    directly, OR is claimable from an owned same-family term (transferable
    tool rule), OR a same-family term actually appears on the CV.
    """
    canon = normalize_term(jd_term)
    if canon is None:
        # Unknown to the ontology: only a literal lower-case match can cover it.
        return jd_term.strip().lower() in cv_terms
    if canon in cv_terms:
        return True
    if is_transferable(candidate_skills, canon):
        return True
    # Same-family term present directly on the CV also covers it.
    return any(
        (cv := normalize_term(t)) is not None and _same_family_safe(cv, canon)
        for t in cv_terms
    )


def _same_family_safe(a: str, b: str) -> bool:
    from server.ontology import same_family
    return same_family(a, b)


def _coverage_ratio(req_terms, cv_terms, candidate_skills):
    """Fraction of a requirement list that is covered. Empty list -> 1.0."""
    canon_reqs = [normalize_term(t) or t.strip().lower() for t in req_terms]
    if not canon_reqs:
        return 1.0, [], []
    matched, missing = [], []
    for raw, canon in zip(req_terms, canon_reqs):
        if _covered(raw, cv_terms, candidate_skills):
            matched.append(canon)
        else:
            missing.append(canon)
    return len(matched) / len(canon_reqs), matched, missing


def score_coverage(reqs: Dict, cv_terms: Set[str], candidate_skills: Set[str]) -> Dict:
    """Compute the JD-coverage score (0-100) for a tailored CV against a JD.

    Steps, in order:
      1. must_have / nice_to_have coverage ratios via the ontology
         (normalize + same-family + transferable-tool rule).
      2. title component — placeholder 0.0 (JD title not threaded here yet).
      3. evidence component — share of cv_terms backed by the master CV.
      4. weighted sum (WEIGHTS) -> 0-100  (the raw, pre-cap score).
      5. SEPARATELY, if any hard requirement is unmet, apply DISQUALIFIER_CAP
         as a ceiling. (Penalty and cap are intentionally distinct operations;
         only the cap is wired up here — penalty is reserved/tunable.)

    Returns the full contract dict. Label this number "JD coverage" upstream,
    never "fit"/"match"/"hire probability".
    """
    must_ratio, must_matched, must_missing = _coverage_ratio(
        reqs.get("must_haves", []), cv_terms, candidate_skills
    )
    nice_ratio, nice_matched, nice_missing = _coverage_ratio(
        reqs.get("nice_to_haves", []), cv_terms, candidate_skills
    )

    # title: not threaded into this signature yet; 0.0 placeholder is acceptable.
    title_component = 0.0
    # evidence: how much of what the CV claims the master actually supports.
    evidence_component = evidence_strength(cv_terms, candidate_skills)

    components = {
        "must_have": must_ratio,
        "nice_to_have": nice_ratio,
        "title": title_component,
        "evidence": evidence_component,
    }

    # 4. Weighted sum -> raw 0-100 score.
    raw = (
        WEIGHTS["must_have"]    * components["must_have"]
        + WEIGHTS["nice_to_have"] * components["nice_to_have"]
        + WEIGHTS["title"]        * components["title"]
        + WEIGHTS["evidence"]     * components["evidence"]
    )
    score = round(raw * 100)

    # 5. Disqualifier handling — a SEPARATE operation from the weighted sum.
    #    Any hard requirement not covered by the CV is "unmet".
    disq_unmet = [
        (normalize_term(d) or d)
        for d in reqs.get("disqualifiers", [])
        if not _covered(d, cv_terms, candidate_skills)
    ]
    if disq_unmet:
        # CAP: hard ceiling via min(). (A multiplicative PENALTY would be a
        # distinct, additional knob — deliberately not applied here.)
        score = min(score, DISQUALIFIER_CAP)

    return {
        "score": int(max(0, min(100, score))),
        "components": components,
        "matched": must_matched + nice_matched,
        "missing": must_missing + nice_missing,
        "disqualifiers_unmet": disq_unmet,
    }
```
- [ ] **Step 4: Run test to verify it passes**
Run: `cd C:\Users\you\Desktop\tailored-cv-generator && python -m pytest server/tests/test_score_coverage.py -q`  Expected: PASS (9 passed).

- [ ] **Step 5: Commit**
```bash
git add server/coverage.py server/tests/test_score_coverage.py
git commit -m "$(cat <<'EOF'
Add coverage.score_coverage with WEIGHTS + DISQUALIFIER_CAP

Pure-Python JD-coverage scorer: must/nice coverage via ontology normalize +
same-family + transferable-tool rule, placeholder title component, evidence
component from evidence_strength, weighted to 0-100. Disqualifier cap applied
separately as a min() ceiling (penalty kept distinct). Verified spread:
Python/SQL/Power BI scores high, Terraform/Go low, unmet disqualifier caps.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>
EOF
)"
```
```

---

### ✅ Task 7: Banned-token detection in `server/text_filters.py` — DONE (commit c98d86c)

**Files:**
- Create: `C:\Users\you\Desktop\tailored-cv-generator\server\text_filters.py`
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_text_filters.py`

- [ ] **Step 1: Write the failing test**
```python
# C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_text_filters.py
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
```

- [ ] **Step 2: Run test to verify it fails**
Run: `python -m pytest server/tests/test_text_filters.py -q`  Expected: FAIL with `ModuleNotFoundError: No module named 'server.text_filters'` (module does not exist yet).

- [ ] **Step 3: Implement `BANNED_TOKENS`, `TOKEN_EXCEPTIONS`, `find_banned`**
```python
# C:\Users\you\Desktop\tailored-cv-generator\server\text_filters.py
"""Resume booster-word detection and LLM proofreading.

`find_banned` is a *prompt-assist + post-check* helper: the generator is told
to avoid these tokens, and after generation we surface any that slipped through.
It deliberately does NOT trigger an unbounded regenerate loop — the caller
decides what to do with the returned list (e.g. one targeted rewrite pass).
"""
import re
from typing import List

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
```

- [ ] **Step 4: Run test to verify it passes**
Run: `python -m pytest server/tests/test_text_filters.py -q`  Expected: PASS (all banned-token tests green).

- [ ] **Step 5: Commit**
```bash
git add server/text_filters.py server/tests/test_text_filters.py
git commit -m "Add banned-token detection to text_filters

BANNED_TOKENS / TOKEN_EXCEPTIONS / find_banned: word-boundary,
case-insensitive, exception-aware booster-word post-check helper.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 8: LLM proofread pass in `server/text_filters.py` — DONE (commit c88472f)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\text_filters.py` (add `proofread`)
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_text_filters.py` (add proofread tests)

- [ ] **Step 1: Write the failing test**
```python
# Append to C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_text_filters.py

from server.text_filters import proofread


def test_proofread_calls_gpt_4_1_mini_temp_0(fake_client):
    # fake_client (from conftest.py) records the last call and returns a
    # canned completion. We assert model + temperature wiring, not content.
    fake_client.set_response("Corrected text.")

    out = proofread("teh quick borwn fox", fake_client)

    assert out == "Corrected text."
    call = fake_client.last_call
    assert call["model"] == "gpt-4.1-mini"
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
```

This assumes the `fake_client` fixture in `conftest.py` exposes a sync `chat.completions.create(...)` that records each call into `fake_client.calls` (with the last available as `fake_client.last_call`, a dict carrying `model`, `temperature`, `messages`) and returns an object whose `.choices[0].message.content` is the value set via `fake_client.set_response(...)`.

- [ ] **Step 2: Run test to verify it fails**
Run: `python -m pytest server/tests/test_text_filters.py -q -k proofread`  Expected: FAIL with `ImportError: cannot import name 'proofread' from 'server.text_filters'` (function not defined yet).

- [ ] **Step 3: Implement `proofread`**
```python
# Append to C:\Users\you\Desktop\tailored-cv-generator\server\text_filters.py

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
        model="gpt-4.1-mini",
        temperature=0,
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
```

- [ ] **Step 4: Run test to verify it passes**
Run: `python -m pytest server/tests/test_text_filters.py -q`  Expected: PASS (Task 7 and Task 8 tests all green).

- [ ] **Step 5: Commit**
```bash
git add server/text_filters.py server/tests/test_text_filters.py
git commit -m "Add conservative LLM proofread pass to text_filters

proofread(text, client): gpt-4.1-mini at temp 0, fixes only real
spelling/grammar while preserving meaning + keywords; falls back to
input on empty completion. Tested via monkeypatched fake_client.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 9: Extend Settings model with two-slider fields + `resolve_levels` legacy mapping — DONE (commit ccc8138)

**Files:**
- Modify: `server/server.py:12` (add `Tuple` to typing import)
- Modify: `server/server.py:93-103` (Settings model fields)
- Modify: `server/server.py:103` (insert `resolve_levels` after the Settings class, before `GroupRequest` at line 105)
- Test: `server/tests/test_settings_levels.py`

- [ ] **Step 1: Write the failing test**

```python
# server/tests/test_settings_levels.py
"""Tests for the two-slider Settings fields and resolve_levels() legacy mapping.

Contract:
  Settings ADDS:
    keyword_level: int = 2   (0 Conservative / 1 Balanced / 2 Aggressive; default Aggressive)
    twist_level:   int = 2   (cap 0..3; default 2; level 3 reachable only via explicit control)
    pages: str = "1"         ("1" | "2" | "auto")
    references_line: bool = False
    embellishment: Optional[str] = None   (LEGACY)
  resolve_levels(s) -> (keyword_level, twist_level):
    - If embellishment is set AND new ints are at defaults -> map legacy:
        low->(0,1)  medium->(1,2)  high->(2,2)
    - Legacy NEVER yields twist_level 3.
    - If the new ints are non-default, they WIN over legacy.
"""
from server.server import Settings, resolve_levels


# ---- new field defaults --------------------------------------------------

def test_new_fields_have_contract_defaults():
    s = Settings()
    assert s.keyword_level == 2
    assert s.twist_level == 2
    assert s.pages == "1"
    assert s.references_line is False
    assert s.embellishment is None


def test_existing_fields_still_present():
    s = Settings()
    assert s.linkedin is True
    assert s.github is True
    assert s.courses is False
    assert s.projects is False
    assert s.certifications is True
    assert s.cover_letter is True
    assert s.pre_match is False
    assert s.post_match is False
    assert s.bullets is None


def test_pages_accepts_valid_values():
    assert Settings(pages="1").pages == "1"
    assert Settings(pages="2").pages == "2"
    assert Settings(pages="auto").pages == "auto"


# ---- default (no legacy, new ints untouched) -----------------------------

def test_resolve_default_returns_new_int_defaults():
    # embellishment is None, ints at defaults -> ints pass through unchanged
    s = Settings()
    assert resolve_levels(s) == (2, 2)


# ---- legacy mapping (embellishment set, ints at defaults) ----------------

def test_resolve_legacy_low():
    s = Settings(embellishment="low")
    assert resolve_levels(s) == (0, 1)


def test_resolve_legacy_medium():
    s = Settings(embellishment="medium")
    assert resolve_levels(s) == (1, 2)


def test_resolve_legacy_high():
    s = Settings(embellishment="high")
    assert resolve_levels(s) == (2, 2)


def test_legacy_never_yields_twist_3():
    # No legacy value may produce twist_level 3.
    for level in ("low", "medium", "high"):
        _, twist = resolve_levels(Settings(embellishment=level))
        assert twist != 3


def test_resolve_legacy_unknown_value_falls_back_to_defaults():
    # An unrecognized legacy string must not crash; ints win.
    s = Settings(embellishment="extreme")
    assert resolve_levels(s) == (2, 2)


# ---- new ints win over legacy when non-default ---------------------------

def test_new_ints_win_over_legacy_when_non_default():
    # embellishment="low" would map to (0,1), but explicit ints override it.
    s = Settings(embellishment="low", keyword_level=1, twist_level=3)
    assert resolve_levels(s) == (1, 3)


def test_partial_override_keyword_only_disables_legacy():
    # keyword_level non-default (1) -> "new ints win" path; legacy ignored entirely.
    s = Settings(embellishment="high", keyword_level=1)
    # twist_level stays at its default 2 because we are on the ints-win path.
    assert resolve_levels(s) == (1, 2)


def test_partial_override_twist_only_disables_legacy():
    s = Settings(embellishment="low", twist_level=3)
    assert resolve_levels(s) == (2, 3)


# ---- explicit-control twist 3 reachable via new ints ---------------------

def test_twist_3_reachable_via_explicit_int():
    s = Settings(twist_level=3)
    assert resolve_levels(s) == (2, 3)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd C:\Users\you\Desktop\tailored-cv-generator\server && python -m pytest server/tests/test_settings_levels.py -q`
Expected: FAIL — collection/import error or AttributeError: `cannot import name 'resolve_levels' from 'server.server'` (function does not exist yet), and `Settings()` lacks `keyword_level`/`twist_level`/`pages`/`references_line` while `embellishment` still defaults to `"medium"` instead of `None`.

- [ ] **Step 3: Implement the Settings field changes and `resolve_levels`**

First, extend the typing import at `server/server.py:12`:

```python
from typing import List, Optional, Tuple
```

Replace the Settings class body at `server/server.py:93-103`:

```python
class Settings(BaseModel):
    linkedin: bool = True
    github: bool = True
    courses: bool = False
    projects: bool = False
    certifications: bool = True
    cover_letter: bool = True
    pre_match: bool = False
    post_match: bool = False
    bullets: Optional[int] = None
    # Two-slider model (Spec A-series). keyword_level: 0 Conservative / 1 Balanced /
    # 2 Aggressive. twist_level: 0..3; level 3 is the explicit-only ceiling and is
    # never produced by the legacy mapping. pages: "1" | "2" | "auto".
    keyword_level: int = 2
    twist_level: int = 2
    pages: str = "1"
    references_line: bool = False
    embellishment: Optional[str] = None  # LEGACY: low | medium | high (mapped by resolve_levels)
```

Insert `resolve_levels` immediately after the Settings class (between the `Settings` class and `class GroupRequest`, i.e. at what was line 104):

```python
# Default values for the new two-slider ints. If a request leaves BOTH of these
# at their defaults while supplying the legacy `embellishment` string, we honor
# the legacy mapping. If either int is non-default, the ints win and legacy is
# ignored entirely.
_KEYWORD_DEFAULT = 2
_TWIST_DEFAULT = 2

# Legacy embellishment -> (keyword_level, twist_level). Legacy NEVER yields
# twist_level 3 (the explicit-only ceiling).
_LEGACY_LEVEL_MAP = {
    "low": (0, 1),
    "medium": (1, 2),
    "high": (2, 2),
}


def resolve_levels(s: Settings) -> Tuple[int, int]:
    """Resolve the effective (keyword_level, twist_level) for a request.

    Precedence:
      1. If the new int sliders are non-default, they win outright and the legacy
         `embellishment` field is ignored.
      2. Otherwise, if `embellishment` is set, map it via _LEGACY_LEVEL_MAP.
         An unrecognized legacy string falls back to the int defaults.
      3. Otherwise, return the int values as-is (the defaults).

    The legacy path can never produce twist_level 3 by construction.
    """
    ints_at_default = (
        s.keyword_level == _KEYWORD_DEFAULT and s.twist_level == _TWIST_DEFAULT
    )
    if s.embellishment is not None and ints_at_default:
        return _LEGACY_LEVEL_MAP.get(
            s.embellishment.lower(), (_KEYWORD_DEFAULT, _TWIST_DEFAULT)
        )
    return (s.keyword_level, s.twist_level)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd C:\Users\you\Desktop\tailored-cv-generator\server && python -m pytest server/tests/test_settings_levels.py -q`
Expected: PASS (14 passed)

- [ ] **Step 5: Commit**

```bash
git add server/server.py server/tests/test_settings_levels.py
git commit -m "Add two-slider Settings fields and resolve_levels legacy mapping

Add keyword_level/twist_level/pages/references_line to Settings and make
embellishment an Optional legacy field. resolve_levels() maps low/medium/high
to (0,1)/(1,2)/(2,2); legacy never yields twist 3, and non-default ints win.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 10: Rewrite Guidelines.md rules 7, 8, and 11 into the human-tone ruleset — DONE (commit ae9d2c8; controller edit)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\Guidelines.md:22-23,26`
- Test: none (pure-text edit — verified by grep)

- [ ] **Step 1: Show the EXACT new text to write**

Replace the existing rule 7 (line 22):

```
7. **Bullet length: 10–12 words per bullet. Hard limit.** One short sentence. No sub-clauses, no em-dashes, no parenthetical lists. If it reads past 12 words, cut it.
```

with this human-tone rule 7:

```
7. **Bullet phrasing — write like a person, not a template.** Use plain verbs (built, wrote, set up, fixed, ran, measured, shipped) over inflated ones. Vary sentence structure and length across the list so the bullets do not read as one rubber-stamped pattern; a short bullet next to a slightly longer one is good. At most **one subordinate clause** per bullet — if a second idea wants in, split it or drop it. Use **numbers only where a real, defensible figure exists** in the master CV; never invent metrics to look quantified. Prefer **concrete nouns** (the actual tool, dataset, board, endpoint) over abstract category words. Keep the register **mild and factual** — no hype, no adjectives praising the work itself.
```

Replace the existing rule 8 (line 23):

```
8. **Summary: one sentence, 20 words maximum.** Format like "Recent [degree] grad looking to break into [field] with hands-on experience in [key skill] and [key skill]." Tailor the field and highlighted skills directly to what the job postings ask for. Never a generic phrase.
```

with this human-tone rule 8:

```
8. **Summary: one short sentence, around 20 words.** State the **degree and field**, then **two real tools** drawn from the master CV that match the target jobs — e.g. "Mechatronics engineering graduate who builds data tooling in Python and SQL." Do **not** write "looking to break into", "passionate", "aspiring", "eager", "motivated", or any trait/character adjective. Describe what the candidate does and works with, not how the candidate feels about it.
```

Replace the existing rule 11 (line 26):

```
11. **No editorial self-commentary in bullets.** Bullets describe what was done — they do not comment on their own significance. Cut anything like "demonstrating more than entry-level..." or "showing end-to-end ownership of...".
```

with this rule 11 (still bans self-praise, but explicitly permits factual outcome clauses):

```
11. **No editorial self-commentary — but factual outcomes are allowed.** Bullets must not rate their own significance: cut praise-of-self like "demonstrating more than entry-level skill" or "showcasing end-to-end ownership". A bullet **may** state a real, verifiable outcome of the work — what shipped, what it enabled, a measured result, who used it — as long as the outcome is fact, not flattery. "Built the parser that fed the nightly reporting job" is fine; "built an impressive, robust parser" is not.
```

- [ ] **Step 2: Verify the banned phrasing is gone and the new phrasing is present**

Run (from repo root):

```
rg -n "10.12 words per bullet|No sub-clauses|no em-dashes|looking to break into" Guidelines.md
```
Expected: **no matches** (exit code 1) — every banned fragment has been removed.

```
rg -n "one subordinate clause|two real tools|factual outcome|Vary sentence structure" Guidelines.md
```
Expected: **4 matches**, one per inserted phrase, confirming the new rules landed on lines 22, 23, and 26.

- [ ] **Step 3: Commit**

```
git add Guidelines.md
git commit -m "Rewrite Guidelines rules 7/8/11 to human-tone ruleset

Replace the 10-12-word/no-sub-clause/no-em-dash bullet ban with plain-verb,
varied-structure, <=1-subordinate-clause guidance. Rewrite the summary rule to
degree+field+two real tools and ban 'looking to break into' and trait
adjectives. Allow factual outcome clauses in rule 11 while still banning
self-praise.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 11: Add the twist-level ladder, four objective dimensions, hard-never list, and transferable-tool rule to Guidelines.md — DONE (commit 4b5a8b6; controller edit)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\Guidelines.md` (append a new section after the "Dates" section, i.e. after line 44)
- Test: none (pure-text edit — verified by grep)

- [ ] **Step 1: Show the EXACT new text to append**

Append the following block to the end of `Guidelines.md` (after the final Dates bullet on line 44). The `keyword_level` and `twist_level` integers referenced here are supplied per-run by the server (see Task 12); this section defines what each level means and the limits no level may cross.

```
## Keyword Aggressiveness (keyword_level)

How hard to surface job-posting keywords. The run supplies an integer; honour it.

- **0 — Conservative:** Only include a tool/skill keyword if the master CV already supports it directly. No reaching.
- **1 — Balanced:** Include directly-supported keywords, plus keywords the master CV clearly implies (a parent platform when a sub-service is shown, a language when its use is described).
- **2 — Aggressive:** Surface every target keyword the candidate can honestly claim, including transferable tools (see the Transferable-Tool Rule). Still never list a tool with zero basis in the master CV.

## Twist Ladder (twist_level)

How much reframing of the candidate's real experience is permitted. The run supplies an integer 0–4; never exceed it. Levels 0–2 are the normal range; Level 3 is reachable only by explicit operator control; Level 4 is a defined ceiling, not a target.

| Level | Name        | What it permits                                                                 | What it still forbids                                  |
|-------|-------------|---------------------------------------------------------------------------------|--------------------------------------------------------|
| 0     | Verbatim    | Restate master-CV facts, lightly reworded. No reframing.                        | Any new framing, any keyword not already present.      |
| 1     | Aligned     | Reorder and reword to foreground job-relevant facts. Choose which real bullets to show. | Re-labelling a task as a different task.               |
| 2     | Reframed    | Describe real work using the target role's vocabulary; emphasise the transferable angle of genuine experience. | Claiming tools/outcomes that did not occur.            |
| 3     | Stretched   | Present adjacent real experience as directly applicable; lead with the strongest honest interpretation. (Operator-gated.) | Inventing projects, employers, dates, or metrics.      |
| 4     | Ceiling     | Maximum honest reframing. Defined only as the upper bound — do not author to this level. | Everything on the Hard-Never list, without exception.  |

## Four Objective Dimensions

When tailoring, judge each edit against these four — not against vague "impressiveness":

1. **Truth:** Every claim traces to a real fact in the master CV. If you cannot point to the source line, do not write it.
2. **Relevance:** The content maps to an actual requirement in the target job postings. Relevant truth beats impressive irrelevance.
3. **Defensibility:** The candidate could explain the bullet in an interview without hesitation or backpedalling. (See the interview test below.)
4. **Specificity:** Concrete tools, systems, and real numbers over abstract category words. Specific-and-true beats grand-and-vague.

## Hard-Never List (inviolable — overrides every level and dimension)

No keyword_level, twist_level, or aggressiveness setting may ever cause any of the following:

- Inventing an employer, job title, project, certification, or degree that the master CV does not contain.
- Inventing or altering dates, durations, or employment timelines.
- Inventing metrics, percentages, dollar amounts, headcounts, or scale figures.
- Listing a tool, language, or platform with **no basis at all** in the master CV.
- Claiming seniority, ownership, or scope the candidate did not have (e.g. "led a team" when there was no team).
- Restating a competency the candidate never demonstrated as if it were experience.

If a target keyword requires crossing any line above, leave it out. Honesty caps every other instruction.

## Transferable-Tool Rule

A target tool the candidate has not used by name **may** be claimed only when the master CV shows hands-on experience with a **same-family** tool — same category and interchangeable skillset (e.g. one cloud platform for another, one SQL dialect for another, one CI system for another). When claiming a transferable tool:

- The candidate must be able to defend the transfer in an interview ("I used X, which is the same idea as Y").
- Do not claim a tool from an unrelated family on transfer grounds (knowing Python does not let you claim AutoCAD).
- At keyword_level 0 this rule is OFF — claim only tools used by name.
```

- [ ] **Step 2: Verify the new section landed with all required parts**

Run (from repo root):

```
rg -n "Twist Ladder|Hard-Never List|Transferable-Tool Rule|Four Objective Dimensions" Guidelines.md
```
Expected: **4 matches**, one heading per required block.

```
rg -n "^\| 0 |^\| 1 |^\| 2 |^\| 3 |^\| 4 " Guidelines.md
```
Expected: **5 matches** — the five ladder rows (L0–L4) of the twist table are present.

- [ ] **Step 3: Commit**

```
git add Guidelines.md
git commit -m "Add twist ladder, objective dimensions, hard-never list, transferable-tool rule

Append a section defining keyword_level (0-2) and twist_level (0-4, L3
operator-gated, L4 ceiling), the four objective dimensions (truth, relevance,
defensibility, specificity), the inviolable hard-never list that overrides
every level, and the same-family transferable-tool rule.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 12: Inject resolve_levels output, interview-defensibility test, and hard-never block into the /generate system prompt — DONE (commit 5db29b5; test import corrected to server.server). KNOWN ISSUE (pre-existing, out of scope): post_match_schema uses doubled braces so the post_match=True prompt renders literal `{{ }}` — non-default path, superseded by new /match.

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\server.py:339-351` (system-prompt assembly in `/generate`)
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\server.py` (add `KEYWORD_LEVEL_DEFS`, `TWIST_LEVEL_DEFS`, `HARD_NEVER_BLOCK`, `INTERVIEW_TEST` constants and a `build_generation_system(...)` helper so the prompt is testable without a network call)
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_generate_prompt.py` (new)

This task assumes `resolve_levels(s: Settings) -> tuple[int, int]` (from the shared contract) already exists in `server.py`. The new helper `build_generation_system` is what we test directly; `/generate` is refactored to call it.

- [ ] **Step 1: Write the failing test**

```python
# C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_generate_prompt.py
"""Tests for the /generate system-prompt assembly: it must inject the resolved
keyword_level / twist_level definitions, the interview-defensibility test, and
the inviolable hard-never block — never the bare 'Embellishment level' line."""
import importlib

import pytest

server = importlib.import_module("server")
Settings = server.Settings
build_generation_system = server.build_generation_system
resolve_levels = server.resolve_levels


def _build(s: Settings) -> str:
    kw, tw = resolve_levels(s)
    return build_generation_system(s, kw, tw, post_match_note="", post_match_schema="")


def test_hard_never_block_always_present():
    sys_prompt = _build(Settings())
    # The inviolable block and its overriding language must be injected verbatim.
    assert "HARD-NEVER" in sys_prompt.upper()
    assert "Inventing an employer, job title, project, certification, or degree" in sys_prompt
    assert "Inventing metrics, percentages, dollar amounts" in sys_prompt
    assert "Honesty caps every other instruction." in sys_prompt


def test_interview_defensibility_test_present():
    sys_prompt = _build(Settings())
    assert "explain this bullet in an interview" in sys_prompt
    assert "Interview-defensibility test" in sys_prompt


def test_aggressive_defaults_inject_level_2_definitions():
    # Defaults per contract: keyword_level=2, twist_level=2.
    s = Settings()
    kw, tw = resolve_levels(s)
    assert (kw, tw) == (2, 2)
    sys_prompt = build_generation_system(s, kw, tw, post_match_note="", post_match_schema="")
    assert "Keyword aggressiveness: level 2" in sys_prompt
    assert "Surface every target keyword the candidate can honestly claim" in sys_prompt
    assert "Twist level: 2" in sys_prompt
    assert "Describe real work using the target role's vocabulary" in sys_prompt


def test_conservative_legacy_low_injects_level_0_and_1():
    # Legacy mapping: embellishment 'low' with new ints at defaults -> (0, 1).
    s = Settings(embellishment="low", keyword_level=2, twist_level=2)
    # resolve_levels treats the legacy field only when the new ints are at defaults;
    # 'low' must map to keyword 0 / twist 1 per the shared contract.
    kw, tw = resolve_levels(s)
    assert (kw, tw) == (0, 1)
    sys_prompt = build_generation_system(s, kw, tw, post_match_note="", post_match_schema="")
    assert "Keyword aggressiveness: level 0" in sys_prompt
    assert "Only include a tool/skill keyword if the master CV already supports it" in sys_prompt
    assert "Twist level: 1" in sys_prompt
    assert "Reorder and reword to foreground job-relevant facts" in sys_prompt


def test_bare_embellishment_line_is_gone():
    sys_prompt = _build(Settings(embellishment="high"))
    # The old prompt fragment must no longer appear in any form.
    assert "Embellishment level: high" not in sys_prompt
    assert "Embellishment level:" not in sys_prompt


def test_returns_more_candidate_bullets_than_needed():
    sys_prompt = _build(Settings())
    # The generator must over-produce ranked bullets for the downstream packer.
    assert "MORE candidate bullets than you will finally use" in sys_prompt
    assert "ranked by relevance" in sys_prompt
```

- [ ] **Step 2: Run test to verify it fails**

Run (from repo root):
```
python -m pytest server/tests/test_generate_prompt.py -q
```
Expected: **FAIL** — `AttributeError: module 'server' has no attribute 'build_generation_system'` (the helper does not exist yet; the prompt is currently assembled inline in `/generate`).

- [ ] **Step 3: Implement — add prompt constants + `build_generation_system`, then call it from `/generate`**

First, add the module-level constants and helper. Insert them in `server.py` immediately before the `@app.post("/generate")` decorator (line 328):

```python
# ── Generation prompt assembly ─────────────────────────────────────────────────

KEYWORD_LEVEL_DEFS = {
    0: ("Keyword aggressiveness: level 0 (Conservative). Only include a "
        "tool/skill keyword if the master CV already supports it directly. "
        "No reaching, and the Transferable-Tool Rule is OFF at this level."),
    1: ("Keyword aggressiveness: level 1 (Balanced). Include directly-supported "
        "keywords, plus keywords the master CV clearly implies (a parent platform "
        "when a sub-service is shown, a language when its use is described)."),
    2: ("Keyword aggressiveness: level 2 (Aggressive). Surface every target keyword "
        "the candidate can honestly claim, including transferable tools per the "
        "Transferable-Tool Rule. Still never list a tool with zero basis in the "
        "master CV."),
}

TWIST_LEVEL_DEFS = {
    0: ("Twist level: 0 (Verbatim). Restate master-CV facts, lightly reworded. "
        "No reframing and no keyword that is not already present."),
    1: ("Twist level: 1 (Aligned). Reorder and reword to foreground job-relevant "
        "facts; choose which real bullets to show. Do not re-label a task as a "
        "different task."),
    2: ("Twist level: 2 (Reframed). Describe real work using the target role's "
        "vocabulary and emphasise the transferable angle of genuine experience. "
        "Never claim tools or outcomes that did not occur."),
    3: ("Twist level: 3 (Stretched). Present adjacent real experience as directly "
        "applicable and lead with the strongest honest interpretation. Never "
        "invent projects, employers, dates, or metrics."),
    4: ("Twist level: 4 (Ceiling). Maximum honest reframing — this is an upper "
        "bound, not a target. The Hard-Never list still applies without exception."),
}

INTERVIEW_TEST = (
    "Interview-defensibility test: before keeping any bullet, ask whether the "
    "candidate could explain this bullet in an interview without hesitation or "
    "backpedalling. If the honest answer is no, rewrite it to what actually "
    "happened or remove it."
)

HARD_NEVER_BLOCK = (
    "HARD-NEVER LIST (inviolable — overrides the level settings and every other "
    "instruction above). No keyword or twist level may ever cause any of the "
    "following:\n"
    "- Inventing an employer, job title, project, certification, or degree that "
    "the master CV does not contain.\n"
    "- Inventing or altering dates, durations, or employment timelines.\n"
    "- Inventing metrics, percentages, dollar amounts, headcounts, or scale "
    "figures.\n"
    "- Listing a tool, language, or platform with no basis at all in the master CV.\n"
    "- Claiming seniority, ownership, or scope the candidate did not have.\n"
    "- Restating a competency the candidate never demonstrated as if it were "
    "experience.\n"
    "If a target keyword requires crossing any line above, leave it out. "
    "Honesty caps every other instruction."
)


def build_generation_system(s, keyword_level: int, twist_level: int,
                            post_match_note: str, post_match_schema: str) -> str:
    """Assemble the /generate system prompt. Pure string assembly so it can be
    unit-tested without any network call."""
    kw_def = KEYWORD_LEVEL_DEFS[keyword_level]
    tw_def = TWIST_LEVEL_DEFS[twist_level]
    bullets_line = (
        "DYNAMIC — most relevant roles get 3–4 bullets, all others get 1–2. "
        "Total across ALL entries must be 10–12. Count before submitting and trim if over."
        if s.bullets is None else f"STATIC — exactly {s.bullets} bullets per entry"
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

CALIBRATION FOR THIS RUN — apply at exactly these levels, never above:
- {kw_def}
- {tw_def}

{INTERVIEW_TEST}

{HARD_NEVER_BLOCK}{post_match_note}

BULLET SUPPLY FOR THE PACKER: For each experience entry, produce MORE candidate bullets than you will finally use — list them ranked by relevance to the target jobs, most relevant first. The downstream page-fit packer decides how many to keep; your job is to give it a good ranked pool, not to pre-trim to the final count.

Return raw JSON only, no markdown fences:
{{
  "contact": {{
    "name": "Jane Doe",
    "location": "Anytown, ON",
    "email": "jane.doe@example.com",
    "phone": "+1 (555) 010-0100",
    "linkedin": "linkedin.com/in/jane-doe",
    "github": "github.com/janedoe"
  }},
  "summary": "...",
  "education": [
    {{"degree": "...", "school": "...", "location": "...", "dates": "..."}}
  ],
  "certifications": ["..."],
  "experience": [
    {{"title": "...", "company": "...", "location": "...", "dates": "...", "bullets": ["most relevant bullet", "next bullet", "..."]}},
    {{"title": "...", "company": "...", "location": "...", "dates": "...", "bullets": ["most relevant bullet", "..."]}}
  ],
  "skills": [
    {{"category": "...", "items": "..."}}
  ]{post_match_schema},
  "justification": "2-3 sentences explaining the key tailoring decisions: which experiences were prioritised and why, which skills were selected, and how the summary was positioned for these specific jobs."
}}"""
```

Then replace the inline assembly in `/generate` (current lines 339-383, the entire `system = f"""..."""` statement) with a call to the helper:

```python
    keyword_level, twist_level = resolve_levels(s)
    system = build_generation_system(
        s, keyword_level, twist_level, post_match_note, post_match_schema
    )
```

(The existing `post_match_note` / `post_match_schema` definitions on lines 333-337 and the `messages = [...]` block on line 385 onward stay unchanged.)

- [ ] **Step 4: Run test to verify it passes**

Run (from repo root):
```
python -m pytest server/tests/test_generate_prompt.py -q
```
Expected: **PASS** — all six tests green; the assembled prompt contains the hard-never block, the interview test, the correct per-level definitions, the ranked-bullet instruction, and no longer contains "Embellishment level:".

- [ ] **Step 5: Commit**

```
git add server/server.py server/tests/test_generate_prompt.py
git commit -m "Inject resolved keyword/twist levels + hard-never block into /generate prompt

Extract the /generate system prompt into testable build_generation_system().
Replace the bare 'Embellishment level: {embellishment}' line with the
resolve_levels output rendered as explicit keyword_level and twist_level
definitions, the interview-defensibility test, and the inviolable hard-never
block. Instruct the generator to return MORE candidate bullets than needed,
ranked by relevance, for the downstream page-fit packer.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 13: Rework the page-fit packer — relevance-driven trim/expand to one-page fit — DONE (commit 68201d5; imports → server.packer; bullet_relevance gained a stopword filter + dot-stripping tokenizer vs plan so sentence-final terms match; 11 packer tests)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\server.py:49` (raise `MIN_PAGE_FILL`)
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\server.py:211-248` (rework `_llm_trim_cv` / `_llm_expand_cv`)
- Create: `C:\Users\you\Desktop\tailored-cv-generator\server\packer.py` (extract pure helpers — keyword scoring + bullet selection)
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_packer.py`

The LLM-driven `_llm_trim_cv` / `_llm_expand_cv` decide *which* bullets to drop or keep. That selection is the load-bearing logic and is testable without a network call: extract it into pure functions (`rank_bullets_by_relevance`, `select_bullets_to_keep`) in a new `packer.py`, unit-test those, and have the LLM functions call them to constrain their prompts (least-relevant-first ordering, keyword-bearing lines protected, >=1 per role). The actual LLM call + pdflatex remain integration-tested only (NOTE below).

- [ ] **Step 1: Write the failing test**
```python
# C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_packer.py
"""Unit tests for the pure relevance-ranking / bullet-selection logic
behind the page-fit packer. No network, no pdflatex here — those are
integration concerns (see NOTE in test_fit_decision.py)."""
import pytest

from packer import (
    bullet_relevance,
    rank_bullets_by_relevance,
    select_bullets_to_keep,
    bears_keyword,
)


# ── bullet_relevance ────────────────────────────────────────────────
def test_relevance_counts_jd_keyword_hits_case_insensitive():
    jd = "We need strong Python and Kubernetes and AWS experience."
    high = bullet_relevance("Built Python services deployed on Kubernetes and AWS", jd)
    low = bullet_relevance("Organized the office holiday party each December", jd)
    assert high > low
    assert high == 3   # python, kubernetes, aws
    assert low == 0


def test_relevance_is_word_boundary_not_substring():
    # "java" must NOT match inside "javascript"
    jd = "Java backend engineer."
    assert bullet_relevance("Wrote javascript on the frontend", jd) == 0
    assert bullet_relevance("Wrote Java on the backend", jd) == 1


def test_relevance_dedupes_repeated_jd_terms():
    jd = "Python python PYTHON everywhere."
    # repeated JD term counts once; bullet mentions it once
    assert bullet_relevance("Shipped a Python tool", jd) == 1


# ── bears_keyword ───────────────────────────────────────────────────
def test_bears_keyword_true_when_jd_term_present():
    jd = "Experience with Terraform required."
    assert bears_keyword("Managed infra with Terraform modules", jd) is True


def test_bears_keyword_false_when_no_jd_term():
    jd = "Experience with Terraform required."
    assert bears_keyword("Mentored two junior teammates", jd) is False


# ── rank_bullets_by_relevance ───────────────────────────────────────
def test_rank_orders_least_relevant_first_stable():
    jd = "React and GraphQL roles."
    bullets = [
        "Built React dashboards with GraphQL APIs",   # 2
        "Wrote internal documentation",               # 0
        "Tuned GraphQL resolvers for speed",          # 1
    ]
    ranked = rank_bullets_by_relevance(bullets, jd)
    # returns (original_index, score) tuples, least-relevant first,
    # ties broken by original order
    assert [idx for idx, _ in ranked] == [1, 2, 0]
    assert [sc for _, sc in ranked] == [0, 1, 2]


def test_rank_empty_list():
    assert rank_bullets_by_relevance([], "anything") == []


# ── select_bullets_to_keep ──────────────────────────────────────────
def test_select_keeps_at_least_one_per_role():
    jd = "Python data engineering."
    bullets = ["Filed expense reports", "Cleaned the kitchen"]  # both score 0
    # asked to drop everything, but >=1 must survive
    keep = select_bullets_to_keep(bullets, jd, target_count=0)
    assert len(keep) == 1
    assert keep == [0]   # first survives on a full tie


def test_select_drops_weakest_first():
    jd = "Python and Kubernetes."
    bullets = [
        "Built Python pipelines",         # 1
        "Watered the office plants",      # 0
        "Ran Kubernetes clusters",        # 1
        "Reorganized the supply closet",  # 0
    ]
    # keep only 2 -> the two weakest (idx 1, 3) are dropped
    keep = select_bullets_to_keep(bullets, jd, target_count=2)
    assert sorted(keep) == [0, 2]


def test_select_protects_keyword_bearing_line_over_count():
    jd = "Rust systems programming."
    bullets = [
        "Optimized Rust memory allocator",   # 1, keyword-bearing
        "Took meeting notes",                # 0
    ]
    # even if target_count says keep 1, the keyword-bearing line wins
    keep = select_bullets_to_keep(bullets, jd, target_count=1)
    assert keep == [0]


def test_select_returns_sorted_original_indices():
    jd = "Go microservices."
    bullets = ["Wrote Go services", "Filed tickets", "Built Go APIs"]
    keep = select_bullets_to_keep(bullets, jd, target_count=2)
    assert keep == sorted(keep)   # ascending original order preserved
```
- [ ] **Step 2: Run test to verify it fails**
Run: `cd C:\Users\you\Desktop\tailored-cv-generator\server && python -m pytest server/tests/test_packer.py -q`  Expected: FAIL with `ModuleNotFoundError: No module named 'packer'`

- [ ] **Step 3: Create `packer.py` with the pure selection logic, raise `MIN_PAGE_FILL`, and rewire the LLM functions to use it**

Create `C:\Users\you\Desktop\tailored-cv-generator\server\packer.py`:
```python
# C:\Users\you\Desktop\tailored-cv-generator\server\packer.py
"""Pure (network-free) relevance ranking and bullet selection for the
page-fit packer. The LLM-driven trim/expand functions in server.py defer
their which-bullets decisions to these helpers so the choice is
deterministic, testable, and keyword-aware."""
import re


def _jd_terms(jd_text: str) -> set[str]:
    """Lowercased distinct word tokens (>=2 chars) appearing in the JD text."""
    return {t for t in re.findall(r"[A-Za-z0-9+#.]{2,}", jd_text.lower())}


def bullet_relevance(bullet: str, jd_text: str) -> int:
    """Count of DISTINCT JD terms that appear in `bullet` on word boundaries,
    case-insensitive. Higher == more relevant to the job(s)."""
    if not bullet or not jd_text:
        return 0
    bullet_tokens = {t for t in re.findall(r"[A-Za-z0-9+#.]{2,}", bullet.lower())}
    return len(bullet_tokens & _jd_terms(jd_text))


def bears_keyword(bullet: str, jd_text: str) -> bool:
    """True if the bullet contains at least one JD-relevant keyword.
    Such lines are protected from trimming."""
    return bullet_relevance(bullet, jd_text) > 0


def rank_bullets_by_relevance(bullets: list[str], jd_text: str) -> list[tuple[int, int]]:
    """Return (original_index, score) tuples ordered LEAST-relevant first.
    Ties are broken by original order (stable), so the first-written bullet
    survives a full tie."""
    scored = [(i, bullet_relevance(b, jd_text)) for i, b in enumerate(bullets)]
    # sort by (score asc, original_index asc); sorted() is stable so the
    # index tiebreak is explicit and total.
    return sorted(scored, key=lambda pair: (pair[1], pair[0]))


def select_bullets_to_keep(bullets: list[str], jd_text: str, target_count: int) -> list[int]:
    """Choose which bullet indices to KEEP when trimming a role's bullets.

    Rules (in priority order):
      1. Always keep >= 1 bullet (a role is never emptied).
      2. Always keep every keyword-bearing (JD-relevant) bullet — protecting
         these can push the kept count ABOVE target_count.
      3. Fill remaining slots up to target_count with the next-most-relevant
         bullets (weakest dropped first).

    Returns sorted ascending original indices."""
    if not bullets:
        return []

    n = len(bullets)
    target = max(1, min(target_count, n))

    protected = {i for i, b in enumerate(bullets) if bears_keyword(b, jd_text)}

    # Start from protected lines; they are never dropped even if that exceeds target.
    keep = set(protected)

    if not keep:
        # Nothing keyword-bearing: keep the strongest `target` by relevance,
        # most-relevant first (reverse of the least-first ranking).
        ranked_strong = sorted(
            range(n),
            key=lambda i: (-bullet_relevance(bullets[i], jd_text), i),
        )
        keep = set(ranked_strong[:target])
    elif len(keep) < target:
        # Top up with the strongest non-protected bullets until we reach target.
        candidates = sorted(
            (i for i in range(n) if i not in keep),
            key=lambda i: (-bullet_relevance(bullets[i], jd_text), i),
        )
        for i in candidates:
            if len(keep) >= target:
                break
            keep.add(i)

    return sorted(keep)
```

Edit `C:\Users\you\Desktop\tailored-cv-generator\server\server.py` line 49 — raise the fill floor:
```python
MIN_PAGE_FILL = 0.93  # page must be at least 93% full to be considered well-fitted
```

Add the import near the top of `server.py` (with the other local imports):
```python
from packer import rank_bullets_by_relevance, select_bullets_to_keep
```

Replace `_llm_trim_cv` (lines 211-226) and `_llm_expand_cv` (lines 229-248) so they terminate on one-page fit (no numeric 10-12 total) and feed the LLM the precomputed least-relevant ordering / keyword-protected lines:
```python
async def _llm_trim_cv(cv: dict, jobs_text: str = "") -> dict:
    """Remove the WEAKEST / least-relevant bullets so the CV fits one page.
    Bullet selection is computed in Python (relevance + keyword protection);
    the LLM only rewrites the surviving array cleanly. We trim one bullet's
    worth of slack per role from the least-relevant lines, never below 1 per
    role, and never drop a keyword-bearing line."""
    experience = cv.get("experience", [])
    guidance_lines = []
    for ei, entry in enumerate(experience):
        bullets = entry.get("bullets", []) or []
        if len(bullets) <= 1:
            guidance_lines.append(f"Entry {ei}: keep all {len(bullets)} bullet(s).")
            continue
        # Aim to shed the single weakest line per role this pass; keyword-bearing
        # lines are protected and may keep the count higher.
        keep = select_bullets_to_keep(bullets, jobs_text, target_count=len(bullets) - 1)
        ranked = rank_bullets_by_relevance(bullets, jobs_text)
        drop = [i for i, _ in ranked if i not in keep]
        if drop:
            dropped_text = "; ".join(bullets[i] for i in drop)
            guidance_lines.append(
                f"Entry {ei}: DROP these least-relevant bullets -> {dropped_text}"
            )
        else:
            guidance_lines.append(f"Entry {ei}: no bullets safe to drop; keep all.")
    guidance = "\n".join(guidance_lines)

    prompt = f"""This CV overflows one page and must be trimmed to fit a single page.
Apply EXACTLY the drop decisions below — they were chosen to remove the
least job-relevant bullets while protecting every keyword-bearing line.
Every entry must keep at least 1 bullet. Do not reword surviving bullets.
Do not add bullets. Keep surviving bullets at 10–12 words.

Drop decisions:
{guidance}

Return ONLY the experience array as raw JSON — no other fields, no markdown:
{{"experience": [...]}}

Current experience:
{json.dumps(experience, indent=2)}"""

    resp = await async_client.chat.completions.create(
        model="gpt-5-nano",
        messages=[{"role": "user", "content": prompt}]
    )
    raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', (resp.choices[0].message.content or "").strip())
    return {**cv, "experience": json.loads(raw)["experience"]}


async def _llm_expand_cv(cv: dict, fill: float, jobs_text: str) -> dict:
    """Add the next-most-relevant REAL bullets toward the target fill when the
    CV is too sparse. Bullets must be genuine, job-relevant content drawn from
    the candidate's real experience — never padding or generic filler. Targets
    the entries most relevant to the jobs first."""
    pct = int(fill * 100)
    target_pct = int(MIN_PAGE_FILL * 100)
    prompt = f"""This CV is only {pct}% full and should reach about {target_pct}% to fill one page properly.
Add the next-most-relevant REAL bullets, 1–2 at a time, to the experience
entries MOST relevant to the jobs below. Each new bullet must be exactly
10–12 words, must describe genuine relevant work for these jobs, and must
contain a job-relevant keyword. No padding, no generic filler — if there is
no genuine relevant content to add to an entry, leave it unchanged.

Jobs being applied to:
{jobs_text[:2000]}

Return ONLY the experience array as raw JSON — no other fields, no markdown:
{{"experience": [...]}}

Current experience:
{json.dumps(cv.get("experience", []), indent=2)}"""

    resp = await async_client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": prompt}]
    )
    raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', (resp.choices[0].message.content or "").strip())
    return {**cv, "experience": json.loads(raw)["experience"]}
```

Update the one caller of `_llm_trim_cv` in `tex_to_pdf_fit` (line 261) to pass `jobs_text`:
```python
        cv = await _llm_trim_cv(cv, jobs_text)
```

> **Integration NOTE (no unit test):** `_llm_trim_cv`, `_llm_expand_cv`, `_fit_search`, `_measure_tex`, and `tex_to_pdf_fit` perform live OpenAI calls and `pdflatex` compilation. They are exercised by an end-to-end integration check (real `pdflatex` + monkeypatched `async_client` returning the precomputed surviving array) and are intentionally NOT unit-tested here. The unit tests cover the extracted decision logic in `packer.py`, which is where the bullet-choice correctness lives.

- [ ] **Step 4: Run test to verify it passes**
Run: `cd C:\Users\you\Desktop\tailored-cv-generator\server && python -m pytest server/tests/test_packer.py -q`  Expected: PASS (all 12 tests green)

- [ ] **Step 5: Commit**
```bash
cd C:\Users\you\Desktop\tailored-cv-generator
git add server/packer.py server/tests/test_packer.py server/server.py
git commit -m "$(cat <<'EOF'
Rework page-fit packer: relevance-driven trim/expand to one-page fit

Extract bullet relevance scoring and keep/drop selection into pure
packer.py helpers (rank_bullets_by_relevance, select_bullets_to_keep)
so the which-bullets decision is deterministic, keyword-aware, and unit
tested without network/pdflatex. Trim now removes the weakest least-
relevant bullets (>=1 per role, keyword-bearing lines protected) and
terminates on one-page fit instead of a fixed 10-12 total; expand adds
the next-most-relevant real bullets toward target fill. Raise
MIN_PAGE_FILL 0.90 -> 0.93.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>
EOF
)"
```

### ✅ Task 14: Make `tex_to_pdf_fit` honor `settings.pages` — DONE (commit a3bbee5; 14 fit-decision tests; full suite 133)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\packer.py` (add `decide_fit_action` helper)
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\server.py:251-285` (`tex_to_pdf_fit` consumes the helper + reads `s.pages`)
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_fit_decision.py`

`tex_to_pdf_fit`'s branch logic (trim vs expand vs accept) currently hardcodes single-page. The pages-aware decision — given measured `(pages, fill)` and the `pages` setting target — is pure and is the part worth testing. Extract it into `decide_fit_action`; `tex_to_pdf_fit` keeps doing the LLM/pdflatex work but routes through the helper.

> **Assumes Task 13 created `server/packer.py`.** This task appends `decide_fit_action` to it. (Settings gains `pages: str = "1"` in the Settings-rework task per the shared contract; this task reads it.)

- [ ] **Step 1: Write the failing test**
```python
# C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_fit_decision.py
"""Unit tests for the pure trim-vs-expand-vs-accept decision the page-fit
packer makes from a measured layout and the `pages` setting.

INTEGRATION NOTE: tex_to_pdf_fit / _fit_search / _llm_* / _measure_tex
call OpenAI and pdflatex and are NOT unit-tested here. They consume
decide_fit_action (tested below) for the routing decision; the live
compile + LLM rewrite are covered by a separate end-to-end check."""
import pytest

from packer import decide_fit_action, normalize_pages_target

MIN_FILL = 0.93


# ── normalize_pages_target ──────────────────────────────────────────
def test_normalize_pages_one():
    assert normalize_pages_target("1") == 1

def test_normalize_pages_two():
    assert normalize_pages_target("2") == 2

def test_normalize_pages_auto_returns_none():
    assert normalize_pages_target("auto") is None

def test_normalize_pages_defaults_to_one_on_garbage():
    assert normalize_pages_target("") == 1
    assert normalize_pages_target("banana") == 1
    assert normalize_pages_target(None) == 1


# ── decide_fit_action: pages="1" (target == 1) ──────────────────────
def test_pages1_overflow_triggers_trim():
    # 2 pages but only one allowed -> must trim
    act = decide_fit_action(pages=2, fill=0.40, result_probe=3,
                            pages_target=1, min_fill=MIN_FILL)
    assert act == "trim"

def test_pages1_sparse_at_loosest_triggers_expand():
    # one page, under fill floor, already at loosest preset -> expand
    act = decide_fit_action(pages=1, fill=0.80, result_probe=0,
                            pages_target=1, min_fill=MIN_FILL)
    assert act == "expand"

def test_pages1_sparse_but_tighter_preset_available_is_accept():
    # under floor but result_probe>0 means a looser preset wasn't needed;
    # the search already chose this — don't LLM-expand, just accept.
    act = decide_fit_action(pages=1, fill=0.80, result_probe=3,
                            pages_target=1, min_fill=MIN_FILL)
    assert act == "accept"

def test_pages1_well_filled_is_accept():
    act = decide_fit_action(pages=1, fill=0.96, result_probe=2,
                            pages_target=1, min_fill=MIN_FILL)
    assert act == "accept"


# ── decide_fit_action: pages="2" (target == 2) ──────────────────────
def test_pages2_single_page_overflow_allowed_is_accept():
    # 2 pages is within the 2-page budget -> accept, do NOT trim
    act = decide_fit_action(pages=2, fill=0.55, result_probe=3,
                            pages_target=2, min_fill=MIN_FILL)
    assert act == "accept"

def test_pages2_three_pages_still_trims():
    # exceeds even the 2-page budget -> trim
    act = decide_fit_action(pages=3, fill=0.30, result_probe=3,
                            pages_target=2, min_fill=MIN_FILL)
    assert act == "trim"

def test_pages2_sparse_single_page_at_loosest_expands():
    # only filled one sparse page but allowed two -> expand toward content
    act = decide_fit_action(pages=1, fill=0.70, result_probe=0,
                            pages_target=2, min_fill=MIN_FILL)
    assert act == "expand"


# ── decide_fit_action: pages="auto" (target == None) ────────────────
def test_auto_two_pages_accepted_no_trim():
    act = decide_fit_action(pages=2, fill=0.55, result_probe=3,
                            pages_target=None, min_fill=MIN_FILL)
    assert act == "accept"

def test_auto_one_sparse_page_at_loosest_expands():
    act = decide_fit_action(pages=1, fill=0.80, result_probe=0,
                            pages_target=None, min_fill=MIN_FILL)
    assert act == "expand"

def test_auto_well_filled_single_page_accepts():
    act = decide_fit_action(pages=1, fill=0.95, result_probe=1,
                            pages_target=None, min_fill=MIN_FILL)
    assert act == "accept"
```
- [ ] **Step 2: Run test to verify it fails**
Run: `cd C:\Users\you\Desktop\tailored-cv-generator\server && python -m pytest server/tests/test_fit_decision.py -q`  Expected: FAIL with `ImportError: cannot import name 'decide_fit_action' from 'packer'`

- [ ] **Step 3: Add `decide_fit_action` + `normalize_pages_target` to `packer.py` and route `tex_to_pdf_fit` through them**

Append to `C:\Users\you\Desktop\tailored-cv-generator\server\packer.py`:
```python
def normalize_pages_target(pages: str | None) -> int | None:
    """Map the `pages` setting to a hard page budget.
      "1"    -> 1   (force single page)
      "2"    -> 2   (allow up to two pages)
      "auto" -> None (no hard cap; second page allowed when warranted)
    Anything unrecognized defaults to a single page (the safe default)."""
    if pages == "2":
        return 2
    if pages == "auto":
        return None
    return 1


def decide_fit_action(pages: int, fill: float, result_probe: int,
                      pages_target: int | None, min_fill: float) -> str:
    """Pure routing decision for the page-fit packer after a layout search.

    Inputs:
      pages         measured page count of the chosen layout
      fill          measured fill ratio (0..1) of the last page
      result_probe  index of the chosen preset (0 == loosest/most spacious)
      pages_target  hard page budget: 1, 2, or None ("auto", no cap)
      min_fill      fill floor below which a single page is "too sparse"

    Returns one of: "trim", "expand", "accept".
      - "trim"   : content exceeds the page budget; drop weakest bullets.
      - "expand" : within budget but the page is too sparse AND we are
                   already at the loosest preset (can't fill via layout).
      - "accept" : compile as-is.
    """
    # 1. Over the page budget? (None == unlimited, so never over-budget.)
    if pages_target is not None and pages > pages_target:
        return "trim"

    # 2. Single sparse page that layout alone cannot fill (already loosest).
    if pages == 1 and fill < min_fill and result_probe == 0:
        return "expand"

    # 3. Otherwise the search did its job — accept.
    return "accept"
```

Replace the body of `tex_to_pdf_fit` (lines 251-266, through the end of Phase 2) in `C:\Users\you\Desktop\tailored-cv-generator\server\server.py`:
```python
async def tex_to_pdf_fit(cv_data: dict, s, out: Path, jobs_text: str = ""):
    """Fit the CV per settings.pages: "1" (default) forces a single page via
    trimming; "2"/"auto" allow a second page only when page 1 overflows AND
    content warrants it. Layout binary search first, then LLM content adjust."""
    cv = dict(cv_data)
    pages_target = normalize_pages_target(getattr(s, "pages", "1"))

    # Phase 1 — layout binary search
    result_probe, pages, fill = await _fit_search(cv, s)

    # Phase 2 — LLM content adjust, routed by the pure decision helper
    action = decide_fit_action(pages, fill, result_probe, pages_target, MIN_PAGE_FILL)
    if action == "trim":
        cv = await _llm_trim_cv(cv, jobs_text)
        result_probe, pages, fill = await _fit_search(cv, s)
    elif action == "expand":
        cv = await _llm_expand_cv(cv, fill, jobs_text)
        result_probe, pages, fill = await _fit_search(cv, s)

    # Phase 3 — final compile with the chosen preset
    tex = get_cv_tex().render(cv=cv, s=s, layout=LAYOUT_PRESETS[result_probe])

    def _final():
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "doc.tex"
            src.write_text(tex, encoding="utf-8")
            r = subprocess.run(
                ["pdflatex", "-interaction=nonstopmode", "-halt-on-error",
                 "-output-directory", tmp, str(src)],
                capture_output=True, text=True, cwd=tmp,
            )
            pdf = Path(tmp) / "doc.pdf"
            if not pdf.exists():
                raise RuntimeError(f"pdflatex failed:\n{r.stdout[-3000:]}")
            shutil.copy(str(pdf), str(out))

    await asyncio.to_thread(_final)
```

Add `normalize_pages_target` and `decide_fit_action` to the existing `packer` import in `server.py`:
```python
from packer import (
    rank_bullets_by_relevance, select_bullets_to_keep,
    decide_fit_action, normalize_pages_target,
)
```

> **Integration NOTE (no unit test):** `tex_to_pdf_fit` itself, plus `_fit_search` and `_measure_tex`, run `pdflatex`, and the trim/expand branches call OpenAI. These remain integration-only. The unit tests above pin the *decision* (`decide_fit_action`) and the *setting parse* (`normalize_pages_target`); the surrounding orchestration is verified end-to-end with a real `pdflatex` and a monkeypatched `async_client`. Note the second `_fit_search` after a trim may still return `pages > 1` for `pages_target=1` if no further trimming is possible — the integration check confirms the final compile still emits a valid (possibly 2-page) PDF rather than crashing.

- [ ] **Step 4: Run test to verify it passes**
Run: `cd C:\Users\you\Desktop\tailored-cv-generator\server && python -m pytest server/tests/test_fit_decision.py -q`  Expected: PASS (all 16 tests green)

- [ ] **Step 5: Commit**
```bash
cd C:\Users\you\Desktop\tailored-cv-generator
git add server/packer.py server/tests/test_fit_decision.py server/server.py
git commit -m "$(cat <<'EOF'
Honor settings.pages in tex_to_pdf_fit via pure decide_fit_action

Extract the trim/expand/accept routing into packer.decide_fit_action and
the pages setting parse into normalize_pages_target, both unit tested
without network/pdflatex. "1" (default) forces a single page via trim;
"2"/"auto" accept a second page only when content overflows page 1, and
still trim when the page budget is exceeded. tex_to_pdf_fit now reads
settings.pages and routes through the helper.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### ✅ Task 15: Wire computed JD-coverage scoring into `/match` and build `CANDIDATE_SKILLS` at startup — DONE (commit 16c313c; corrected vs plan: /match scores CANDIDATE_SKILLS against JD reqs, not find_terms_in_text(jd); test pins CANDIDATE_SKILLS; conftest gained queue_json/call_count/last_prompt; import → server.server; full suite 136)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\server.py` (imports near lines 18–19; startup block after line 32; `/match` endpoint lines 309–325)
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_match_endpoint.py` (new)

This task assumes the shared-contract modules `server/ontology.py` (providing `find_terms_in_text`, `build_candidate_skills` lives in `server/coverage.py`) and `server/coverage.py` (`build_candidate_skills`, `extract_requirements`, `score_coverage`, `evidence_strength`, `WEIGHTS`, `DISQUALIFIER_CAP`) already exist from earlier tasks. Task 15 only wires them into the server and replaces the subjective LLM `/match` body with a deterministic, Python-computed coverage score.

- [ ] **Step 1: Write the failing test**

```python
# C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_match_endpoint.py
"""Task 15 — /match returns a Python-COMPUTED JD-coverage score.

The score must NOT be eyeballed by the LLM. The only LLM call in the new /match
path is extract_requirements (requirement extraction), which we monkeypatch via
the fake_client fixture. matched/missing must come from set operations between
the JD requirements and the candidate's verbatim master-CV skills.
"""
import json
import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def srv(fake_client, monkeypatch):
    """Import server with the OpenAI clients replaced by fake_client.

    fake_client (from conftest.py) is a stand-in OpenAI client whose
    chat.completions.create returns whatever JSON we queue on it. We patch
    BOTH the sync and async module-level clients so no network call happens.
    """
    import server as server_module
    importlib.reload(server_module)
    monkeypatch.setattr(server_module, "client", fake_client)
    monkeypatch.setattr(server_module, "async_client", fake_client)
    return server_module


def test_match_score_is_computed_not_llm_reported(srv, fake_client):
    # extract_requirements is the ONLY LLM call in the new /match path.
    # Queue a requirements object whose must_haves are all real master-CV skills
    # so coverage should be high, and a nice_to_have that is genuinely missing.
    fake_client.queue_json({
        "must_haves": ["python", "sql"],
        "nice_to_haves": ["terraform"],
        "disqualifiers": [],
    })

    client = TestClient(srv.app)
    resp = client.post("/match", json={"job": {
        "title": "Data Analyst",
        "company": "Acme",
        "description": "We need Python and SQL. Terraform is a plus.",
    }})
    assert resp.status_code == 200
    body = resp.json()

    # Backward-compatible keys the popup badge reads: score / matched / missing
    assert set(["score", "components", "matched", "missing",
                "disqualifiers_unmet"]).issubset(body.keys())

    # The score is computed by score_coverage in Python — recompute it here from
    # the SAME inputs and assert equality. If /match were LLM-eyeballed, the
    # value could not be reproduced deterministically like this.
    from server.coverage import score_coverage, build_candidate_skills
    from server.ontology import find_terms_in_text
    reqs = {"must_haves": ["python", "sql"],
            "nice_to_haves": ["terraform"],
            "disqualifiers": []}
    cv_terms = find_terms_in_text("We need Python and SQL. Terraform is a plus.")
    expected = score_coverage(reqs, cv_terms, srv.CANDIDATE_SKILLS)
    assert body["score"] == expected["score"]
    assert body["components"] == expected["components"]

    # matched/missing are set-derived, not free-text from a model.
    assert "terraform" in body["missing"]
    assert "python" in body["matched"]


def test_match_does_not_call_llm_for_the_score(srv, fake_client):
    # Only one queued response (extract_requirements). If /match tried to also
    # ask an LLM for the score, it would consume a second response and the
    # fake_client would raise on an empty queue — proving the score is local.
    fake_client.queue_json({
        "must_haves": ["python"],
        "nice_to_haves": [],
        "disqualifiers": [],
    })
    client = TestClient(srv.app)
    resp = client.post("/match", json={"job": {
        "title": "Engineer", "company": "X", "description": "Python required.",
    }})
    assert resp.status_code == 200
    assert fake_client.call_count == 1  # exactly one LLM call: extract_requirements


def test_match_disqualifier_caps_score(srv, fake_client):
    from server.coverage import DISQUALIFIER_CAP
    # An unmet disqualifier (a hard requirement the candidate cannot satisfy)
    # must cap the reported score at DISQUALIFIER_CAP.
    fake_client.queue_json({
        "must_haves": ["python"],
        "nice_to_haves": [],
        "disqualifiers": ["active secret security clearance"],
    })
    client = TestClient(srv.app)
    resp = client.post("/match", json={"job": {
        "title": "Defense Analyst", "company": "Gov",
        "description": "Python required. Must hold an active secret security clearance.",
    }})
    body = resp.json()
    assert body["disqualifiers_unmet"]  # at least one unmet
    assert body["score"] <= DISQUALIFIER_CAP
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest server/tests/test_match_endpoint.py -q` (from repo root `C:\Users\you\Desktop\tailored-cv-generator`)
Expected: FAIL — `AssertionError` on `set([...]).issubset(body.keys())` because the current `/match` returns only `{"score","matched","missing"}` (no `components`/`disqualifiers_unmet`) and the score comes straight from `gpt-5-nano` (not reproducible by `score_coverage`); `test_match_does_not_call_llm_for_the_score` also fails because the current path makes its single call to `gpt-5-nano` for the score rather than to `extract_requirements`, and `srv.CANDIDATE_SKILLS` does not yet exist (`AttributeError`).

- [ ] **Step 3: Wire ontology + coverage into server.py**

First, add the imports alongside the existing third-party imports (after line 19, `from jinja2 import ...`):

```python
# C:\Users\you\Desktop\tailored-cv-generator\server\server.py  (add after the jinja2 import, ~line 19)
from server.coverage import build_candidate_skills, extract_requirements, score_coverage
from server.ontology import find_terms_in_text
```

Next, build the candidate-skill set at startup, immediately after `GUIDELINES` is read (after line 32):

```python
# C:\Users\you\Desktop\tailored-cv-generator\server\server.py  (after line 32: GUIDELINES = ...)
# Candidate's verbatim, ontology-normalized skill set, computed once at startup
# from the FULL master CV (prose included). Used to ground JD-coverage scoring so
# the reported score reflects what the master CV actually supports — never a
# self-reported number from the generator. Restart the server after editing
# MasterCV.md (same lifecycle note as MASTER_CV / GUIDELINES).
CANDIDATE_SKILLS = build_candidate_skills(MASTER_CV)
```

Finally, replace the entire `/match` endpoint (current lines 309–325) with the computed-coverage version:

```python
# C:\Users\you\Desktop\tailored-cv-generator\server\server.py  (replaces the /match endpoint)
@app.post("/match")
async def match_job(req: MatchRequest):
    """Compute JD coverage for one job against the master CV.

    NOTE: this returns *JD coverage* — the share of the job's stated
    requirements that the master CV verbatim-supports. It is NOT a "fit",
    "match probability", or "hire probability" estimate.

    The ONLY LLM call here is extract_requirements (requirement extraction at
    temperature 0). The score itself is computed in Python by score_coverage
    from set operations over the ontology-normalized terms — it is never
    eyeballed by a model.
    """
    jd_text = f"{req.job.title} at {req.job.company}\n{req.job.description}"

    # 1. LLM extracts structured requirements (must/nice/disqualifiers) at temp 0.
    reqs = await asyncio.to_thread(extract_requirements, jd_text, client)

    # 2. Canonicalize the JD's own skill terms via the ontology (word-boundary).
    cv_terms = find_terms_in_text(jd_text)

    # 3. Score deterministically against the startup-built candidate skill set.
    result = score_coverage(reqs, cv_terms, CANDIDATE_SKILLS)

    # 4. Return the full computed shape. score / matched / missing remain present
    #    and keep their meaning so the existing popup badge keeps working.
    return {
        "score": result["score"],
        "components": result["components"],
        "matched": result["matched"],
        "missing": result["missing"],
        "disqualifiers_unmet": result["disqualifiers_unmet"],
    }
```

Note: `extract_requirements` and `score_coverage` per the shared contract are synchronous functions taking a sync `client`; wrapping the LLM-bound `extract_requirements` in `asyncio.to_thread` keeps the FastAPI event loop unblocked, consistent with how `_measure_tex`/`tex_to_pdf` are dispatched elsewhere in this module. The pure-Python `find_terms_in_text` and `score_coverage` are called directly.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest server/tests/test_match_endpoint.py -q` (from repo root)
Expected: PASS — all three tests green. The response carries `score/components/matched/missing/disqualifiers_unmet`; `body["score"]` equals the locally recomputed `score_coverage(...)["score"]`; exactly one LLM call is made (`call_count == 1`); and an unmet disqualifier caps the score at `DISQUALIFIER_CAP`.

- [ ] **Step 5: Commit**

```bash
git add server/server.py server/tests/test_match_endpoint.py
git commit -m "Wire computed JD-coverage scoring into /match endpoint

Build CANDIDATE_SKILLS from the full master CV at startup and replace the
subjective gpt-5-nano /match body with extract_requirements (the only LLM
call) + Python score_coverage. Response gains components/disqualifiers_unmet
while keeping score/matched/missing for the existing popup badge. Score is
computed from set operations, not LLM-eyeballed; unmet hard requirements cap
the score. Label is JD coverage, never fit/match probability.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 16: Pass job descriptions (not just titles) into the `/group` prompt — DONE (commit effb432; conftest response made awaitable for async client; import → server.server; full suite 139)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\server.py` (`/group` endpoint, current lines 290–306)
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_group_descriptions.py` (new)

Currently `/group` builds its prompt from `f"{i}. {j.title} at {j.company}"` only — the `Job.description` field (already populated by the scraper and sent in the request) is discarded, so two jobs with identical titles but very different responsibilities get clustered purely on title. This task feeds a truncated description into the grouping prompt so clustering reflects actual role content.

- [ ] **Step 1: Write the failing test**

```python
# C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_group_descriptions.py
"""Task 16 — /group prompt includes job DESCRIPTIONS, not just titles.

We capture the prompt text sent to the (faked) LLM and assert that distinctive
words from each job's description appear in it. The LLM response itself is
faked, so no network call occurs.
"""
import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def srv(fake_client, monkeypatch):
    import server as server_module
    importlib.reload(server_module)
    monkeypatch.setattr(server_module, "client", fake_client)
    monkeypatch.setattr(server_module, "async_client", fake_client)
    return server_module


def test_group_prompt_includes_descriptions(srv, fake_client):
    # Queue a valid grouping response so the endpoint returns cleanly.
    fake_client.queue_json({"groups": [{"name": "Data", "job_indices": [0, 1]}]})

    client = TestClient(srv.app)
    resp = client.post("/group", json={"jobs": [
        {"title": "Analyst", "company": "Acme",
         "description": "Build dashboards in Tableau and write SQL pipelines."},
        {"title": "Analyst", "company": "Beta",
         "description": "Forecast revenue using Python and statistical models."},
    ]})
    assert resp.status_code == 200
    assert resp.json() == {"groups": [{"name": "Data", "job_indices": [0, 1]}]}

    # The prompt actually sent to the model must contain description content,
    # not just the (identical) titles. fake_client records the last messages.
    prompt = fake_client.last_prompt()
    assert "Tableau" in prompt
    assert "Forecast revenue" in prompt
    # Titles/companies still present so the model has full context.
    assert "Analyst" in prompt and "Acme" in prompt and "Beta" in prompt


def test_group_prompt_truncates_long_descriptions(srv, fake_client):
    # A very long description must be truncated so the prompt stays bounded.
    long_tail = "X" * 5000
    fake_client.queue_json({"groups": [{"name": "G", "job_indices": [0]}]})

    client = TestClient(srv.app)
    resp = client.post("/group", json={"jobs": [
        {"title": "Engineer", "company": "Acme",
         "description": "Kubernetes platform work. " + long_tail},
    ]})
    assert resp.status_code == 200

    prompt = fake_client.last_prompt()
    # The leading, meaningful part survives ...
    assert "Kubernetes platform work" in prompt
    # ... but the full 5000-char tail does NOT (per-job description is capped).
    assert long_tail not in prompt


def test_group_handles_empty_descriptions(srv, fake_client):
    # Jobs with no description must not break the prompt (regression guard).
    fake_client.queue_json({"groups": [{"name": "G", "job_indices": [0]}]})
    client = TestClient(srv.app)
    resp = client.post("/group", json={"jobs": [
        {"title": "Manager", "company": "Acme", "description": ""},
    ]})
    assert resp.status_code == 200
    prompt = fake_client.last_prompt()
    assert "Manager" in prompt and "Acme" in prompt
```

This test relies on the `fake_client` fixture exposing `last_prompt()` (the concatenated text of the messages passed to the most recent `chat.completions.create`). If the shared `conftest.py` names this helper differently, swap `last_prompt()` for the equivalent recorded-prompt accessor — the assertions on prompt content are the load-bearing part.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest server/tests/test_group_descriptions.py -q` (from repo root)
Expected: FAIL — `AssertionError: assert 'Tableau' in prompt`. The current `/group` builds `job_list` from `f"{i}. {j.title} at {j.company}"` only, so no description text (`Tableau`, `Forecast revenue`, `Kubernetes platform work`) ever reaches the prompt.

- [ ] **Step 3: Include truncated descriptions in the grouping prompt**

Replace the `job_list` construction and the prompt body in the `/group` endpoint (current lines 292–304):

```python
# C:\Users\you\Desktop\tailored-cv-generator\server\server.py  (replaces the /group endpoint)
@app.post("/group")
async def group_jobs(req: GroupRequest):
    # Cap each description so a few verbose postings can't blow up the prompt.
    GROUP_DESC_CHARS = 600

    def _job_block(i: int, j: Job) -> str:
        head = f"{i}. {j.title} at {j.company}"
        desc = (j.description or "").strip()
        if not desc:
            return head
        snippet = desc[:GROUP_DESC_CHARS]
        return f"{head}\n   {snippet}"

    job_list = "\n".join(_job_block(i, j) for i, j in enumerate(req.jobs))

    resp = await async_client.chat.completions.create(
        model="gpt-5-nano",
        messages=[{"role": "user", "content": f"""Group these jobs by similar role type. Use both the title and the description — two jobs with the same title can be different roles, and two jobs with different titles can be the same role.

{job_list}

Return raw JSON only, no markdown:
{{"groups": [{{"name": "e.g. Data & Analytics", "job_indices": [0, 1]}}]}}

job_indices are 0-based."""}]
    )
    return json.loads(resp.choices[0].message.content or "")
```

The 600-character per-job cap keeps total prompt size bounded for typical scan sizes (dozens of jobs) while preserving the distinguishing opening of each posting; empty descriptions fall back to the original title-only line, so existing behavior for description-less jobs is unchanged.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest server/tests/test_group_descriptions.py -q` (from repo root)
Expected: PASS — descriptions appear in the prompt (`Tableau`, `Forecast revenue`), long descriptions are truncated (the 5000-char tail is absent while `Kubernetes platform work` survives), and empty-description jobs still render their title/company without error.

- [ ] **Step 5: Commit**

```bash
git add server/server.py server/tests/test_group_descriptions.py
git commit -m "Feed job descriptions into /group clustering prompt

The grouping prompt was title+company only, so same-titled but different
roles clustered together. Include a 600-char truncated description per job
and instruct the model to use both title and description. Empty descriptions
fall back to the title-only line.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 17: Cover letter uses full tailored CV + shared guardrails + proofread pass — DONE (commit f1b4681; test sys.path hack removed; full suite 147)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\server.py:422-443` (cover-letter branch) and add `build_cover_letter_prompt` helper near the other generation helpers (after the `/generate` route, before `/download`).
- Test: `C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_cover_letter_prompt.py` (new)

Assumes prior tasks already added `from server.text_filters import proofread, ...` usage and `def resolve_levels(s: Settings) -> tuple[int, int]` to `server.py`, and that `text_filters.proofread(text, client)` exists. This task only consumes them; it does not redefine them.

- [ ] **Step 1: Write the failing test**

```python
# C:\Users\you\Desktop\tailored-cv-generator\server\tests\test_cover_letter_prompt.py
"""Unit tests for the cover-letter prompt builder (Task 17).

The builder must:
  * include the candidate summary,
  * include EVERY experience bullet from the tailored cv_data,
  * include the skills items,
  * inject the shared hard-never + twist-level guardrail text,
  * scale the guardrail strictness with twist_level,
  * NOT contain any 'echo N keywords' / keyword-count instruction.
"""
import os
import sys

import pytest

# Ensure `server` package dir is importable regardless of pytest invocation cwd.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server.server import build_cover_letter_prompt


CV_DATA = {
    "contact": {"name": "Jane Doe"},
    "summary": "Recent MEng grad looking to break into data engineering with Python and SQL.",
    "experience": [
        {
            "title": "Data Intern",
            "company": "Acme",
            "bullets": [
                "Built ETL pipelines moving sensor data into Azure SQL.",
                "Automated reporting with Power BI for plant managers.",
            ],
        },
        {
            "title": "Research Assistant",
            "company": "UofT",
            "bullets": [
                "Analysed embedded telemetry using Python and pandas dashboards.",
            ],
        },
    ],
    "skills": [
        {"category": "Languages", "items": "Python, SQL"},
        {"category": "Cloud", "items": "Azure"},
    ],
}

JOBS_TEXT = "Data Engineer at Globex\nBuild pipelines on Azure with Python and SQL."


def _all_bullets(cv):
    out = []
    for e in cv.get("experience", []):
        out.extend(e.get("bullets", []))
    return out


def test_prompt_includes_summary():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2)
    assert CV_DATA["summary"] in p


def test_prompt_includes_every_experience_bullet():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2)
    for bullet in _all_bullets(CV_DATA):
        assert bullet in p, f"missing bullet: {bullet}"


def test_prompt_includes_skill_items():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2)
    assert "Python, SQL" in p
    assert "Azure" in p


def test_prompt_includes_jobs_text():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2)
    assert JOBS_TEXT in p


def test_prompt_injects_hard_never_guardrails():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2)
    low = p.lower()
    # Hard-never list: no fabricated employers/titles/dates/credentials.
    assert "do not invent" in low or "never invent" in low or "never claim" in low
    assert "employer" in low or "title" in low or "credential" in low
    # Buzzword ban carried over from Guidelines rule 12.
    assert "leveraged" in low
    assert "spearheaded" in low
    assert "results-driven" in low


def test_prompt_has_no_keyword_echo_instruction():
    p = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=2).lower()
    assert "echo" not in p
    assert "keywords" not in p
    # Reject any "include N keywords" / "mention N keywords" phrasing.
    import re
    assert re.search(r"\b\d+\s+keyword", p) is None


def test_prompt_strictness_scales_with_twist_level():
    strict = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=0)
    loose = build_cover_letter_prompt(CV_DATA, JOBS_TEXT, twist_level=3)
    # The twist level must be surfaced verbatim so the model knows the ceiling.
    assert "twist level: 0" in strict.lower()
    assert "twist level: 3" in loose.lower()
    # Conservative (0) must explicitly forbid reframing/new framing;
    # higher levels relax it. The two prompts must differ.
    assert strict != loose
    assert "stay close to the wording" in strict.lower()


def test_prompt_handles_missing_sections_gracefully():
    minimal = {"summary": "Recent grad.", "experience": [], "skills": []}
    p = build_cover_letter_prompt(minimal, "Some job", twist_level=1)
    assert "Recent grad." in p
    assert isinstance(p, str) and len(p) > 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest server/tests/test_cover_letter_prompt.py -q`
Expected: FAIL with `ImportError: cannot import name 'build_cover_letter_prompt' from 'server.server'` (the helper does not exist yet).

- [ ] **Step 3: Add the `build_cover_letter_prompt` helper and rewire the cover-letter branch**

First, add the helper function. Place it immediately after the `/generate` route ends (after line 450, before the `/download` route at line 453):

```python
# ── Cover letter prompt builder ────────────────────────────────────────────────

# Buzzword ban carried verbatim from Guidelines.md rule 12 so the cover letter
# obeys the same tone rules as the CV. Kept as a module constant for testability.
COVER_LETTER_BANNED = (
    "results-driven, passionate team player, leveraged, spearheaded, "
    "dynamic, proactive, synergies, proven track record, cutting-edge"
)

# Hard-never guardrails (spec hard-never list, decision A-series). These are the
# same factual-integrity rules enforced in /generate: nothing fabricated.
COVER_LETTER_HARD_NEVER = (
    "HARD RULES — these override everything else:\n"
    "- Do not invent employers, job titles, dates, degrees, certifications, or "
    "credentials. Use only what appears in the CV content below.\n"
    "- Do not claim years of experience, seniority, or ownership beyond what a "
    "recent graduate could defend in an interview.\n"
    "- Do not state metrics, numbers, or outcomes that are not present in the CV "
    "bullets below.\n"
    f"- Never use buzzwords or filler: {COVER_LETTER_BANNED}. Write plainly, like a human."
)

# Twist-level descriptions. Index = twist_level (0..3). Level 3 is the ceiling,
# reachable only via explicit control (see resolve_levels). Strictness decreases
# as the level rises: 0 sticks to CV wording, 3 allows the most reframing.
_TWIST_GUIDANCE = {
    0: ("Conservative reframing only. Stay close to the wording and claims in the "
        "CV below. Do not introduce framing or emphasis the CV does not already support."),
    1: ("Light reframing. You may rephrase CV content to connect it to the jobs, but "
        "every claim must trace directly back to a CV bullet."),
    2: ("Moderate reframing. You may emphasise the most job-relevant CV content and "
        "draw reasonable connections, while keeping every claim grounded in the CV."),
    3: ("Strong reframing. You may foreground transferable angles aggressively, but "
        "you still may not introduce facts, tools, or outcomes absent from the CV."),
}


def build_cover_letter_prompt(cv_data: dict, jobs_text: str, twist_level: int) -> str:
    """Build the gpt-4.1-mini cover-letter prompt from the FULL tailored CV.

    Feeds the summary, every experience bullet, and the skills items into the
    prompt, then injects the shared hard-never + twist-level guardrails. There is
    deliberately NO "echo N keywords" instruction — keyword coverage is handled
    upstream in CV generation, not by the cover letter.
    """
    twist_level = max(0, min(3, int(twist_level)))

    exp_lines = []
    for entry in cv_data.get("experience", []) or []:
        title = entry.get("title", "")
        company = entry.get("company", "")
        header = " at ".join(p for p in (title, company) if p) or "(role)"
        exp_lines.append(f"{header}:")
        for bullet in entry.get("bullets", []) or []:
            exp_lines.append(f"  - {bullet}")
    experience_block = "\n".join(exp_lines) if exp_lines else "(no experience entries)"

    skill_lines = []
    for skill in cv_data.get("skills", []) or []:
        category = skill.get("category", "")
        items = skill.get("items", "")
        if isinstance(items, list):
            items = ", ".join(items)
        skill_lines.append(f"{category}: {items}".strip(": ").strip())
    skills_block = "\n".join(skill_lines) if skill_lines else "(no skills listed)"

    return f"""Write a concise tailored cover letter body for these jobs.

The candidate is a recent graduate. Use ONLY the tailored CV content below as the
source of facts. Connect the candidate's real experience to what the jobs ask for.

CANDIDATE SUMMARY:
{cv_data.get('summary', '')}

CANDIDATE EXPERIENCE (every tailored bullet — draw the letter's evidence from these):
{experience_block}

CANDIDATE SKILLS:
{skills_block}

TARGET JOBS:
{jobs_text}

Reframing latitude — Twist level: {twist_level}.
{_TWIST_GUIDANCE[twist_level]}

{COVER_LETTER_HARD_NEVER}

Return only the body paragraphs (3 short paragraphs max). No greeting, no sign-off, no JSON."""
```

Then replace the cover-letter branch (current lines 422-443) so it calls the helper, threads the resolved twist level, and runs `proofread` over the generated body:

```python
    cl_url = None
    if s.cover_letter:
        _kw_level, _twist_level = resolve_levels(s)
        cl_resp = await async_client.chat.completions.create(
            model="gpt-4.1-mini",
            messages=[{"role": "user", "content": build_cover_letter_prompt(cv_data, jobs_text, _twist_level)}]
        )
        cl_body = (cl_resp.choices[0].message.content or "").strip()
        cl_body = await asyncio.to_thread(proofread, cl_body, client)
        cl_path = OUTPUT_DIR / f"cl_{run_id}.pdf"
        await tex_to_pdf(get_cl_tex().render(
            contact=cv_data["contact"],
            paragraphs=[p.strip() for p in cl_body.split("\n\n") if p.strip()],
            today=date.today().strftime("%B %d, %Y"),
            s=s,
        ), cl_path)
        cl_url = f"/download/cl_{run_id}.pdf"
```

And ensure the `proofread` import is present near the top of `server.py` (add only if a prior task has not already added it; it lives beside the other server-local imports, after line 22):

```python
from server.text_filters import proofread
```

`proofread` is the synchronous LLM helper from `text_filters.py`; it is run via `asyncio.to_thread` (matching the codebase pattern used for `tex_to_pdf`) so the sync `client` call does not block the event loop. `resolve_levels(s)` returns `(keyword_level, twist_level)`; only the twist level is passed to the prompt builder, capped 0..3 inside the helper.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest server/tests/test_cover_letter_prompt.py -q`
Expected: PASS (all 8 tests green). The prompt builder is pure (no network), so no `fake_client` is needed for these unit tests; the `proofread` call is exercised separately and is monkeypatched via `fake_client` in the `/generate` integration tests.

- [ ] **Step 5: Commit**

```bash
git add server/server.py server/tests/test_cover_letter_prompt.py
git commit -m "$(cat <<'EOF'
Task 17: cover letter uses full tailored CV + shared guardrails + proofread

Extract build_cover_letter_prompt(cv_data, jobs_text, twist_level): feeds the
full tailored CV (summary + every experience bullet + skills) instead of only
the summary, injects the same hard-never + twist-level guardrails used in
/generate, and removes the legacy keyword-echo instruction. The generated body
now passes through proofread() (run via asyncio.to_thread to avoid blocking).

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### ✅ Task 18: Single full-width CV header with full contact line (Email | Phone | LinkedIn | GitHub | Location) — DONE (commit 757e4c3; render verified 1 page; MIN_PAGE_FILL note step skipped — already 0.93 from Task 13)

**Files:**
- Modify: `C:\Users\you\Desktop\tailored-cv-generator\server\cv_template.tex:33-48`
- Modify (tuning note only): `C:\Users\you\Desktop\tailored-cv-generator\server\server.py:39-49` (`LAYOUT_PRESETS` / `MIN_PAGE_FILL`)

This is a pure-text LaTeX/template edit (no Python logic), so it uses the text-edit step format: write the exact new LaTeX, verify by rendering a sample with `pdflatex` and confirming 1 page + every contact field present, then commit.

- [ ] **Step 1: Replace the two-column minipage header with a single full-width block**

Open `server/cv_template.tex` and replace the current header — lines 33-48, which are:

```latex
%% HEADER
\noindent
\begin{minipage}[t]{0.60\textwidth}
  {\large\bfseries\color{accent} (( cv.contact.name | tex ))}\\[1pt]
  {\small (( cv.contact.phone | tex )) \,$\cdot$\, \href{mailto:(( cv.contact.email ))}{(( cv.contact.email | tex ))}}
\end{minipage}%
\hfill
\begin{minipage}[t]{0.36\textwidth}
  \raggedleft
(% if s.github and cv.contact.github %)
  {\small \href{https://(( cv.contact.github ))}{(( cv.contact.github | tex ))}}\\[1pt]
(% endif %)
(% if s.linkedin and cv.contact.linkedin %)
  {\small \href{https://(( cv.contact.linkedin ))}{(( cv.contact.linkedin | tex ))}}
(% endif %)
\end{minipage}
```

with this single full-width block — name on its own line, then ONE contact line in the order **Email | Phone | LinkedIn | GitHub | Location**, each field guarded by its own `(% if %)` and joined by a ` $\cdot$ ` separator. A Jinja namespace flag (`sep.first`) suppresses the leading separator so the line never starts with a dangling bullet regardless of which fields are toggled off:

```latex
%% HEADER
\noindent{\large\bfseries\color{accent} (( cv.contact.name | tex ))}\par
\vspace{1pt}
(% set sep = namespace(first=True) %)
\noindent{\small%
(% if cv.contact.email %)
(% if not sep.first %) \,$\cdot$\, (% endif %)\href{mailto:(( cv.contact.email ))}{(( cv.contact.email | tex ))}(% set sep.first = False %)
(% endif %)
(% if cv.contact.phone %)
(% if not sep.first %) \,$\cdot$\, (% endif %)(( cv.contact.phone | tex ))(% set sep.first = False %)
(% endif %)
(% if s.linkedin and cv.contact.linkedin %)
(% if not sep.first %) \,$\cdot$\, (% endif %)\href{https://(( cv.contact.linkedin ))}{(( cv.contact.linkedin | tex ))}(% set sep.first = False %)
(% endif %)
(% if s.github and cv.contact.github %)
(% if not sep.first %) \,$\cdot$\, (% endif %)\href{https://(( cv.contact.github ))}{(( cv.contact.github | tex ))}(% set sep.first = False %)
(% endif %)
(% if cv.contact.location %)
(% if not sep.first %) \,$\cdot$\, (% endif %)(( cv.contact.location | tex ))(% set sep.first = False %)
(% endif %)
}\par
```

Notes on the edit:
- Order is exactly **Email | Phone | LinkedIn | GitHub | Location** as specified.
- `Location` is now rendered (the contact JSON already carries `location`; the old template omitted it).
- Each field keeps its existing guard: `email`/`phone`/`location` guard on the field's truthiness; `linkedin` keeps `s.linkedin and cv.contact.linkedin`; `github` keeps `s.github and cv.contact.github` — identical toggle behavior to today.
- `trim_blocks=True` eats the newline after each `(% ... %)` tag, so each field and its separator collapse onto the single output line — there is no need for explicit line-join glue beyond the leading `%` after `{\small`.
- `\href{mailto:...}` and `\href{https://...}` are preserved exactly as before so links stay clickable.
- The downstream rule lines (51-57: the `\rule`, `summary_space`, summary block) are unchanged — leave everything from line 50 onward (the original `\vspace{2pt}` / accent rule) intact.

- [ ] **Step 2: Add a tuning note for `LAYOUT_PRESETS` (higher target fill)**

The new single-line header is shorter (vertically) than the old two-minipage block, which frees roughly one line of vertical space and can push borderline CVs below `MIN_PAGE_FILL`. No code change is required for the header to work, but record the tuning direction inline so the next iteration nudges the page-fit machinery toward a fuller page. Add this comment immediately above `MIN_PAGE_FILL = 0.90` in `server/server.py:49`:

```python
# NOTE (Task 18): single-line header reclaimed ~1 line of vertical space vs the
# old two-column minipage. To keep pages looking full, future tuning should bias
# LAYOUT_PRESETS toward higher fill — e.g. raise MIN_PAGE_FILL toward 0.92–0.94
# and/or widen the loosest presets (indices 0–2: larger sec_space/exp_space/
# item_sep) so the binary search prefers a fuller, less cramped layout before
# falling back to _llm_expand_cv. Values are tunable; do not tighten below today.
MIN_PAGE_FILL = 0.90  # page must be at least 90% full to be considered well-fitted
```

This is a documentation-only change — `MIN_PAGE_FILL` keeps its current `0.90` value and `LAYOUT_PRESETS` is untouched, so no test or rendering behavior regresses.

- [ ] **Step 3: Render a sample and verify 1 page + all contact fields present**

Render the template with a representative contact payload through the real Jinja2→`pdflatex` path and assert (a) the PDF is exactly 1 page and (b) every contact field appears in the rendered `.tex`. Run from the repo root:

```powershell
$env:OPENAI_API_KEY = $env:OPENAI_API_KEY ?? "sk-test"
python -c @'
import re, subprocess, tempfile, sys
from pathlib import Path
sys.path.insert(0, "server")
from server.server import get_cv_tex, LAYOUT_PRESETS

cv = {
    "contact": {
        "name": "Jane Doe",
        "location": "Istanbul, Turkey",
        "email": "jane.doe@example.com",
        "phone": "+90 555 123 4567",
        "linkedin": "linkedin.com/in/jane-doe",
        "github": "github.com/janedoe",
    },
    "summary": "Recent CS grad looking to break into backend engineering roles.",
    "education": [{"degree": "BSc Computer Science", "school": "Bogazici University", "dates": "2021 - 2025"}],
    "certifications": [],
    "experience": [{
        "title": "Software Engineering Intern", "company": "Acme Corp", "dates": "Summer 2024",
        "bullets": ["Built REST endpoints in Python serving production traffic daily reliably"],
    }],
    "skills": [{"category": "Languages", "items": "Python, JavaScript, SQL"}],
}

class S:
    linkedin = True; github = True; certifications = True; courses = False; projects = False
    cover_letter = False; pre_match = False; post_match = False; bullets = None; embellishment = "medium"

tex = get_cv_tex().render(cv=cv, s=S(), layout=LAYOUT_PRESETS[0])

c = cv["contact"]
for field, needle in [
    ("email", c["email"]), ("phone", c["phone"]),
    ("linkedin", c["linkedin"]), ("github", c["github"]),
    ("location", c["location"]), ("name", c["name"]),
]:
    assert needle in tex, f"MISSING contact field in rendered tex: {field} ({needle})"
# header must be single-block (no two-column minipage)
assert "minipage" not in tex, "header still uses minipage (should be single full-width block)"
# field order: email before phone before linkedin before github before location
order = [tex.index(c[k]) for k in ("email", "phone", "linkedin", "github", "location")]
assert order == sorted(order), f"contact fields out of order: {order}"
assert "CVFill" in tex, "typeout CVFill marker was dropped"

with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / "doc.tex"
    src.write_text(tex, encoding="utf-8")
    subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error",
                    "-output-directory", tmp, str(src)],
                   capture_output=True, text=True, cwd=tmp)
    log = (Path(tmp) / "doc.log").read_text(encoding="utf-8", errors="ignore")
    pdf = Path(tmp) / "doc.pdf"
    assert pdf.exists(), "pdflatex produced no PDF"
    m = re.search(r"Output written on .*?\((\d+) page", log)
    assert m, "could not find page count in pdflatex log"
    pages = int(m.group(1))
    assert pages == 1, f"expected 1 page, got {pages}"

print("OK: 1 page, all contact fields present, order Email|Phone|LinkedIn|GitHub|Location, CVFill kept")
'@
```

Expected output: `OK: 1 page, all contact fields present, order Email|Phone|LinkedIn|GitHub|Location, CVFill kept` (exit code 0). If `pdflatex` is not on PATH, install/expose MiKTeX first — the render check is the acceptance gate for this task.

- [ ] **Step 4: Commit**

```powershell
git add server/cv_template.tex server/server.py
git commit -m @'
Task 18: single full-width CV header with full contact line

Replace the two-column minipage header in cv_template.tex with a single
full-width block: name on its own line, then one contact line in the order
Email | Phone | LinkedIn | GitHub | Location, separated by " $\cdot$ ".
Render Location (present in the contact JSON but previously omitted) and keep
each field guarded by its existing (% if %); preserve \typeout{CVFill...}.
Add a tuning note above MIN_PAGE_FILL to bias LAYOUT_PRESETS toward higher fill,
since the single-line header reclaims vertical space.

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>
'@
```

---

### ✅ Task 19: Wire the `proofread` pass over the generated CV (summary + bullets) — DONE (commit b0d7c4d; full suite 149)

**Depends on:** Task 8 (`proofread`). **Files:**
- Modify: `server/server.py` (add `proofread_cv` helper near the other helpers; call it in `/generate` after skills normalization, before `tex_to_pdf_fit`)
- Test: `server/tests/test_proofread_cv.py`

- [ ] **Step 1: Write the failing test**

```python
# server/tests/test_proofread_cv.py
"""proofread_cv runs the spell/grammar pass over the summary and every bullet,
returning a new dict. Tested offline with the fake_client (it returns a canned
string for every call, so we assert the call COUNT and that fields were replaced)."""
from server.server import proofread_cv


def test_proofread_cv_processes_summary_and_every_bullet(fake_client):
    fake_client.set_response("CLEAN")
    cv = {
        "summary": "teh summry",
        "experience": [
            {"title": "A", "bullets": ["borwn fox", "lazy dog"]},
            {"title": "B", "bullets": ["one bullet"]},
        ],
        "skills": [{"category": "X", "items": "Python"}],
    }
    out = proofread_cv(cv, fake_client)
    assert out["summary"] == "CLEAN"
    assert out["experience"][0]["bullets"] == ["CLEAN", "CLEAN"]
    assert out["experience"][1]["bullets"] == ["CLEAN"]
    # 1 summary + 3 bullets = 4 model calls
    assert len(fake_client.calls) == 4
    # input dict not mutated
    assert cv["summary"] == "teh summry"


def test_proofread_cv_handles_missing_fields(fake_client):
    fake_client.set_response("CLEAN")
    out = proofread_cv({"experience": []}, fake_client)
    assert out == {"experience": []}
    assert fake_client.calls == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest server/tests/test_proofread_cv.py -q`
Expected: FAIL with `ImportError: cannot import name 'proofread_cv' from 'server.server'`.

- [ ] **Step 3: Add the `proofread_cv` helper to `server/server.py`**

Ensure the import is present near the top (Task 17 adds it; add if absent):
```python
from server.text_filters import proofread
```
Add the helper after `tex_to_pdf_fit` (before the routes section):
```python
def proofread_cv(cv_data: dict, client) -> dict:
    """Spell/grammar-correct the summary and every bullet (Sterkens et al. 2023:
    the strongest causal lever). Pure-dict transform so it is unit-testable; never
    mutates the input. proofread() preserves tool names, numbers, dates, keywords."""
    cv = dict(cv_data)
    if cv.get("summary"):
        cv["summary"] = proofread(cv["summary"], client)
    if "experience" in cv:
        new_exp = []
        for exp in cv["experience"]:
            e = dict(exp)
            e["bullets"] = [proofread(b, client) for b in e.get("bullets", [])]
            new_exp.append(e)
        cv["experience"] = new_exp
    return cv
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest server/tests/test_proofread_cv.py -q`
Expected: PASS (2 passed).

- [ ] **Step 5: Wire it into `/generate`**

In `/generate`, immediately after the skills-normalization loop and before `run_id = str(uuid.uuid4())[:8]`, insert:
```python
    # Spell/grammar pass over the finalized CV text (strongest causal lever).
    cv_data = await asyncio.to_thread(proofread_cv, cv_data, client)
```

- [ ] **Step 6: Commit**

```
git add server/server.py server/tests/test_proofread_cv.py
git commit -m "feat: proofread the generated CV summary and bullets before PDF" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 20: Rewrite the Guidelines skills rules (A5) + add a timeline/gap note — DONE (commit 8ec8006; controller edit)

**Files:**
- Modify: `Guidelines.md` (the `## Skills Section Rules` block; the `## Entry-Level Positioning` block)
- Test: none (pure-text edit — verified by grep)

- [ ] **Step 1: Replace the entire `## Skills Section Rules` section** with:

```markdown
## Skills Section Rules

The skills section lists **tools only** — software, platforms, programming languages, and frameworks (things with a concrete product name). Non-tool competencies (ETL design, data modelling, stakeholder communication, agile, documentation) belong in experience bullets, not here.

- **Every listed tool must be supported by the master CV** — either used directly, or claimable via the transferable-tool rule (a same-family tool the candidate genuinely knows; see the Experience-Twisting framework). Never invent a tool the candidate has no basis for.
- **Match the job's exact spelling** for any tool you list (write `PostgreSQL` not `Postgres`, `CI/CD` not `continuous integration`) so the term matches verbatim. Do not pair an acronym with its expansion (e.g. avoid `ETL (extract-transform-load)`).
- **Keep a role-family relevance filter, but do not over-cut.** List every master-CV tool relevant to this role family; drop only genuinely off-domain tools (e.g. omit CAD tools on a data-analyst CV). Do not drop a real, role-relevant tool merely because one posting did not name it.
- Do not list basic sub-libraries under a language (e.g. `Pandas, NumPy` under Python reads as padding — describe Python capability at a higher level).
- Do not list sub-services when the parent platform is already listed (e.g. no `Amazon S3` if `AWS` is there).
- **Honest note (do not over-invest):** self-listed skills carry little screening weight on their own — they support keyword matching and readability, not a guaranteed callback. Surface them where real; never stuff.
- **Consistency:** if a term is cut, remove it everywhere it appears in the CV.
```

- [ ] **Step 2: Append a timeline/gap note to `## Entry-Level Positioning`**

Add this bullet to the `## Entry-Level Positioning` list:
```markdown
- **Keep the timeline continuous.** For a recent graduate, present education and projects so there are no large unexplained gaps between dated entries; never leave a visible idle period unframed. Do not fabricate or alter dates (see the hard-never list).
```

- [ ] **Step 3: Verify the edits**

Run: `python -m pytest -q` is not applicable. Instead grep:
- Confirm the old over-cut phrasing is gone: searching `Guidelines.md` for `should not appear in the skills section` returns nothing.
- Confirm the new rule is present: searching for `transferable-tool rule` and `Match the job's exact spelling` each returns a hit.
- Confirm the timeline note: searching for `Keep the timeline continuous` returns a hit.

- [ ] **Step 4: Commit**

```
git add Guidelines.md
git commit -m "docs(guidelines): evidence-based skills rules + timeline-gap note" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 21: Render the optional "References available" line — DONE (commit bb09ac7; controller edit; render-checked True/False)

**Depends on:** Task 9 (`Settings.references_line`). **Files:**
- Modify: `server/cv_template.tex` (insert between the skills `\end{itemize}` and the `%% Page fill measurement` comment)
- Test: none (template edit — verified by grep + the Task 18 render check)

- [ ] **Step 1: Insert the conditional References line**

In `server/cv_template.tex`, immediately after the Technical Skills `\end{itemize}` and before the `%% Page fill measurement` comment, insert:
```latex
(% if s.references_line %)
\vspace{(( layout.exp_space ))}
{\small\itshape References available upon request.}
(% endif %)
```
(`s` is the Settings object already passed into the render context; the Jinja delimiters are `(% %)` and `(( ))`.)

- [ ] **Step 2: Verify**

- Grep `server/cv_template.tex` for `References available upon request` → one hit, wrapped in `(% if s.references_line %)`.
- If the Task 18 header render test exists, extend its fixture with a settings object exposing `references_line=True` and assert the phrase renders; with `references_line=False` assert it does not.

- [ ] **Step 3: Commit**

```
git add server/cv_template.tex
git commit -m "feat(template): optional 'References available' line gated by setting" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### ✅ Task 22: Full-suite + integration verification — DONE (unit suite: 149 passed offline). Steps 2–3 LIVE smoke (real OpenAI key + MiKTeX) deferred to the user (real API cost/network); pdflatex confirmed available + 1-page render verified in Task 18.

**Files:** none (verification only). **Depends on:** all prior tasks.

- [ ] **Step 1: Run the whole unit suite**

Run: `python -m pytest server/tests -q`
Expected: all tests PASS (ontology, coverage, text_filters, settings, prompt-builder, packer-helper, endpoints, proofread_cv).

- [ ] **Step 2: Integration smoke (requires `.env` `OPENAI_API_KEY` + MiKTeX on PATH)**

Start the server from the repo root: `uvicorn server.server:app --reload`. Then POST a sample to `/generate`:
```
curl -s -X POST http://127.0.0.1:8000/generate -H "Content-Type: application/json" -d "{\"jobs\":[{\"title\":\"Data Analyst\",\"company\":\"Acme\",\"description\":\"Python, SQL, Power BI. Build dashboards and ETL.\"}],\"settings\":{\"keyword_level\":2,\"twist_level\":2,\"pages\":\"1\"}}"
```
Verify by opening the returned `cv_url` PDF:
- Exactly **one page**, well-filled (≈ ≥0.92).
- Single-column header with Email | Phone | LinkedIn | GitHub | Location all present.
- No banned booster words (spot-check; `server.text_filters.find_banned` over the bullets should return `[]`).
- Dates/titles match `MasterCV.md` verbatim.

- [ ] **Step 3: Integration smoke — coverage score**

POST a strong-fit and a poor-fit JD to `/match`; confirm the strong-fit JD scores clearly higher, `matched`/`missing` are populated by set operations (not an LLM guess), and a JD with an unmet hard disqualifier is capped at/below `DISQUALIFIER_CAP`.

- [ ] **Step 4: Final commit**

```
git add -A
git commit -m "chore: complete Sub-project A generation-engine rework" -m "Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

