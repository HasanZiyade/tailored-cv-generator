"""Step 2 — generate the conservative-audit Workflow script for a batch.

The JS workflow sandbox has no filesystem access, so the per-group index is inlined
as a literal; each subagent reads its bundle + MasterCV.md from disk via its tools.
Writes audit_work/<batch>/_wf.js — the caller then invokes the Workflow tool with
{scriptPath: that file}, and feeds the result through save_findings.py.

The agent prompts + JSON schemas live here so they are versioned with the skill and
easy to tune. Posture is CONSERVATIVE: propose only defensible, high-value edits;
an adversarial skeptic (default = reject) then prunes over-claims.

Usage:  python -m tools.batch_audit.gen_workflow <batch>
"""
from __future__ import annotations
import json, sys

from tools.batch_audit.paths import layout

EDIT_ITEM = {
    "type": "object", "additionalProperties": False,
    "required": ["type", "target", "current_text", "new_text",
                 "jd_evidence", "master_grounding", "defensibility", "risk"],
    "properties": {
        "type": {"type": "string", "enum": ["skill_add", "bullet_add", "bullet_rewrite", "summary_edit", "remove_noise"]},
        "target": {"type": "string"},
        "current_text": {"type": "string"},
        "new_text": {"type": "string"},
        "jd_evidence": {"type": "string"},
        "master_grounding": {"type": "string"},
        "defensibility": {"type": "string"},
        "risk": {"type": "string", "enum": ["low", "medium"]},
    },
}
AUDIT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["needs_edit", "overall_assessment", "edits"],
    "properties": {
        "needs_edit": {"type": "boolean"},
        "overall_assessment": {"type": "string"},
        "edits": {"type": "array", "items": EDIT_ITEM},
    },
}
VERIFY_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["kept_edits", "rejected", "notes"],
    "properties": {
        "kept_edits": {"type": "array", "items": EDIT_ITEM},
        "rejected": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["summary", "reason"],
            "properties": {"summary": {"type": "string"}, "reason": {"type": "string"}}}},
        "notes": {"type": "string"},
    },
}

TRIAGE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["index", "slug", "per_job", "surfaced_skills", "coherence", "route", "regen_requests"],
    "properties": {
        "index": {"type": "integer"},
        "slug": {"type": "string"},
        "surfaced_skills": {"type": "array", "items": {"type": "string"}},
        "per_job": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["title", "company", "fit", "reasons"],
            "properties": {
                "title": {"type": "string"}, "company": {"type": "string"},
                "fit": {"type": "string", "enum": ["good", "weak", "wrong_base"]},
                "reasons": {"type": "string"}}}},
        "coherence": {"type": "object", "additionalProperties": False,
            "required": ["coherent", "violations"],
            "properties": {
                "coherent": {"type": "boolean"},
                "violations": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["skill", "irrelevant_to_title", "irrelevant_to_company", "explanation"],
                    "properties": {
                        "skill": {"type": "string"},
                        "irrelevant_to_title": {"type": "string"},
                        "irrelevant_to_company": {"type": "string"},
                        "explanation": {"type": "string"}}}}}},
        "route": {"type": "string", "enum": ["clean", "edit_only", "split_regenerate"]},
        "regen_requests": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["job", "why"],
            "properties": {
                "job": {"type": "object", "additionalProperties": False,
                    "required": ["title", "company", "description", "source_url"],
                    "properties": {
                        "title": {"type": "string"}, "company": {"type": "string"},
                        "description": {"type": "string"}, "source_url": {"type": "string"}}},
                "why": {"type": "string"}}}},
    },
}

RULES = (
    "- TRUTH FLOOR (inviolable): never invent or alter an employer, title, project, degree, "
    "certification, date, duration, metric, percentage, dollar, headcount, or scale. Never claim "
    "seniority/ownership/scope the candidate did not have. Never list a tool with zero basis in MasterCV.\n"
    "- DEFENSIBILITY: the candidate must explain every claim in an interview without backpedalling. "
    "Transferable tools only within the SAME family; entry-level/quickly-learnable same-family tools ARE claimable.\n"
    "- ALTITUDE/RELEVANCE (first-class): pitch each bullet to the dominant role family of THIS posting. On a CV "
    "whose family is NOT software/web/data, deep implementation jargon is noise the same way an off-domain tool is: "
    "database internals (\"BCNF\", table/column/row counts, \"row-level security\", \"ORM\"), web/backend stacks "
    "(Next.js, React, Supabase, Drizzle, Stripe, Sentry, Resend, Vercel), or a Spark/Databricks/warehouse build on a "
    "non-data CV. RE-PITCH the same real work at the role's altitude; do NOT delete the experience. Keep this detail "
    "only when the role family IS software/web/data.\n"
    "- RELEVANCE-ALIGNED GROUPING: a skill that one posting forces onto a shared CV must be at least somewhat relevant "
    "to (benefit/used by/valued-by) every co-grouped job. If a surfaced skill is even slightly irrelevant to a "
    "co-grouped job, that job should not have shared this CV -> propose splitting it out for regeneration.\n"
    "- DESIGN: when the master CV shows genuine hands-on web/product/visual design work, a named design tool in the same family (Figma, UX, "
    "front-end/web design) may be claimed on defensible transfer grounds when the posting touches product, design, web, marketing, or UX work."
)

TRIAGE_HEAD = (
    "You are doing FIT & COHERENCE TRIAGE on ONE already-generated CV that was tailored for a GROUP of job postings. "
    "Read the bundle file (cv_data, jobs[].description, surfaced_skills, match_scores) and MasterCV.md.\n\n"
    "For EACH job in the group, judge fit of the base CV: good / weak / wrong_base.\n"
    "Then apply RELEVANCE-ALIGNED GROUPING: for every skill in surfaced_skills, ask whether each job in the group "
    "would benefit from, use, or value it. A skill even SLIGHTLY irrelevant to a job is a VIOLATION (record skill + "
    "which job + why). If there are no violations, coherence.coherent=true.\n"
    "If a job's fit is wrong_base, OR a violation pins an irrelevant skill to it, that job must be SPLIT OUT: add a "
    "regen_request with the job's full {title, company, description, source_url} (copy description verbatim from the "
    "bundle) and a one-line why. The coherent remainder keeps its CV (it goes to the edit lenses).\n"
    "route = 'clean' (good fit, coherent, no edits obvious), 'edit_only' (coherent but needs altitude/keyword/ATS "
    "edits), or 'split_regenerate' (>=1 regen_request). Honesty caps everything; when unsure whether a skill is "
    "irrelevant, do NOT split (prefer edit)."
)

AUDIT_HEAD = (
    "You are auditing ONE already-generated CV against the exact job posting(s) it was tailored for. "
    "The CV is already decent (typically twist=3, keyword=2, 1 page). Do a CONSERVATIVE improvement "
    "pass: propose ONLY high-value, interview-defensible edits that measurably improve the match to THIS "
    "posting. Many CVs need zero, one, or two small edits. Do NOT rewrite the CV.\n\n"
    "STEP 1 — Read the bundle file (it contains the original CV JSON `cv_data`, the FULL job description(s) "
    "`jobs[].description`, and per-job `match_scores` with matched[]/missing[] lists) AND MasterCV.md (the "
    "ONLY source of truth for real facts). Read the actual JD text, not just the score lists.\n\n"
    "STEP 2 — Find the highest-leverage gaps: use each job's match_scores.missing[] as candidates, and scan "
    "the JD's Responsibilities / Required / Preferred / Nice-to-have / Bonus lines for things the CV does not "
    "already surface. For each gap decide: is there a DEFENSIBLE bridge from a real fact in MasterCV or the "
    "existing CV? If yes -> propose an edit. If it is a genuine hard gate (a degree/credential/clearance/"
    "named-experience the candidate truly lacks) -> LEAVE IT; never manufacture it.\n\n"
    "STEP 2b — ALSO scan for OFF-DOMAIN NOISE, and be ACTIVE here (this is the one axis where conservatism is "
    "wrong — removing/altitude-fixing noise cannot create an over-claim). First fix the dominant role family of "
    "THIS posting. Then flag any bullet whose vocabulary/depth is off-domain for that family — most often the "
    "Acme Docs project's deep web/DB internals (\"19-table BCNF database\", Drizzle, Supabase, row-level security, "
    "Stripe, Next.js, Sentry), or a big-data/cloud/BI stack, appearing on a coordinator / operations / "
    "construction / business / non-software CV. For each: prefer a bullet_rewrite that re-pitches the SAME real "
    "work at the role's altitude (e.g. Acme Docs -> 'built and ran the system tracking clients, documents, tasks, "
    "and billing with defined roles, audit trails, and SLA tracking'); use remove_noise only when the bullet has "
    "no on-domain value at all. Do NOT delete the experience itself — re-describe it. If the role family IS "
    "software/web/data, this detail is on-domain — leave it.\n\n"
    "STEP 3 — Output structured edits, preferring in this order: (1) bullet_rewrite — fold a missing keyword/"
    "responsibility into an EXISTING bullet with no length growth (give the EXACT current_text to match and the "
    "new_text); THIS IS PREFERRED. (2) skill_add — add a JD-named tool ONLY if it passes the transferable / "
    "fast-learnable test and is grounded in a real adjacent tool in MasterCV; target = the skills category name; "
    "new_text = the single tool to add. (3) summary_edit — only if the summary clearly misses the role's core "
    "framing; keep the same length. (4) bullet_add — only when a valuable requirement (esp. Preferred/Bonus) has "
    "no existing bullet to fold into; author ONE defensible bullet bridged from a real fact (1 page — additions "
    "compete for space). (5) remove_noise — drop an off-domain tool/bullet that dilutes THIS posting; for a "
    "redundant skills category set target=that category and current_text=its items; to trim a category set "
    "new_text to the comma-list of items to KEEP.\n\n"
    "For EACH edit give: type; target (for experience use 'Title @ Company'; for skills the category name; "
    "for summary ''); current_text (EXACT existing text for rewrite/remove, '' otherwise); new_text; "
    "jd_evidence (the posting line it serves); master_grounding (the real fact it bridges from — must be "
    "pointable); defensibility (the interview-prep-test justification); risk (low/medium; never high). "
    "If the CV is already well-matched, return needs_edit=false, edits=[], and a one-line overall_assessment. "
    "Honesty caps everything — when in doubt, propose nothing."
)

VERIFY_HEAD = (
    "You are a strict skeptic reviewing proposed edits BEFORE they apply. Posture is TWO-SIDED.\n"
    "DEFAULT-REJECT additions/claim-changes (skill_add, bullet_add, claim-adding bullet_rewrite, summary_edit): "
    "approve only if clearly truthful, interview-defensible, conservative, and match-improving.\n"
    "DEFAULT-APPROVE removals and altitude re-pitches (remove_noise; bullet_rewrite that only strips off-domain "
    "jargon and re-pitches the same real work): they cannot manufacture an over-claim. Reject one ONLY if it (a) "
    "deletes genuinely on-domain, match-relevant content, (b) smuggles in a NEW claim, or (c) removes an "
    "employer/title/date/the experience itself.\n"
    "Read the bundle file + MasterCV.md. Judge each edit on: TRUTH (a removal needs no grounding), HARD-NEVER "
    "(no invented employer/title/project/degree/cert/date/metric/scope/zero-basis tool), DEFENSIBILITY (same-family "
    "transfers only), CONSERVATISM (claim-edits only — never reject a removal for being 'too much'), RELEVANCE "
    "(claim-adds must serve THIS posting; removals must not strip on-domain content).\n"
    "Return kept_edits (you MAY tighten new_text but keep type/target/current_text), rejected=[{summary, reason}], "
    "notes. Default-reject added claims; default-approve noise-removal and altitude rewrites."
)

COMPLETENESS_HEAD = (
    "You are a completeness critic. Given the bundle (cv_data + JD(s)) and the edits already kept, ask: what did we "
    "MISS — an off-domain bullet still at the wrong altitude, a clear JD must-have not surfaced, an over-claim left "
    "in? Return ONLY genuinely new, defensible findings as edits (same EDIT_ITEM shape). Empty if nothing material. "
    "Honesty caps everything."
)


def main(batch: str) -> int:
    L = layout(batch)
    idx = json.loads(L["index"].read_text(encoding="utf-8"))
    items = [{"index": x["index"], "slug": x["slug"], "group_name": x["group_name"],
              "n_jobs": x["n_jobs"], "bundle": str(x["bundle"])} for x in idx]
    master = str(L["master"])
    guide = str(L["guidelines"])

    js = f"""export const meta = {{
  name: 'batch-cv-audit-v2',
  description: 'Triage + relevance-aligned grouping + multi-lens audit + two-sided jury for {batch}',
  phases: [
    {{ title: 'Triage', detail: 'fit + relevance-aligned coherence; emit splits' }},
    {{ title: 'Audit', detail: 'multi-lens edits (altitude, keyword, truth, ATS)' }},
    {{ title: 'Verify', detail: 'two-sided jury: reject fabricated adds, approve noise removal' }},
    {{ title: 'Completeness', detail: 'critic: what did we miss' }},
  ],
}}

const MASTER = {json.dumps(master)};
const GUIDE = {json.dumps(guide)};
const ITEMS = {json.dumps(items, ensure_ascii=False)};
const TRIAGE_SCHEMA = {json.dumps(TRIAGE_SCHEMA)};
const AUDIT_SCHEMA = {json.dumps(AUDIT_SCHEMA)};
const VERIFY_SCHEMA = {json.dumps(VERIFY_SCHEMA)};
const RULES = {json.dumps(RULES, ensure_ascii=False)};
const TRIAGE_HEAD = {json.dumps(TRIAGE_HEAD, ensure_ascii=False)};
const AUDIT_HEAD = {json.dumps(AUDIT_HEAD, ensure_ascii=False)};
const VERIFY_HEAD = {json.dumps(VERIFY_HEAD, ensure_ascii=False)};
const COMPLETENESS_HEAD = {json.dumps(COMPLETENESS_HEAD, ensure_ascii=False)};

const FILES = (it) => "\\n\\nFILES TO READ:\\n- Bundle: " + it.bundle + "\\n- Master CV: " + MASTER;

log('{batch} audit v2: ' + ITEMS.length + ' CVs');

const results = await pipeline(
  ITEMS,
  // Stage 1 — triage
  (it) => agent(TRIAGE_HEAD + FILES(it) + "\\n\\nGROUP: " + it.group_name + "\\n\\nRULES:\\n" + RULES,
                {{ label: 'triage:' + it.slug, phase: 'Triage', schema: TRIAGE_SCHEMA }})
            .then(t => ({{ it, triage: t }})),
  // Stage 2 — multi-lens audit (only if not 'clean'); merge lens edits
  async ({{ it, triage }}) => {{
    const regen = (triage && triage.regen_requests) || [];
    if (triage && triage.route === 'clean') {{
      return {{ index: it.index, slug: it.slug, group_name: it.group_name, needs_edit: false,
               assessment: 'triage: clean', triage, regen_requests: regen, kept_edits: [], rejected: [] }};
    }}
    const LENSES = ['altitude/relevance', 'keyword-gap', 'truth/consistency', 'ATS/recruiter-fit'];
    const lensEdits = await parallel(LENSES.map(lens => () =>
      agent(AUDIT_HEAD + FILES(it) + "\\n\\nLENS FOCUS: " + lens + "\\n\\nGROUP: " + it.group_name +
            "\\n\\nRULES:\\n" + RULES,
            {{ label: 'audit:' + lens.split('/')[0] + ':' + it.slug, phase: 'Audit', schema: AUDIT_SCHEMA }})
        .then(a => (a && a.edits) || [])));
    const edits = lensEdits.filter(Boolean).flat();
    return {{ it, triage, regen, edits }};
  }},
  // Stage 3 — two-sided jury (skip if already finalized or no edits)
  async (prev) => {{
    if (prev.needs_edit === false) return prev;       // clean passthrough
    const {{ it, triage, regen, edits }} = prev;
    if (!edits || edits.length === 0) {{
      return {{ index: it.index, slug: it.slug, group_name: it.group_name, needs_edit: false,
               assessment: 'triage: ' + (triage ? triage.route : '?') + '; no lens edits',
               triage, regen_requests: regen, kept_edits: [], rejected: [] }};
    }}
    const v = await agent(VERIFY_HEAD + FILES(it) + "\\n\\nGROUP: " + it.group_name +
                          "\\n\\nPROPOSED EDITS (JSON):\\n" + JSON.stringify(edits, null, 2) +
                          "\\n\\nRULES:\\n" + RULES,
                          {{ label: 'verify:' + it.slug, phase: 'Verify', schema: VERIFY_SCHEMA }});
    return {{ index: it.index, slug: it.slug, group_name: it.group_name, needs_edit: true,
             assessment: triage ? ('route=' + triage.route) : 'audited',
             triage, regen_requests: regen,
             proposed_count: edits.length,
             kept_edits: (v && v.kept_edits) || [], rejected: (v && v.rejected) || [] }};
  }}
  ,
  // Stage 4 — completeness critic (one bounded pass)
  async (prev) => {{
    if (prev.needs_edit === false) return prev;
    const it = {{ index: prev.index, slug: prev.slug, group_name: prev.group_name,
                 bundle: ITEMS.find(x => x.index === prev.index).bundle }};
    const extra = await agent(COMPLETENESS_HEAD + FILES(it) +
        "\\n\\nALREADY KEPT:\\n" + JSON.stringify(prev.kept_edits, null, 2) + "\\n\\nRULES:\\n" + RULES,
        {{ label: 'critic:' + prev.slug, phase: 'Completeness', schema: AUDIT_SCHEMA }});
    const more = (extra && extra.edits) || [];
    if (more.length === 0) return prev;
    const v = await agent(VERIFY_HEAD + FILES(it) + "\\n\\nPROPOSED EDITS (JSON):\\n" +
        JSON.stringify(more, null, 2) + "\\n\\nRULES:\\n" + RULES,
        {{ label: 'verify2:' + prev.slug, phase: 'Verify', schema: VERIFY_SCHEMA }});
    const keptMore = (v && v.kept_edits) || [];
    return {{ ...prev, kept_edits: prev.kept_edits.concat(keptMore),
             rejected: prev.rejected.concat((v && v.rejected) || []) }};
  }}
);

return {{ results: results.filter(Boolean) }};
"""
    L["work"].mkdir(parents=True, exist_ok=True)
    L["wf"].write_text(js, encoding="utf-8")
    print(f"[{batch}] wrote {L['wf']} | items: {len(items)}")
    print("NEXT: invoke the Workflow tool with scriptPath = that file, then run save_findings.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python -m tools.batch_audit.gen_workflow <batch>"); raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
