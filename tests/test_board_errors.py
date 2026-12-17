"""A board that cannot be read raises BoardError instead of looking empty."""

import asyncio
from unittest.mock import MagicMock, patch

import httpx
import pytest

from agent.nodes.scrapers import (
    BoardError,
    ashby,
    greenhouse,
    lever,
    oracle,
    personio,
    pinpoint,
    recruitee,
    rippling,
    smartrecruiters,
    teamtailor,
    workable,
    workday,
)

SYNC = [
    (greenhouse, lambda: greenhouse.scrape_greenhouse("acme", set(), set())),
    (ashby, lambda: ashby.scrape_ashby("acme", set(), set())),
    (lever, lambda: lever.scrape_lever("acme", set(), set())),
    (personio, lambda: personio.scrape_personio({"company": "acme", "slug": "acme", "domain": "de"}, set(), set())),
    (recruitee, lambda: recruitee.scrape_recruitee("acme", set(), set())),
    (workable, lambda: workable.scrape_workable("acme", set(), set())),
    (teamtailor, lambda: teamtailor.scrape_teamtailor("acme", set(), set())),
    (pinpoint, lambda: pinpoint.scrape_pinpoint("acme", set(), set())),
]

ASYNC = [
    (rippling, "async_get", lambda: rippling.scrape_rippling("acme", set(), set())),
    (smartrecruiters, "async_get", lambda: smartrecruiters.scrape_smartrecruiters("acme", set(), set())),
    (oracle, "async_get", lambda: oracle.scrape_oracle("acme.fa.us2/CX_1", set(), set())),
    (
        workday,
        "async_post",
        lambda: workday.scrape_workday({"company": "acme", "wd": "wd1", "site": "Ext"}, set(), set()),
    ),
]


@pytest.mark.parametrize("module, call", SYNC)
def test_sync_http_error_raises(module, call):
    with patch.object(module, "http_get", return_value=MagicMock(status_code=404)):
        with pytest.raises(BoardError, match="HTTP 404"):
            call()


@pytest.mark.parametrize("module, call", SYNC)
def test_sync_network_error_raises(module, call):
    with patch.object(module, "http_get", side_effect=httpx.ConnectError("refused")):
        with pytest.raises(BoardError, match="ConnectError"):
            call()


@pytest.mark.parametrize("module, name, call", ASYNC)
def test_async_http_error_raises(module, name, call):
    async def fake(*args, **kwargs):
        return MagicMock(status_code=503)

    with patch.object(module, name, side_effect=fake):
        with pytest.raises(BoardError, match="HTTP 503"):
            call()


@pytest.mark.parametrize("module, name, call", ASYNC)
def test_async_network_error_raises(module, name, call):
    async def fake(*args, **kwargs):
        raise httpx.ReadTimeout("slow")

    with patch.object(module, name, side_effect=fake):
        with pytest.raises(BoardError, match="ReadTimeout"):
            call()


def test_board_error_keeps_board_label():
    with patch.object(greenhouse, "http_get", return_value=MagicMock(status_code=404)):
        with pytest.raises(BoardError) as info:
            greenhouse.scrape_greenhouse("acme", set(), set())
    assert "acme" in str(info.value)


def test_empty_board_is_not_an_error():
    ok = MagicMock(status_code=200)
    ok.json.return_value = {"jobs": []}
    with patch.object(greenhouse, "http_get", return_value=ok):
        assert greenhouse.scrape_greenhouse("acme", set(), set()) == ([], [])
    ok.json.return_value = []
    with patch.object(lever, "http_get", return_value=ok):
        assert lever.scrape_lever("acme", set(), set()) == ([], [])


def test_workday_first_page_failure_raises():
    async def fake(*args, **kwargs):
        return MagicMock(status_code=422)

    with patch.object(workday, "async_post", side_effect=fake):
        with pytest.raises(BoardError, match="HTTP 422"):
            asyncio.run(workday._scrape_async({"company": "acme", "wd": "wd1", "site": "Ext"}))


def test_classifier_problems_are_not_board_errors():
    ok = MagicMock(status_code=200)
    ok.json.return_value = {"jobs": [{"title": "Data Scientist", "absolute_url": "https://x/1", "id": 1, "content": "ML"}]}
    with patch.object(greenhouse, "http_get", return_value=ok), patch.object(
        greenhouse, "classify_and_filter", side_effect=RuntimeError("classifier bug")
    ):
        with pytest.raises(RuntimeError, match="classifier bug"):
            greenhouse.scrape_greenhouse("acme", set(), set())
