import asyncio
import logging
import re

import httpx

from ._classify import classify_and_filter
from ._errors import BoardError
from ._retry import async_get

logger = logging.getLogger(__name__)

_SALARY_RE = re.compile(
    r"\$[\d,]+(?:\.\d+)?\s*(?:to|-|\u2013|\u2014)\s*\$[\d,]+(?:\.\d+)?(?:\s*(?:USD|CAD|GBP|EUR))?"
)
_CONCURRENCY = 10


async def _fetch_detail(client: httpx.AsyncClient, company: str, job_id: str) -> tuple[str, str]:
    try:
        resp = await async_get(
            client,
            f"https://api.smartrecruiters.com/v1/companies/{company}/postings/{job_id}",
            timeout=10,
        )
        if resp.status_code != 200:
            return "", ""
        data = resp.json()
        salary = ""
        desc_parts = []
        for section in data.get("jobAd", {}).get("sections", {}).values():
            text = section.get("text", "")
            if text:
                plain = re.sub(r"<[^>]+>", " ", text)
                plain = re.sub(r"\s+", " ", plain).strip()
                desc_parts.append(plain)
                if not salary:
                    match = _SALARY_RE.search(text)
                    if match:
                        salary = match.group()
        return salary, " ".join(desc_parts)
    except Exception:
        return "", ""


async def _scrape_async(company: str) -> list[dict]:
    sem = asyncio.Semaphore(_CONCURRENCY)
    async with httpx.AsyncClient() as client:
        offset = 0
        listings = []
        page = 0
        while True:
            try:
                resp = await async_get(
                    client,
                    f"https://api.smartrecruiters.com/v1/companies/{company}/postings",
                    params={"limit": 100, "offset": offset},
                )
            except Exception as e:
                if page == 0:
                    raise BoardError(f"SmartRecruiters {company}: {type(e).__name__}: {e}") from e
                logger.warning("SmartRecruiters %s: page %d failed - %s", company, page, e)
                break
            if resp.status_code != 200:
                if page == 0:
                    raise BoardError(f"SmartRecruiters {company}: HTTP {resp.status_code}")
                logger.warning("SmartRecruiters %s: HTTP %s on page %d", company, resp.status_code, page)
                break
            try:
                content = resp.json().get("content", [])
            except Exception as e:
                if page == 0:
                    raise BoardError(f"SmartRecruiters {company}: {type(e).__name__}: {e}") from e
                logger.warning("SmartRecruiters %s: page %d parse failed - %s", company, page, e)
                break
            listings.extend(content)
            if len(content) < 100:
                break
            offset += 100
            page += 1

        async def fetch_one(job: dict) -> dict:
            loc = job.get("location", {})
            job_id = str(job["id"])
            async with sem:
                salary, desc = await _fetch_detail(client, company, job_id)
            return {
                "title": job["name"],
                "company": company.lower(),
                "url": f"https://jobs.smartrecruiters.com/{company}/{job_id}",
                "location": loc.get("city", ""),
                "description": desc,
                "salary_range": salary,
                "source": "smartrecruiters_direct",
                "ats_type": "smartrecruiters",
                "ats_org": company,
                "posting_id": job_id,
                "is_remote": loc.get("remote", False),
            }

        raw_results = await asyncio.gather(*[fetch_one(j) for j in listings], return_exceptions=True)
        raw_jobs = []
        for r in raw_results:
            if isinstance(r, Exception):
                logger.warning("SmartRecruiters %s: fetch_one failed: %s", company, r)
            else:
                raw_jobs.append(r)
        return raw_jobs


def scrape_smartrecruiters(company: str, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    raw_jobs = asyncio.run(_scrape_async(company))
    return classify_and_filter(raw_jobs, seen_urls, blacklist, f"SmartRecruiters {company}")
