"""Workday is asked politely: paced, few requests, and never again when it refuses for good.

The browser-check answer below has the headers Workday sites on wd1, wd3, wd5
and wd103 sent to every request on 2026-12-16 (the page itself is shortened).
"""

import asyncio
import threading

import httpx
import pytest

from agent.nodes.scrapers import BoardError, PartialBoard, _classify, workday

ENTRY = {"company": "acme", "wd": "wd5", "site": "Careers"}
BROWSER_CHECK = {"server": "cloudflare", "cf-mitigated": "challenge", "content-type": "text/html; charset=UTF-8"}


def browser_check():
    return httpx.Response(429, headers=BROWSER_CHECK, text="<!DOCTYPE html><html><head><style>body {")


def listing(i, title=None, place="US, CA, San Jose"):
    return {"title": title or f"Data Analyst {i}", "externalPath": f"/job/{i}", "bulletFields": [f"R{i}"],
            "locationsText": place}


def page(postings, total=None):
    return httpx.Response(200, json={"total": len(postings) if total is None else total, "jobPostings": postings})


def detail(text="Real text"):
    return httpx.Response(200, json={"jobPostingInfo": {"jobDescription": f"<p>{text}</p>"}})


@pytest.fixture
def waits(monkeypatch):
    """No real waiting; the seconds each wait would have taken."""
    waited = []

    async def fake_sleep(seconds):
        waited.append(seconds)

    monkeypatch.setattr(workday, "_GAP", 0)
    monkeypatch.setattr(workday, "_PACE", workday._Pace())
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    return waited


def scrape(monkeypatch, pages, details=lambda n: detail(), seen=()):
    """pages: answers for listing pages in order; details(job number): detail answer.

    Returns (relevant, rejected, error, asked) where asked lists "page" and job numbers.
    """
    asked = []
    pages = list(pages)

    async def fake_post(client, url, *, json, **kw):
        assert kw.get("retries") == 1
        asked.append("page")
        return pages.pop(0) if pages else page([])

    async def fake_get(client, url, **kw):
        assert kw.get("retries") == 1
        number = int(url.rsplit("/", 1)[1])
        asked.append(number)
        return details(number)

    monkeypatch.setattr(workday, "async_post", fake_post)
    monkeypatch.setattr(workday, "async_get", fake_get)
    monkeypatch.setattr(_classify, "classify_and_filter", lambda jobs, *a: (jobs, []))
    try:
        relevant, rejected = workday.scrape_workday(ENTRY, set(seen), set())
        error = None
    except PartialBoard as e:
        relevant, rejected, error = e.relevant, e.rejected, str(e)
    return relevant, rejected, error, asked


def test_a_browser_check_is_asked_once_and_explained(monkeypatch, waits):
    with pytest.raises(BoardError) as err:
        scrape(monkeypatch, [browser_check()])
    assert not isinstance(err.value, PartialBoard)
    assert "acme/Careers" in str(err.value) and "HTTP 429" in str(err.value)
    assert "only lets web browsers in" in str(err.value)
    assert waits == []


def test_a_browser_check_on_a_job_page_stops_the_job_pages(monkeypatch, waits):
    jobs = [listing(i) for i in range(1, 6)]
    relevant, _, error, asked = scrape(monkeypatch, [page(jobs)],
                                       details=lambda n: browser_check() if n == 2 else detail())
    assert asked == ["page", 1, 2]
    assert [j["title"] for j in relevant] == ["Data Analyst 1"]
    assert "could not read 4 jobs" in error and "web browsers" in error


def test_a_browser_check_on_a_later_page_keeps_the_jobs_read(monkeypatch, waits):
    relevant, _, error, asked = scrape(monkeypatch, [page([listing(1)], total=40), browser_check()])
    assert asked == ["page", "page", 1] and len(relevant) == 1
    assert "page 2" in error


def test_too_many_requests_without_retry_after_is_not_asked_again(monkeypatch, waits):
    with pytest.raises(BoardError, match="HTTP 429"):
        scrape(monkeypatch, [httpx.Response(429), page([listing(1)])])
    assert waits == []


def test_a_short_retry_after_is_obeyed_once(monkeypatch, waits):
    relevant, _, error, asked = scrape(
        monkeypatch, [httpx.Response(429, headers={"Retry-After": "7"}), page([listing(1)])]
    )
    assert waits == [7.0] and asked == ["page", "page", 1]
    assert len(relevant) == 1 and error is None


def test_a_second_refusal_after_waiting_fails_the_board(monkeypatch, waits):
    again = httpx.Response(429, headers={"Retry-After": "7"})
    with pytest.raises(BoardError, match="HTTP 429"):
        scrape(monkeypatch, [again, again, page([listing(1)])])
    assert waits == [7.0]


def test_a_long_retry_after_fails_the_board_for_this_run(monkeypatch, waits):
    with pytest.raises(BoardError, match="wait 3600 seconds"):
        scrape(monkeypatch, [httpx.Response(429, headers={"Retry-After": "3600"})])
    assert waits == []


def test_retry_after_as_a_date():
    resp = httpx.Response(503, headers={"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"})
    assert workday._retry_after(resp) == 0.0
    assert workday._retry_after(httpx.Response(503, headers={"Retry-After": "soon"})) is None
    assert workday._retry_after(httpx.Response(503)) is None


def test_jobs_turned_away_by_title_or_place_need_no_job_page(monkeypatch, waits):
    jobs = [listing(1), listing(2, title="Senior Data Analyst"), listing(3, place="Berlin, Germany"),
            listing(4, place="2 Locations")]
    relevant, rejected, error, asked = scrape(monkeypatch, [page(jobs)])
    assert asked == ["page", 1, 4]
    assert [j["title"] for j in relevant] == ["Data Analyst 1", "Data Analyst 4"]
    reasons = {r["title"]: r["reason"] for r in rejected}
    assert reasons["Senior Data Analyst"] == "local: too senior"
    assert reasons["Data Analyst 3"].startswith("local: location outside your countries")
    assert not any(r.get("retry") for r in rejected) and error is None


def test_at_most_a_few_job_pages_per_run_and_the_rest_wait(monkeypatch, waits):
    monkeypatch.setattr(workday, "_MAX_DETAILS", 3)
    relevant, rejected, error, asked = scrape(monkeypatch, [page([listing(i) for i in range(1, 6)])])
    assert asked == ["page", 1, 2, 3] and len(relevant) == 3 and error is None
    assert [(r["title"], r["retry"]) for r in rejected] == [("Data Analyst 4", True), ("Data Analyst 5", True)]


def test_known_jobs_are_not_counted_against_the_limit(monkeypatch, waits):
    monkeypatch.setattr(workday, "_MAX_DETAILS", 2)
    known = {f"https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/{i}" for i in (1, 2)}
    relevant, rejected, _, asked = scrape(monkeypatch, [page([listing(i) for i in range(1, 5)])], seen=known)
    assert asked == ["page", 3, 4] and rejected == []


def test_requests_are_spaced_out():
    pace = workday._Pace()
    waits = [pace.wait_for("one", 10) for _ in range(3)]
    assert waits[0] == 0 and 9.9 < waits[1] <= 10 and 19.9 < waits[2] <= 20
    assert pace.wait_for("two", 10) == 0                  # another company does not wait for it


def test_two_sites_of_one_company_take_turns(monkeypatch):
    """Also when they are read at once in two threads."""
    monkeypatch.setattr(workday, "_PACE", workday._Pace())
    gap = 0.05
    starts = []
    lock = threading.Lock()

    async def fake_post(client, url, *, json, **kw):
        with lock:
            starts.append(asyncio.get_running_loop().time())
        return page([] if json["offset"] else [listing(json["offset"] + 1)], total=60)

    async def fake_get(client, url, **kw):
        with lock:
            starts.append(asyncio.get_running_loop().time())
        return detail()

    monkeypatch.setattr(workday, "async_post", fake_post)
    monkeypatch.setattr(workday, "async_get", fake_get)
    boards = [dict(ENTRY, site=name) for name in ("One", "Two")]
    threads = [threading.Thread(target=asyncio.run, args=(workday._scrape_async(b, gap=gap),)) for b in boards]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    starts.sort()
    assert len(starts) == 6  # per board: page 1, its job, page 2 (empty)
    assert all(b - a >= gap * 0.9 for a, b in zip(starts, starts[1:]))


def test_two_sites_of_one_company_have_their_own_record():
    from agent.nodes.scrape import _board_id_for_entry

    assert _board_id_for_entry(ENTRY) != _board_id_for_entry(dict(ENTRY, site="Campus"))


def test_jobs_left_for_the_next_run_are_not_stored(monkeypatch):
    from agent.nodes import scrape as step
    from agent.nodes.scrape import BoardResult

    left = {"url": "u2", "title": "t", "company": "c", "reason": "left for the next run", "retry": True}
    stored = []
    monkeypatch.setattr(step, "cleanup_old_data", lambda: None)
    monkeypatch.setattr(step, "get_existing_job_urls", set)
    monkeypatch.setattr(step, "skipped_companies", set)
    monkeypatch.setattr(step, "insert_rejected_jobs", stored.extend)
    monkeypatch.setattr(step, "_record_board", lambda *a: None)
    monkeypatch.setattr(step, "collect_candidates", lambda *a, **_k: ([BoardResult("workday", "a/b", rejected=[left])], []))
    assert step.scrape_node({})["retry_count"] == 1 and stored == []
