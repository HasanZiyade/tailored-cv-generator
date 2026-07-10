from tools.batch_audit.apply_edits import apply_one


def _cv():
    return {"experience": [{"title": "Founder", "company": "Acme Docs", "dates": "2026",
            "bullets": ["Architected a 19-table BCNF PostgreSQL database with Drizzle ORM and Supabase RLS.",
                        "Tracked clients, documents, and billing."]}], "skills": []}


def test_altitude_bullet_rewrite_applies():
    cv = _cv()
    edits = [{"type": "bullet_rewrite", "target": "Founder @ Acme Docs",
              "current_text": "Architected a 19-table BCNF PostgreSQL database with Drizzle ORM and Supabase RLS.",
              "new_text": "Built and ran the system tracking clients, documents, tasks, and billing with audit trails.",
              "lens": "altitude/relevance"}]
    out, applied, failed = apply_one(cv, edits)
    assert failed == []
    assert "19-table" not in out["experience"][0]["bullets"][0]
    assert "audit trails" in out["experience"][0]["bullets"][0]


def test_remove_noise_drops_offdomain_bullet():
    cv = _cv()
    edits = [{"type": "remove_noise", "target": "Founder @ Acme Docs", "new_text": "",
              "current_text": "Architected a 19-table BCNF PostgreSQL database with Drizzle ORM and Supabase RLS."}]
    out, applied, failed = apply_one(cv, edits)
    assert failed == []
    assert len(out["experience"][0]["bullets"]) == 1
    assert "19-table" not in out["experience"][0]["bullets"][0]
