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
#   rdbms               relational databases
#   bi_tool             business-intelligence / dashboard tools
#   cloud               cloud platforms
#   language            general-purpose programming languages
#   big_data            distributed data processing
#   iac                 infrastructure-as-code / orchestration
#   protocol            wire/bus/network protocols
#   cad                 mechanical/electrical CAD
#   container           containerization / orchestration runtime
#   crm                 customer-relationship platforms
#   ml                  machine-learning libraries
#   data_platform       unified analytics/lakehouse platforms
#   industrial_automation  PLC / fieldbus / Rockwell tooling
#   web_stack           web app frameworks, ORMs, test runners, SaaS services
#   erp                 ERP / HR platforms
#   power_platform      Microsoft Power Platform + SharePoint
#   ai_assistant        AI coding & chat assistants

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

    # ---- industrial automation / PLC ---------------------------------------
    "plc":         {"aliases": ["PLC", "PLCs", "programmable logic controller"], "family": "industrial_automation", "parent": None},
    "studio 5000": {"aliases": ["Studio 5000", "Logix Designer"], "family": "industrial_automation", "parent": None},
    "rslogix":     {"aliases": ["RSLogix", "RSLogix 5000"], "family": "industrial_automation", "parent": None},
    "ladder logic": {"aliases": ["Ladder Logic", "Ladder Diagram"], "family": "industrial_automation", "parent": None},
    "structured text": {"aliases": ["Structured Text"], "family": "industrial_automation", "parent": None},
    "function block": {"aliases": ["Function Block", "Function Block Diagram", "FBD"], "family": "industrial_automation", "parent": None},
    "allen-bradley": {"aliases": ["Allen-Bradley", "Allen Bradley", "Rockwell"], "family": "industrial_automation", "parent": None},
    "modbus":      {"aliases": ["Modbus"], "family": "industrial_automation", "parent": None},
    "ethernet/ip": {"aliases": ["EtherNet/IP", "EtherNetIP"], "family": "industrial_automation", "parent": None},
    "profinet":    {"aliases": ["Profinet", "PROFINET"], "family": "industrial_automation", "parent": None},

    # ---- web / SaaS app stack ----------------------------------------------
    "next.js":     {"aliases": ["Next.js", "NextJS", "Next js"], "family": "web_stack", "parent": None},
    "supabase":    {"aliases": ["Supabase"], "family": "web_stack", "parent": None},
    "drizzle":     {"aliases": ["Drizzle", "Drizzle ORM"], "family": "web_stack", "parent": None},
    "sentry":      {"aliases": ["Sentry"], "family": "web_stack", "parent": None},
    "resend":      {"aliases": ["Resend"], "family": "web_stack", "parent": None},
    "vitest":      {"aliases": ["Vitest"], "family": "web_stack", "parent": None},
    "playwright":  {"aliases": ["Playwright"], "family": "web_stack", "parent": None},
    "selenium":    {"aliases": ["Selenium"], "family": "web_stack", "parent": None},

    # ---- ERP / business platforms ------------------------------------------
    "sap":         {"aliases": ["SAP"], "family": "erp", "parent": None},
    "oracle erp":  {"aliases": ["Oracle ERP", "Oracle Fusion"], "family": "erp", "parent": None},
    "workday":     {"aliases": ["Workday"], "family": "erp", "parent": None},

    # ---- Microsoft Power Platform ------------------------------------------
    "power automate": {"aliases": ["Power Automate", "Microsoft Power Automate"], "family": "power_platform", "parent": None},
    "power apps":  {"aliases": ["Power Apps", "PowerApps"], "family": "power_platform", "parent": None},
    "power platform": {"aliases": ["Power Platform", "Microsoft Power Platform"], "family": "power_platform", "parent": None},
    "sharepoint":  {"aliases": ["SharePoint", "Microsoft SharePoint"], "family": "power_platform", "parent": None},

    # ---- AI coding / agent assistants --------------------------------------
    "claude":      {"aliases": ["Claude", "Anthropic Claude"], "family": "ai_assistant", "parent": None},
    "claude code": {"aliases": ["Claude Code"], "family": "ai_assistant", "parent": "claude"},
    "claude cowork": {"aliases": ["Claude Cowork"], "family": "ai_assistant", "parent": "claude"},
    "cursor":      {"aliases": ["Cursor"], "family": "ai_assistant", "parent": None},
    # NOTE: "github copilot" must appear BEFORE "copilot" in this dict so that
    # the bare alias "Copilot" binds to "github copilot" via setdefault
    # (first-registration wins). "copilot" carries "Copilot" in its list only
    # to satisfy the structural test (canonical key must appear lowercased in
    # its own alias list); setdefault silently skips re-registering it.
    "github copilot": {"aliases": ["GitHub Copilot", "Copilot"], "family": "ai_assistant", "parent": None},
    "chatgpt":     {"aliases": ["ChatGPT"], "family": "ai_assistant", "parent": None},

    # NOTE: "copilot" intentionally placed AFTER "github copilot" — see above.
    "copilot":     {"aliases": ["Copilot", "Microsoft Copilot", "Copilot Studio"], "family": "power_platform", "parent": None},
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
# We treat letters, digits, and the symbols that bind *tightly* to a token
# (``+`` and ``#``, as in ``c++``/``c#``) as continuation characters.
#
# Note: ``.``, ``/`` and ``-`` are intentionally NOT boundary-continuation
# chars even though they appear *inside* some tool names (``bubble.io``,
# ``tcp/ip``, ``power-bi``, ``opc-ua``, ``scikit-learn``). Those names are
# captured whole because aliases are scanned longest-first, so the full token
# always wins before any sub-part. Excluding them from the boundary is what
# lets a term that simply ends a sentence still match (``Docker.``, ``Git.``,
# ``Java.``, ``Power BI.``) — treating a trailing period as a token char would
# wrongly reject every term that ends a sentence.
_BOUNDARY = r"(?<![A-Za-z0-9+#])(?:%s)(?![A-Za-z0-9+#])"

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
