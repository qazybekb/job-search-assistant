"""Workday paging (finding A3): some sites report the total only on page one."""

import asyncio
from unittest.mock import MagicMock, patch

from agent.nodes.scrapers import workday

ENTRY = {"company": "nvidia", "wd": "wd5", "site": "NVIDIAExternalCareerSite"}
BASE = "https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite"


def _posting(i):
    return {
        "title": f"Job {i}",
        "externalPath": f"/job/Santa-Clara/Job-{i}_JR{i}",
        "bulletFields": [f"JR{i}"],
        "locationsText": "US, CA, Santa Clara",
        "remoteType": "",
    }


def _run(pages, seen_urls=frozenset()):
    """pages: list of (count, total) per page; returns (jobs, post_calls, detail_calls)."""
    posts = []
    details = []

    async def fake_post(client, url, *, json, headers=None, **kw):
        posts.append(json["offset"])
        page = len(posts) - 1
        resp = MagicMock(status_code=200)
        if page >= len(pages):
            resp.json.return_value = {"jobPostings": [], "total": 0}
            return resp
        count, total = pages[page]
        start = sum(c for c, _ in pages[:page])
        resp.json.return_value = {
            "jobPostings": [_posting(i) for i in range(start, start + count)],
            "total": total,
        }
        return resp

    async def fake_detail(client, base, company, site, ext_path):
        details.append(ext_path)
        return "", "description"

    with patch.object(workday, "async_post", side_effect=fake_post), patch.object(
        workday, "_fetch_detail", side_effect=fake_detail
    ):
        jobs = asyncio.run(workday._scrape_async(ENTRY, seen_urls=seen_urls))
    return jobs, posts, details


def test_keeps_paging_when_later_pages_report_zero_total():
    # Nvidia-style: total only on the first page, 0 afterwards.
    jobs, posts, _ = _run([(20, 95), (20, 0), (20, 0), (20, 0), (15, 0)])
    assert len(jobs) == 95
    assert posts == [0, 20, 40, 60, 80]


def test_stops_at_total_when_every_page_reports_it():
    # Capital One-style: total on every page.
    jobs, posts, _ = _run([(20, 45), (20, 45), (5, 45)])
    assert len(jobs) == 45
    assert posts == [0, 20, 40]


def test_stops_on_an_empty_page():
    jobs, posts, _ = _run([(20, 100), (20, 0), (0, 0)])
    assert len(jobs) == 40
    assert posts == [0, 20, 40]


def test_seen_urls_are_skipped_without_fetching_details():
    seen = {f"{BASE}/job/Santa-Clara/Job-0_JR0", f"{BASE}/job/Santa-Clara/Job-1_JR1"}
    jobs, _, details = _run([(20, 20)], seen_urls=seen)
    assert len(jobs) == 18
    assert len(details) == 18
    assert all(j["url"] not in seen for j in jobs)


def test_job_fields():
    jobs, _, _ = _run([(1, 1)])
    job = jobs[0]
    assert job["url"] == f"{BASE}/job/Santa-Clara/Job-0_JR0"
    assert job["posting_id"] == "JR0"
    assert job["ats_type"] == "workday"
    assert job["ats_org"] == "nvidia.wd5/NVIDIAExternalCareerSite"
    assert job["description"] == "description"
