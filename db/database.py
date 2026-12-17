"""Postgres access for the worker, the apply tool and maintenance commands.

The schema lives in numbered files in db/migrations and is changed only by
``migrate()`` (the worker runs it at start; ``python -m scripts.init_db`` runs
it by hand). The web app reads and updates rows but never changes the schema.
"""

import atexit
import hashlib
import json
import logging
import os
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_MIGRATION_LOCK_ID = 723_001

_pool: ConnectionPool | None = None

# Tests set AUTO_APPLY_TEST_MODE=1 (see tests/conftest.py). In test mode only
# TEST_DATABASE_URL is used, it must point at a local database whose name
# contains "test", and DATABASE_URL is never read.
TEST_MODE_ENV = "AUTO_APPLY_TEST_MODE"


def _check_test_database_url(url: str) -> None:
    from psycopg.conninfo import conninfo_to_dict

    info = conninfo_to_dict(url)
    host = info.get("host") or ""
    local_hosts = {"", "localhost", "127.0.0.1", "::1"}
    if host not in local_hosts and not host.startswith("/"):
        raise RuntimeError(f"TEST_DATABASE_URL must point at a local server, not {host!r}")
    if "test" not in (info.get("dbname") or ""):
        raise RuntimeError("TEST_DATABASE_URL must name a database containing 'test'")


def database_url() -> str:
    """Return the connection string, read at call time (never at import)."""
    if os.environ.get(TEST_MODE_ENV) == "1":
        url = os.environ.get("TEST_DATABASE_URL", "")
        if not url:
            raise RuntimeError("Test mode: no TEST_DATABASE_URL set, refusing to connect")
        _check_test_database_url(url)
        return url
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return url


def connect(autocommit: bool = True) -> psycopg.Connection:
    """Open a dedicated connection outside the pool.

    Use it for anything tied to one session, such as an advisory lock, which
    must be released on the same connection that took it.
    """
    return psycopg.connect(database_url(), autocommit=autocommit, row_factory=dict_row)


def _get_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            database_url(),
            min_size=1,
            max_size=10,
            kwargs={"row_factory": dict_row},
            open=True,
        )
        atexit.register(reset_pool)
    return _pool


@contextmanager
def get_conn():
    """A pooled connection; commits on success, rolls back on error."""
    with _get_pool().connection() as conn:
        yield conn


def reset_pool() -> None:
    """Close the pool so the next call opens a new one (tests, URL changes)."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


# --- Migrations ---


def _migration_files() -> list[tuple[int, Path]]:
    files = [(int(p.name[:3]), p) for p in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql"))]
    versions = [v for v, _ in files]
    if len(versions) != len(set(versions)):
        raise RuntimeError(f"Duplicate migration numbers in {MIGRATIONS_DIR}")
    return files


def _migrate_variant_checks(conn) -> None:
    """Recreate the resume_variant CHECK constraints from the profile's resume names.

    Names already stored are kept in the list, so renaming or removing a
    resume in resumes.yaml never makes old rows break the constraint.
    """
    from config.variants import sql_check_list

    stored = [
        r["resume_variant"]
        for r in conn.execute(
            """SELECT resume_variant FROM job_matches
               UNION SELECT resume_variant FROM applications"""
        ).fetchall()
    ]
    check_sql = sql_check_list(sorted(stored))
    for table in ("job_matches", "applications"):
        rows = conn.execute(
            """SELECT con.conname
               FROM pg_constraint con
               JOIN pg_attribute att ON att.attnum = ANY(con.conkey)
                   AND att.attrelid = con.conrelid
               WHERE con.conrelid = %s::regclass
                 AND con.contype = 'c'
                 AND att.attname = 'resume_variant'""",
            (table,),
        ).fetchall()
        for row in rows:
            conn.execute(f'ALTER TABLE {table} DROP CONSTRAINT IF EXISTS "{row["conname"]}"')
        conn.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {table}_resume_variant_check "
            f"CHECK (resume_variant IN ({check_sql}))"
        )


def migrate() -> list[str]:
    """Apply pending migrations in order, each in its own transaction.

    Returns the file names applied. Concurrent runs are serialised by an
    advisory lock held on this function's own connection.
    """
    applied: list[str] = []
    with connect(autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (_MIGRATION_LOCK_ID,))
        try:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS schema_migrations (
                       version INTEGER PRIMARY KEY,
                       name TEXT NOT NULL,
                       applied_at TIMESTAMPTZ DEFAULT NOW()
                   )"""
            )
            done = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations")}
            for version, path in _migration_files():
                if version in done:
                    continue
                with conn.transaction():
                    conn.execute(path.read_text(encoding="utf-8"))
                    conn.execute(
                        "INSERT INTO schema_migrations (version, name) VALUES (%s, %s)",
                        (version, path.name),
                    )
                applied.append(path.name)
                logger.info("Applied migration %s", path.name)
            with conn.transaction():
                _migrate_variant_checks(conn)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (_MIGRATION_LOCK_ID,))
    return applied


def init_db() -> list[str]:
    """Same as migrate(); kept for scripts/init_db.py."""
    return migrate()


# --- Jobs and scores ---

# Statuses that do not count toward a company's application limit.
_STATUSES_NOT_COUNTED = ("held", "not_interested", "withdrawn")

_JOB_FIELDS = (
    "title", "company", "location", "url", "description", "salary_range",
    "source", "ats_type", "ats_org", "posting_id", "is_remote",
)


def _upsert_match(conn, job_id: int, m: dict) -> None:
    conn.execute(
        """INSERT INTO job_matches
           (job_id, resume_variant, match_score, reasoning, secondary_variant,
            composite_score, cross_encoder_score, skills_coverage, title_relevance,
            location_score, skills_matched, skills_missing, flags, ranker, judge)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (job_id) DO UPDATE SET
               resume_variant = EXCLUDED.resume_variant,
               match_score = EXCLUDED.match_score,
               reasoning = EXCLUDED.reasoning,
               secondary_variant = EXCLUDED.secondary_variant,
               composite_score = EXCLUDED.composite_score,
               cross_encoder_score = EXCLUDED.cross_encoder_score,
               skills_coverage = EXCLUDED.skills_coverage,
               title_relevance = EXCLUDED.title_relevance,
               location_score = EXCLUDED.location_score,
               skills_matched = EXCLUDED.skills_matched,
               skills_missing = EXCLUDED.skills_missing,
               flags = EXCLUDED.flags,
               ranker = EXCLUDED.ranker,
               judge = COALESCE(EXCLUDED.judge, job_matches.judge),
               scored_at = NOW()""",
        (
            job_id,
            m["resume_variant"],
            m.get("match_score") or 0.0,
            m.get("reasoning") or "",
            m.get("secondary_variant") or None,
            m.get("composite_score"),
            m.get("cross_encoder_score"),
            m.get("skills_coverage"),
            m.get("title_relevance"),
            m.get("location_score"),
            json.dumps(m.get("skills_matched") or []),
            json.dumps(m.get("skills_missing") or []),
            json.dumps(m.get("flags") or []),
            m.get("ranker") or "embedding",
            json.dumps(m["judge"]) if m.get("judge") else None,
        ),
    )


def save_scored_job(job: dict, match: dict) -> int:
    """Insert a job and its match in one transaction and return the job id.

    If anything fails nothing is written, so the job stays unseen and the next
    run tries it again.
    """
    row_in = {f: job.get(f) for f in _JOB_FIELDS}
    with get_conn() as conn:
        with conn.transaction():
            row = conn.execute(
                """INSERT INTO jobs (title, company, location, url, description,
                       salary_range, source, ats_type, ats_org, posting_id, is_remote)
                   VALUES (%(title)s, %(company)s, %(location)s, %(url)s, %(description)s,
                       %(salary_range)s, %(source)s, %(ats_type)s, %(ats_org)s,
                       %(posting_id)s, %(is_remote)s)
                   ON CONFLICT DO NOTHING
                   RETURNING id""",
                row_in,
            ).fetchone()
            if row:
                job_id = row["id"]
            else:
                # Same URL, or same ATS posting under another URL.
                row = conn.execute("SELECT id FROM jobs WHERE url = %(url)s", row_in).fetchone()
                if row is None and row_in.get("posting_id"):
                    row = conn.execute(
                        """SELECT id FROM jobs
                           WHERE ats_type IS NOT DISTINCT FROM %(ats_type)s
                             AND ats_org IS NOT DISTINCT FROM %(ats_org)s
                             AND posting_id = %(posting_id)s""",
                        row_in,
                    ).fetchone()
                if row is None:
                    raise RuntimeError(f"job insert conflicted but no row found: {row_in['url']}")
                job_id = row["id"]
                conn.execute(
                    """UPDATE jobs SET
                           description = COALESCE(NULLIF(%(description)s, ''), description),
                           salary_range = COALESCE(NULLIF(%(salary_range)s, ''), salary_range),
                           location = COALESCE(NULLIF(%(location)s, ''), location),
                           is_remote = COALESCE(%(is_remote)s, is_remote)
                       WHERE id = %(id)s""",
                    {**row_in, "id": job_id},
                )
            _upsert_match(conn, job_id, match)
    return job_id


def insert_match(job_id: int, match: dict) -> None:
    """Insert or replace the match row for an existing job."""
    with get_conn() as conn:
        _upsert_match(conn, job_id, match)


def get_jobs_missing_score(limit: int = 500) -> list[dict]:
    """Matched jobs without an overall score (for example, saved by old scripts)."""
    with get_conn() as conn:
        return conn.execute(
            """SELECT j.id AS job_id, j.title, j.company, j.location, j.description,
                      j.salary_range, j.is_remote, jm.resume_variant, jm.reasoning,
                      jm.secondary_variant, jm.match_score, jm.flags
               FROM job_matches jm JOIN jobs j ON j.id = jm.job_id
               WHERE jm.composite_score IS NULL
               ORDER BY j.scraped_at DESC
               LIMIT %s""",
            (limit,),
        ).fetchall()


def get_all_matched_jobs() -> list[dict]:
    """Every matched job, for rescoring after the scorer changes."""
    with get_conn() as conn:
        return conn.execute(
            """SELECT j.id AS job_id, j.title, j.company, j.location, j.description,
                      j.salary_range, j.is_remote, jm.resume_variant, jm.reasoning,
                      jm.secondary_variant, jm.match_score, jm.flags
               FROM job_matches jm JOIN jobs j ON j.id = jm.job_id
               ORDER BY j.id"""
        ).fetchall()


def get_unmatched_jobs(limit: int = 200) -> list[dict]:
    """Jobs saved without a match or application, for example by a crashed run."""
    with get_conn() as conn:
        return conn.execute(
            """SELECT j.id AS job_id, j.title, j.company, j.location, j.url,
                      j.description, j.salary_range, j.is_remote
               FROM jobs j
               LEFT JOIN job_matches jm ON jm.job_id = j.id
               LEFT JOIN applications a ON a.job_id = j.id
               LEFT JOIN rejected_jobs r ON r.url = j.url
               WHERE jm.id IS NULL AND a.id IS NULL AND r.id IS NULL
               ORDER BY j.scraped_at DESC
               LIMIT %s""",
            (limit,),
        ).fetchall()


# --- Queue decisions ---


def get_queue_candidates() -> list[dict]:
    """Scored jobs that have no application yet, or are held from earlier runs."""
    with get_conn() as conn:
        return conn.execute(
            """SELECT j.id AS job_id, j.title, j.company, j.ats_type, j.source, j.scraped_at,
                      jm.resume_variant, jm.composite_score,
                      a.id AS application_id, a.status, a.status_reason
               FROM job_matches jm
               JOIN jobs j ON j.id = jm.job_id
               LEFT JOIN applications a ON a.job_id = j.id
               WHERE jm.composite_score IS NOT NULL
                 AND (a.id IS NULL OR a.status = 'held')
                 AND LOWER(j.company) NOT IN (SELECT LOWER(company) FROM blacklist)"""
        ).fetchall()


def apply_queue_decisions(decisions: list[dict]) -> dict[str, int]:
    """Write queue decisions: each is {job_id, resume_variant, platform, status, reason}.

    Only new rows and rows still 'held' are written; a status the user has set
    is never overwritten, and unchanged held rows are left alone. A held job
    that is queued gets a fresh queued_at. Returns counts by status of rows
    actually written.
    """
    counts: dict[str, int] = {}
    with get_conn() as conn:
        for d in decisions:
            row = conn.execute(
                """INSERT INTO applications (job_id, resume_variant, platform, status, status_reason)
                   VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (job_id) DO UPDATE SET
                       status = EXCLUDED.status,
                       status_reason = EXCLUDED.status_reason,
                       resume_variant = EXCLUDED.resume_variant,
                       queued_at = CASE WHEN EXCLUDED.status = 'new' THEN NOW()
                                        ELSE applications.queued_at END
                   WHERE applications.status = 'held'
                     AND (applications.status, applications.status_reason, applications.resume_variant)
                         IS DISTINCT FROM
                         (EXCLUDED.status, EXCLUDED.status_reason, EXCLUDED.resume_variant)
                   RETURNING id""",
                (d["job_id"], d["resume_variant"], d.get("platform"), d["status"], d.get("reason")),
            ).fetchone()
            if row:
                counts[d["status"]] = counts.get(d["status"], 0) + 1
    return counts


def get_recent_applications_by_company(days: int = 30) -> dict[str, list[str]]:
    """Return {company: [variant, ...]} for recent applications that count toward limits."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT LOWER(j.company) AS co, a.resume_variant
               FROM applications a JOIN jobs j ON a.job_id = j.id
               WHERE a.status <> ALL(%s)
                 AND a.queued_at >= NOW() - (%s * INTERVAL '1 day')""",
            (list(_STATUSES_NOT_COUNTED), days),
        ).fetchall()
    result: dict[str, list[str]] = {}
    for r in rows:
        result.setdefault(r["co"], []).append(r["resume_variant"])
    return result


def count_jobs_by_company() -> dict[str, int]:
    """Return {lowercased_company: job_count} for tier inference."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT LOWER(company) AS co, COUNT(*) AS cnt FROM jobs GROUP BY LOWER(company)"
        ).fetchall()
        return {r["co"]: r["cnt"] for r in rows}


# --- Applications ---


def update_status(app_id: int, status: str, reason: str | None = None) -> None:
    """Change an application's status. The database sets the status dates."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE applications SET status = %s, status_reason = %s WHERE id = %s",
            (status, reason, app_id),
        )


# --- Pipeline runs ---


def start_pipeline_run() -> int:
    """Create a new pipeline_runs record. Returns run_id."""
    with get_conn() as conn:
        row = conn.execute(
            "INSERT INTO pipeline_runs (status) VALUES ('running') RETURNING id"
        ).fetchone()
        return row["id"]


def complete_pipeline_run(
    run_id: int,
    *,
    jobs_scraped: int = 0,
    jobs_filtered: int = 0,
    jobs_matched: int = 0,
    jobs_queued: int = 0,
    jobs_held: int = 0,
    jobs_retry: int = 0,
    jobs_failed: int = 0,
    boards_failed: int = 0,
    duration_seconds: float | None = None,
    error_message: str | None = None,
) -> None:
    """Mark a pipeline run as completed or failed."""
    status = "failed" if error_message else "completed"
    with get_conn() as conn:
        conn.execute(
            """UPDATE pipeline_runs SET
                status = %s, completed_at = NOW(),
                jobs_scraped = %s, jobs_filtered = %s,
                jobs_matched = %s, jobs_queued = %s,
                jobs_held = %s, jobs_retry = %s, jobs_failed = %s,
                boards_failed = %s,
                duration_seconds = %s, error_message = %s
            WHERE id = %s""",
            (status, jobs_scraped, jobs_filtered, jobs_matched, jobs_queued,
             jobs_held, jobs_retry, jobs_failed, boards_failed,
             duration_seconds, error_message, run_id),
        )


def cleanup_old_data(rejected_days: int = 90) -> None:
    """Forget old rejected-job URLs so they can be checked again.

    Applications are never deleted: their outcomes are what the ranking
    learns from.
    """
    with get_conn() as conn:
        r = conn.execute(
            "DELETE FROM rejected_jobs WHERE rejected_at < NOW() - (%s * INTERVAL '1 day')",
            (rejected_days,),
        )
        if r.rowcount:
            logger.info("Cleanup: forgot %d old rejected job URLs", r.rowcount)


# --- Helpers for scraping ---


def get_blacklisted_companies() -> set[str]:
    """Return set of lowercased blacklisted company names."""
    with get_conn() as conn:
        rows = conn.execute("SELECT company FROM blacklist").fetchall()
        return {r["company"].lower() for r in rows}


def get_recent_saved_jobs(days: int = 30) -> list[dict]:
    """Company, title, place, source and address of the jobs saved in the last ``days`` days.

    Only saved jobs, not rejected ones: a job site showing one of them again
    later is the same job, already judged.
    """
    with get_conn() as conn:
        return conn.execute(
            """SELECT url, company, title, location, source, is_remote FROM jobs
               WHERE scraped_at >= NOW() - make_interval(days => %s)""",
            (days,),
        ).fetchall()


def get_existing_job_urls() -> set[str]:
    """Return set of all known job URLs (accepted + rejected) for dedup."""
    with get_conn() as conn:
        accepted = conn.execute("SELECT url FROM jobs").fetchall()
        rejected = conn.execute("SELECT url FROM rejected_jobs").fetchall()
        return {r["url"] for r in accepted} | {r["url"] for r in rejected}


def get_board_last_scraped(ats_type: str, board_id: str):
    """Return last_scraped_at for a board that last succeeded, or None."""
    with get_conn() as conn:
        row = conn.execute(
            """SELECT last_scraped_at FROM scrape_boards
               WHERE ats_type = %s AND board_identifier = %s
                 AND COALESCE(last_status, 'ok') = 'ok'""",
            (ats_type, board_id),
        ).fetchone()
        return row["last_scraped_at"] if row else None


def upsert_board_scrape(
    ats_type: str,
    board_id: str,
    jobs_found: int = 0,
    jobs_relevant: int = 0,
    duration_ms: int = 0,
    error: str | None = None,
    partial: bool = False,
) -> None:
    """Record a board's scrape result, including failures.

    partial: the board was only partly read (for example page 2 failed). Its
    jobs are kept, but the board is recorded as 'partial' with the error and
    is not fresh, so the next run reads it again.
    """
    status = "partial" if (partial and error) else ("error" if error else "ok")
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO scrape_boards (ats_type, board_identifier, last_scraped_at,
                   jobs_found, jobs_relevant, duration_ms, last_status, last_error,
                   consecutive_failures)
               VALUES (%s, %s, NOW(), %s, %s, %s, %s, %s, %s)
               ON CONFLICT (ats_type, board_identifier) DO UPDATE SET
                   last_scraped_at = NOW(),
                   jobs_found = EXCLUDED.jobs_found,
                   jobs_relevant = EXCLUDED.jobs_relevant,
                   duration_ms = EXCLUDED.duration_ms,
                   last_status = EXCLUDED.last_status,
                   last_error = EXCLUDED.last_error,
                   consecutive_failures = CASE WHEN EXCLUDED.last_status = 'ok' THEN 0
                       ELSE scrape_boards.consecutive_failures + 1 END""",
            (ats_type, board_id, jobs_found, jobs_relevant, duration_ms, status, error,
             1 if error else 0),
        )


def insert_rejected_jobs(jobs: list[dict]) -> None:
    """Batch-insert rejected job URLs so they aren't re-evaluated next scrape."""
    if not jobs:
        return
    with get_conn() as conn:
        for job in jobs:
            conn.execute(
                """INSERT INTO rejected_jobs (url, title, company, reason)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (url) DO NOTHING""",
                (job.get("url", ""), job.get("title", ""), job.get("company", ""), job.get("reason", "")),
            )


# --- Resume files ---


def sync_resume_files(variant_paths: dict[str, Path]) -> int:
    """Copy resume PDFs into the database for the web app. Returns rows changed."""
    changed = 0
    with get_conn() as conn:
        for variant, path in variant_paths.items():
            path = Path(path)
            if not path.exists():
                logger.warning("Resume PDF missing for %s: %s", variant, path)
                continue
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            row = conn.execute(
                """INSERT INTO resume_files (variant, filename, sha256, content)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (variant) DO UPDATE SET
                       filename = EXCLUDED.filename, sha256 = EXCLUDED.sha256,
                       content = EXCLUDED.content, updated_at = NOW()
                   WHERE resume_files.sha256 <> EXCLUDED.sha256
                      OR resume_files.filename <> EXCLUDED.filename
                   RETURNING variant""",
                (variant, path.name, digest, content),
            ).fetchone()
            if row:
                changed += 1
    return changed


# --- Feedback calibrations ---


def record_feedback(app_id: int, signal: str) -> None:
    """Record a feedback signal (interested/not_interested) with the application's composite score."""
    if signal not in ("interested", "not_interested"):
        return
    with get_conn() as conn:
        row = conn.execute(
            """SELECT a.job_id, jm.composite_score, jm.resume_variant
               FROM applications a
               LEFT JOIN job_matches jm ON a.job_id = jm.job_id
               WHERE a.id = %s""",
            (app_id,),
        ).fetchone()
        if not row or row.get("composite_score") is None:
            return
        conn.execute(
            """INSERT INTO score_calibrations (signal, composite_score, resume_variant)
               VALUES (%s, %s, %s)""",
            (signal, row["composite_score"], row.get("resume_variant")),
        )


def get_score_calibrations() -> dict[str, dict]:
    """Return {signal: {"avg": float, "count": int}} for calibration."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT signal, COUNT(*) AS count, AVG(composite_score) AS avg_score
               FROM score_calibrations
               GROUP BY signal"""
        ).fetchall()
    return {
        r["signal"]: {"avg": float(r["avg_score"]), "count": int(r["count"])}
        for r in rows
    }


# ----- Apply tool (python -m agent.apply) -----

APPLY_ATS = ("greenhouse",)
# Statuses a job may be taken from when the user names it with --job-id.
RETRYABLE_STATUSES = ("interested", "needs_you", "apply_failed")
RESULT_STATUSES = {"submitted": "applied", "needs_you": "needs_you", "failed": "apply_failed"}


def reserve_application(by: str, *, job_id: int | None = None) -> dict | None:
    """Take one approved Greenhouse application and mark it 'applying'.

    Without job_id: the oldest-approved 'interested' application. With
    job_id: that job, if it is interested, needs_you or apply_failed (the
    user chose to retry it). A reservation already in 'applying' is never
    handed out again: see flag_stale_reservations. Two callers never get the
    same row.
    """
    if job_id is None:
        where = "a.status = 'interested'"
        params: list = []
    else:
        where = "a.job_id = %s AND a.status = ANY(%s)"
        params = [job_id, list(RETRYABLE_STATUSES)]
    with get_conn() as conn:
        row = conn.execute(
            f"""
            WITH pick AS (
                SELECT a.id FROM applications a JOIN jobs j ON j.id = a.job_id
                WHERE j.ats_type = ANY(%s) AND {where}
                ORDER BY a.approved_at NULLS LAST, a.id
                LIMIT 1
                FOR UPDATE OF a SKIP LOCKED
            )
            UPDATE applications a
            SET status = 'applying', status_reason = NULL, reserved_at = NOW(),
                reserved_by = %s, apply_attempts = COALESCE(a.apply_attempts, 0) + 1
            FROM pick WHERE a.id = pick.id
            RETURNING a.id
            """,
            [list(APPLY_ATS), *params, by],
        ).fetchone()
    return get_application(row["id"]) if row else None


STALE_REASON = "may already have been submitted: check before retrying"


def flag_stale_reservations(stale_hours: float) -> list[dict]:
    """Move reservations older than stale_hours to 'needs_you'.

    The session holding one may have died after Submit but before `record`,
    so the job is never handed out again automatically: the user checks
    whether it was submitted, then records it or retries it by job id.
    """
    with get_conn() as conn:
        return conn.execute(
            """
            UPDATE applications a
            SET status = 'needs_you', status_reason = %s,
                reserved_at = NULL, reserved_by = NULL
            FROM jobs j
            WHERE j.id = a.job_id AND a.status = 'applying'
              AND a.reserved_at < NOW() - make_interval(secs => %s)
            RETURNING a.id AS application_id, a.job_id, j.title, j.company, j.url
            """,
            (STALE_REASON, stale_hours * 3600),
        ).fetchall()


def get_application(app_id: int) -> dict | None:
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT a.id AS application_id, a.status, a.status_reason, a.resume_variant,
                   a.reserved_at, a.reserved_by, a.apply_attempts, a.proof_path,
                   j.id AS job_id, j.title, j.company, j.url, j.location,
                   j.ats_type, j.ats_org, j.posting_id
            FROM applications a JOIN jobs j ON j.id = a.job_id
            WHERE a.id = %s
            """,
            (app_id,),
        ).fetchone()


def get_application_for_job(job_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM applications WHERE job_id = %s", (job_id,)).fetchone()
    return get_application(row["id"]) if row else None


def release_application(app_id: int, status: str, reason: str | None) -> bool:
    """Hand a reserved application back (to 'interested', or 'apply_failed')."""
    with get_conn() as conn:
        cur = conn.execute(
            """
            UPDATE applications
            SET status = %s, status_reason = %s, reserved_at = NULL, reserved_by = NULL
            WHERE id = %s AND status = 'applying'
            """,
            (status, reason, app_id),
        )
        return cur.rowcount == 1


def record_application_result(
    app_id: int, result: str, *, answers: dict | None, proof_path: str | None, note: str | None
) -> bool:
    """Store what happened to a reserved application.

    Only an application in 'applying' or 'needs_you' can be recorded, so a
    result is never written over a job nobody was applying to.
    """
    status = RESULT_STATUSES[result]
    with get_conn() as conn:
        cur = conn.execute(
            """
            UPDATE applications
            SET status = %s, status_reason = %s,
                screening_answers = COALESCE(%s::jsonb, screening_answers),
                proof_path = COALESCE(%s, proof_path),
                reserved_at = NULL, reserved_by = NULL
            WHERE id = %s AND status IN ('applying', 'needs_you')
            """,
            (status, note, json.dumps(answers) if answers is not None else None, proof_path, app_id),
        )
        return cur.rowcount == 1


# ----- Ranking labels (scripts/label_jobs.py, scripts/evaluate_ranking.py) -----

def save_job_label(job_id: int, would_apply: bool, note: str | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO job_labels (job_id, would_apply, note) VALUES (%s, %s, %s)
            ON CONFLICT (job_id) DO UPDATE
            SET would_apply = EXCLUDED.would_apply, note = EXCLUDED.note, labelled_at = NOW()
            """,
            (job_id, would_apply, note),
        )


def get_label_candidates() -> list[dict]:
    """Scored jobs without a label, with their best score, lowest first."""
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT j.id AS job_id, j.title, j.company, j.location, j.url, j.description,
                   MAX(jm.composite_score) AS score
            FROM jobs j
            JOIN job_matches jm ON jm.job_id = j.id
            LEFT JOIN job_labels l ON l.job_id = j.id
            WHERE l.job_id IS NULL AND jm.composite_score IS NOT NULL
            GROUP BY j.id
            ORDER BY score, j.id
            """
        ).fetchall()


def get_labelled_jobs() -> list[dict]:
    """Every labelled job with what each ranker made of it.

    embedding_score: the best composite_score from the embedding scorer.
    judge_score: the judge's fit / 100, if the judge has seen the job.
    title_score: the embedding scorer's title relevance alone (a baseline).
    """
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT j.id AS job_id, j.title, j.company, j.location, j.url, j.description,
                   j.salary_range, j.is_remote, l.would_apply,
                   MAX(jm.composite_score) FILTER (WHERE COALESCE(jm.ranker, 'embedding') = 'embedding')
                       AS embedding_score,
                   MAX((jm.judge->>'fit')::float / 100) FILTER (WHERE jm.judge IS NOT NULL)
                       AS judge_score,
                   MAX(jm.title_relevance) AS title_score
            FROM job_labels l
            JOIN jobs j ON j.id = l.job_id
            LEFT JOIN job_matches jm ON jm.job_id = j.id
            GROUP BY j.id, l.would_apply
            ORDER BY j.id
            """
        ).fetchall()


def count_job_labels() -> dict:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE would_apply) AS yes FROM job_labels"
        ).fetchone()
    return {"total": row["total"], "yes": row["yes"]}


def store_judge_verdict(job_id: int, verdict: dict) -> bool:
    """Keep the judge's verdict next to the job's match without changing its score."""
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE job_matches SET judge = %s WHERE job_id = %s", (json.dumps(verdict), job_id)
        )
        return cur.rowcount == 1
