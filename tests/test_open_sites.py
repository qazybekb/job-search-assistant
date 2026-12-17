"""Job sites that publish their jobs openly, and jobs found by several sources."""

import time
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from agent.nodes import scrape
from agent.nodes.scrape import BoardResult, drop_repeats
from agent.nodes.scrapers import BoardError, PartialBoard, jobspy_scraper, open_sites, teamtailor, workable
from agent.nodes.scrapers._classify import deferred_classification
from config.profile import COUNTRY_JOB_SITES, OPEN_JOB_SITES, reset_profile

NOW = time.time()


def _answer(monkeypatch, module, *pages):
    """Each request gets the next page; returns the list of requests made."""
    calls, left = [], list(pages)

    def get(url, **kwargs):
        calls.append((url, kwargs.get("params") or {}))
        page = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(page, int):
            return MagicMock(status_code=page, text="")
        return page if isinstance(page, MagicMock) else MagicMock(status_code=200, json=lambda: page, text="")

    monkeypatch.setattr(module, "http_get", get)
    return calls


def _search(site, queries=("Data Analyst",), hours=72):
    with deferred_classification():
        return open_sites.scrape_open_site(site, list(queries), "United States", hours, set(), set())


def _himalayas(title, hours=5, **extra):
    return {"title": title, "companyName": "Acme", "guid": f"https://himalayas.app/{title}/{hours}".replace(" ", "-"),
            "applicationLink": "https://himalayas.app/x?utm_source=api", "pubDate": NOW - hours * 3600,
            "description": "<p>SQL &amp; Python</p>", "locationRestrictions": ["United States", "Canada"], **extra}


def test_himalayas_reads_recent_jobs_for_the_country(monkeypatch):
    calls = _answer(monkeypatch, open_sites, {"jobs": [
        _himalayas("Data Analyst", minSalary=90000, maxSalary=120000, currency="USD", salaryPeriod="annual"),
        _himalayas("Data Analyst II", hours=200)]})
    jobs, _ = _search("himalayas")
    assert calls[0][1]["country"] == "US" and calls[0][1]["q"] == "Data Analyst"
    assert [j["title"] for j in jobs] == ["Data Analyst"]             # the old one is left out
    job = jobs[0]
    assert job["url"] == "https://himalayas.app/Data-Analyst/5"       # the site's own page
    assert job["description"] == "SQL & Python" and job["salary_range"] == "$90,000 - $120,000"
    assert job["location"] == "United States; Canada" and job["is_remote"] and job["source"] == "himalayas"


def test_titles_that_barely_match_are_left_out_and_the_best_come_first():
    jobs = [{"title": t} for t in ("Office Manager", "Legal Analyst", "Senior Data Analyst", "Data Analyst")]
    assert [j["title"] for j in open_sites.best_matches(jobs, "Data Analyst", 10)] == ["Data Analyst"]
    managers = [{"title": t} for t in ("Creator Manager", "Product Manager", "Product Manager, AI")]
    assert [j["title"] for j in open_sites.best_matches(managers, "AI Product Manager", 10)] == [
        "Product Manager, AI", "Product Manager"]
    assert len(open_sites.best_matches(managers, "AI Product Manager", 1)) == 1
    assert open_sites.best_matches([{"title": "Office Manager"}], "AI Product Manager", 10) == []


def test_a_long_list_of_countries_is_shortened_to_your_own():
    many = ["Anguilla", "Canada", "France", "India", "Japan", "United States"]
    assert open_sites._where(many, "US") == "United States (and 5 other countries)"
    assert open_sites._where(many, "BR") == "Remote (6 countries)"
    assert open_sites._where(["Canada", "United States"], "US") == "Canada; United States"
    assert open_sites._where([], "US") == "Remote"


def test_workable_follows_pages_and_asks_for_the_right_age(monkeypatch):
    def job(n, **extra):
        return {"title": f"Data Analyst {n}", "company": {"title": "Acme"}, "url": f"https://jobs.workable.com/view/{n}",
                "created": datetime.now(timezone.utc).isoformat(), "locations": ["Austin, Texas, United States", "TELECOMMUTE"],
                "description": "<p>SQL</p>", "requirementsSection": "<p>Excel</p>", "workplace": "remote", **extra}

    old = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat()
    calls = _answer(monkeypatch, open_sites, {"jobs": [job(1)], "nextPageToken": "t2"}, {"jobs": [job(2), job(3, created=old)]})
    jobs, _ = _search("workable")
    assert [j["url"][-1] for j in jobs] == ["1", "2"]
    assert calls[0][1]["day_range"] == 3 and calls[1][1]["pageToken"] == "t2"
    assert jobs[0]["location"] == "Austin, Texas, United States" and jobs[0]["description"] == "SQL Excel"


def test_jobicy_uses_the_country_and_says_when_it_does_not_know_it(monkeypatch):
    now = datetime.now(timezone.utc).isoformat()
    calls = _answer(monkeypatch, open_sites, {"jobs": [{
        "jobTitle": "Data &amp; BI Analyst", "companyName": "Acme", "url": "https://jobicy.com/jobs/1", "jobGeo": "Canada,  USA",
        "pubDate": now, "jobDescription": "SQL", "salaryMin": 50, "salaryMax": 60, "salaryCurrency": "EUR", "salaryPeriod": "hourly"}]})
    jobs, _ = _search("jobicy")
    assert calls[0][1]["geo"] == "usa"
    assert jobs[0]["title"] == "Data & BI Analyst" and jobs[0]["location"] == "Canada; USA"
    assert jobs[0]["salary_range"] == "50 - 60 EUR (hourly)"
    _answer(monkeypatch, open_sites, MagicMock(status_code=400, text="Invalid 'geo' value"))
    with pytest.raises(BoardError, match="no jobs for the country"):
        _search("jobicy")


def test_arbeitnow_is_read_once_and_searched_here(monkeypatch):
    def job(title, hours=2):
        return {"title": title, "company_name": "Acme", "url": f"https://www.arbeitnow.com/{title}", "location": "Berlin",
                "remote": False, "description": "&lt;p&gt;SQL&lt;/p&gt;", "created_at": NOW - hours * 3600}

    calls = _answer(monkeypatch, open_sites, {"data": [job("Data Analyst"), job("Nurse"), job("Business Analyst"),
                                                       job("Data Analyst old", 500), job("x", 500), job("y", 500), job("z", 500)]})
    with deferred_classification():
        jobs, rejected = open_sites.scrape_open_site("arbeitnow", ["Data Analyst", "Business Analyst"], "Berlin", 72, set(), set())
    assert len(calls) == 1                                            # not once per search word
    assert {j["title"] for j in jobs} | {r["title"] for r in rejected} == {"Data Analyst", "Business Analyst"}


@pytest.mark.parametrize("site", [s for s in OPEN_JOB_SITES if s not in COUNTRY_JOB_SITES])
def test_a_site_that_is_down_is_reported(monkeypatch, site):
    _answer(monkeypatch, open_sites, 500)
    with pytest.raises(BoardError, match="HTTP 500"):
        _search(site)


def test_jobs_read_before_a_failure_are_kept(monkeypatch):
    _answer(monkeypatch, open_sites, {"jobs": [_himalayas("Data Analyst")]}, 500)
    with pytest.raises(PartialBoard) as e:
        _search("himalayas", ["Data Analyst", "Business Analyst"])
    assert [j["title"] for j in e.value.relevant] == ["Data Analyst"]


def test_workable_company_page(monkeypatch):
    _answer(monkeypatch, workable, {"jobs": [{
        "title": "Data Analyst", "url": "https://apply.workable.com/j/AB12", "shortcode": "AB12", "telecommuting": False,
        "description": "<p>SQL</p>", "locations": [{"city": "Austin", "region": "Texas", "country": "United States"}]}]})
    with deferred_classification():
        (job,), _ = workable.scrape_workable("acme", set(), set())
    assert job["location"] == "Austin, Texas, United States" and job["ats_type"] == "workable" and job["posting_id"] == "AB12"


FEED = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:tt="https://teamtailor.com/locations"><channel>
<item><title>Data Analyst</title><description>&lt;p&gt;SQL&lt;/p&gt;</description>
<link>https://acme.teamtailor.com/jobs/88-data-analyst</link><remoteStatus>fully</remoteStatus>
<tt:locations><tt:location><tt:name>HQ</tt:name><tt:city>Chicago</tt:city><tt:country>United States</tt:country></tt:location></tt:locations>
</item></channel></rss>"""


@pytest.mark.parametrize("name, host", [("acme", "acme.teamtailor.com"), ("jobs.acme.com", "jobs.acme.com")])
def test_teamtailor_feed(monkeypatch, name, host):
    calls = _answer(monkeypatch, teamtailor, MagicMock(status_code=200, content=FEED))
    with deferred_classification():
        (job,), _ = teamtailor.scrape_teamtailor(name, set(), set())
    assert calls[0][0] == f"https://{host}/jobs.rss"
    assert job["location"] == "Chicago, United States" and job["is_remote"] and job["posting_id"] == "88"
    assert job["description"] == "SQL"


def _j(url, company="Acme", title="Data Analyst", place="Austin, TX"):
    return {"url": url, "company": company, "title": title, "location": place}


def test_a_job_found_twice_is_paid_for_once():
    page = BoardResult("greenhouse", "capitalone", passed=[_j("g1", "capitalone"), _j("g2", "capitalone")])
    indeed = BoardResult("jobspy", "search", passed=[_j("i1", "Capital One"), _j("i2"), _j("i2"), _j("i3")])
    site = BoardResult("site", "himalayas", passed=[_j("h1"), _j("h2", "Other")])
    drop_repeats([site, indeed, page])
    assert [j["url"] for j in page.passed] == ["g1", "g2"]            # one company may post a title twice
    assert [j["url"] for j in indeed.passed] == ["i2", "i3"]          # i2 was found by two search words
    assert indeed.rejected[0]["url"] == "i1" and "greenhouse/capitalone" in indeed.rejected[0]["reason"]
    assert [j["url"] for j in site.passed] == ["h2"]                  # h1 repeats i2


def test_within_one_site_another_address_is_another_job():
    site = BoardResult("site", "workable", passed=[_j("w1"), _j("w2"), _j("w3", place="Boston, MA")])
    drop_repeats([site])
    assert [j["url"] for j in site.passed] == ["w1", "w2", "w3"]


def test_one_failing_site_does_not_lose_the_others(monkeypatch):
    from config import profile as config_profile

    class Found:
        def to_dict(self, _kind):
            return [{"title": "Data Analyst", "company": "Acme", "job_url": "https://indeed.com/1", "site": "indeed",
                     "location": "Austin, TX, US", "description": "SQL"}]

    def scrape_jobs(site_name, **_):
        if site_name == ["bdjobs"]:
            raise TypeError("broken")
        return Found()

    fake = MagicMock(job_sites=("bdjobs", "himalayas", "indeed"), indeed_country="USA", results_per_search=20)
    monkeypatch.setattr(jobspy_scraper, "get_profile", lambda: fake)
    monkeypatch.setattr(jobspy_scraper, "scrape_jobs", scrape_jobs)
    with deferred_classification():
        jobs, _ = jobspy_scraper.scrape_jobspy(["Data Analyst"], "United States", 72, set(), set())
    assert [j["url"] for j in jobs] == ["https://indeed.com/1"]       # and himalayas is not sent to JobSpy
    assert config_profile.DEFAULT_JOB_SITES == ("indeed", "himalayas", "workable", "jobicy")


def test_searches_are_not_recorded_as_company_pages(monkeypatch):
    recorded = []
    monkeypatch.setattr(scrape, "cleanup_old_data", lambda: None)
    monkeypatch.setattr(scrape, "get_existing_job_urls", set)
    monkeypatch.setattr(scrape, "skipped_companies", set)
    monkeypatch.setattr(scrape, "insert_rejected_jobs", lambda rows: None)
    monkeypatch.setattr(scrape, "_record_board", lambda r, n: recorded.append(r.key))
    monkeypatch.setattr(scrape, "classify_jobs", lambda jobs, label: (list(jobs), []))
    monkeypatch.setattr(scrape, "collect_candidates", lambda *a, **_k: (
        [BoardResult("site", "himalayas", passed=[_j("h")]), BoardResult("ashby", "notion", passed=[_j("n", "notion")])], []))
    out = scrape.scrape_node({})
    assert len(out["raw_jobs"]) == 2 and recorded == ["ashby/notion"]
    reset_profile()
