"""More open job sites with no key: NHS Jobs and NYC Jobs.

The sample answers have the shape of the sites' real answers (December 2026).
No test reads the internet.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agent.nodes.scrapers import BoardError, PartialBoard, more_sites
from agent.nodes.scrapers._classify import deferred_classification

NOW = datetime.now(timezone.utc)


def _country(monkeypatch, country, per_search=20):
    from config import candidate

    monkeypatch.setattr(more_sites, "get_profile",
                        lambda: SimpleNamespace(indeed_country=country, results_per_search=per_search))
    # The example profile works in the US only; here any country is fine.
    monkeypatch.setattr(candidate, "work_countries", lambda: None)


def _answer(monkeypatch, *pages):
    """Each request gets the next page; returns the requests made as (url, params)."""
    calls, left = [], list(pages)

    def get(url, **kwargs):
        calls.append((url, kwargs.get("params") or {}))
        page = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(page, int):
            return MagicMock(status_code=page, content=b"", json=MagicMock(side_effect=ValueError("no JSON")))
        if isinstance(page, bytes):
            return MagicMock(status_code=200, content=page, json=MagicMock(side_effect=ValueError("not JSON")))
        return MagicMock(status_code=200, json=lambda: page, content=b"")

    monkeypatch.setattr(more_sites, "http_get", get)
    return calls


def _search(site, location, queries=("Data Analyst",), hours=72):
    with deferred_classification():
        return more_sites.scrape_more_site(site, list(queries), location, hours, set(), set())


def test_each_site_says_where_it_has_jobs():
    for name, site in more_sites.MORE_SITES.items():
        assert site.name == name and site.about.endswith(".") and site.home.startswith("https://")
        assert all(len(c) == 2 and c.isupper() for c in site.countries)


@pytest.mark.parametrize("site, country", [("nhs_jobs", "USA"), ("nyc_jobs", "UK")])
def test_a_site_for_another_country_is_skipped_before_any_request(monkeypatch, site, country):
    _country(monkeypatch, country)
    with pytest.raises(BoardError, match=f"your country \\(indeed_country\\) is '{country}'") as e:
        _search(site, "London")                                       # a request would raise RuntimeError
    assert "the United" in str(e.value) and not isinstance(e.value, PartialBoard)


# ---------------------------------------------------------------------------
# NHS Jobs
# ---------------------------------------------------------------------------

def _vacancy(n, title="Data Analyst", days=1, salary="£34186.00 to £37389.00", place="London, NW3 2QG",
             description="Supporting the clinical system with data quality checks...", url=None):
    when = (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.874193654")
    link = url if url is not None else f"https://beta.jobs.nhs.uk/candidate/jobadvert/C9391-26-{n:05d}?source=feed"
    return (f"<vacancyDetails><id>{n}</id><reference>C9391-26-{n:05d}</reference><title>{title}</title>"
            f"<description>{description}</description><employer>Royal Free London NHS Foundation Trust</employer>"
            f"<type>Permanent</type><salary>{salary}</salary><closeDate>2099-12-21</closeDate>"
            f"<postDate>{when}</postDate><url>{link}</url>"
            f"<locations><location>{place}</location></locations></vacancyDetails>")


def _nhs_page(*vacancies, total=None):
    body = "".join(vacancies)
    return (f"<?xml version='1.0' encoding='UTF-8'?><nhsJobs>{body}<totalPages>1</totalPages>"
            f"<totalResults>{total or len(vacancies)}</totalResults></nhsJobs>").encode("utf-8")


def test_nhs_reads_recent_jobs_near_the_town(monkeypatch):
    _country(monkeypatch, "UK")
    calls = _answer(monkeypatch, _nhs_page(
        _vacancy(1), _vacancy(2, title="Data Analyst &amp; Coder", days=20), _vacancy(3, title="Kitchen Assistant"),
        _vacancy(4, title="Data Analyst, Renal", salary="£22.27", place="Tooting, SW17 0QT"),
        _vacancy(5, title="Data Analyst (Bank)", salary="Negotiable", place="Llay, LL12 0TR</location><location>WREXHAM, LL12 0HE")))
    jobs, _ = _search("nhs_jobs", "London, UK")
    url, params = calls[0]
    assert url == "https://www.jobs.nhs.uk/api/v1/search_xml"
    assert params == {"keyword": "Data Analyst", "limit": 100, "page": 1, "location": "London"}
    assert [j["title"] for j in jobs] == ["Data Analyst", "Data Analyst, Renal", "Data Analyst (Bank)"]
    job = jobs[0]
    assert job["url"] == "https://beta.jobs.nhs.uk/candidate/jobadvert/C9391-26-00001"    # same at every search
    assert job["company"] == "Royal Free London NHS Foundation Trust" and job["source"] == "nhs_jobs"
    assert job["salary_range"] == "34,186 - 37,389 GBP" and job["location"] == "London, NW3 2QG"
    assert job["description"].startswith("Supporting the clinical system")
    assert "only the start" in job["description"] and job["description"].endswith("Contract: Permanent.")
    assert jobs[1]["salary_range"] == "£22.27" and jobs[1]["location"] == "Tooting, SW17 0QT (United Kingdom)"
    assert jobs[2]["salary_range"] == "Negotiable"
    assert jobs[2]["location"] == "Llay, LL12 0TR; WREXHAM, LL12 0HE (United Kingdom)"


@pytest.mark.parametrize("location", ["United Kingdom", "UK", "England"])
def test_nhs_searches_the_whole_country(monkeypatch, location):
    _country(monkeypatch, "United Kingdom")
    calls = _answer(monkeypatch, _nhs_page())
    assert _search("nhs_jobs", location) == ([], [])                 # nothing found is not a failure
    assert "location" not in calls[0][1]


def test_nhs_reads_a_second_page_only_when_needed(monkeypatch):
    _country(monkeypatch, "UK", per_search=3)
    full = _nhs_page(*[_vacancy(n, title="Kitchen Assistant") for n in range(99)], _vacancy(100))
    calls = _answer(monkeypatch, full, _nhs_page(_vacancy(101), _vacancy(102)))
    jobs, _ = _search("nhs_jobs", "London")
    assert [c[1]["page"] for c in calls] == [1, 2] and len(jobs) == 3
    calls = _answer(monkeypatch, _nhs_page(*[_vacancy(n) for n in range(100)]))     # full, but enough good titles
    _search("nhs_jobs", "London")
    assert len(calls) == 1


@pytest.mark.parametrize("page", [500, 403, b"", b"<html><body>Service Domain Information</body></html>",
                                  b"<nhsJobs><vacancyDetails>", b"\x00not xml"])
def test_an_nhs_answer_that_cannot_be_read_is_reported(monkeypatch, page):
    _country(monkeypatch, "UK")
    _answer(monkeypatch, page)
    with pytest.raises(BoardError) as e:
        _search("nhs_jobs", "London")
    assert str(e.value).startswith("nhs_jobs: ") and not isinstance(e.value, PartialBoard)


def test_nhs_jobs_with_missing_fields(monkeypatch):
    _country(monkeypatch, "UK")
    bare = f"<vacancyDetails><title>Data Analyst</title><postDate>{NOW.isoformat()}</postDate>" \
           "<url>https://beta.jobs.nhs.uk/candidate/jobadvert/X1</url></vacancyDetails>"
    _answer(monkeypatch, _nhs_page(bare, _vacancy(2, url="")))
    jobs, rejected = _search("nhs_jobs", "London")
    (job,) = jobs + rejected                                          # a job without a link is skipped
    assert job["url"] == "https://beta.jobs.nhs.uk/candidate/jobadvert/X1"
    assert (job["company"], job["salary_range"], job["location"], job["description"]) == ("", "", "United Kingdom", "")


def test_an_empty_nhs_description_stays_empty(monkeypatch):
    """So the profile's rule for jobs without a description (no_description) still applies."""
    _country(monkeypatch, "UK")
    _answer(monkeypatch, _nhs_page(_vacancy(1, title="Office Manager", description="")))
    jobs, rejected = _search("nhs_jobs", "London", queries=["Office Manager"])
    assert jobs == [] and "no description" in rejected[0]["reason"]


def test_nhs_jobs_read_before_a_failure_are_kept(monkeypatch):
    _country(monkeypatch, "UK")
    _answer(monkeypatch, _nhs_page(_vacancy(1)), 500)
    with pytest.raises(PartialBoard, match="nhs_jobs: HTTP 500") as e:
        _search("nhs_jobs", "London", queries=["Data Analyst", "Business Analyst"])
    assert [j["title"] for j in e.value.relevant] == ["Data Analyst"]


# ---------------------------------------------------------------------------
# NYC Jobs
# ---------------------------------------------------------------------------

def _posting(job_id, title="Data Analyst", days=1, **extra):
    return {"job_id": str(job_id), "agency": "DEPARTMENT OF BUILDINGS", "posting_type": "External",
            "business_title": title, "civil_service_title": "COMMUNITY ASSOCIATE", "title_classification": "Competitive-1",
            "salary_range_from": "51162", "salary_range_to": "58836", "salary_frequency": "Annual",
            "work_location": "11 Park Place, New York, Ny", "job_description": "Analyze inspection data.",
            "minimum_qual_requirements": "A baccalaureate degree.", "preferred_skills": "Excel and SQL.",
            "residency_requirement": "New York City residency is generally required within 90 days of appointment.",
            "posting_date": (NOW - timedelta(days=days)).strftime("%Y-%m-%dT00:00:00.000"), **extra}


def test_nyc_reads_recent_city_jobs_once_for_all_search_words(monkeypatch):
    _country(monkeypatch, "USA")
    rows = [_posting(1), _posting(1), _posting(2, title="Business Analyst", salary_frequency="Hourly",
                                                    salary_range_from="25", salary_range_to="31",
                                                    work_location="42 Broadway, N.Y."),
            _posting(3, title="Bridge Painter", title_classification="Non-Competitive-5")]
    calls = _answer(monkeypatch, rows)
    jobs, _ = _search("nyc_jobs", "New York, NY", queries=["Data Analyst", "Business Analyst"])
    assert len(calls) == 1                                            # not once per search word
    url, params = calls[0]
    assert url == "https://data.cityofnewyork.us/resource/kpav-sd4t.json"
    since = (NOW - timedelta(hours=72)).date().isoformat()
    assert params["$where"] == f"posting_type = 'External' AND posting_date >= '{since}'"
    assert [j["url"] for j in jobs] == ["https://cityjobs.nyc.gov/job/1", "https://cityjobs.nyc.gov/job/2"]
    job = jobs[0]
    assert job["company"] == "NYC Department Of Buildings" and job["salary_range"] == "$51,162 - $58,836"
    assert job["location"] == "11 Park Place, New York, Ny" and not job["is_remote"]
    assert jobs[1]["location"] == "42 Broadway, N.Y., New York, NY"
    assert job["description"].startswith("Residency: New York City residency is generally required")
    assert "Competitive-1" in job["description"] and "civil service exam" in job["description"]
    assert job["description"].endswith("Minimum qualifications: A baccalaureate degree. Preferred skills: Excel and SQL.")
    assert jobs[1]["salary_range"] == "$25 - $31 (hourly)"


@pytest.mark.parametrize("location, ok", [("New York, NY", True), ("Brooklyn, NY", True), ("NYC", True),
                                          ("United States", True), ("USA", True),
                                          ("Chicago, IL", False), ("Buffalo, NY", False)])
def test_nyc_is_only_for_a_search_in_new_york_city(monkeypatch, location, ok):
    _country(monkeypatch, "USA")
    _answer(monkeypatch, [])
    if ok:
        assert _search("nyc_jobs", location) == ([], [])
    else:
        with pytest.raises(BoardError, match="only jobs with the City of New York"):
            _search("nyc_jobs", location)


def test_nyc_reads_the_next_page_when_one_is_full(monkeypatch):
    _country(monkeypatch, "USA")
    calls = _answer(monkeypatch, [_posting(n, title="Clerk") for n in range(1000)], [_posting(5000)])
    jobs, _ = _search("nyc_jobs", "New York, NY")
    assert [c[1]["$offset"] for c in calls] == [0, 1000] and len(jobs) == 1


@pytest.mark.parametrize("page", [500, 400, {"error": True, "message": "query.soql.no-such-column"},
                                  [1, 2], b"<html>down</html>"])
def test_an_nyc_answer_that_cannot_be_read_is_reported(monkeypatch, page):
    _country(monkeypatch, "USA")
    _answer(monkeypatch, page)
    with pytest.raises(BoardError) as e:
        _search("nyc_jobs", "New York, NY")
    assert str(e.value).startswith("nyc_jobs: ") and not isinstance(e.value, PartialBoard)


def test_nyc_postings_with_missing_fields(monkeypatch):
    _country(monkeypatch, "USA")
    _answer(monkeypatch, [{"job_id": "7", "business_title": "Data Analyst"}, {"business_title": "Data Analyst"}])
    jobs, rejected = _search("nyc_jobs", "New York, NY")
    (job,) = jobs + rejected                                          # no job number, no link: skipped
    assert job["url"] == "https://cityjobs.nyc.gov/job/7" and job["location"] == "New York, NY"
    assert (job["company"], job["salary_range"], job["description"]) == ("NYC", "", "")
