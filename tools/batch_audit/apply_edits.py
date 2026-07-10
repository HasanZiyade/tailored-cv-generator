"""Step 4 — apply the skeptic-approved edits to each original cv_data
DETERMINISTICALLY, so nothing changes except what an edit explicitly specifies.

Input : audit_work/<batch>/findings.json   (workflow output: per-group kept_edits)
        audit_work/<batch>/bundles/NN.json  (original cv_data + jobs)
Output: audit_work/<batch>/patched/NN.json  (patched cv_data; changed groups only)
        audit_work/<batch>/changelog.json   (applied / failed / unchanged, per group)

Edit shape: {type, target, current_text, new_text, jd_evidence, master_grounding,
             defensibility, risk}; type in
  skill_add | bullet_add | bullet_rewrite | summary_edit | remove_noise

remove_noise convention learned from real agent output:
  - new_text empty       -> remove the single item (current_text) OR the whole
                            redundant "Additional"/"Other" dumping-ground category.
  - new_text non-empty   -> a category TRIM: new_text lists the items to KEEP.
Removals are SCOPED to the target category so a generic token (e.g. "Azure") can't
clobber a different category's item (e.g. "Azure DevOps"). skill_add splits
comma/JSON lists (respecting parentheses), dedups on base name ("Azure DevOps" !=
"Azure"), and never injects a claim. Immutable fields (contact, education, certs,
employer/title/date) are never touched here.

Usage:  python -m tools.batch_audit.apply_edits <batch>
"""
from __future__ import annotations
import json, re, difflib, sys

from tools.batch_audit.paths import layout


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower()).rstrip(".,;:")


def find_exp(cv: dict, target: str):
    exps = cv.get("experience") or []
    tgt = norm(target)
    t_title, t_comp = (tgt.split("@", 1) + [""])[:2] if "@" in tgt else (tgt, tgt)
    t_title, t_comp = t_title.strip(), t_comp.strip()
    best, best_score = None, 0.0
    for e in exps:
        comp = norm(e.get("company", "")); title = norm(e.get("title", ""))
        combo = f"{title} @ {comp}"
        score = 0.0
        if t_comp and (t_comp in comp or comp in t_comp):
            score += 0.6
        if t_title and (t_title in title or title in t_title):
            score += 0.4
        score = max(score, difflib.SequenceMatcher(None, tgt, combo).ratio())
        if score > best_score:
            best, best_score = e, score
    return best if best_score >= 0.5 else None


def find_bullet_idx(bullets: list[str], current: str) -> int:
    cur = norm(current)
    if not cur:
        return -1
    for i, b in enumerate(bullets):
        if norm(b) == cur:
            return i
    for i, b in enumerate(bullets):
        nb = norm(b)
        if cur in nb or nb in cur:
            return i
    best_i, best_r = -1, 0.0
    for i, b in enumerate(bullets):
        r = difflib.SequenceMatcher(None, cur, norm(b)).ratio()
        if r > best_r:
            best_i, best_r = i, r
    return best_i if best_r >= 0.7 else -1


def _word_match(needle: str, hay: str) -> bool:
    n, h = norm(needle), norm(hay)
    if not n:
        return False
    return n == h or re.search(r"\b" + re.escape(n) + r"\b", h) is not None


def rewrite_skill_item(cv: dict, current: str, new: str) -> str | None:
    for c in cv.get("skills") or []:
        items = c.get("items", [])
        idx = find_bullet_idx(items, current)
        if idx >= 0:
            items[idx] = new
            return c.get("category")
    return None


def item_match(a: str, b: str) -> bool:
    return _word_match(a, b) or _word_match(b, a)


def _base(x: str) -> str:
    return norm(re.sub(r"\(.*?\)", "", x or "")).strip()


def dup_skill(a: str, b: str) -> bool:
    return norm(a) == norm(b) or (_base(a) != "" and _base(a) == _base(b))


def split_items(s: str) -> list[str]:
    s = (s or "").strip()
    if not s:
        return []
    if s.startswith("["):
        try:
            return [str(x).strip() for x in json.loads(s) if str(x).strip()]
        except Exception:
            pass
    out, buf, depth = [], "", 0
    for ch in s:
        if ch in "([{":
            depth += 1; buf += ch
        elif ch in ")]}":
            depth = max(0, depth - 1); buf += ch
        elif ch == "," and depth == 0:
            if buf.strip():
                out.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        out.append(buf.strip())
    return out


def strip_label(x: str) -> str:
    m = re.match(r"^([A-Z][A-Za-z]{0,11}):\s*(.+)$", x.strip())
    return m.group(2).strip() if m else x.strip()


def parse_keep_list(s: str) -> list[str]:
    s = (s or "").strip()
    if not s:
        return []
    if s.startswith("["):
        try:
            return [str(x).strip() for x in json.loads(s) if str(x).strip()]
        except Exception:
            pass
    return [p.strip().strip('"').strip() for p in s.split(",") if p.strip().strip('"').strip()]


def prune_empty_skill_cats(cv: dict) -> list[str]:
    cats = cv.get("skills") or []
    dropped = [c.get("category") for c in cats if not (c.get("items") or [])]
    cv["skills"] = [c for c in cats if (c.get("items") or [])]
    return dropped


def find_skill_cat(cv: dict, target: str):
    tgt = norm(target)
    cats = cv.get("skills") or []
    for c in cats:
        if norm(c.get("category", "")) == tgt:
            return c
    for c in cats:
        nc = norm(c.get("category", ""))
        if tgt and (tgt in nc or nc in tgt):
            return c
    best, best_r = None, 0.0
    for c in cats:
        r = difflib.SequenceMatcher(None, tgt, norm(c.get("category", ""))).ratio()
        if r > best_r:
            best, best_r = c, r
    return best if best_r >= 0.6 else None


def apply_one(cv: dict, edits: list[dict]) -> tuple[dict, list, list]:
    cv = json.loads(json.dumps(cv))  # deep copy
    applied, failed = [], []
    for e in edits:
        # Edits may carry extra metadata keys (e.g. "lens"); only the known fields below are read.
        t = (e.get("type") or "").strip()
        tgt = e.get("target") or ""
        cur = e.get("current_text") or ""
        new = (e.get("new_text") or "").strip()
        try:
            if t == "summary_edit":
                if new:
                    cv["summary"] = new
                    applied.append({**e, "_note": "summary replaced"})
                else:
                    failed.append({**e, "_why": "empty new_text"})
            elif t == "skill_add":
                cand = [strip_label(x) for x in split_items(new)]
                cand = [x for x in cand if x]
                existing = [it for c in (cv.get("skills") or []) for it in c.get("items", [])]
                to_add = []
                for x in cand:
                    if any(dup_skill(x, ex) for ex in existing) or any(dup_skill(x, y) for y in to_add):
                        continue
                    to_add.append(x)
                if not to_add:
                    failed.append({**e, "_why": "all proposed skill(s) already present"})
                else:
                    cat = find_skill_cat(cv, tgt)
                    if cat is None:
                        cv.setdefault("skills", []).append({"category": tgt or "Skills", "items": list(to_add)})
                        applied.append({**e, "_note": f"new category '{tgt}' with {to_add}"})
                    else:
                        cat.setdefault("items", []).extend(to_add)
                        applied.append({**e, "_note": f"added {to_add} to '{cat.get('category')}'"})
            elif t == "bullet_add":
                exp = find_exp(cv, tgt)
                if exp is None:
                    failed.append({**e, "_why": "experience target not found"})
                elif any(norm(b) == norm(new) for b in exp.get("bullets", [])):
                    failed.append({**e, "_why": "bullet already present"})
                else:
                    exp.setdefault("bullets", []).append(new)
                    applied.append({**e, "_note": f"added bullet to {exp.get('company')}"})
            elif t == "bullet_rewrite":
                if not new:
                    failed.append({**e, "_why": "empty new_text"}); continue
                exp = find_exp(cv, tgt)
                idx = find_bullet_idx(exp.get("bullets", []), cur) if exp else -1
                if exp is not None and idx >= 0:
                    old = exp["bullets"][idx]
                    exp["bullets"][idx] = new
                    applied.append({**e, "_note": f"rewrote bullet in {exp.get('company')}", "_old": old})
                else:
                    cat = rewrite_skill_item(cv, cur, new)
                    if cat:
                        applied.append({**e, "_note": f"rewrote skill item in '{cat}'"})
                    elif exp is None:
                        failed.append({**e, "_why": "experience target not found"})
                    else:
                        failed.append({**e, "_why": "current bullet not matched"})
            elif t == "remove_noise" and parse_keep_list(new):
                keep = parse_keep_list(new)
                cat = find_skill_cat(cv, tgt)
                if cat is None:
                    failed.append({**e, "_why": "trim target category not found"})
                else:
                    orig = list(cat.get("items", []))
                    new_items = [it for it in orig if any(item_match(k, it) for k in keep)]
                    if new_items and len(new_items) < len(orig):
                        dropped = [it for it in orig if it not in new_items]
                        cat["items"] = new_items
                        applied.append({**e, "_note": f"trimmed skills '{cat.get('category')}' -> kept {new_items}",
                                        "_old": ", ".join(str(x) for x in dropped)})
                    elif new_items == orig:
                        failed.append({**e, "_why": "trim keep-list equals original (no change)"})
                    else:
                        failed.append({**e, "_why": "trim keep-list matched no original items"})
            elif t == "remove_noise":
                cat = find_skill_cat(cv, tgt)
                removed = False
                if cat is not None:
                    items = cat.get("items", [])
                    keep = [x for x in items if not dup_skill(cur, x)]
                    if len(keep) != len(items):
                        dropped = [x for x in items if x not in keep]
                        cat["items"] = keep
                        removed = True
                        applied.append({**e, "_note": f"removed {dropped} from skills '{cat.get('category')}'"})
                    else:
                        covered = sum(1 for it in items if norm(it) in norm(cur))
                        name_in = bool(norm(cat.get("category", "")) and norm(cat.get("category", "")) in norm(cur))
                        if items and (name_in or covered >= max(1, (len(items) + 1) // 2)):
                            cv["skills"] = [c for c in cv.get("skills", []) if c is not cat]
                            removed = True
                            applied.append({**e, "_note": f"removed whole skills category '{cat.get('category')}'",
                                            "_old": ", ".join(str(x) for x in items)})
                if not removed:
                    for c in cv.get("skills") or []:
                        items = c.get("items", [])
                        keep = [x for x in items if not dup_skill(cur, x)]
                        if len(keep) != len(items):
                            c["items"] = keep
                            removed = True
                            applied.append({**e, "_note": f"removed '{cur}' from skills '{c.get('category')}'"})
                            break
                if not removed:
                    exp = find_exp(cv, tgt)
                    idx = find_bullet_idx(exp.get("bullets", []), cur) if exp else -1
                    if exp is not None and idx >= 0:
                        old = exp["bullets"].pop(idx)
                        applied.append({**e, "_note": f"removed bullet from {exp.get('company')}", "_old": old})
                    else:
                        failed.append({**e, "_why": "noise target not found"})
            else:
                failed.append({**e, "_why": f"unknown type {t}"})
        except Exception as ex:
            failed.append({**e, "_why": f"exception {ex!r}"})
    dropped = prune_empty_skill_cats(cv)
    if dropped:
        applied.append({"type": "prune_empty_category", "new_text": "", "target": ", ".join(dropped),
                        "_note": f"pruned now-empty skills categories: {dropped}"})
    return cv, applied, failed


def main(batch: str) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    L = layout(batch)
    if L["patched"].exists():
        for p in L["patched"].glob("*.json"):
            p.unlink()
    findings = json.loads(L["findings"].read_text(encoding="utf-8"))
    if isinstance(findings, dict):
        findings = findings.get("results") or findings.get("findings") or []
    L["patched"].mkdir(parents=True, exist_ok=True)
    changelog, n_changed = [], 0
    for f in findings:
        i = f["index"]
        bundle = json.loads((L["bundles"] / f"{i:02d}.json").read_text(encoding="utf-8"))
        cv = bundle["cv_data"]
        kept = f.get("kept_edits") or []
        if not kept:
            changelog.append({"index": i, "slug": bundle["slug"], "group_name": bundle["group_name"],
                              "changed": False, "assessment": f.get("assessment", ""),
                              "applied": [], "failed": [], "rejected": f.get("rejected", []),
                              "triage": f.get("triage")})
            continue
        patched, applied, failed = apply_one(cv, kept)
        changed = bool(applied)
        if changed:
            n_changed += 1
            (L["patched"] / f"{i:02d}.json").write_text(
                json.dumps(patched, indent=2, ensure_ascii=False), encoding="utf-8")
        changelog.append({"index": i, "slug": bundle["slug"], "group_name": bundle["group_name"],
                          "changed": changed, "assessment": f.get("assessment", ""),
                          "applied": applied, "failed": failed, "rejected": f.get("rejected", []),
                          "triage": f.get("triage")})
    L["changelog"].write_text(json.dumps(changelog, indent=2, ensure_ascii=False), encoding="utf-8")
    n_applied = sum(len(c["applied"]) for c in changelog)
    n_failed = sum(len(c["failed"]) for c in changelog)
    print(f"[{batch}] groups={len(changelog)} changed={n_changed} "
          f"edits_applied={n_applied} edits_failed={n_failed}")
    for c in changelog:
        if c["failed"]:
            print(f"  [{c['index']:02d}] {c['slug']}: {len(c['failed'])} failed -> "
                  + "; ".join(x.get("_why", "?") for x in c["failed"]))
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python -m tools.batch_audit.apply_edits <batch>"); raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
