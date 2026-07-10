# server/packer.py
"""Pure (network-free) relevance ranking and bullet selection for the
page-fit packer. The LLM-driven trim/expand functions in server.py defer
their which-bullets decisions to these helpers so the choice is
deterministic, testable, and keyword-aware."""
from __future__ import annotations

import re

# Common English words that carry no role-relevance signal; excluded from the
# token overlap so they never inflate a bullet's relevance score (e.g. a shared
# "and" between the JD and a bullet must not count as a keyword hit).
_STOPWORDS = {
    "a", "an", "and", "or", "the", "of", "to", "in", "on", "for", "with", "at",
    "by", "from", "as", "is", "are", "be", "we", "you", "our", "your", "this",
    "that", "these", "those", "it", "its", "into", "per", "via",
}


def _tokens(text: str) -> set[str]:
    """Lowercased distinct word tokens (>=2 chars), minus common stopwords.

    Leading/trailing '.' is stripped so a sentence-final term ("Kubernetes.")
    still matches the bare token ("kubernetes"), while internal dots
    ("node.js", "3.5") are preserved."""
    out = set()
    for raw in re.findall(r"[A-Za-z0-9+#.]{2,}", text.lower()):
        t = raw.strip(".")
        if len(t) >= 2 and t not in _STOPWORDS:
            out.add(t)
    return out


def _jd_terms(jd_text: str) -> set[str]:
    """Distinct, stopword-filtered JD tokens used as the relevance vocabulary."""
    return _tokens(jd_text)


def bullet_relevance(bullet: str, jd_text: str) -> int:
    """Count of DISTINCT JD terms that appear in `bullet` on word boundaries,
    case-insensitive, ignoring common stopwords. Higher == more relevant."""
    if not bullet or not jd_text:
        return 0
    return len(_tokens(bullet) & _jd_terms(jd_text))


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


def choose_bullet_to_drop(cv: dict, jd_text: str) -> tuple[str, int, int] | None:
    """Pick the single least-valuable bullet to remove to shrink the CV by one
    line, or None if no bullet can be removed without emptying a section entry.

    Returns (section, entry_index, bullet_index) where section is "experience"
    or "projects". Experience is drained before projects, so the featured
    projects survive longest. Within a section the globally least JD-relevant
    bullet is chosen; ties prefer the longest entry, then the latest bullet
    position. An entry is never reduced below one bullet.

    This is the deterministic engine behind page-budget enforcement: the model
    over-produces a ranked bullet pool, and this drops the weakest lines (even
    keyword-bearing ones, when fitting demands it) until the CV fits the page."""
    for section in ("experience", "projects"):
        entries = cv.get(section) or []
        best = None  # (sort_key, entry_idx, bullet_idx)
        for ei, entry in enumerate(entries):
            bullets = entry.get("bullets", []) or []
            if len(bullets) <= 1:
                continue  # floor: never empty an entry
            for bi, b in enumerate(bullets):
                # least relevant first; ties -> longer entry, then later bullet,
                # then later entry (all via negation so smaller key == drop first).
                key = (bullet_relevance(b, jd_text), -len(bullets), -bi, -ei)
                if best is None or key < best[0]:
                    best = (key, ei, bi)
        if best is not None:
            return (section, best[1], best[2])
    return None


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
