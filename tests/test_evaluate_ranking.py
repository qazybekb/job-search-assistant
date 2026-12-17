"""The ranking evaluation script. No database or model calls."""

import json

import pytest

from scripts import evaluate_ranking as ev


def row(job_id, label, embedding=None, judge=None, title=None, **extra):
    base = {"job_id": job_id, "title": f"Role {job_id}", "company": "Co", "location": "New York, NY",
            "url": f"https://example.com/{job_id}", "description": "Python.", "salary_range": None,
            "is_remote": False, "would_apply": label, "embedding_score": embedding,
            "judge_score": judge, "title_score": title}
    base.update(extra)
    return base


def test_rankers_use_only_jobs_they_scored():
    rows = [row(1, True, embedding=0.9, judge=0.8), row(2, False, embedding=0.95),
            row(3, True, judge=0.7, title=0.6)]
    out = ev.evaluate(rows, k=10, needed=8)
    assert out["labels"] == {"total": 3, "yes": 2}
    assert out["rankers"]["embedding"]["n"] == 2
    assert out["rankers"]["embedding"]["pairwise_accuracy"] == 0.0
    assert out["rankers"]["judge"]["n"] == 2
    assert out["rankers"]["title"]["n"] == 1
    assert out["rankers"]["judge"]["meets_target"] is None      # fewer than k scored


def test_target_is_checked_on_the_top_k():
    rows = [row(i, i < 8, judge=1 - i / 100) for i in range(12)]
    out = ev.evaluate(rows, k=10, needed=8)
    assert out["rankers"]["judge"]["top_k_hits"] == 8
    assert out["rankers"]["judge"]["meets_target"] is True


def test_pending_until_enough_labels():
    out = ev.evaluate([row(1, True, judge=0.9)], k=10, needed=8, min_labels=50)
    assert out["pending"] is True
    assert "50" in out["pending_reason"] and "1" in out["pending_reason"]
    many = [row(i, i % 2 == 0, judge=0.5) for i in range(50)]
    assert ev.evaluate(many, k=10, needed=8, min_labels=50)["pending"] is False


def test_rules_that_drop_jobs_the_user_wants_are_counted():
    rows = [row(1, True, description="Fluent German is required for this role."),
            row(2, False, description="Fluent German is required for this role."),
            row(3, True)]
    out = ev.evaluate(rows, k=10, needed=8, needs_sponsorship=None, work_countries=None)
    assert out["rules"]["rejects_yes"] == [{"job_id": 1, "title": "Role 1", "reason": out["rules"]["rejects_yes"][0]["reason"]}]
    assert "german" in out["rules"]["rejects_yes"][0]["reason"].lower()
    assert out["rules"]["rejects_no"] == 1


def test_format_report_mentions_each_ranker_and_pending():
    rows = [row(i, i % 3 == 0, embedding=i / 20, judge=(20 - i) / 20) for i in range(20)]
    text = ev.format_report(ev.evaluate(rows, k=10, needed=8, min_labels=50))
    for word in ("embedding", "judge", "title", "pending"):
        assert word in text.lower()


def test_main_prints_json_and_runs_the_judge_only_when_asked(monkeypatch, capsys):
    rows = [row(1, True, embedding=0.9), row(2, False, embedding=0.1)]
    monkeypatch.setattr(ev.db, "get_labelled_jobs", lambda: [dict(r) for r in rows])
    judged = []
    monkeypatch.setattr(ev, "judge_batch", lambda jobs: judged.extend(jobs) or [
        {"status": "ok", "fit": 90, "score": 0.9, "decision": "apply", "best_resume": "Data_Analyst",
         "reasons": ["r"], "concerns": [], "model": "m", "prompt": "p"},
        {"status": "error", "reason": "judge_error: HTTP 429"}])
    stored = []
    monkeypatch.setattr(ev.db, "store_judge_verdict", lambda job_id, verdict: stored.append((job_id, verdict["fit"])) or True)

    assert ev.main(["--json"]) == 0
    assert judged == [] and stored == []
    out = json.loads(capsys.readouterr().out)
    assert out["rankers"]["embedding"]["n"] == 2

    assert ev.main(["--json", "--judge"]) == 0
    assert [j["job_id"] for j in judged] == [1, 2]
    assert stored == [(1, 90)]                       # errors are not stored
    out = json.loads(capsys.readouterr().out)
    assert out["judge_run"] == {"judged": 1, "errors": 1}
    assert out["rankers"]["judge"]["n"] == 1


def test_main_with_no_labels(monkeypatch, capsys):
    monkeypatch.setattr(ev.db, "get_labelled_jobs", lambda: [])
    assert ev.main([]) == 0
    assert "label_jobs.py" in capsys.readouterr().out
