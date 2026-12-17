"""Pipeline worker entry point.

Usage:
    DATABASE_URL=<url> python -m agent.worker            # one pipeline run
    DATABASE_URL=<url> python -m agent.worker rescore    # rescore saved jobs, then queue

Applies pending migrations, takes an advisory lock so cron runs cannot
overlap, copies resume PDFs into the database for the web app, and records
each run in pipeline_runs.
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from config.logging_config import LogContext, setup_logging

logger = logging.getLogger(__name__)

ADVISORY_LOCK_ID = 123456789  # arbitrary constant for pg_try_advisory_lock

COMMANDS = ("run", "rescore")


def _sync_resumes() -> None:
    from config.variants import resume_pdf_paths
    from db.database import sync_resume_files

    try:
        changed = sync_resume_files(resume_pdf_paths())
        if changed:
            logger.info("Copied %d resume PDFs to the database", changed)
    except Exception as e:  # the web app falls back to files; do not stop the run
        logger.warning("Could not copy resume PDFs: %s", e)


def _run() -> None:
    from agent.graph import run_pipeline
    from config.profile import get_profile
    from db.database import complete_pipeline_run, start_pipeline_run

    profile = get_profile()
    run_id = start_pipeline_run()
    LogContext.set_run(run_id)
    start = time.monotonic()
    state = {
        "search_queries": list(profile.search_words),
        "location": profile.location,
        "raw_jobs": [],
        "run_id": run_id,
    }
    try:
        stats = run_pipeline(state)
    except Exception as e:
        complete_pipeline_run(
            run_id,
            duration_seconds=time.monotonic() - start,
            error_message=f"{type(e).__name__}: {e}",
        )
        raise
    duration = time.monotonic() - start
    over_limit = stats.pop("jobs_over_limit", 0)
    complete_pipeline_run(run_id, duration_seconds=duration, **stats)
    logger.info("Pipeline complete in %.1fs: %s", duration, stats)
    if over_limit:
        logger.warning(
            "%d jobs were not sent to the language model because of max_jobs_to_model_per_run "
            "(profile/search.yaml); they are tried on the next run.", over_limit,
        )


def _rescore() -> None:
    from agent.nodes.queue import queue_node
    from agent.nodes.save import rescore_all

    rescore_all()
    queue_node()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    command = argv[0] if argv else "run"
    if command not in COMMANDS:
        print(f"Unknown command {command!r}. Use one of: {', '.join(COMMANDS)}", file=sys.stderr)
        return 2

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    setup_logging()

    from config.profile import ProfileError, get_profile
    from config.validators import validate_all_configs
    from db.database import connect, migrate

    try:
        profile = get_profile()
    except ProfileError as e:
        print(str(e), file=sys.stderr)
        return 2
    for warning in profile.warnings:
        logger.warning("Profile: %s", warning)
    validate_all_configs()
    applied = migrate()
    if applied:
        logger.info("Applied migrations: %s", ", ".join(applied))

    # The lock lives on its own connection for the whole run, so it is
    # released on the same session that took it.
    with connect() as lock_conn:
        locked = lock_conn.execute(
            "SELECT pg_try_advisory_lock(%s) AS locked", (ADVISORY_LOCK_ID,)
        ).fetchone()["locked"]
        if not locked:
            logger.info("Another pipeline run is in progress. Exiting.")
            return 0
        try:
            _sync_resumes()
            if command == "rescore":
                _rescore()
            else:
                _run()
        finally:
            lock_conn.execute("SELECT pg_advisory_unlock(%s)", (ADVISORY_LOCK_ID,))
    return 0


if __name__ == "__main__":
    sys.exit(main())
