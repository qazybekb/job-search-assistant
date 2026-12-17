"""Numbered migrations (finding E4)."""

import psycopg
import pytest

from db import database

pytestmark = pytest.mark.db


def _reset_schema():
    database.reset_pool()
    with psycopg.connect(database.database_url(), autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")


def _versions():
    with database.connect() as conn:
        return [r["version"] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]


def test_fresh_database_gets_every_migration_once():
    _reset_schema()
    applied = database.migrate()
    files = [p.name for _, p in database._migration_files()]
    assert applied == files
    assert _versions() == [v for v, _ in database._migration_files()]
    assert database.migrate() == []


def test_database_created_by_the_old_schema_file_upgrades():
    """Production was created by running schema.sql on every start."""
    _reset_schema()
    old_schema = (database.MIGRATIONS_DIR / "001_initial.sql").read_text(encoding="utf-8")
    with database.connect() as conn:
        conn.execute(old_schema)
        conn.execute(
            "INSERT INTO jobs (title, company, url) VALUES ('Data Scientist', 'acme', 'https://x/1')"
        )
    database.migrate()
    with database.connect() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()["n"] == 1


def test_variant_check_follows_config():
    _reset_schema()
    database.migrate()
    with database.connect() as conn:
        conn.execute("INSERT INTO jobs (title, company, url) VALUES ('t', 'c', 'https://x/2')")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO applications (job_id, resume_variant) VALUES (1, 'Not_A_Variant')"
            )


@pytest.fixture(autouse=True, scope="module")
def _leave_clean_schema():
    yield
    _reset_schema()
    database.migrate()


def test_jobs_from_every_career_page_system_can_be_saved():
    from config.profile import _SIMPLE_BOARDS

    _reset_schema()
    database.migrate()
    with database.connect() as conn:
        for system in (*_SIMPLE_BOARDS, "workday", "personio", None):
            conn.execute("INSERT INTO jobs (title, company, url, ats_type) VALUES ('Analyst', 'acme', %s, %s)",
                         (f"https://x/{system}", system))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO jobs (title, company, url, ats_type) VALUES ('A', 'a', 'https://x/no', 'myspace')")
