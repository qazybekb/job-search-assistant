"""The same job found twice, jobs already seen, changed answers, and shared pacing.

Every case here once lost a job, paid for one twice, or read a changed answer
as "no jobs". No test reads the internet.
"""

import asyncio
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agent.nodes import scrape
from agent.nodes.scrape import BoardResult, drop_repeats, settle_repeats
from agent.nodes.scrapers import BoardError, more_sites, open_sites, oracle, pinpoint, teamtailor, workable
from agent.nodes.scrapers._classify import LEFT, choose_to_read, deferred_classification
from agent.nodes.scrapers._pace import Pace
from agent.ranking.places import same_place


def _j(url, title, company, place):
    return {"url": url, "title": title, "company": company, "location": place}


# --- 1. A job-site copy is a repeat only when the rule clearly says so ---------------

def _r(key, *jobs):
    ats, board = key.split("/")
    return BoardResult(ats, board, passed=list(jobs))


def test_the_same_title_in_two_towns_is_two_jobs():
    leeds = _r("site/himalayas", _j("a", "Sales Assistant", "Tesco", "Leeds, United Kingdom"))
    york = _r("site/nhs_jobs", _j("b", "Sales Assistant", "Tesco", "York, United Kingdom"))
    london = _r("greenhouse/acme", _j("c", "Staff Nurse", "Acme", "London"))
    manchester = _r("site/workable", _j("d", "Staff Nurse", "Acme", "Manchester"))
    drop_repeats([leeds, york, london, manchester])
    assert [len(r.passed) for r in (leeds, york, london, manchester)] == [1, 1, 1, 1]
    assert not any(r.rejected for r in (leeds, york, london, manchester))


@pytest.mark.parametrize("a, b", [
    ("Austin, TX", "Austin, Texas, United States"), ("Washington, DC", "Washington, D.C."),
    ("London, UK", "London, England, United Kingdom"), ("New York, NY", "New York City, NY"), ("NYC", "New York"),
    ("New York, NY", "New York, New York, United States"), ("Houston, TX", "Houston, TX 77030"),
    ("Remote", "Remote, US"), ("Chicago, IL; Dallas, TX", "Dallas, TX; Chicago, Illinois"),
])
def test_places_that_agree(a, b):
    assert same_place(a, b) and same_place(b, a)


@pytest.mark.parametrize("a, b", [
    ("Portland, OR", "Portland, ME"), ("York, PA", "New York, NY"), ("Springfield, IL", "Springfield, MA"),
    ("Kansas City, MO", "Kansas City, KS"), ("Forest, MS", "Lake Forest, IL"), ("Remote", "Chicago, IL"),
    ("Leeds", "York"), ("London, Ontario", "London, UK"), ("", "Austin, TX"), ("United States", "Austin, TX"),
    ("Chicago, IL; Dallas, TX", "Chicago, IL"),            # a job in several towns against one of them
])
def test_places_that_differ(a, b):
    assert not same_place(a, b) and not same_place(b, a)


def test_a_remote_flag_counts_as_remote():
    assert same_place("Austin, TX", "Remote", remote_a=True)
    assert not same_place("Chicago, IL", "Chicago, IL", remote_a=True)


def test_within_one_source_every_address_is_a_job():
    """Three postings with one title at one hospital group in one city."""
    site = _r("jobspy/search", *(_j(f"i{n}", "Registered Nurse", "HCA Healthcare", "Houston, TX") for n in range(3)))
    drop_repeats([site])
    assert len(site.passed) == 3 and site.rejected == []


@pytest.mark.parametrize("company", ["Confidential", "Company Confidential", "Undisclosed", "Anonymous", "Private",
                                     "Hidden", "Not Disclosed", ""])
def test_a_company_without_a_real_name_is_never_a_repeat(company):
    first = _r("site/himalayas", _j("h", "Registered Nurse", company, "Houston, TX"))
    again = _r("site/jobicy", _j("j", "Registered Nurse", company, "Houston, TX"))
    drop_repeats([first, again])
    assert len(again.passed) == 1


def test_one_first_copy_takes_away_one_repeat_per_source():
    page = _r("greenhouse/acme", _j("g", "Data Analyst", "Acme", "Austin, TX"))
    indeed = _r("jobspy/search", *(_j(f"i{n}", "Data Analyst", "Acme", "Austin, TX") for n in range(3)))
    site = _r("site/himalayas", _j("h", "Data Analyst", "Acme", "Austin, Texas"))
    drop_repeats([page, indeed, site])
    assert [r["url"] for r in indeed.rejected] == ["i0"] and [j["url"] for j in indeed.passed] == ["i1", "i2"]
    assert [r["url"] for r in site.rejected] == ["h"]                   # another source: one more repeat


def test_a_repeat_waits_until_the_job_it_repeats_was_judged():
    first = _r("site/himalayas", _j("h", "Data Analyst", "Acme", "Remote"))
    again = _r("site/jobicy", _j("j", "Data Analyst", "Acme", "Remote"))
    drop_repeats([first, again])
    (repeat,) = again.rejected
    assert repeat["retry"] and "site/himalayas" in repeat["reason"]
    settle_repeats([first, again], judged_urls=set())                  # himalayas' copy was over the limit
    assert repeat.get("retry") and scrape.SAME_AS not in repeat


def test_a_repeat_of_a_judged_job_is_stored():
    first = _r("site/himalayas", _j("h", "Data Analyst", "Acme", "Remote"))
    again = _r("site/jobicy", _j("j", "Data Analyst", "Acme", "Remote"))
    drop_repeats([first, again])
    settle_repeats([first, again], judged_urls={"h"})
    assert "retry" not in again.rejected[0]


def test_scrape_node_stores_a_repeat_only_when_the_other_copy_was_judged(monkeypatch):
    stored = []
    results = lambda: [_r("greenhouse/zeta", _j("gh", "Data Analyst", "Zeta", "Austin, TX")),  # noqa: E731
                       _r("site/himalayas", _j("him", "Data Analyst", "Acme", "Remote")),
                       _r("site/jobicy", _j("jcy", "Data Analyst", "Acme", "Remote"))]
    for name, value in (("cleanup_old_data", lambda: None), ("get_existing_job_urls", set),
                        ("skipped_companies", set), ("_record_board", lambda *a: None),
                        ("insert_rejected_jobs", stored.extend)):
        monkeypatch.setattr(scrape, name, value)
    monkeypatch.setattr(scrape, "classify_jobs", lambda jobs, label: (list(jobs), []))

    def collect(*_a, **_k):
        found = results()
        drop_repeats(found)
        return found, []

    monkeypatch.setattr(scrape, "collect_candidates", collect)
    monkeypatch.setattr(scrape, "get_profile", lambda: SimpleNamespace(max_jobs_to_model=1))
    scrape.scrape_node({})
    assert stored == []                                  # himalayas' copy was over the limit: jobicy's waits too
    monkeypatch.setattr(scrape, "get_profile", lambda: SimpleNamespace(max_jobs_to_model=5))
    scrape.scrape_node({})
    assert [r["url"] for r in stored] == ["jcy"]


# --- 3. A job site showing a job saved in an earlier run -------------------------

SAVED = {"url": "https://www.indeed.com/viewjob?jk=1", "company": "Acme", "title": "Data Analyst",
         "location": "Austin, TX", "source": "indeed", "is_remote": False}


def test_a_job_saved_in_an_earlier_run_is_not_paid_for_again():
    site = _r("site/workable", {**_j("w1", "Data Analyst", "Acme", "Austin, Texas, United States"), "source": "workable"},
              {**_j("w2", "Data Analyst", "Acme", "Denver, CO"), "source": "workable"})
    drop_repeats([site], earlier=[SAVED])
    assert [j["url"] for j in site.passed] == ["w2"]
    (repeat,) = site.rejected
    assert repeat["url"] == "w1" and "earlier run" in repeat["reason"] and not repeat.get("retry")


def test_a_saved_job_from_the_same_source_or_with_an_unknown_one_is_not_a_repeat():
    for saved in (SAVED, {**SAVED, "source": None}):
        site = _r("jobspy/search", {**_j("i9", "Data Analyst", "Acme", "Austin, TX"), "source": "indeed"})
        drop_repeats([site], earlier=[saved])
        assert len(site.passed) == 1


def test_a_remote_job_saved_earlier_does_not_take_away_an_on_site_one():
    site = _r("site/workable", {**_j("w9", "Customer Service Representative", "Acme", "Chicago, IL"), "source": "workable"})
    drop_repeats([site], earlier=[{**SAVED, "title": "Customer Service Representative", "location": "Remote"}])
    assert len(site.passed) == 1


def test_a_company_page_is_never_dropped_for_an_earlier_job():
    page = _r("greenhouse/acme", _j("g2", "Data Analyst", "Acme", "Austin, TX"))
    drop_repeats([page], earlier=[{**SAVED, "source": "workable"}])
    assert len(page.passed) == 1


@pytest.mark.db
def test_jobs_saved_in_the_last_7_days_are_read_back(clean_db):
    job = {"url": "https://job-boards.greenhouse.io/acme/jobs/1", "title": "Data Analyst", "company": "Acme",
           "location": "Austin, TX", "description": "SQL", "source": "greenhouse_direct", "ats_type": "greenhouse",
           "ats_org": "acme", "posting_id": "1", "is_remote": False}
    clean_db.save_scored_job(job, {"resume_variant": "Data_Analyst", "match_score": 0.8})
    clean_db.insert_rejected_jobs([{"url": "https://r/1", "title": "Cook", "company": "Acme", "reason": "x"}])
    recent = clean_db.get_recent_saved_jobs(scrape.SAVED_JOBS_DAYS)
    assert [(r["company"], r["title"], r["location"], r["source"]) for r in recent] == [
        ("Acme", "Data Analyst", "Austin, TX", "greenhouse_direct")]
    with clean_db.get_conn() as conn:
        conn.execute("UPDATE jobs SET scraped_at = NOW() - INTERVAL '8 days'")
    assert clean_db.get_recent_saved_jobs(scrape.SAVED_JOBS_DAYS) == []


# --- 2. Jobs already seen do not use up results_per_search -------------------------

NOW = datetime.now(timezone.utc)


def _vacancy(n, days):
    when = (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    return (f"<vacancyDetails><title>Healthcare Assistant</title><description>Care</description>"
            f"<employer>Trust {n}</employer><postDate>{when}</postDate>"
            f"<url>https://www.jobs.nhs.uk/candidate/jobadvert/C{n:05d}</url>"
            f"<locations><location>London</location></locations></vacancyDetails>")


def _nhs(monkeypatch, vacancies, total=None):
    from config import candidate

    monkeypatch.setattr(candidate, "work_countries", lambda: None)
    monkeypatch.setattr(more_sites, "get_profile", lambda: SimpleNamespace(indeed_country="UK", results_per_search=20))
    page = (f"<nhsJobs>{''.join(vacancies)}<totalResults>{len(vacancies) if total is None else total}"
            "</totalResults></nhsJobs>").encode()
    monkeypatch.setattr(more_sites, "http_get", lambda url, **k: MagicMock(status_code=200, content=page))


def test_new_jobs_show_when_the_site_lists_seen_ones_first(monkeypatch):
    old = [_vacancy(i, 1) for i in range(20)]
    _nhs(monkeypatch, old + [_vacancy(100 + i, 0) for i in range(5)])
    seen = {f"https://www.jobs.nhs.uk/candidate/jobadvert/C{i:05d}" for i in range(20)}
    with deferred_classification():
        new, _ = more_sites.scrape_more_site("nhs_jobs", ["Healthcare Assistant"], "London", 72, seen, set())
    assert len(new) == 5


def test_best_matches_leaves_seen_jobs_out_before_the_limit():
    jobs = [{"title": "Data Analyst", "url": f"u{n}"} for n in range(4)]
    assert [j["url"] for j in open_sites.best_matches(jobs, "Data Analyst", 2, {"u0", "u1"})] == ["u2", "u3"]


# --- 4. A changed answer is an error, a real empty list is not ---------------------

def _open(monkeypatch, answer):
    monkeypatch.setattr(open_sites, "http_get", lambda url, **k: MagicMock(status_code=200, json=lambda: answer, text=""))


@pytest.mark.parametrize("site, changed, empty", [
    ("himalayas", {"results": [{"title": "Data Analyst"}]}, {"jobs": []}),
    ("workable", {"items": []}, {"jobs": []}),
    ("jobicy", {"data": []}, {"jobs": []}),
    ("arbeitnow", {"jobs": []}, {"data": []}),
    ("himalayas", {"jobs": "none"}, {"jobs": []}),
    ("himalayas", {"jobs": [{"name": "Data Analyst", "link": "x"}]}, {"jobs": []}),     # fields renamed
])
def test_open_sites_say_when_the_answer_changed(monkeypatch, site, changed, empty):
    _open(monkeypatch, changed)
    with deferred_classification(), pytest.raises(BoardError, match="not understood"):
        open_sites.scrape_open_site(site, ["Data Analyst"], "United States", 72, set(), set())
    _open(monkeypatch, empty)
    with deferred_classification():
        assert open_sites.scrape_open_site(site, ["Data Analyst"], "United States", 72, set(), set()) == ([], [])


def test_nhs_says_when_the_answer_changed(monkeypatch):
    _nhs(monkeypatch, [], total=None)
    page = b"<nhsJobs><vacancy><title>Data Analyst</title></vacancy></nhsJobs>"
    monkeypatch.setattr(more_sites, "http_get", lambda url, **k: MagicMock(status_code=200, content=page))
    with deferred_classification(), pytest.raises(BoardError, match="not understood"):
        more_sites.scrape_more_site("nhs_jobs", ["Data Analyst"], "London", 72, set(), set())
    _nhs(monkeypatch, [], total=0)                                    # what NHS Jobs sends for no results
    with deferred_classification():
        assert more_sites.scrape_more_site("nhs_jobs", ["Data Analyst"], "London", 72, set(), set()) == ([], [])


@pytest.mark.parametrize("module, call, body", [
    (workable, lambda: workable.scrape_workable("acme", set(), set()), {"results": []}),
    (workable, lambda: workable.scrape_workable("acme", set(), set()), {"jobs": [{"name": "x"}]}),
    (pinpoint, lambda: pinpoint.scrape_pinpoint("acme", set(), set()), {"data": ["x"]}),
    (pinpoint, lambda: pinpoint.scrape_pinpoint("acme", set(), set()), {"data": [{"name": "x"}]}),
])
def test_company_pages_say_when_the_answer_changed(monkeypatch, module, call, body):
    monkeypatch.setattr(module, "http_get", lambda url, **k: MagicMock(status_code=200, json=lambda: body))
    with deferred_classification(), pytest.raises(BoardError, match="not understood"):
        call()


def test_teamtailor_says_when_the_answer_is_not_a_feed(monkeypatch):
    monkeypatch.setattr(teamtailor, "http_get", lambda url, **k: MagicMock(status_code=200, content=b"<html></html>"))
    with pytest.raises(BoardError, match="not understood"):
        teamtailor.scrape_teamtailor("acme", set(), set())
    empty = b"<rss><channel><title>Acme</title></channel></rss>"
    monkeypatch.setattr(teamtailor, "http_get", lambda url, **k: MagicMock(status_code=200, content=empty))
    assert teamtailor.scrape_teamtailor("acme", set(), set()) == ([], [])


# --- 8. A whole address is not a company name --------------------------------------

def test_teamtailor_on_its_own_address_takes_the_feed_name(monkeypatch):
    feed = (b"<rss xmlns:tt='https://teamtailor.com/locations'><channel><title>Polestar Careers</title><item>"
            b"<title>Data Analyst</title><link>https://jobs.polestar.com/jobs/1-data-analyst</link>"
            b"<description>SQL</description></item></channel></rss>")
    monkeypatch.setattr(teamtailor, "http_get", lambda url, **k: MagicMock(status_code=200, content=feed))
    with deferred_classification():
        (job,), _ = teamtailor.scrape_teamtailor("jobs.polestar.com", set(), set())
        (same,), _ = teamtailor.scrape_teamtailor("polestar", set(), set())
    assert job["company"] == "Polestar" and job["ats_org"] == "jobs.polestar.com"
    assert same["company"] == "polestar"                     # a short name stays as written


# --- 6. Pages of matching titles are read first -------------------------------------

def test_matching_titles_are_read_first_newest_first():
    jobs = [{"title": t, "url": t} for t in ("Cook", "Data Analyst", "Nurse", "Data Analyst II", "Cleaner")]
    to_read, others = choose_to_read(jobs, 3, titles=["Data Analyst"])
    assert [j["url"] for j in to_read] == ["Data Analyst", "Data Analyst II", "Cook"]
    assert [j["url"] for j in others if j.get(LEFT)] == ["Nurse", "Cleaner"]


# --- 7. One pace per web site, shared by every entry ---------------------------------

def test_workable_companies_share_one_pace(monkeypatch):
    times = []
    monkeypatch.setattr(workable, "_GAP", 0.1)
    monkeypatch.setattr(workable, "PACE", Pace())

    def get(url, **_k):
        times.append(time.monotonic())
        return MagicMock(status_code=200, json=lambda: {"jobs": []})

    monkeypatch.setattr(workable, "http_get", get)
    threads = [threading.Thread(target=workable.scrape_workable, args=(slug, set(), set())) for slug in "abc"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    times.sort()
    assert len(times) == 3 and all(b - a >= 0.09 for a, b in zip(times, times[1:]))


def test_two_oracle_sites_on_one_host_share_one_pace(monkeypatch):
    times = []
    monkeypatch.setattr(oracle, "_GAP", 0.1)
    monkeypatch.setattr(oracle, "PACE", Pace())

    async def get(_client, url, **_k):
        times.append(time.monotonic())
        return MagicMock(status_code=404, text="")

    monkeypatch.setattr(oracle, "async_get", get)

    def read(site):
        with pytest.raises(BoardError):
            asyncio.run(oracle._scrape_async(f"acme.fa.us2/{site}"))

    threads = [threading.Thread(target=read, args=(site,)) for site in ("CX_1", "CX_2")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    times.sort()
    assert len(times) == 2 and times[1] - times[0] >= 0.09
