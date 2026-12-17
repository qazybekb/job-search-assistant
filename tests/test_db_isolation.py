"""Tests can never connect to the database named by DATABASE_URL."""

import pytest

from db import database


def test_test_mode_is_on():
    import os

    assert os.environ.get(database.TEST_MODE_ENV) == "1"
    assert "DATABASE_URL" not in os.environ


def test_inherited_database_url_is_ignored(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pw@prod.example.com:5432/railway")
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="TEST_DATABASE_URL"):
        database.database_url()


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://user:pw@prod.example.com:5432/auto_apply_test",
        "postgresql://user:pw@10.0.0.5/auto_apply_test",
    ],
)
def test_remote_test_database_is_refused(monkeypatch, url):
    monkeypatch.setenv("TEST_DATABASE_URL", url)
    with pytest.raises(RuntimeError, match="local"):
        database.database_url()


def test_database_name_must_say_test(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://localhost/railway")
    with pytest.raises(RuntimeError, match="test"):
        database.database_url()


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://localhost/auto_apply_test",
        "postgresql:///auto_apply_test?host=/tmp/pgsock",
    ],
)
def test_local_test_database_is_allowed(monkeypatch, url):
    monkeypatch.setenv("TEST_DATABASE_URL", url)
    assert database.database_url() == url
