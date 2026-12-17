"""Finding a company's career page system, and adding it to companies.yaml.

No test reads the internet: every answer is a saved sample.
"""

import dataclasses
import importlib.util
import shlex
import shutil
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
import yaml

from agent import company_finder as cf
from agent.company_finder import Board
from agent.nodes import scrapers
from agent.nodes.scrapers import oracle, workday
from config.profile import validate_profile

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "profile.example"


@pytest.fixture(autouse=True)
def _no_internet(monkeypatch):
    def refuse(*args, **_kwargs):
        raise RuntimeError(f"a test tried to read {args}")

    monkeypatch.setattr(httpx, "request", refuse)
    monkeypatch.setattr(httpx.AsyncClient, "request", refuse)
    monkeypatch.setattr(cf, "http_get", refuse)
    monkeypatch.setattr(cf, "PAUSE", 0)


def _answers(monkeypatch, pages: dict):
    """cf.http_get answers from ``pages`` (start of the url -> answer); returns the urls asked."""
    asked = []

    def get(url, **kwargs):
        asked.append(url)
        for start, page in pages.items():
            if url.startswith(start):
                return page
        return _resp(404, text="Not Found")

    monkeypatch.setattr(cf, "http_get", get)
    return asked


def _resp(status=200, *, json=None, text="", content=None, url="https://x.test/", headers=None):
    r = MagicMock(status_code=status, text=text, url=url)
    r.headers = headers or {}
    r.content = content if content is not None else text.encode()
    if json is None:
        r.json.side_effect = ValueError("not json")
    else:
        r.json.return_value = json
    return r


@pytest.fixture
def profile_copy(tmp_path, use_profile):
    folder = tmp_path / "profile"
    shutil.copytree(EXAMPLE, folder)
    use_profile(folder)
    return folder


# -- recognising an address -----------------------------------------------------

@pytest.mark.parametrize("address, system, value", [
    ("https://job-boards.greenhouse.io/stripe/jobs/123?gh_src=abc", "greenhouse", "stripe"),
    ("boards.greenhouse.io/acme", "greenhouse", "acme"),
    ("https://job-boards.eu.greenhouse.io/acme/jobs/1", "greenhouse", "acme"),
    ("https://boards.greenhouse.io/embed/job_board?for=acme&b=https%3A%2F%2Facme.com", "greenhouse", "acme"),
    ("https://boards.greenhouse.io/embed/job_app?token=123&for=acme", "greenhouse", "acme"),
    ("//boards.greenhouse.io/embed/job_board/js?for=acme", "greenhouse", "acme"),
    ("https://boards-api.greenhouse.io/v1/boards/acme/jobs", "greenhouse", "acme"),
    ("https://jobs.ashbyhq.com/notion/1234-abcd?utm_source=linkedin", "ashby", "notion"),
    ("https://jobs.ashbyhq.com/The%20Company/1", "ashby", "The Company"),
    ("jobs.lever.co/spotify/abc-123/apply?lever-source=LinkedIn", "lever", "spotify"),
    ("https://jobs.eu.lever.co/acme", "lever", "acme"),
    ("https://jobs.smartrecruiters.com/Visa/7440-data-analyst", "smartrecruiters", "Visa"),
    ("https://jobs.smartrecruiters.com/oneclick-ui/company/Visa/publication/1", "smartrecruiters", "Visa"),
    ("https://ats.rippling.com/acme/jobs/uuid", "rippling", "acme"),
    ("https://ats.rippling.com/en-GB/acme/jobs", "rippling", "acme"),
    ("https://acme.recruitee.com/o/data-analyst", "recruitee", "acme"),
    ("https://apply.workable.com/huggingface/j/ABC123/", "workable", "huggingface"),
    ("https://acme.teamtailor.com/jobs/1-data-analyst", "teamtailor", "acme"),
    ("https://acme.na.teamtailor.com/jobs", "teamtailor", "acme.na.teamtailor.com"),
    ("HTTPS://CapitalOne.WD12.MyWorkdayJobs.com/en-US/Capital_One/job/McLean-VA/Analyst_R1?src=x",
     "workday", {"company": "capitalone", "wd": "wd12", "site": "Capital_One"}),
    ("salesforce.wd12.myworkdayjobs.com/External_Career_Site",
     "workday", {"company": "salesforce", "wd": "wd12", "site": "External_Career_Site"}),
    ("https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/Ext/jobs", "workday", {"company": "acme", "wd": "wd1", "site": "Ext"}),
    ("https://wd3.myworkdaysite.com/en-US/recruiting/acme/Careers/job/x",
     "workday", {"company": "acme", "wd": "wd3", "site": "Careers"}),
    ("https://acme-gmbh.jobs.personio.de/job/123?display=en", "personio", {"slug": "acme-gmbh", "domain": "personio.de"}),
    ("acme.jobs.personio.com", "personio", {"slug": "acme", "domain": "personio.com"}),
])
def test_addresses_are_recognised(address, system, value):
    assert cf.recognise(address) == Board(system, value)


@pytest.mark.parametrize("address", [
    "https://www.example.com/careers?gh_jid=123",      # a job shown inside the company's site
    "https://apply.workable.com/j/ABC123",             # no company name in it
    "https://www.recruitee.com",
    "https://boards.greenhouse.io/v1/boards/",         # a page's script template, no name
    "https://jobs.lever.co/",
    "https://www.linkedin.com/jobs/view/123",
])
def test_addresses_that_name_no_board(address):
    assert cf.recognise(address) is None


def test_oracle_names_have_two_parts():
    board = cf.recognise("https://eimy.fa.us6.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/123?utm=x")
    assert board == Board("oracle", "eimy.fa.us6.oraclecloud.com/CX_1")
    assert board.address == "https://eimy.fa.us6.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1"
    assert cf.recognise("ibwsjb.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en-US/sites/CX_13/jobs") == Board(
        "oracle", "ibwsjb.fa.ocs.oraclecloud.com/CX_13")                      # the site keeps its case
    assert cf.recognise("https://eimy.fa.us6.oraclecloud.com/hcmUI/other") is None
    assert board.same_as(Board("oracle", "EIMY.fa.us6/cx_1"))                 # the short form the reader accepts
    assert not board.same_as(Board("oracle", "eimy.fa.us6.oraclecloud.com/CX_2"))
    assert cf.entry_text(board) == "eimy.fa.us6.oraclecloud.com/CX_1"


def test_pinpoint_names_and_own_addresses():
    assert cf.recognise("https://herrs.pinpointhq.com/postings/abc-1?source=x") == Board("pinpoint", "herrs")
    assert cf.recognise("https://app.pinpointhq.com/login") is None
    assert Board("pinpoint", "herrs").address == "https://herrs.pinpointhq.com"
    assert Board("pinpoint", "jobs.acme.test").address == "https://jobs.acme.test"
    assert Board("pinpoint", "herrs").same_as(Board("pinpoint", "HERRS.pinpointhq.com"))


def test_names_and_addresses_are_told_apart():
    assert [cf.looks_like_address(x) for x in ("Stripe", "Capital One", "stripe.com", "https://x.test/a",
                                               "www.acme.com/careers")] == [False, False, True, True, True]


def test_spellings_of_a_name():
    assert cf.spellings("Stripe") == ["stripe"]
    assert cf.spellings("Capital One, Inc.") == ["capitalone", "capital-one"]
    assert cf.spellings("AT&T") == ["att", "atandt", "at-and-t"]
    assert cf.spellings("!!!") == []
    assert cf.name_guesses("careers.acme-foods.co.uk") == ["acme-foods", "acmefoods"]
    assert cf.name_guesses("www.stripe.com") == ["stripe"]


def test_same_board_ignores_case_and_teamtailor_spelling():
    assert Board("greenhouse", "Stripe").same_as(Board("greenhouse", "stripe"))
    assert not Board("greenhouse", "stripe").same_as(Board("lever", "stripe"))
    assert Board("teamtailor", "acme").same_as(Board("teamtailor", "ACME.teamtailor.com"))
    a = Board("workday", {"company": "Acme", "wd": "wd1", "site": "Ext"})
    assert a.same_as(Board("workday", {"company": "acme", "wd": "wd5", "site": "ext"}))
    assert not a.same_as(Board("workday", {"company": "acme", "wd": "wd1", "site": "Other"}))
    assert a.address == "https://Acme.wd1.myworkdayjobs.com/Ext"


# -- the company's own page -------------------------------------------------------

PAGE = """<html><a href="https://acme.wd5.myworkdayjobs.com/en-US/AcmeCareers/job/x">Jobs</a>
<script src="//boards.greenhouse.io/embed/job_board/js?for=acme&amp;b=1"></script>
<script>var u = "https:\\/\\/jobs.lever.co\\/acme"; var t = "https://boards.greenhouse.io/v1/boards/";</script>
<a href="https://www.linkedin.com/company/acme">LinkedIn</a></html>"""


def test_every_board_a_page_links_to_is_found_once():
    found = cf.boards_in_html(PAGE + PAGE)
    assert found == [Board("workday", {"company": "acme", "wd": "wd5", "site": "AcmeCareers"}),
                     Board("greenhouse", "acme"), Board("lever", "acme")]


def test_own_page_is_read_when_robots_allows(monkeypatch):
    asked = _answers(monkeypatch, {
        "https://www.acme.test/robots.txt": _resp(200, text="User-agent: *\nDisallow: /private/"),
        "https://www.acme.test/careers": _resp(200, text=PAGE, url="https://www.acme.test/careers"),
    })
    result = cf.find_on_page("www.acme.test/careers?utm_source=x")
    assert len(result.boards) == 3 and not result.problem
    assert asked == ["https://www.acme.test/robots.txt", "https://www.acme.test/careers?utm_source=x"]


def test_own_page_is_not_read_when_robots_says_no(monkeypatch):
    asked = _answers(monkeypatch, {"https://www.acme.test/robots.txt": _resp(200, text="User-agent: *\nDisallow: /")})
    result = cf.find_on_page("https://www.acme.test/careers")
    assert result.boards == [] and "robots.txt" in result.problem
    assert asked == ["https://www.acme.test/robots.txt"]


def test_a_page_that_sends_you_to_a_known_system(monkeypatch):
    _answers(monkeypatch, {
        "https://acme.test/robots.txt": _resp(404),
        "https://acme.test/jobs": _resp(301, headers={"location": "https://jobs.lever.co/acme"}),
    })
    assert cf.find_on_page("acme.test/jobs").boards == [Board("lever", "acme")]


def test_own_page_problems_are_explained(monkeypatch):
    _answers(monkeypatch, {"https://a.test/robots.txt": _resp(404), "https://a.test/": _resp(503, url="https://a.test/")})
    assert "HTTP 503" in cf.find_on_page("a.test").problem
    _answers(monkeypatch, {"https://a.test/robots.txt": _resp(404),
                           "https://a.test/": _resp(200, text="<p>We use our own system</p>", url="https://a.test/")})
    assert "No link" in cf.find_on_page("a.test").problem


def test_a_teamtailor_site_on_the_company_own_address(monkeypatch):
    feed = b"<rss><channel><item><title>Chef</title></item></channel></rss>"
    _answers(monkeypatch, {"https://jobs.acme.test/robots.txt": _resp(404),
                           "https://jobs.acme.test/jobs.rss": _resp(200, content=feed),
                           "https://jobs.acme.test/": _resp(
        200, text='<link href="https://assets.teamtailor-cdn.com/x.css">', url="https://jobs.acme.test/")})
    assert cf.find_on_page("https://jobs.acme.test/").boards == [Board("teamtailor", "jobs.acme.test")]


def test_a_greenhouse_job_inside_the_company_site_is_matched_by_its_number(monkeypatch):
    asked = _answers(monkeypatch, {"https://boards-api.greenhouse.io/v1/boards/acmefoods/jobs/42": _resp(200, json={})})
    result = cf.find_on_page("https://careers.acme-foods.com/open-roles?gh_jid=42")
    assert result.boards == [Board("greenhouse", "acmefoods")]
    assert asked[0].endswith("/acme-foods/jobs/42")          # the other spelling was tried first


def test_an_ashby_job_inside_the_company_site(monkeypatch):
    _answers(monkeypatch, {"https://api.ashbyhq.com/posting-api/job-board/acme": _resp(200, json={"jobs": [{"id": "u-1"}]})})
    assert cf.find_on_page("https://www.acme.com/careers?ashby_jid=u-1").boards == [Board("ashby", "acme")]


# -- a light look at a board by name ----------------------------------------------

def test_probes_tell_missing_from_broken(monkeypatch):
    _answers(monkeypatch, {"https://boards-api.greenhouse.io/v1/boards/acme/": _resp(200, json={"jobs": [
        {"title": "Nurse", "location": {"name": "Austin, TX"}}]})})
    assert cf._probe_greenhouse("acme").jobs == (("Nurse", "Austin, TX"),)
    assert cf._probe_greenhouse("other") is None                              # 404: no such board
    _answers(monkeypatch, {"https://": _resp(500)})
    with pytest.raises(cf.ProbeError, match="HTTP 500"):
        cf._probe_lever("acme")
    _answers(monkeypatch, {"https://": _resp(200, text="<html>")})
    with pytest.raises(cf.ProbeError, match="not understood"):
        cf._probe_ashby("acme")
    assert cf._probe_teamtailor("acme") is None                               # a web page, not a feed
    _answers(monkeypatch, {"https://": _resp(200, json={"unexpected": True})})
    with pytest.raises(cf.ProbeError):
        cf._probe_rippling("acme")


def test_probe_feeds_are_read(monkeypatch):
    rss = b"<rss><channel><item><title>Chef</title></item><item><title>Barista</title></item></channel></rss>"
    xml = b"<workzag-jobs><position><name>Engineer</name><office>Berlin</office></position></workzag-jobs>"
    _answers(monkeypatch, {"https://acme.teamtailor.com/": _resp(200, content=rss),
                           "https://acme.jobs.personio.com/": _resp(200, content=xml)})
    assert [t for t, _ in cf._probe_teamtailor("acme").jobs] == ["Chef", "Barista"]
    assert cf._probe_personio({"slug": "acme", "domain": "personio.com"}).jobs == (("Engineer", "Berlin"),)


def test_pinpoint_probe(monkeypatch):
    _answers(monkeypatch, {"https://herrs.pinpointhq.com/postings.json": _resp(200, json={"data": [
        {"title": "Route Sales ", "location": {"city": "Nottingham", "province": "PA"}}]}),
        "https://empty.pinpointhq.com/postings.json": _resp(200, json={"data": []}),
        "https://odd.pinpointhq.com/postings.json": _resp(200, json={"jobs": []})})
    assert cf._probe_pinpoint("herrs").jobs == (("Route Sales", "Nottingham, PA"),)
    assert cf._probe_pinpoint("empty").jobs == ()                             # a real board with no jobs now
    assert cf._probe_pinpoint("wrong") is None                                # HTTP 404
    with pytest.raises(cf.ProbeError):
        cf._probe_pinpoint("odd")


def _oracle_site(monkeypatch, answer: httpx.Response):
    """The Oracle reader's own site check answers ``answer``; returns the addresses asked."""
    asked = []

    async def get(_client, url, **_kwargs):
        asked.append(url)
        return answer

    monkeypatch.setattr(oracle, "async_get", get)
    return asked


UW_SITE = httpx.Response(200, text="<title>UW Health Careers</title>")


def test_oracle_probe_reads_one_page_and_the_total(monkeypatch):
    site = _oracle_site(monkeypatch, UW_SITE)
    asked = _answers(monkeypatch, {"https://eimy.fa.us6.oraclecloud.com/hcmRestApi/": _resp(200, json={"items": [
        {"TotalJobsCount": 945, "requisitionList": [{"Title": "Nurse", "PrimaryLocation": "Madison, WI"}]}]})})
    probe = cf._probe_oracle("eimy.fa.us6/CX_1")
    assert probe.count == 945 and probe.jobs == (("Nurse", "Madison, WI"),)
    assert len(asked) == 1
    assert site == ["https://eimy.fa.us6.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/jobs"]
    _answers(monkeypatch, {"https://": _resp(200, json={"items": []})})
    with pytest.raises(cf.ProbeError):
        cf._probe_oracle("eimy.fa.us6.oraclecloud.com/CX_1")


def test_the_checker_asks_once_where_it_can(monkeypatch):
    _answers(monkeypatch, {"https://herrs.pinpointhq.com/": _resp(200, json={"data": [{"title": "Merchandiser"}]}),
                           "https://gone.pinpointhq.com/": _resp(404)})
    assert cf.check_board(Board("pinpoint", "herrs")).jobs == 1
    assert "no career page" in cf.check_board(Board("pinpoint", "gone")).error
    monkeypatch.setattr(cf, "read_board", lambda board: cf.Reading(jobs=7))
    assert cf.check_board(Board("smartrecruiters", "acme")).jobs == 7      # no light look there


def test_a_pinpoint_site_on_the_company_own_address(monkeypatch):
    _answers(monkeypatch, {
        "https://careers.acme.test/robots.txt": _resp(404),
        "https://careers.acme.test/postings.json": _resp(200, json={"data": [{"title": "Driver"}]}),
        "https://careers.acme.test/": _resp(200, url="https://careers.acme.test/",
                                            text='<meta name="twitter:site" content="@pinpointhq">'),
    })
    assert cf.find_on_page("https://careers.acme.test/").boards == [Board("pinpoint", "careers.acme.test")]


def test_a_mark_without_a_board_behind_it_is_not_taken(monkeypatch):
    _answers(monkeypatch, {"https://a.test/robots.txt": _resp(404), "https://a.test/": _resp(
        200, url="https://a.test/", text='<a href="https://app.pinpointhq.com/x">We compared Pinpoint</a>')})
    assert "No link" in cf.find_on_page("https://a.test/").problem


def _fake_systems(monkeypatch, boards: dict):
    """Each name-searchable system answers from ``boards``: {(system, name): [(title, place)] or Exception}."""
    for key, system in list(cf.SYSTEMS.items()):
        if not system.by_name:
            continue

        def probe(value, key=key):
            name = value["slug"] if isinstance(value, dict) else value
            found = boards.get((key, name))
            if isinstance(found, Exception):
                raise found
            return None if found is None else cf.Probe(tuple(found))

        monkeypatch.setitem(cf.SYSTEMS, key, dataclasses.replace(system, probe=probe))


def test_a_name_found_once(monkeypatch):
    _fake_systems(monkeypatch, {("greenhouse", "capitalone"): [("Analyst ", "McLean,  VA")] * 3})
    result = cf.search_name("Capital One")
    assert [f.board for f in result.found] == [Board("greenhouse", "capitalone")]
    assert result.found[0].jobs == 3 and result.found[0].titles == ["Analyst"] * 3
    assert result.found[0].places == ["McLean, VA"]


def test_places_shared_by_one_job_are_shown_once(monkeypatch):
    _fake_systems(monkeypatch, {("greenhouse", "duolingo"): [
        ("A", "New York, NY"), ("B", "New York, NY; Pittsburgh, PA"), ("C", "Pittsburgh, PA")]})
    assert cf.search_name("Duolingo").found[0].places == ["New York, NY", "Pittsburgh, PA"]


def test_a_name_found_on_two_systems_is_not_guessed(monkeypatch):
    _fake_systems(monkeypatch, {("lever", "acme"): [("A", "")], ("greenhouse", "acme"): [("B", "")] * 5,
                                ("ashby", "acme"): [], ("workable", "acme"): cf.ProbeError("HTTP 429"),
                                ("personio", "acme"): [("C", "Berlin")]})
    result = cf.search_name("Acme")
    assert [(f.board.system, f.jobs) for f in result.found] == [("greenhouse", 5), ("lever", 1), ("personio", 1)]
    assert result.found[2].board.value == {"slug": "acme", "domain": "personio.de"}
    assert result.empty == [Board("ashby", "acme")] and result.could_not_ask == ["Workable (HTTP 429)"]


# -- reading a board (free filters only) ----------------------------------------------

def _job(n, location="Austin, TX"):
    return {"title": f"Data Analyst {n}", "company": "acme", "url": f"https://x.test/{n}", "location": location,
            "description": "SQL"}


def test_reading_counts_jobs_and_never_asks_the_model(monkeypatch):
    def model(*_a, **_k):
        raise AssertionError("the model was asked")

    monkeypatch.setattr("agent.tools.job_classifier.classify_batch", model)
    monkeypatch.setattr(scrapers, "scrape_greenhouse", lambda name, seen, skip: scrapers.classify_and_filter(
        [_job(1), _job(2), _job(3, "Paris, France")], seen, skip, name))
    reading = cf.read_board(Board("greenhouse", "acme"))
    assert (reading.jobs, reading.passed, reading.error) == (3, 2, "")     # the example profile wants the US
    assert reading.titles == ["Data Analyst 1", "Data Analyst 2"]


def test_reading_failures(monkeypatch):
    def broken(*_a):
        raise scrapers.BoardError("Greenhouse acme: HTTP 404")

    def partly(*_a):
        raise scrapers.PartialBoard("page 2 failed", relevant=[_job(1)], rejected=[])

    monkeypatch.setattr(scrapers, "scrape_greenhouse", broken)
    assert cf.read_board(Board("greenhouse", "acme")).error == "Greenhouse acme: HTTP 404"
    monkeypatch.setattr(scrapers, "scrape_greenhouse", partly)
    reading = cf.read_board(Board("greenhouse", "acme"))
    assert reading.partial and reading.jobs == 1
    monkeypatch.setattr(scrapers, "scrape_greenhouse", lambda *_a: 1 / 0)
    assert "ZeroDivisionError" in cf.read_board(Board("greenhouse", "acme")).error


# -- changing companies.yaml as text ----------------------------------------------------

@pytest.mark.parametrize("before, after", [
    ("greenhouse:\n  - a\n  - b\n\n# Next one\nashby: []\n", "greenhouse:\n  - a\n  - b\n  - new\n\n# Next one\nashby: []\n"),
    ("greenhouse:\n- a\n# note\n- b\nashby: []\n", "greenhouse:\n- a\n# note\n- b\n- new\nashby: []\n"),
    ("greenhouse: []\n", "greenhouse: [new]\n"),
    ("greenhouse: [ ]  # none yet\n", "greenhouse: [new]  # none yet\n"),
    ("greenhouse: [a, b]  # mine\n", "greenhouse: [a, b, new]  # mine\n"),
    ("greenhouse: [a, b,]\n", "greenhouse: [a, b, new]\n"),
    ("greenhouse: [\n  a,\n  b\n]\n", "greenhouse: [\n  a,\n  b, new\n]\n"),
    ("greenhouse: a\n", "greenhouse: [a, new]\n"),
    ("greenhouse: ~\n", "greenhouse: [new]\n"),
    ("greenhouse:\nashby: []\n", "greenhouse:\n  - new\nashby: []\n"),
    ("greenhouse:   # later\n\nashby: []\n", "greenhouse:   # later\n  - new\n\nashby: []\n"),
    ("ashby: []\n", "ashby: []\n\ngreenhouse:\n  - new\n"),
    ("ashby: []", "ashby: []\n\ngreenhouse:\n  - new\n"),
    ("", "greenhouse:\n  - new\n"),
    ("# greenhouse: [x]\ngreenhouse: [a]\n", "# greenhouse: [x]\ngreenhouse: [a, new]\n"),
])
def test_entries_are_added_in_the_list_own_style(before, after):
    assert cf.add_entry_to_text(before, "greenhouse", "new") == after
    assert "new" in yaml.safe_load(after)["greenhouse"]


def test_workday_entries_over_several_lines():
    before = "workday:\n  - company: a\n    wd: wd1\n    site: S\n\nskip_companies: []\n"
    item = cf.entry_text(Board("workday", {"company": "b", "wd": "wd5", "site": "Ext"}))
    after = cf.add_entry_to_text(before, "workday", item)
    assert after == "workday:\n  - company: a\n    wd: wd1\n    site: S\n  - {company: b, wd: wd5, site: Ext}\n\nskip_companies: []\n"
    assert yaml.safe_load(after)["workday"][1] == {"company": "b", "wd": "wd5", "site": "Ext"}


def test_names_yaml_would_misread_are_quoted():
    assert [cf.yaml_scalar(x) for x in ("stripe", "on", "null", "123", "a b", "it's")] == [
        "stripe", "'on'", "'null'", "'123'", "'a b'", "'it''s'"]


def test_a_value_that_is_not_a_list_is_left_alone():
    with pytest.raises(cf.CompaniesFileError):
        cf.add_entry_to_text("workday: {company: a}\n", "workday", "x")
    with pytest.raises(cf.CompaniesFileError):
        cf.add_entry_to_text("greenhouse: [a, b\n", "greenhouse", "x")


COMPANIES = """# My companies.
greenhouse:
  - airbnb   # travel
  - stripe

# Workday needs three parts.
workday:
  - {company: capitalone, wd: wd12, site: Capital_One}

personio: []
teamtailor: []
skip_companies: []
"""


def test_adding_keeps_every_other_line_and_never_duplicates(profile_copy):
    path = profile_copy / "companies.yaml"
    path.write_text(COMPANIES, encoding="utf-8")
    added, already = cf.add_boards(profile_copy, [
        Board("greenhouse", "Duolingo"), Board("greenhouse", "STRIPE"), Board("greenhouse", "duolingo"),
        Board("workday", {"company": "acme", "wd": "wd5", "site": "Ext"}),
        Board("personio", {"slug": "acme", "domain": "personio.de"}), Board("teamtailor", "acme"),
        Board("oracle", "eimy.fa.us6.oraclecloud.com/CX_1"), Board("pinpoint", "herrs")])
    assert [b.system for b in added] == ["greenhouse", "workday", "personio", "teamtailor", "oracle", "pinpoint"]
    assert [b.value for b in already] == ["STRIPE", "duolingo"]
    assert path.read_text(encoding="utf-8") == COMPANIES.replace(
        "  - stripe\n", "  - stripe\n  - Duolingo\n").replace(
        "Capital_One}\n", "Capital_One}\n  - {company: acme, wd: wd5, site: Ext}\n").replace(
        "personio: []", "personio: [{slug: acme, domain: personio.de}]").replace(
        "teamtailor: []", "teamtailor: [acme]") + (
        "\noracle:\n  - eimy.fa.us6.oraclecloud.com/CX_1\n"      # lists not there yet are added at the end
        "\npinpoint:\n  - herrs\n")
    profile, problems = validate_profile(profile_copy)
    assert profile is not None, problems
    assert "duolingo" in [x.lower() for x in profile.board_list("greenhouse")]
    assert profile.board_list("personio") == [{"slug": "acme", "domain": "personio.de"}]
    assert cf.add_boards(profile_copy, [Board("teamtailor", "Acme.teamtailor.com")]) == ([], [Board("teamtailor", "Acme.teamtailor.com")])
    assert not list(profile_copy.glob(".companies-*"))                         # no temporary file left


def test_windows_line_ends_and_a_bom_are_kept(profile_copy):
    path = profile_copy / "companies.yaml"
    path.write_bytes(b"\xef\xbb\xbfgreenhouse:\r\n  - airbnb\r\n")
    cf.add_boards(profile_copy, [Board("greenhouse", "stripe")])
    assert path.read_bytes() == b"\xef\xbb\xbfgreenhouse:\r\n  - airbnb\r\n  - stripe\r\n"


def test_a_missing_file_is_created(profile_copy):
    (profile_copy / "companies.yaml").unlink()
    cf.add_boards(profile_copy, [Board("lever", "acme")])
    assert yaml.safe_load((profile_copy / "companies.yaml").read_text(encoding="utf-8")) == {"lever": ["acme"]}


def test_a_result_that_is_not_valid_puts_the_old_file_back(profile_copy):
    path = profile_copy / "companies.yaml"
    before = path.read_bytes()
    # A system the profile does not know yet: the result would not be valid.
    monkey = dataclasses.replace(cf.SYSTEMS["lever"], key="nosuchsystem")
    cf.SYSTEMS["nosuchsystem"] = monkey
    try:
        with pytest.raises(cf.CompaniesFileError, match="not changed"):
            cf.add_boards(profile_copy, [Board("nosuchsystem", "acme")])
    finally:
        del cf.SYSTEMS["nosuchsystem"]
    assert path.read_bytes() == before


def test_an_unreadable_file_is_not_touched(profile_copy):
    path = profile_copy / "companies.yaml"
    path.write_text("greenhouse: [a\nashby: :\n", encoding="utf-8")
    with pytest.raises(cf.CompaniesFileError, match="cannot be read"):
        cf.add_boards(profile_copy, [Board("greenhouse", "b")])
    assert path.read_text(encoding="utf-8") == "greenhouse: [a\nashby: :\n"


# -- the starter list -----------------------------------------------------------------------

def test_the_starter_list_is_complete_and_valid():
    company_list = cf.load_company_list()
    assert len(company_list.fields) == 11
    for key in company_list.fields:
        members = company_list.in_field(key)
        assert 8 <= len(members) <= 16, key
        assert sum(c.board.system == "workday" for c in members) <= 3, key
    for c in company_list.companies:
        assert c.board.system in cf.SYSTEMS and c.board.system != "smartrecruiters"
        assert c.jobs > 0 and c.checked and c.places and set(c.fields) <= set(company_list.fields), c.name
    boards = [c.board for c in company_list.companies]
    assert all(not a.same_as(b) for i, a in enumerate(boards) for b in boards[i + 1:])
    assert company_list.field_key("Health") == "healthcare"
    assert company_list.field_key("zzz") is None


# -- the command ------------------------------------------------------------------------------

@pytest.fixture
def _script(monkeypatch):
    """Loads scripts/companies.py; calling it again returns the same module."""
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    monkeypatch.chdir(ROOT)                     # the script moves to the project folder
    spec = importlib.util.spec_from_file_location("_script_companies", ROOT / "scripts" / "companies.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return lambda: module


def _reads(monkeypatch, jobs=12, passed=4, error=""):
    reading = cf.Reading(jobs=jobs, passed=passed, titles=["Nurse"], error=error)
    monkeypatch.setattr(cf, "read_board", lambda board, skip=frozenset(): reading)


def test_add_an_address(profile_copy, monkeypatch, capsys, _script):
    _reads(monkeypatch)
    assert _script().main(["add", "https://jobs.lever.co/acme/123?lever-source=x"]) == 0
    out = capsys.readouterr().out
    assert "12 open jobs; 4 pass your free filters" in out and "in the list lever: acme" in out
    assert "acme" in yaml.safe_load((profile_copy / "companies.yaml").read_text(encoding="utf-8"))["lever"]
    assert _script().main(["add", "jobs.lever.co/ACME"]) == 0
    assert "Already in your list" in capsys.readouterr().out


def test_a_board_that_cannot_be_read_is_not_added(profile_copy, monkeypatch, capsys, _script):
    _reads(monkeypatch, error="Lever acme: HTTP 404")
    before = (profile_copy / "companies.yaml").read_bytes()
    assert _script().main(["add", "https://jobs.lever.co/acme"]) == 1
    assert "It was not added" in capsys.readouterr().out
    assert (profile_copy / "companies.yaml").read_bytes() == before


def test_add_a_name_with_several_answers_adds_nothing(profile_copy, monkeypatch, capsys, _script):
    _fake_systems(monkeypatch, {("greenhouse", "acme"): [("A", "Austin")], ("lever", "acme"): [("B", "Berlin")]})
    before = (profile_copy / "companies.yaml").read_bytes()
    assert _script().main(["add", "Acme"]) == 1
    out = capsys.readouterr().out
    assert 'uv run scripts/companies.py add "https://job-boards.greenhouse.io/acme"' in out
    assert 'uv run scripts/companies.py add "https://jobs.lever.co/acme"' in out
    assert (profile_copy / "companies.yaml").read_bytes() == before


def test_add_a_name_found_once(profile_copy, monkeypatch, capsys, _script):
    _fake_systems(monkeypatch, {("ashby", "acme"): [("Analyst", "Austin")] * 12})
    _reads(monkeypatch)
    assert _script().main(["add", "Acme"]) == 0
    assert "acme" in yaml.safe_load((profile_copy / "companies.yaml").read_text(encoding="utf-8"))["ashby"]


@pytest.mark.parametrize("address", [
    "https://www.linkedin.com/jobs/view/123", "uk.linkedin.com/jobs/view/1", "https://www.indeed.co.uk/viewjob?jk=1",
    "https://de.indeed.com/x", "https://www.glassdoor.com/job-listing/x", "https://www.ziprecruiter.com/c/Acme/Job/x",
    "https://www.google.com/search?q=jobs", "https://app.joinhandshake.com/jobs/1", "https://www.monster.com/job/x",
    "https://www.simplyhired.com/job/x", "https://www.dice.com/job-detail/x", "https://wellfound.com/jobs/1",
    "https://builtin.com/job/x", "https://www.builtinnyc.com/job/x", "https://jobs.workable.com/view/1",
    "https://x.com/acme", "https://www.facebook.com/acme/jobs",
])
def test_job_sites_are_never_looked_up(address, profile_copy, monkeypatch, capsys, _script):
    def no(*_a, **_k):
        raise AssertionError("a request was made")

    monkeypatch.setattr(cf, "find_on_page", no)
    monkeypatch.setattr(cf, "search_name", no)
    before = (profile_copy / "companies.yaml").read_bytes()
    assert cf.job_site(address)
    assert _script().main(["add", address]) == 1
    out = capsys.readouterr().out
    assert "is a job site" in out and "apply on company website" in out
    assert (profile_copy / "companies.yaml").read_bytes() == before


@pytest.mark.parametrize("address", [
    "https://jobs.lever.co/acme", "https://job-boards.greenhouse.io/acme", "https://www.example.com/careers",
    "https://careers.dicegames.com/", "https://www.boxed.com/careers", "https://acme.wd5.myworkdayjobs.com/Ext",
])
def test_career_pages_are_not_job_sites(address):
    assert cf.job_site(address) is None


def test_a_name_guessed_from_an_address_is_shown_not_added(profile_copy, monkeypatch, capsys, _script):
    # "https://example.com/x" once added Greenhouse "example" by itself.
    monkeypatch.setattr(cf, "find_on_page", lambda a: cf.PageResult(problem="No link was found on example.com."))
    _fake_systems(monkeypatch, {("greenhouse", "example"): [("Sales Lead", "Austin, TX")] * 30})
    before = (profile_copy / "companies.yaml").read_bytes()
    script = _script()
    assert script.main(["add", "https://example.com/x"]) == 1
    out = capsys.readouterr().out
    assert "it was not added" in out and "guessed from the address" in out
    assert 'Greenhouse "example": 30 open jobs in Austin, TX' in out and "Sales Lead" in out
    assert (profile_copy / "companies.yaml").read_bytes() == before
    # The printed command works when copied.
    command = next(line.strip() for line in out.splitlines() if "companies.py add" in line and "example" in line)
    _reads(monkeypatch)
    assert script.main(shlex.split(command)[3:]) == 0
    assert "example" in yaml.safe_load((profile_copy / "companies.yaml").read_text(encoding="utf-8"))["greenhouse"]


@pytest.mark.parametrize("typed, board, titles, doubtful", [
    ("linkedin", ("lever", "linkedin"), ["Kritika Bug Bash Job 2", "Test job 3", "QA Engineer"], True),
    ("Acme", ("greenhouse", "acme-demo"), ["Engineer"] * 20, True),
    ("Atlas", ("ashby", "atlas"), ["Web Engineer"] * 9, True),          # one word, small board
    ("Atlas", ("ashby", "atlas"), ["Web Engineer"] * 40, False),
    ("Capital One", ("greenhouse", "capitalone"), ["Analyst"] * 3, False),
    ("Mercury", ("greenhouse", "mercury"), ["Data Analyst", "Testing Lead", "Designer"] * 5, False),
])
def test_doubtful_single_matches(typed, board, titles, doubtful):
    found = cf.Found(Board(*board), len(titles), titles[:cf.SAMPLE_TITLES], [])
    assert bool(cf.doubt(found, typed)) is doubtful


def test_a_doubtful_name_is_shown_not_added(profile_copy, monkeypatch, capsys, _script):
    _fake_systems(monkeypatch, {("lever", "linkedin"): [("Kritika Bug Bash Job 2", "")] * 12})
    before = (profile_copy / "companies.yaml").read_bytes()
    assert _script().main(["add", "linkedin"]) == 1
    out = capsys.readouterr().out
    assert "test board" in out and 'uv run scripts/companies.py add "https://jobs.lever.co/linkedin"' in out
    assert (profile_copy / "companies.yaml").read_bytes() == before


CAPITAL_ONE = "https://capitalone.wd12.myworkdayjobs.com/Capital_One"


def _workday_answers(monkeypatch, answer: httpx.Response):
    """The Workday reader's client answers ``answer``; returns the requests asked."""
    asked = []

    async def post(_client, url, **kwargs):
        asked.append(("POST", url, kwargs.get("json")))
        return answer

    monkeypatch.setattr(workday, "async_post", post)
    return asked


def test_workday_probe_asks_once_for_the_first_page(monkeypatch):
    asked = _workday_answers(monkeypatch, httpx.Response(200, json={
        "total": 2080, "jobPostings": [{"title": "Analyst ", "locationsText": "McLean, VA"}]}))
    found = cf.look_at(cf.recognise(CAPITAL_ONE))
    assert (found.jobs, found.titles, found.places) == (2080, ["Analyst"], ["McLean, VA"])
    assert asked == [("POST", "https://capitalone.wd12.myworkdayjobs.com/wday/cxs/capitalone/Capital_One/jobs",
                      {"limit": 20, "offset": 0, "appliedFacets": {}})]


@pytest.mark.parametrize("answer, browser_check", [
    (httpx.Response(403, headers={"cf-mitigated": "challenge"}, text="Just a moment..."), True),
    (httpx.Response(429, text="slow down"), False),
])
def test_workday_probe_tells_a_refusal(monkeypatch, answer, browser_check):
    _workday_answers(monkeypatch, answer)
    with pytest.raises(cf.Refused) as e:
        cf.look_at(cf.recognise(CAPITAL_ONE))
    assert e.value.browser_check is browser_check


def test_workday_probe_missing_site(monkeypatch):
    _workday_answers(monkeypatch, httpx.Response(404))
    assert cf.look_at(cf.recognise(CAPITAL_ONE)) is None


def _never_read(monkeypatch):
    def read(*_a, **_k):
        raise AssertionError("the whole board was read")

    monkeypatch.setattr(cf, "read_board", read)


def test_add_a_big_workday_site_quickly(profile_copy, monkeypatch, capsys, _script):
    _never_read(monkeypatch)
    asked = _workday_answers(monkeypatch, httpx.Response(200, json={
        "total": 2080, "jobPostings": [{"title": "Analyst", "locationsText": "McLean, VA"}] * 20}))
    assert _script().main(["add", CAPITAL_ONE]) == 0
    out = capsys.readouterr().out
    assert len(asked) == 1
    assert ("2,080 open jobs. This is a big system that is read a part at a time, so see how many\n"
            "  fit you with: uv run scripts/search.py --dry-run") in out
    assert "pass your free filters" not in out
    entries = yaml.safe_load((profile_copy / "companies.yaml").read_text(encoding="utf-8"))["workday"]
    assert entries == [{"company": "capitalone", "wd": "wd12", "site": "Capital_One"}]


def test_add_an_oracle_site_quickly(profile_copy, monkeypatch, capsys, _script):
    _never_read(monkeypatch)
    _oracle_site(monkeypatch, UW_SITE)
    asked = _answers(monkeypatch, {"https://eimy.fa.us6.oraclecloud.com/hcmRestApi/": _resp(200, json={"items": [
        {"TotalJobsCount": 945, "requisitionList": [{"Title": "Nurse", "PrimaryLocation": "Madison, WI"}]}]})})
    address = "https://eimy.fa.us6.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/jobs"
    assert _script().main(["add", address]) == 0
    out = capsys.readouterr().out
    assert len(asked) == 1 and "945 open jobs. This is a big system" in out and "For example: Nurse" in out
    assert "eimy.fa.us6.oraclecloud.com/CX_1" in yaml.safe_load(
        (profile_copy / "companies.yaml").read_text(encoding="utf-8"))["oracle"]


def test_a_workday_site_behind_a_browser_check_is_not_added(profile_copy, monkeypatch, capsys, _script):
    _never_read(monkeypatch)
    _workday_answers(monkeypatch, httpx.Response(403, headers={"cf-mitigated": "challenge"}, text="Just a moment"))
    before = (profile_copy / "companies.yaml").read_bytes()
    assert _script().main(["add", CAPITAL_ONE]) == 1
    out = capsys.readouterr().out
    assert '"checking your browser" page' in out and "It was not added" in out
    assert "add this line by hand to the workday: list in profile/companies.yaml" in out
    assert "      - {company: capitalone, wd: wd12, site: Capital_One}" in out
    assert (profile_copy / "companies.yaml").read_bytes() == before


def test_oracle_label_fits_the_suggest_table():
    assert cf.SYSTEMS["oracle"].label == "Oracle"
    assert all(len(cf.SYSTEMS[c.board.system].label) <= 12 for c in cf.load_company_list().companies)


def test_own_page_without_links_explains_the_hand_way(profile_copy, monkeypatch, capsys, _script):
    monkeypatch.setattr(cf, "find_on_page", lambda a: cf.PageResult(problem="No link was found on acme.test."))
    _fake_systems(monkeypatch, {})
    assert _script().main(["add", "https://acme.test/careers"]) == 1
    out = capsys.readouterr().out
    assert "click one job" in out and "myworkdayjobs.com" in out


def test_suggest_list_and_add(profile_copy, capsys, _script):
    script = _script()
    assert script.main(["suggest"]) == 0
    assert "healthcare" in capsys.readouterr().out
    assert script.main(["suggest", "nope"]) == 2
    assert script.main(["suggest", "finance"]) == 0
    assert "--add" in capsys.readouterr().out
    assert script.main(["suggest", "finance", "--add"]) == 0
    out = capsys.readouterr().out
    assert "Added" in out and "max_jobs_to_model_per_run" in out
    profile, problems = validate_profile(profile_copy)
    assert profile is not None, problems
    assert script.main(["suggest", "finance", "--add"]) == 0
    assert "Added 0 companies" in capsys.readouterr().out
    assert script.main(["list"]) == 0
    assert "Greenhouse" in capsys.readouterr().out


# -- review fixes: quoted list names, the whole-file check, Oracle sites, private addresses --------

@pytest.mark.parametrize("before, after", [
    ('"greenhouse":\n  - stripe\n  - oscar\n', '"greenhouse":\n  - stripe\n  - oscar\n  - new\n'),
    ("'greenhouse': [stripe]  # mine\n", "'greenhouse': [stripe, new]  # mine\n"),
    ('"greenhouse": ~\n', '"greenhouse": [new]\n'),
    ("greenhouse: [\n  stripe,  # it's big\n]\n", "greenhouse: [\n  stripe, new  # it's big\n]\n"),
    ("greenhouse: [  # don't forget\n]\n", "greenhouse: [new  # don't forget\n]\n"),
    ("greenhouse:\n  [stripe, oscar]\n", "greenhouse:\n  [stripe, oscar, new]\n"),
    ("greenhouse: [o'neil, 'a, b']\n", "greenhouse: [o'neil, 'a, b', new]\n"),
])
def test_quoted_names_comments_and_lists_on_the_next_line(before, after):
    result = cf.add_entry_to_text(before, "greenhouse", "new")
    assert result == after
    assert yaml.safe_load(result)["greenhouse"] == _as_list(yaml.safe_load(before)["greenhouse"]) + ["new"]


def _as_list(value):
    return [] if value is None else value


def test_a_quoted_list_name_keeps_the_person_companies(profile_copy):
    path = profile_copy / "companies.yaml"
    path.write_text('"greenhouse":\n  - stripe\n  - oscar\n\n\'lever\': [netflix]\n', encoding="utf-8")
    cf.add_boards(profile_copy, [Board("greenhouse", "newco"), Board("lever", "acme")])
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data == {"greenhouse": ["stripe", "oscar", "newco"], "lever": ["netflix", "acme"]}


@pytest.mark.parametrize("old, new, words", [
    ("greenhouse: [a]\n", "greenhouse: [a]\ngreenhouse: [new]\n", "appear twice"),
    ("greenhouse: [a, b]\n", "greenhouse: [a, new]\n", "old entries"),
    ("greenhouse: [a]\nmax_jobs: 5\n", "greenhouse: [a, new]\nmax_jobs: 6\n", "'max_jobs' would change"),
    ("greenhouse: [a]\nlever: [x]\n", "greenhouse: [a, new]\n", "'lever' would be lost"),
    ("greenhouse: [a]\n", "greenhouse: [a, new]\nlever: [x]\n", "'lever' would change"),
])
def test_anything_but_the_new_entries_changing_is_caught(old, new, words):
    assert words in cf.unexpected_change(old, new, [Board("greenhouse", "new")])
    assert cf.unexpected_change(old, cf.add_entry_to_text(old, "greenhouse", "new"), [Board("greenhouse", "new")]) == ""


def test_the_file_is_left_alone_when_adding_would_change_more(profile_copy, monkeypatch):
    path = profile_copy / "companies.yaml"
    path.write_text("greenhouse:\n  - stripe\n", encoding="utf-8")
    before = path.read_bytes()
    # A slip in the text editing, like the one quoted names caused: a second list at the end.
    monkeypatch.setattr(cf, "add_entry_to_text", lambda text, key, item: f"{text}\n{key}:\n  - {item}\n")
    with pytest.raises(cf.CompaniesFileError) as e:
        cf.add_boards(profile_copy, [Board("greenhouse", "newco")])
    assert "would appear twice" in str(e.value) and "greenhouse:  - newco" in str(e.value)
    assert path.read_bytes() == before


def test_a_wrong_oracle_site_is_not_added(profile_copy, monkeypatch, capsys, _script):
    _never_read(monkeypatch)
    site = _oracle_site(monkeypatch, httpx.Response(
        302, headers={"location": "https://eimy.fa.us6.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/jobs"}))
    listed = _answers(monkeypatch, {})
    before = (profile_copy / "companies.yaml").read_bytes()
    address = "https://eimy.fa.us6.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_999/jobs"
    assert _script().main(["add", address]) == 1
    out = capsys.readouterr().out
    assert "no career site called 'CX_999'" in out
    assert 'uv run scripts/companies.py add "https://eimy.fa.us6.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1"' in out
    assert len(site) == 1 and listed == []            # the job list was never asked for
    assert (profile_copy / "companies.yaml").read_bytes() == before


def test_a_missing_oracle_site(monkeypatch):
    _oracle_site(monkeypatch, httpx.Response(404))
    assert cf.look_at(Board("oracle", "eimy.fa.us6.oraclecloud.com/CX_1")) is None


@pytest.mark.parametrize("host, private", [
    ("localhost", True), ("x.localhost", True), ("printer.local", True), ("127.0.0.1", True), ("127.1", True),
    ("2130706433", True), ("10.0.0.5", True), ("172.16.0.1", True), ("172.31.255.1", True), ("192.168.1.1", True),
    ("169.254.169.254", True), ("::1", True), ("[::1]", True), ("fd00::1", True), ("::ffff:10.0.0.1", True),
    ("0.0.0.0", True), ("172.32.0.1", False), ("8.8.8.8", False), ("careers.acme.com", False), ("1password.com", False),
])
def test_private_hosts(host, private):
    assert cf.private_host(host) is private


def test_a_private_address_is_never_asked(profile_copy, monkeypatch, capsys, _script):
    asked = _answers(monkeypatch, {})
    _fake_systems(monkeypatch, {("greenhouse", "intranet"): [("A", "")] * 20})
    assert "private network" in cf.find_on_page("http://192.168.1.10/careers").problem
    assert _script().main(["add", "http://intranet.local/careers?gh_jid=1"]) == 1
    out = capsys.readouterr().out
    assert "private network" in out and "Looking for career pages" not in out
    assert asked == []


def test_a_redirect_to_a_private_address_is_not_followed(monkeypatch):
    asked = _answers(monkeypatch, {
        "https://acme.test/robots.txt": _resp(302, headers={"location": "http://127.0.0.1/robots.txt"}),
        "https://acme.test/jobs": _resp(301, headers={"location": "http://169.254.169.254/latest/"}),
    })
    result = cf.find_on_page("https://acme.test/jobs")
    assert "169.254.169.254" in result.problem and "not followed" in result.problem
    assert asked == ["https://acme.test/robots.txt", "https://acme.test/jobs"]
