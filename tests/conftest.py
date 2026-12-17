"""Test isolation.

Tests must never reach a real database. This file runs before any test module
is imported and:

* drops DATABASE_URL from the environment and switches db.database into test
  mode, where only TEST_DATABASE_URL is used (and it must be a local database
  whose name contains "test");
* drops model API keys and the user's answer settings from the environment,
  and points config/candidate.py away from the user's private answer files;
* uses the fictional profile in profile.example/, never the user's profile/
  (tests that need another profile use the ``use_profile`` fixture);
* skips tests marked ``db`` unless TEST_DATABASE_URL is set;
* gives db tests a freshly migrated, empty schema.

Run the database tests against a throwaway local Postgres, for example:

    TEST_DATABASE_URL=postgresql:///auto_apply_test?host=/tmp/pgsock pytest -m db
"""

import os
import sys
import types

os.environ.pop("DATABASE_URL", None)
os.environ["AUTO_APPLY_TEST_MODE"] = "1"
# No test may call a paid model API or read the user's own answers.
for _name in ("DEEPSEEK_API_KEY", "NEEDS_VISA_SPONSORSHIP", "WORK_COUNTRIES", "RANKER"):
    os.environ.pop(_name, None)
# Tests run against the fictional example profile, whatever is in profile/.
EXAMPLE_PROFILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profile.example")
os.environ["AUTO_APPLY_PROFILE"] = EXAMPLE_PROFILE

# python-jobspy pulls in heavy optional deps; no test needs the real thing.
if "jobspy" not in sys.modules:
    _jobspy_stub = types.ModuleType("jobspy")
    _jobspy_stub.scrape_jobs = lambda *a, **k: []
    sys.modules["jobspy"] = _jobspy_stub

import pytest  # noqa: E402


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "db: needs a throwaway Postgres named by TEST_DATABASE_URL"
    )


def pytest_collection_modifyitems(config, items):
    if os.environ.get("TEST_DATABASE_URL"):
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL not set")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_live_job_sites(monkeypatch):
    """The example profile turns on sites and career pages read over the internet: never in a test."""
    from agent.nodes.scrapers import more_sites, open_sites, oracle, pinpoint, workable, workday

    def refuse(url, **_kwargs):
        raise RuntimeError(f"a test tried to read {url}")

    async def refuse_async(_client, url, **_kwargs):
        raise RuntimeError(f"a test tried to read {url}")

    for module in (open_sites, more_sites):
        monkeypatch.setattr(module, "http_get", refuse)
        monkeypatch.setattr(module, "_PAUSE", 0)
    # Career pages added with the example's companies, read one request at a time.
    monkeypatch.setattr(pinpoint, "http_get", refuse)
    monkeypatch.setattr(oracle, "async_get", refuse_async)
    monkeypatch.setattr(oracle, "_GAP", 0)
    monkeypatch.setattr(workable, "_GAP", 0)
    monkeypatch.setattr(workday, "async_get", refuse_async)
    monkeypatch.setattr(workday, "async_post", refuse_async)
    monkeypatch.setattr(workday, "_GAP", 0)


@pytest.fixture(autouse=True)
def _no_saved_jobs_without_a_database(request, monkeypatch):
    """A scrape in a test without a database sees no jobs saved in earlier runs."""
    if request.node.get_closest_marker("db") is None:
        from agent.nodes import scrape

        monkeypatch.setattr(scrape, "get_recent_saved_jobs", lambda days=30: [])


@pytest.fixture(scope="session")
def _migrated_db():
    """Drop and recreate the public schema once, then apply migrations."""
    import db.database as database

    database.reset_pool()
    url = database.database_url()  # validates the URL is local and a test db
    import psycopg

    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
    database.migrate()
    yield
    database.reset_pool()


@pytest.fixture
def clean_db(_migrated_db):
    """An empty, migrated database for one test."""
    import db.database as database

    with database.get_conn() as conn:
        tables = [
            r["tablename"]
            for r in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename <> 'schema_migrations'"
            ).fetchall()
        ]
        if tables:
            conn.execute(
                "TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE"
            )
    yield database


@pytest.fixture(autouse=True)
def _no_private_answers(monkeypatch, tmp_path_factory):
    """Tests never see anyone's personal_info.yaml or screening_answers.yaml."""
    from config import candidate

    absent = tmp_path_factory.getbasetemp() / "no-such-answers.yaml"
    monkeypatch.setattr(candidate, "PERSONAL_INFO_PATH", absent)
    monkeypatch.setattr(candidate, "SCREENING_ANSWERS_PATH", absent)


@pytest.fixture(autouse=True)
def _example_profile(monkeypatch):
    """Every test starts on the example profile, freshly loaded."""
    from config.profile import reset_profile

    monkeypatch.setenv("AUTO_APPLY_PROFILE", EXAMPLE_PROFILE)
    reset_profile()
    yield
    reset_profile()


@pytest.fixture
def use_profile(monkeypatch):
    """Switch to another profile folder for one test: use_profile(path)."""
    from config.profile import get_profile, reset_profile

    def switch(folder):
        monkeypatch.setenv("AUTO_APPLY_PROFILE", str(folder))
        reset_profile()
        return get_profile()

    return switch


@pytest.fixture
def ai_data_profile(tmp_path_factory, use_profile):
    """A fictional AI/data profile with five resumes and pattern title rules."""
    from tests.profiles import AI_DATA_EXTRA, AI_DATA_RESUMES, AI_DATA_SEARCH, write_profile

    folder = tmp_path_factory.mktemp("ai_data_profile")
    write_profile(folder, search=AI_DATA_SEARCH, resumes=AI_DATA_RESUMES, **AI_DATA_EXTRA)
    return use_profile(folder)


@pytest.fixture
def boards_profile(tmp_path_factory, use_profile):
    """boards_profile(greenhouse=[...], ...): the example profile with only these boards."""
    import shutil

    import yaml

    def make(**boards):
        folder = tmp_path_factory.mktemp("boards_profile")
        shutil.copytree(EXAMPLE_PROFILE, folder, dirs_exist_ok=True)
        (folder / "companies.yaml").write_text(yaml.safe_dump(boards), encoding="utf-8")
        use_profile(folder)
        return folder

    return make
