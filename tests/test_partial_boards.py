"""A board read only in part keeps its jobs but is recorded as partial, not OK."""

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from agent.nodes import scrape
from agent.nodes.scrapers import BoardError, PartialBoard, _classify, workday

ENTRY = {"company": "adobe", "wd": "wd5", "site": "external_experienced"}


def _posting(i):
    return {"title": f"Job {i}", "externalPath": f"/job/San-Jose/Job-{i}_R{i}",
            "bulletFields": [f"R{i}"], "locationsText": "San Jose, CA", "remoteType": ""}


def _fake_post(statuses):
    """statuses: HTTP status per listing page; 200 pages hold 20 postings of a 60-job board."""
    calls = []

    async def fake_post(client, url, *, json, headers=None, **kw):
        calls.append(json["offset"])
        status = statuses[len(calls) - 1]
        resp = MagicMock(status_code=status)
        if status == 200:
            start = json["offset"]
            resp.json.return_value = {"jobPostings": [_posting(i) for i in range(start, start + 20)],
                                      "total": 60 if start == 0 else 0}
        return resp

    return fake_post, calls


async def _fake_detail(client, base, company, site, ext_path):
    return "", "description"


def _scrape(statuses):
    fake_post, calls = _fake_post(statuses)
    with patch.object(workday, "async_post", side_effect=fake_post), \
         patch.object(workday, "_fetch_detail", side_effect=_fake_detail):
        return asyncio.run(workday._scrape_async(ENTRY)), calls


def test_partial_board_is_a_board_error():
    assert issubclass(PartialBoard, BoardError)


def test_later_page_failure_raises_partial_with_the_jobs_read():
    with pytest.raises(PartialBoard) as err:
        _scrape([200, 429])
    assert len(err.value.jobs) == 20
    assert all(j["description"] == "description" for j in err.value.jobs)
    assert "HTTP 429" in str(err.value) and "page 2" in str(err.value)
    assert "adobe/external_experienced" in str(err.value)


def test_later_page_network_error_raises_partial():
    fake_post, _ = _fake_post([200])

    async def post(client, url, *, json, headers=None, **kw):
        if json["offset"] == 0:
            return await fake_post(client, url, json=json, headers=headers)
        raise ConnectionError("reset")

    with patch.object(workday, "async_post", side_effect=post), \
         patch.object(workday, "_fetch_detail", side_effect=_fake_detail), \
         pytest.raises(PartialBoard) as err:
        asyncio.run(workday._scrape_async(ENTRY))
    assert len(err.value.jobs) == 20 and "page 2" in str(err.value)


def test_complete_board_still_returns_a_list():
    jobs, calls = _scrape([200, 200, 200])
    assert len(jobs) == 60 and calls == [0, 20, 40]


def test_first_page_failure_is_still_a_plain_board_error():
    with pytest.raises(BoardError) as err:
        _scrape([429])
    assert not isinstance(err.value, PartialBoard)


def test_scrape_workday_classifies_what_was_read_and_reports_partial():
    fake_post, _ = _fake_post([200, 503])
    classified = []

    def fake_classify(raw, seen, blacklist, label):
        classified.extend(raw)
        return raw[:5], raw[5:]

    with patch.object(workday, "async_post", side_effect=fake_post), \
         patch.object(workday, "_fetch_detail", side_effect=_fake_detail), \
         patch.object(_classify, "classify_and_filter", side_effect=fake_classify), \
         pytest.raises(PartialBoard) as err:
        workday.scrape_workday(ENTRY, set(), set())
    assert len(classified) == 20
    assert len(err.value.relevant) == 5 and len(err.value.rejected) == 15
    assert "HTTP 503" in str(err.value)


def test_timed_scrape_keeps_jobs_and_records_partial(monkeypatch):
    recorded = []
    monkeypatch.setattr(scrape, "upsert_board_scrape", lambda *a, **k: recorded.append((a, k)))

    def partly(*args):
        raise PartialBoard("Workday adobe/external_experienced: HTTP 429 on page 2",
                           relevant=[{"url": "r"}], rejected=[{"url": "x"}, {"url": "y"}])

    relevant, rejected, error = scrape._timed_scrape(partly, (), "workday", "adobe/external_experienced")
    assert relevant == [{"url": "r"}] and len(rejected) == 2
    assert error == "Workday adobe/external_experienced: HTTP 429 on page 2"
    (args, kwargs), = recorded
    assert args[:4] == ("workday", "adobe/external_experienced", 3, 1)
    assert kwargs["error"] == error and kwargs["partial"] is True


def test_timed_scrape_failures_and_successes_are_unchanged(monkeypatch):
    recorded = []
    monkeypatch.setattr(scrape, "upsert_board_scrape", lambda *a, **k: recorded.append((a, k)))

    def broken(*args):
        raise BoardError("Greenhouse acme: HTTP 404")

    assert scrape._timed_scrape(broken, (), "greenhouse", "acme") == ([], [], "Greenhouse acme: HTTP 404")
    assert scrape._timed_scrape(lambda: ([{"url": "a"}], []), (), "greenhouse", "acme") == ([{"url": "a"}], [], None)
    assert recorded[0][1]["error"] == "Greenhouse acme: HTTP 404" and not recorded[0][1].get("partial")
    assert recorded[1][1].get("error") is None and not recorded[1][1].get("partial")
