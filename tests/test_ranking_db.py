"""Judge mode in the save stage, and the label queries, on a throwaway database."""

from unittest.mock import patch

import pytest

pytestmark = pytest.mark.db

VERDICT = {"status": "ok", "fit": 82, "score": 0.82, "decision": "apply",
           "best_resume": "Business_Analyst", "reasons": ["Leads AI products."],
           "concerns": [], "model": "test-model", "prompt": "judge-v1"}


def _raw(n):
    return {"title": f"AI Product Manager {n}", "company": "acme", "url": f"https://example.com/{n}",
            "location": "New York, NY", "description": "Own the AI roadmap.", "ats_type": "ashby",
            "ats_org": "acme", "posting_id": str(n), "resume_variant": "Data_Analyst",
            "flags": ["no visa sponsorship"]}


def test_judge_mode_saves_judged_jobs_and_leaves_errors_for_next_run(clean_db):
    from agent.nodes import save

    error = {"status": "error", "reason": "judge_error: HTTP 429"}
    with patch.object(save, "judge_batch", return_value=[VERDICT, error]) as judged, \
         patch.object(save, "score_job", side_effect=AssertionError("embedding scorer not used")):
        counts = save.save_node({"raw_jobs": [_raw(1), _raw(2)]}, ranker="judge")
    assert counts == {"saved": 1, "failed": 1, "skipped": 0}
    assert len(judged.call_args.args[0]) == 2
    with clean_db.get_conn() as conn:
        rows = conn.execute(
            "SELECT j.url, jm.resume_variant, jm.composite_score, jm.ranker, jm.judge, jm.flags "
            "FROM job_matches jm JOIN jobs j ON j.id = jm.job_id").fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert row["url"] == "https://example.com/1"
    assert (row["resume_variant"], row["composite_score"], row["ranker"]) == ("Business_Analyst", 0.82, "judge")
    assert row["judge"]["fit"] == 82 and row["judge"]["reasons"] == ["Leads AI products."]
    assert row["flags"] == ["no visa sponsorship"]
    assert "https://example.com/2" not in clean_db.get_existing_job_urls()


def test_unknown_ranker_is_refused(clean_db):
    from agent.nodes import save

    with pytest.raises(ValueError):
        save.save_node({"raw_jobs": []}, ranker="vibes")


def test_labels_and_both_rankers_scores(clean_db):
    db = clean_db
    ids = []
    for n, score in ((1, 0.9), (2, 0.4), (3, 0.7)):
        ids.append(db.save_scored_job(
            {"title": f"Role {n}", "company": "acme", "url": f"https://example.com/{n}",
             "description": "x", "ats_type": "ashby", "ats_org": "acme", "posting_id": str(n)},
            {"resume_variant": "Data_Analyst", "composite_score": score},
        ))
    assert [r["job_id"] for r in db.get_label_candidates()] == [ids[1], ids[2], ids[0]]  # lowest first

    db.save_job_label(ids[0], False)
    db.save_job_label(ids[1], True, "great team")
    db.save_job_label(ids[1], True, "still yes")          # relabelling replaces
    assert db.count_job_labels() == {"total": 2, "yes": 1}
    assert [r["job_id"] for r in db.get_label_candidates()] == [ids[2]]

    # A verdict kept for evaluation does not change the embedding score.
    assert db.store_judge_verdict(ids[1], {**VERDICT, "fit": 75})
    rows = {r["job_id"]: r for r in db.get_labelled_jobs()}
    assert rows[ids[0]]["would_apply"] is False and rows[ids[0]]["judge_score"] is None
    assert rows[ids[1]]["embedding_score"] == pytest.approx(0.4)
    assert rows[ids[1]]["judge_score"] == pytest.approx(0.75)

    # A later embedding rescore keeps the verdict.
    db.insert_match(ids[1], {"resume_variant": "Data_Analyst", "composite_score": 0.5})
    assert {r["job_id"]: r for r in db.get_labelled_jobs()}[ids[1]]["judge_score"] == pytest.approx(0.75)
