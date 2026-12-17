"""Queue planning keeps every job with a visible state (finding A2)."""

from datetime import datetime, timedelta, timezone

import pytest

from agent.tools.job_scorer import (
    HOLD_COMPANY_LIMIT,
    HOLD_OVERLAP,
    HOLD_RUN_LIMIT,
    HOLD_SAME_VARIANT,
    plan_queue,
)

pytestmark = pytest.mark.usefixtures("ai_data_profile")

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _job(job_id, company="acme", variant="AI_Architect", score=0.8, ats="ashby", days_old=1):
    return {
        "job_id": job_id,
        "company": company,
        "resume_variant": variant,
        "composite_score": score,
        "ats_type": ats,
        "scraped_at": NOW - timedelta(days=days_old),
    }


def _plan(jobs, existing=None, max_new=100, window=30):
    return plan_queue(jobs, existing or {}, {}, max_new=max_new, window_days=window, now=NOW)


def test_six_jobs_one_company_one_queued_five_held():
    jobs = [_job(i, score=0.9 - i / 100) for i in range(6)]
    decisions = _plan(jobs)
    assert len(decisions) == 6
    assert [d["status"] for d in decisions] == ["new"] + ["held"] * 5
    assert decisions[0]["job_id"] == 0  # highest score wins
    assert {d["reason"] for d in decisions[1:]} == {HOLD_SAME_VARIANT.format(n=1)}


def test_company_limit_and_overlap():
    jobs = [
        _job(1, variant="AI_Architect", score=0.9),
        _job(2, variant="AI_Consultant", score=0.85),  # overlaps with AI_Architect
        _job(3, variant="Analytics_Manager", score=0.8),
        _job(4, variant="AI_Product_Manager", score=0.75),
        _job(5, variant="Technical_Project_Manager", score=0.7),
    ]
    by_id = {d["job_id"]: d for d in _plan(jobs)}  # ashby -> small tier, cap 3
    assert by_id[1]["status"] == "new"
    assert by_id[2]["reason"] == HOLD_OVERLAP
    assert by_id[3]["status"] == "new"
    assert by_id[4]["status"] == "new"
    assert by_id[5]["reason"] == HOLD_COMPANY_LIMIT.format(tier="small", cap=3)


def test_existing_applications_count():
    decisions = _plan([_job(1)], existing={"acme": ["AI_Architect"]})
    assert decisions[0]["reason"] == HOLD_SAME_VARIANT.format(n=1)


def test_run_limit():
    jobs = [_job(i, company=f"c{i}", score=0.9 - i / 100) for i in range(5)]
    decisions = _plan(jobs, max_new=2)
    assert [d["status"] for d in decisions] == ["new", "new", "held", "held", "held"]
    assert decisions[2]["reason"] == HOLD_RUN_LIMIT.format(limit=2)


def test_stale_jobs_are_held():
    decisions = _plan([_job(1, days_old=45), _job(2, company="other", days_old=2)])
    by_id = {d["job_id"]: d for d in decisions}
    assert by_id[1]["reason"] == "found more than 30 days ago (queue_window_days in search.yaml)"
    assert by_id[2]["status"] == "new"


def test_missing_score_sorts_last_and_naive_dates_work():
    jobs = [_job(1, score=None), _job(2, company="b", score=0.5)]
    jobs[0]["scraped_at"] = jobs[0]["scraped_at"].replace(tzinfo=None)
    decisions = _plan(jobs)
    assert [d["job_id"] for d in decisions] == [2, 1]
    assert all(d["status"] == "new" for d in decisions)


def test_jobs_without_a_company_are_not_one_employer():
    from agent.tools.job_scorer import COMPANY_NOT_LISTED

    jobs = [_job(i, company=COMPANY_NOT_LISTED) for i in range(5)] + [_job(9, company="")]
    decisions = _plan(jobs, existing={COMPANY_NOT_LISTED.lower(): ["AI_Architect"]})
    assert [d["status"] for d in decisions] == ["new"] * 6


def test_same_resume_per_company_lets_one_resume_people_see_more(use_profile, tmp_path):
    import shutil

    from tests.conftest import EXAMPLE_PROFILE

    folder = tmp_path / "p"
    shutil.copytree(EXAMPLE_PROFILE, folder)     # same_resume_per_company: 3
    use_profile(folder)
    jobs = [_job(i, variant="Data_Analyst", ats=None) for i in range(5)]
    decisions = _plan(jobs)
    assert [d["status"] for d in decisions] == ["new"] * 3 + ["held"] * 2
    assert decisions[3]["reason"] == HOLD_SAME_VARIANT.format(n=3)
    assert "same_resume_per_company: 3" in decisions[3]["reason"]
