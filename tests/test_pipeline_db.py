"""Pipeline behaviour against a throwaway Postgres (findings A1, A2, C1, C2)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from agent.tools.job_scorer import HOLD_RUN_LIMIT, HOLD_SAME_VARIANT

pytestmark = pytest.mark.db

FAKE_SCORES = {
    "composite_score": 0.8,
    "cross_encoder_score": 0.5,
    "skills_coverage": 0.5,
    "title_relevance": 0.9,
    "location_score": 1.0,
    "skills_matched": ["python"],
    "skills_missing": [],
}


@pytest.fixture(autouse=True)
def _one_job_per_resume_per_company(tmp_path, use_profile):
    """These tests count holds with the default of one job per company per resume."""
    import shutil

    from tests.conftest import EXAMPLE_PROFILE

    folder = tmp_path / "profile"
    shutil.copytree(EXAMPLE_PROFILE, folder)
    text = (folder / "companies.yaml").read_text(encoding="utf-8")
    (folder / "companies.yaml").write_text(
        text.replace("same_resume_per_company: 3", "same_resume_per_company: 1"), encoding="utf-8")
    use_profile(folder)


@pytest.fixture(autouse=True)
def _no_models():
    """The real scorers load 1.7 GB of models; tests use fixed scores."""
    with patch("agent.nodes.save.jd_resume_match", return_value=0.6), patch(
        "agent.nodes.save.score_candidate", side_effect=lambda *a, **k: dict(FAKE_SCORES)
    ), patch("agent.nodes.save.reset_calibration_cache"):
        yield


def _raw(n, company="acme", variant="Data_Analyst", **extra):
    job = {
        "title": f"ML Engineer {n}",
        "company": company,
        "url": f"https://jobs.example.com/{company}/{n}",
        "location": "New York, NY",
        "description": "Python and PyTorch",
        "ats_type": "ashby",
        "ats_org": company,
        "posting_id": f"{company}-{n}",
        "resume_variant": variant,
        "classify_reason": "fits",
    }
    job.update(extra)
    return job


def _rows(db, sql, params=()):
    with db.get_conn() as conn:
        return conn.execute(sql, params).fetchall()


def test_bad_rows_do_not_stop_the_run_and_are_retried(clean_db):
    from agent.nodes.save import save_node

    jobs = [
        _raw(1),
        _raw(2, resume_variant=""),            # classifier gave no resume
        _raw(3, resume_variant="Data_Wizard"),  # unknown resume
        _raw(4, title=None),                    # no title
        _raw(5, company="other"),
        _raw(6, ats_type="taleo"),              # fails a database CHECK
    ]
    result = save_node({"raw_jobs": jobs})
    assert result == {"saved": 2, "failed": 4, "skipped": 0}
    saved = {r["url"] for r in _rows(clean_db, "SELECT url FROM jobs")}
    assert saved == {jobs[0]["url"], jobs[4]["url"]}
    assert len(_rows(clean_db, "SELECT * FROM job_matches")) == 2

    # The failed jobs were not saved, so the next run sees them again.
    fixed = [_raw(2), _raw(3, resume_variant="Business_Analyst"), _raw(4), _raw(6)]
    assert save_node({"raw_jobs": fixed})["saved"] == 4
    # Nothing half-written: every saved job has its match.
    assert _rows(clean_db, "SELECT COUNT(*) AS n FROM jobs j LEFT JOIN job_matches m ON m.job_id = j.id WHERE m.id IS NULL")[0]["n"] == 0


def test_saving_twice_is_harmless(clean_db):
    from agent.nodes.save import save_node

    assert save_node({"raw_jobs": [_raw(1)]})["saved"] == 1
    assert save_node({"raw_jobs": [_raw(1)]})["skipped"] == 1
    # Same posting under a new URL updates the existing row.
    from agent.nodes.save import normalize_job, score_job

    moved = _raw(1, url="https://jobs.example.com/acme/1?src=x", description="New text")
    job_id = clean_db.save_scored_job(normalize_job(moved), score_job(moved, "Data_Analyst"))
    rows = _rows(clean_db, "SELECT id, description FROM jobs")
    assert len(rows) == 1 and rows[0]["id"] == job_id and rows[0]["description"] == "New text"


def test_every_scored_job_is_queued_or_held(clean_db):
    from agent.nodes.queue import queue_node
    from agent.nodes.save import save_node

    save_node({"raw_jobs": [_raw(i) for i in range(6)]})
    assert queue_node() == {"queued": 1, "held": 5}
    rows = _rows(clean_db, "SELECT status, status_reason FROM applications ORDER BY id")
    assert len(rows) == 6
    assert sorted(r["status"] for r in rows) == ["held"] * 5 + ["new"]
    assert {r["status_reason"] for r in rows if r["status"] == "held"} == {
        HOLD_SAME_VARIANT.format(n=1)
    }

    # Running again changes nothing.
    assert queue_node() == {"queued": 0, "held": 5}

    # The user declines the queued job: a held one takes its place.
    clean_db.update_status(
        _rows(clean_db, "SELECT id FROM applications WHERE status = 'new'")[0]["id"], "not_interested"
    )
    assert queue_node() == {"queued": 1, "held": 4}


def test_the_platform_is_the_career_page_system_or_the_job_site(clean_db):
    from agent.nodes.queue import queue_node
    from agent.nodes.save import save_node

    on_a_site = {"ats_type": None, "ats_org": None, "posting_id": None}
    save_node({"raw_jobs": [
        _raw(1, "acme", ats_type="teamtailor", source="teamtailor_direct"),
        _raw(2, "beta", source="himalayas", **on_a_site),
        _raw(3, "gamma", source="indeed", **on_a_site),
    ]})
    queue_node()
    rows = _rows(clean_db, "SELECT j.company, a.platform FROM applications a JOIN jobs j ON j.id = a.job_id")
    assert {r["company"]: r["platform"] for r in rows} == {"acme": "teamtailor", "beta": "himalayas", "gamma": "indeed"}


def test_user_statuses_are_never_overwritten(clean_db):
    from agent.nodes.queue import queue_node
    from agent.nodes.save import save_node

    save_node({"raw_jobs": [_raw(i) for i in range(3)]})
    queue_node()
    held = _rows(clean_db, "SELECT id FROM applications WHERE status = 'held' ORDER BY id")
    clean_db.update_status(held[0]["id"], "interested")
    queue_node()
    row = _rows(clean_db, "SELECT status FROM applications WHERE id = %s", (held[0]["id"],))[0]
    assert row["status"] == "interested"


def test_run_limit_queues_the_rest_later(clean_db):
    from agent.nodes.queue import queue_node
    from agent.nodes.save import save_node

    save_node({"raw_jobs": [_raw(i, company=f"c{i}") for i in range(5)]})
    assert queue_node(max_new=2) == {"queued": 2, "held": 3}
    reasons = {r["status_reason"] for r in _rows(clean_db, "SELECT status_reason FROM applications WHERE status = 'held'")}
    assert reasons == {HOLD_RUN_LIMIT.format(limit=2)}
    assert queue_node(max_new=2) == {"queued": 2, "held": 1}


def test_old_jobs_are_held_as_stale(clean_db):
    from agent.nodes.queue import queue_node
    from agent.nodes.save import save_node

    save_node({"raw_jobs": [_raw(1)]})
    with clean_db.get_conn() as conn:
        conn.execute("UPDATE jobs SET scraped_at = NOW() - INTERVAL '40 days'")
    assert queue_node() == {"queued": 0, "held": 1}
    assert _rows(clean_db, "SELECT status_reason FROM applications")[0]["status_reason"] == (
        "found more than 30 days ago (queue_window_days in search.yaml)"
    )


def test_status_dates_and_history_are_kept(clean_db):
    """C1: applied_at is set however the status changes, and every change is logged."""
    from agent.nodes.queue import queue_node
    from agent.nodes.save import save_node

    save_node({"raw_jobs": [_raw(1)]})
    queue_node()
    app_id = _rows(clean_db, "SELECT id FROM applications")[0]["id"]

    clean_db.update_status(app_id, "interested")
    # The web app updates the row directly; the database still sets the date.
    with clean_db.get_conn() as conn:
        conn.execute("UPDATE applications SET status = 'applied' WHERE id = %s", (app_id,))
    row = _rows(clean_db, "SELECT * FROM applications WHERE id = %s", (app_id,))[0]
    assert row["approved_at"] is not None
    assert row["applied_at"] is not None
    assert row["response_at"] is None

    clean_db.update_status(app_id, "interview")
    row = _rows(clean_db, "SELECT * FROM applications WHERE id = %s", (app_id,))[0]
    assert row["response_at"] is not None

    events = _rows(
        clean_db,
        "SELECT from_status, to_status FROM application_events WHERE application_id = %s ORDER BY id",
        (app_id,),
    )
    assert [(e["from_status"], e["to_status"]) for e in events] == [
        (None, "new"),
        ("new", "interested"),
        ("interested", "applied"),
        ("applied", "interview"),
    ]


def test_closed_applications_are_kept(clean_db):
    """C2: cleanup no longer deletes closed applications."""
    from agent.nodes.queue import queue_node
    from agent.nodes.save import save_node

    save_node({"raw_jobs": [_raw(1)]})
    queue_node()
    with clean_db.get_conn() as conn:
        conn.execute(
            """UPDATE applications SET status = 'rejected',
                   response_at = NOW() - INTERVAL '200 days'"""
        )
        conn.execute(
            """INSERT INTO rejected_jobs (url, title, company, reason, rejected_at)
               VALUES ('https://old', 't', 'c', 'r', NOW() - INTERVAL '200 days')"""
        )
    clean_db.cleanup_old_data()
    assert len(_rows(clean_db, "SELECT * FROM applications")) == 1
    assert _rows(clean_db, "SELECT * FROM rejected_jobs") == []


def test_board_failures_are_recorded(clean_db):
    clean_db.upsert_board_scrape("ashby", "acme", 10, 2, 100)
    assert clean_db.get_board_last_scraped("ashby", "acme") is not None
    clean_db.upsert_board_scrape("ashby", "acme", error="Ashby acme: HTTP 404")
    clean_db.upsert_board_scrape("ashby", "acme", error="Ashby acme: HTTP 404")
    row = _rows(clean_db, "SELECT * FROM scrape_boards")[0]
    assert (row["last_status"], row["consecutive_failures"]) == ("error", 2)
    assert row["last_error"] == "Ashby acme: HTTP 404"
    # A failed board is not "fresh", so the next run tries it again.
    assert clean_db.get_board_last_scraped("ashby", "acme") is None
    clean_db.upsert_board_scrape("ashby", "acme", 3, 1, 50)
    row = _rows(clean_db, "SELECT * FROM scrape_boards")[0]
    assert (row["last_status"], row["consecutive_failures"], row["last_error"]) == ("ok", 0, None)


def test_partial_boards_keep_their_counts_but_are_not_fresh(clean_db):
    db = clean_db
    db.upsert_board_scrape("workday", "adobe", 20, 3, 900,
                           error="Workday adobe/external: HTTP 429 on page 2", partial=True)
    row = _rows(db, "SELECT * FROM scrape_boards")[0]
    assert (row["last_status"], row["jobs_found"], row["jobs_relevant"]) == ("partial", 20, 3)
    assert row["last_error"] == "Workday adobe/external: HTTP 429 on page 2"
    assert row["consecutive_failures"] == 1
    # Not fresh: the next run reads the board again.
    assert db.get_board_last_scraped("workday", "adobe") is None


def test_scrape_node_counts_failed_boards(clean_db, monkeypatch, boards_profile):
    from agent.nodes import scrape
    from agent.nodes.scrapers import BoardError

    def broken(*args):
        raise BoardError("Greenhouse acme: HTTP 404")

    boards_profile(greenhouse=["acme"])
    monkeypatch.setattr(scrape, "scrape_greenhouse", broken)
    monkeypatch.setattr(scrape, "scrape_jobspy", lambda *a: ([], []))
    result = scrape.scrape_node({"search_queries": [], "location": "US"})
    assert result["boards_failed"] == 1
    row = _rows(clean_db, "SELECT last_status, last_error FROM scrape_boards")[0]
    assert row == {"last_status": "error", "last_error": "Greenhouse acme: HTTP 404"}


def test_stranded_jobs_are_recovered(clean_db, monkeypatch):
    """Jobs saved by an old crashed run (no match, no application) get scored."""
    from agent.nodes import save
    from agent.tools import job_classifier

    with clean_db.get_conn() as conn:
        for n, title in ((1, "ML Engineer"), (2, "Data Scientist"), (3, "Data Engineer")):
            conn.execute(
                "INSERT INTO jobs (title, company, url, description) VALUES (%s, 'acme', %s, 'ML work')",
                (title, f"https://x/{n}"),
            )
        # A job saved by the removed scripts: matched, but with no overall score.
        conn.execute(
            "INSERT INTO jobs (title, company, url, description) VALUES ('AI Architect', 'acme', 'https://x/4', 'AI')"
        )
        conn.execute(
            "INSERT INTO job_matches (job_id, resume_variant) VALUES (4, 'Data_Analyst')"
        )

    replies = {
        "ML Engineer": {"status": "ok", "relevant": True, "variant": "Data_Analyst", "reason": "fits",
                        "confidence": 0.9, "secondary_variant": ""},
        "Data Scientist": {"status": "ok", "relevant": False, "variant": "", "reason": "no",
                           "confidence": 0.9, "secondary_variant": ""},
        "Data Engineer": {"status": "error", "relevant": None, "variant": "", "reason": "timeout",
                          "confidence": None, "secondary_variant": ""},
    }
    monkeypatch.setattr(job_classifier, "classify_batch", lambda jobs: [replies[j["title"]] for j in jobs])
    assert save.recover_node() == {"scored": 2, "rejected": 1, "failed": 1}
    scored = {r["job_id"] for r in _rows(clean_db, "SELECT job_id FROM job_matches WHERE composite_score IS NOT NULL")}
    assert scored == {1, 4}
    assert [r["url"] for r in _rows(clean_db, "SELECT url FROM rejected_jobs")] == ["https://x/2"]
    # The job the classifier could not judge is still waiting for the next run.
    assert [r["job_id"] for r in clean_db.get_unmatched_jobs()] == [3]


def test_flags_are_saved(clean_db):
    from agent.nodes.save import save_node

    save_node({"raw_jobs": [_raw(1, flags=["no visa sponsorship"])]})
    assert _rows(clean_db, "SELECT flags FROM job_matches")[0]["flags"] == ["no visa sponsorship"]


def test_resume_files_are_synced(clean_db, tmp_path):
    pdf = tmp_path / "Data_Analyst.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    assert clean_db.sync_resume_files({"Data_Analyst": pdf, "Missing": tmp_path / "nope.pdf"}) == 1
    assert clean_db.sync_resume_files({"Data_Analyst": pdf}) == 0
    pdf.write_bytes(b"%PDF-1.4 changed")
    assert clean_db.sync_resume_files({"Data_Analyst": pdf}) == 1
    row = _rows(clean_db, "SELECT filename, content FROM resume_files")[0]
    assert row["filename"] == "Data_Analyst.pdf" and bytes(row["content"]) == b"%PDF-1.4 changed"


def test_worker_exits_quietly_when_another_run_holds_the_lock(clean_db, monkeypatch):
    from agent import worker

    ran = []
    monkeypatch.setattr(worker, "_run", lambda: ran.append(True))
    monkeypatch.setattr(worker, "_sync_resumes", lambda: None)
    with clean_db.connect() as other:
        other.execute("SELECT pg_advisory_lock(%s)", (worker.ADVISORY_LOCK_ID,))
        assert worker.main(["run"]) == 0
        assert ran == []
        other.execute("SELECT pg_advisory_unlock(%s)", (worker.ADVISORY_LOCK_ID,))
    assert worker.main(["run"]) == 0
    assert ran == [True]


def test_worker_records_a_full_run(clean_db, monkeypatch):
    from agent import worker
    from agent.nodes import scrape

    monkeypatch.setattr(worker, "_sync_resumes", lambda: None)
    monkeypatch.setattr(
        scrape,
        "scrape_node",
        lambda state: {"raw_jobs": [_raw(1), _raw(2, resume_variant="")], "rejected_count": 4,
                       "retry_count": 1, "boards_failed": 1},
    )
    monkeypatch.setattr("agent.graph.scrape_node", scrape.scrape_node)
    monkeypatch.setattr("agent.nodes.save.get_unmatched_jobs", lambda limit: [])
    assert worker.main(["run"]) == 0
    run = _rows(clean_db, "SELECT * FROM pipeline_runs")[0]
    assert run["status"] == "completed"
    assert (run["jobs_scraped"], run["jobs_matched"], run["jobs_queued"], run["jobs_failed"]) == (2, 1, 1, 1)
    assert (run["jobs_filtered"], run["jobs_retry"], run["boards_failed"]) == (4, 1, 1)


def test_job_without_a_company_is_saved_and_never_paid_for_again(clean_db):
    """Job sites sometimes give no company. Such a job is saved under a
    placeholder, so it reaches a final state; each one counts as its own
    employer when queueing."""
    from agent.nodes.queue import queue_node
    from agent.nodes.save import save_node
    from agent.tools.job_scorer import COMPANY_NOT_LISTED

    jobs = [_raw(n, company="", ats_type=None, url=f"https://jobs.example.com/x/{n}") for n in range(1, 6)]
    jobs[4]["company"] = None
    assert save_node({"raw_jobs": jobs}) == {"saved": 5, "failed": 0, "skipped": 0}
    assert {r["company"] for r in _rows(clean_db, "SELECT company FROM jobs")} == {COMPANY_NOT_LISTED}
    # Seen now: the next run does not send them to the model again.
    assert {j["url"] for j in jobs} <= clean_db.get_existing_job_urls()
    # Five jobs with no company and the same resume are all queued: no company limit.
    assert queue_node()["queued"] == 5
