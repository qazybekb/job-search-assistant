"""Career pages on Pinpoint and Oracle Recruiting Cloud, read from saved sample answers."""

from unittest.mock import MagicMock

import pytest

from agent.nodes.scrapers import BoardError, PartialBoard, oracle, pinpoint
from agent.nodes.scrapers._classify import deferred_classification


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """No test here may read the internet."""
    def refuse(url, *args, **_kwargs):
        raise RuntimeError(f"a test tried to read {url}")

    async def refuse_async(_client, url, **_kwargs):
        raise RuntimeError(f"a test tried to read {url}")

    monkeypatch.setattr(pinpoint, "http_get", refuse)
    monkeypatch.setattr(oracle, "async_get", refuse_async)


def _reply(status=200, body=None, text="", headers=None):
    def as_json():
        if isinstance(body, Exception):
            raise body
        return body

    return MagicMock(status_code=status, json=as_json, text=text, headers=headers or {})


# --- Pinpoint ----------------------------------------------------------------

def _posting(n, **extra):
    return {
        "id": str(n), "title": f"Forklift Operator {n}", "url": f"https://acme.pinpointhq.com/en/postings/{n}",
        "description": "<div>Move <b>pallets</b> &amp; boxes.</div>",
        "key_responsibilities_header": "What you'll do", "key_responsibilities": "<ul><li>Load trucks</li></ul>",
        "skills_knowledge_expertise_header": None, "skills_knowledge_expertise": "<p>A forklift licence</p>",
        "benefits_header": "Benefits", "benefits": "",
        "compensation": "$20.00 - $23.78 / hour", "compensation_visible": True,
        "workplace_type": "onsite",
        "location": {"id": "1", "city": "Clackamas", "name": "Clackamas plant", "province": "OR"},
        **extra,
    }


def _pinpoint(monkeypatch, reply):
    calls = []

    def get(url, **_kwargs):
        calls.append(url)
        return reply

    monkeypatch.setattr(pinpoint, "http_get", get)
    return calls


@pytest.mark.parametrize("name, host", [("acme", "acme.pinpointhq.com"), ("jobs.acme.com", "jobs.acme.com")])
def test_pinpoint_reads_every_posting(monkeypatch, name, host):
    calls = _pinpoint(monkeypatch, _reply(body={"data": [
        _posting(1),
        _posting(2, compensation="$90,000 / year", compensation_visible=False, workplace_type="remote",
                 location={"name": "Various Locations", "city": "", "province": ""}),
    ]}))
    with deferred_classification():
        jobs, _ = pinpoint.scrape_pinpoint(name, set(), set())
    assert calls == [f"https://{host}/postings.json"]
    first, second = jobs
    assert first["location"] == "Clackamas, OR" and first["salary_range"] == "$20.00 - $23.78 / hour"
    assert first["description"] == "Move pallets & boxes. What you'll do Load trucks A forklift licence"
    assert first["posting_id"] == "1" and first["ats_type"] == "pinpoint" and first["source"] == "pinpoint_direct"
    assert not first["is_remote"] and first["company"] == name and first["ats_org"] == name
    assert second["location"] == "Various Locations" and second["salary_range"] == ""      # pay hidden by the company
    assert second["is_remote"]


def test_pinpoint_posting_with_missing_fields(monkeypatch):
    _pinpoint(monkeypatch, _reply(body={"data": [{"title": "Cook", "url": "https://acme.pinpointhq.com/en/postings/x"}]}))
    with deferred_classification():
        _jobs, rejected = pinpoint.scrape_pinpoint("acme", set(), set())
    (job,) = _jobs + rejected
    assert job["title"] == "Cook" and job.get("location", "") == ""


def test_pinpoint_empty_board_is_empty(monkeypatch):
    _pinpoint(monkeypatch, _reply(body={"data": []}))
    assert pinpoint.scrape_pinpoint("acme", set(), set()) == ([], [])


@pytest.mark.parametrize("reply, message", [
    (_reply(404, text="<html>404 Not Found</html>"), "no career page has this name"),
    (_reply(500), "HTTP 500"),
    (_reply(body=ValueError("not JSON")), "not understood"),
    (_reply(body={"jobs": []}), "not understood"),
    (_reply(body={"data": {"title": "x"}}), "not understood"),
])
def test_pinpoint_failures_are_reported(monkeypatch, reply, message):
    _pinpoint(monkeypatch, reply)
    with pytest.raises(BoardError, match=message):
        pinpoint.scrape_pinpoint("acme", set(), set())


# --- Oracle Recruiting Cloud -----------------------------------------------------

HOST = "eimy.fa.us6.oraclecloud.com"
SITE_PAGE = _reply(text="<html><head><title>Acme Health Careers</title></head></html>")


def _req(n, title="Radiation Therapist", **extra):
    return {"Id": str(n), "Title": title, "PrimaryLocation": "Madison, WI, United States",
            "secondaryLocations": [], "WorkplaceTypeCode": "ORA_ON_SITE", **extra}


def _page(jobs, total):
    return _reply(body={"items": [{"TotalJobsCount": total, "requisitionList": jobs}]})


def _detail(n, **extra):
    return _reply(body={"items": [{
        "Id": str(n), "ExternalDescriptionStr": "<p>Treat patients.</p>",
        "ExternalQualificationsStr": "<p>ARRT certificate</p>",
        "requisitionFlexFields": [{"Prompt": "FTE", "Value": "1"}, {"Prompt": "Pay Range", "Value": "$41.04 - $61.57 / hour"}],
        **extra}]})


def _oracle(monkeypatch, *, site_page=SITE_PAGE, pages=(), details=None):
    """Answers by address: the site page, the list pages in order, details by job Id."""
    calls, left = [], list(pages)
    details = details or {}

    async def get(_client, url, **kwargs):
        finder = (kwargs.get("params") or {}).get("finder", "")
        calls.append((url.rsplit("/", 1)[-1], finder))
        if "/hcmUI/" in url:
            return site_page
        if url.endswith("recruitingCEJobRequisitions"):
            return left.pop(0)
        job_id = finder.split('"')[1]
        return details.get(job_id, _detail(job_id))

    monkeypatch.setattr(oracle, "async_get", get)
    return calls


def _read(name=f"{HOST}/CX_1", seen=()):
    with deferred_classification():
        return oracle.scrape_oracle(name, set(seen), set())


@pytest.mark.parametrize("name, host, site", [
    ("eimy.fa.us6.oraclecloud.com/CX_1", HOST, "CX_1"),
    ("eimy.fa.us6/CX_1", HOST, "CX_1"),
    ("jpmc.fa/CX_1001", "jpmc.fa.oraclecloud.com", "CX_1001"),
    ("ibxwjb.fa.ocs/CX_1001", "ibxwjb.fa.ocs.oraclecloud.com", "CX_1001"),
    (" EIMY.fa.us6.oraclecloud.com/PMHCareers/ ", HOST, "PMHCareers"),
])
def test_oracle_names(name, host, site):
    assert oracle.split_name(name) == (host, site)


@pytest.mark.parametrize("name", ["eimy.fa.us6.oraclecloud.com", "/CX_1", "eimy.fa.us6/en/sites/CX_1"])
def test_oracle_a_name_without_its_site_is_explained(name):
    with pytest.raises(BoardError, match="write the host and the site"):
        oracle.split_name(name)


def test_oracle_reads_every_page_and_each_new_job(monkeypatch):
    two = _req(2, "Medical Assistant", PrimaryLocation="Rockford, IL, United States",
               secondaryLocations=[{"Name": "Belvidere, IL, United States"}], WorkplaceTypeCode="ORA_REMOTE")
    calls = _oracle(monkeypatch, pages=[
        _page([_req(1), two], 4),
        _page([_req(3, "Senior Director of Nursing"), _req(4, "Cook")], 4),
    ], details={"2": _detail(2, requisitionFlexFields=[], ExternalDescriptionStr="Pay $18.50 - $24.00 per hour")})
    seen = {f"https://{HOST}/hcmUI/CandidateExperience/en/sites/CX_1/job/4"}
    jobs, rejected = _read(seen=seen)

    asked = [f.split('"')[1] for u, f in calls if u == "recruitingCEJobRequisitionDetails"]
    assert sorted(asked) == ["1", "2"]                 # not the seen job, not the title the profile skips
    assert "offset=2" in calls[2][1]                   # the second page starts after the first
    assert [r["title"] for r in rejected] == ["Senior Director of Nursing"]

    one, two = sorted(jobs, key=lambda j: j["posting_id"])
    assert one["url"] == f"https://{HOST}/hcmUI/CandidateExperience/en/sites/CX_1/job/1"
    assert one["company"] == "Acme Health" and one["ats_org"] == f"{HOST}/CX_1" and one["ats_type"] == "oracle"
    assert one["description"] == "Treat patients. ARRT certificate" and one["salary_range"] == "$41.04 - $61.57 / hour"
    assert one["location"] == "Madison, WI, United States" and not one["is_remote"]
    assert two["location"] == "Rockford, IL, United States; Belvidere, IL, United States" and two["is_remote"]
    assert two["salary_range"] == "$18.50 - $24.00 per hour"


def test_oracle_empty_site_is_empty(monkeypatch):
    _oracle(monkeypatch, pages=[_page([], 0)])
    assert _read() == ([], [])


def test_oracle_a_job_taken_down_meanwhile_is_left_out(monkeypatch):
    _oracle(monkeypatch, pages=[_page([_req(1), _req(2)], 2)], details={"2": _reply(body={"items": []})})
    jobs, rejected = _read()
    assert [j["posting_id"] for j in jobs + rejected] == ["1"]


def test_oracle_a_wrong_site_is_not_read_as_the_main_one(monkeypatch):
    moved = _reply(302, headers={"location": f"https://{HOST}/hcmUI/CandidateExperience/en/sites/CX_1/jobs"})
    calls = _oracle(monkeypatch, site_page=moved)
    with pytest.raises(BoardError, match="no career site called 'CX_9'.*main site is 'CX_1'"):
        _read(f"{HOST}/CX_9")
    assert len(calls) == 1                             # the jobs of the main site were not asked for


@pytest.mark.parametrize("site_page, pages, message", [
    (_reply(404), [], "no career site at this address"),
    (_reply(504), [], r"HTTP 504 \(check the address\)"),
    (SITE_PAGE, [_reply(500)], "HTTP 500"),
    (SITE_PAGE, [_reply(body={"items": [{"TotalJobsCount": 3}]})], "not understood"),
    (SITE_PAGE, [_reply(body=ValueError("not JSON"))], "not understood"),
    (SITE_PAGE, [_reply(body={"items": []})], "not understood"),
])
def test_oracle_failures_are_reported(monkeypatch, site_page, pages, message):
    _oracle(monkeypatch, site_page=site_page, pages=pages)
    with pytest.raises(BoardError, match=message) as e:
        _read()
    assert not isinstance(e.value, PartialBoard)


def test_oracle_jobs_read_before_a_later_page_failed_are_kept(monkeypatch):
    _oracle(monkeypatch, pages=[_page([_req(1, "Data Analyst")], 5), _reply(503)])
    with pytest.raises(PartialBoard, match="HTTP 503 on page 2") as e:
        _read()
    assert [j["title"] for j in e.value.relevant + e.value.rejected] == ["Data Analyst"]


def test_oracle_jobs_whose_details_are_refused_are_left_for_the_next_run(monkeypatch):
    jobs = [_req(n, "Data Analyst") for n in range(1, 9)]
    refused = {str(n): _reply(429) for n in range(2, 9)}
    _oracle(monkeypatch, pages=[_page(jobs, 8)], details=refused)
    with pytest.raises(PartialBoard, match="could not read 7 jobs, left for the next run") as e:
        _read()
    assert [j["posting_id"] for j in e.value.relevant + e.value.rejected] == ["1"]


def test_oracle_reads_at_most_so_many_new_jobs_a_run(monkeypatch):
    monkeypatch.setattr(oracle, "_MAX_DETAILS", 2)
    jobs = [_req(n, "Data Analyst") for n in range(1, 5)] + [_req(5, "Senior Data Analyst")]
    calls = _oracle(monkeypatch, pages=[_page(jobs, 5)])
    relevant, rejected = _read()
    assert len([u for u, _f in calls if u == "recruitingCEJobRequisitionDetails"]) == 2
    assert [j["posting_id"] for j in relevant] == ["1", "2"]
    waiting = [r["title"] for r in rejected if r.get("retry")]
    assert waiting == ["Data Analyst", "Data Analyst"] and len(rejected) == 3      # "Senior" is turned away


def test_oracle_a_site_too_big_to_list_is_partial(monkeypatch):
    monkeypatch.setattr(oracle, "_MAX_PAGES", 1)
    _oracle(monkeypatch, pages=[_page([_req(1, "Data Analyst")], 12000)])
    with pytest.raises(PartialBoard, match="only the newest 1 of its 12,000 jobs are read"):
        _read()


def test_oracle_company_is_the_career_site_name(monkeypatch):
    page = _reply(text="<title>pOpshelf Career Site</title>")
    _oracle(monkeypatch, site_page=page, pages=[_page([_req(1, "Data Analyst")], 1)])
    jobs, rejected = _read()
    assert [j["company"] for j in jobs + rejected] == ["pOpshelf"]


def test_oracle_jobs_left_for_later_are_read_on_the_next_run(monkeypatch):
    """Run 1 reads two pages and leaves two jobs unstored; run 2 reads exactly those."""
    monkeypatch.setattr(oracle, "_MAX_DETAILS", 2)
    jobs = [_req(n, "Data Analyst") for n in range(1, 5)] + [_req(5, "Senior Data Analyst")]
    calls = _oracle(monkeypatch, pages=[_page(jobs, 5), _page(jobs, 5)])
    relevant, rejected = _read()
    stored = {j["url"] for j in relevant} | {r["url"] for r in rejected if not r.get("retry")}
    assert len(stored) == 3                                  # 1, 2 and the "Senior" job turned away

    calls.clear()
    relevant, rejected = _read(seen=stored)
    asked = sorted(f.split('"')[1] for u, f in calls if u == "recruitingCEJobRequisitionDetails")
    assert asked == ["3", "4"] and [j["posting_id"] for j in relevant] == ["3", "4"] and rejected == []


def test_a_job_listed_twice_is_read_once(monkeypatch):
    calls = _oracle(monkeypatch, pages=[_page([_req(1, "Data Analyst"), _req(1, "Data Analyst")], 2)])
    relevant, rejected = _read()
    assert len([u for u, _f in calls if u == "recruitingCEJobRequisitionDetails"]) == 1
    assert len(relevant + rejected) == 1


def test_oracle_sends_one_request_at_a_time_with_a_pause(monkeypatch):
    import time

    monkeypatch.setattr(oracle, "_GAP", 0.05)
    calls = _oracle(monkeypatch, pages=[_page([_req(n, "Data Analyst") for n in range(1, 4)], 3)])
    start = time.monotonic()
    _read()
    assert len(calls) == 5                                   # site page, list, three jobs
    assert time.monotonic() - start >= 4 * 0.05
