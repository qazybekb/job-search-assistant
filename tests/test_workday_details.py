"""A Workday job whose detail page is refused is retried, never saved blank.

A saved job counts as seen, so a blank description would never be read again.
"""

from unittest.mock import patch

import httpx
import pytest

from agent.nodes.scrapers import PartialBoard, _classify, workday

ENTRY = {"company": "nvidia", "wd": "wd5", "site": "Careers"}


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(workday, "_GAP", 0)
    monkeypatch.setattr(workday, "_PACE", workday._Pace())


def _scrape(detail, count=2, seen=frozenset()):
    """Scrape a one-page board; detail(job number) is the detail response or an exception."""
    asked = []

    async def fake_post(client, url, *, json, **kw):
        postings = [{"title": f"Job {i}", "externalPath": f"/job/{i}", "bulletFields": [f"R{i}"]}
                    for i in range(1, count + 1)]
        return httpx.Response(200, json={"total": count, "jobPostings": postings if json["offset"] == 0 else []})

    async def fake_get(client, url, **kw):
        number = int(url.rsplit("/", 1)[1])
        asked.append(number)
        result = detail(number)
        if isinstance(result, Exception):
            raise result
        return result

    with patch.object(workday, "async_post", fake_post), patch.object(workday, "async_get", fake_get), \
         patch.object(_classify, "classify_and_filter", lambda jobs, *a: (jobs, [])):
        try:
            relevant, error = workday.scrape_workday(ENTRY, set(seen), set())[0], None
        except PartialBoard as e:
            relevant, error = e.relevant, str(e)
    return relevant, error, asked


def _ok(text="Real text"):
    return httpx.Response(200, json={"jobPostingInfo": {"jobDescription": f"<p>{text}</p>"}})


@pytest.mark.parametrize("failure", [
    httpx.Response(429), httpx.Response(503), httpx.ConnectTimeout("slow"), httpx.Response(200, text="<html>"),
])
def test_refused_detail_page_leaves_the_job_out_and_marks_the_board_partial(failure):
    relevant, error, _ = _scrape(lambda n: failure if n == 1 else _ok())
    assert [(j["title"], j["description"]) for j in relevant] == [("Job 2", "Real text")]
    assert "1 job" in error and "nvidia/Careers" in error


def test_the_next_run_asks_for_the_refused_job_again():
    relevant, _, _ = _scrape(lambda n: httpx.Response(429) if n == 1 else _ok())
    again, error, asked = _scrape(lambda n: _ok(), seen={j["url"] for j in relevant})
    assert asked == [1] and error is None
    assert [j["title"] for j in again] == ["Job 1"]


def test_a_removed_posting_is_left_out_without_failing_the_board():
    relevant, error, _ = _scrape(lambda n: httpx.Response(404) if n == 1 else _ok())
    assert [j["title"] for j in relevant] == ["Job 2"] and error is None


def test_a_posting_that_really_has_no_description_is_kept():
    relevant, error, _ = _scrape(lambda n: _ok(""), count=1)
    assert [j["description"] for j in relevant] == [""] and error is None


def test_a_blocking_site_is_not_asked_for_every_job():
    relevant, error, asked = _scrape(lambda n: httpx.Response(429), count=30)
    assert relevant == [] and "30 jobs" in error
    assert asked == [1, 2, 3, 4, 5]


def test_scattered_failures_do_not_stop_the_board():
    relevant, error, asked = _scrape(lambda n: httpx.Response(429) if n % 3 == 0 else _ok(), count=30)
    assert len(asked) == 30 and len(relevant) == 20 and "10 jobs" in error
