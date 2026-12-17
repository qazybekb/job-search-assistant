import asyncio
import logging
import re

import httpx

from ._classify import classify_and_filter
from ._errors import BoardError
from ._retry import async_get

logger = logging.getLogger(__name__)

_CONCURRENCY = 10


async def _fetch_detail(client: httpx.AsyncClient, board: str, uuid: str) -> tuple[str, str]:
    """Fetch salary and description from Rippling job detail."""
    try:
        resp = await async_get(
            client,
            f"https://api.rippling.com/platform/api/ats/v1/board/{board}/jobs/{uuid}",
            timeout=10,
        )
        if resp.status_code != 200:
            return "", ""
        data = resp.json()
        desc_obj = data.get("description", {})
        desc_parts = []
        if isinstance(desc_obj, dict):
            for html in desc_obj.values():
                if isinstance(html, str) and html:
                    plain = re.sub(r"<[^>]+>", " ", html)
                    plain = re.sub(r"\s+", " ", plain).strip()
                    if plain:
                        desc_parts.append(plain)
        desc = " ".join(desc_parts)
        salary = ""
        for pay in data.get("payRangeDetails", []):
            lo = pay.get("rangeStart")
            hi = pay.get("rangeEnd")
            currency = pay.get("currency", "USD")
            if lo and hi:
                salary = f"${lo:,.0f} - ${hi:,.0f} {currency}" if lo != hi else f"${lo:,.0f} {currency}"
                break
            elif lo:
                salary = f"${lo:,.0f}+ {currency}"
                break
        return salary, desc
    except Exception:
        return "", ""


async def _scrape_async(board: str) -> list[dict]:
    async with httpx.AsyncClient() as client:
        try:
            resp = await async_get(
                client,
                f"https://api.rippling.com/platform/api/ats/v1/board/{board}/jobs",
            )
            if resp.status_code != 200:
                raise BoardError(f"Rippling {board}: HTTP {resp.status_code}")
            raw_data = resp.json()
        except BoardError:
            raise
        except Exception as e:
            raise BoardError(f"Rippling {board}: {type(e).__name__}: {e}") from e

        sem = asyncio.Semaphore(_CONCURRENCY)

        async def fetch_one(job: dict) -> dict:
            uuid = job.get("uuid", "")
            loc = job.get("workLocation", {})
            async with sem:
                salary, desc = await _fetch_detail(client, board, uuid) if uuid else ("", "")
            return {
                "title": job.get("name", ""),
                "company": board,
                "url": job.get("url", f"https://ats.rippling.com/{board}/jobs/{uuid}"),
                "location": loc.get("label", "") if isinstance(loc, dict) else "",
                "description": desc,
                "salary_range": salary,
                "source": "rippling_direct",
                "ats_type": "rippling",
                "ats_org": board,
                "posting_id": uuid,
                "is_remote": False,
            }

        raw_results = await asyncio.gather(*[fetch_one(j) for j in raw_data], return_exceptions=True)
        raw_jobs = []
        for r in raw_results:
            if isinstance(r, Exception):
                logger.warning("Rippling %s: fetch_one failed: %s", board, r)
            else:
                raw_jobs.append(r)

    return raw_jobs


def scrape_rippling(board: str, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    raw_jobs = asyncio.run(_scrape_async(board))
    return classify_and_filter(raw_jobs, seen_urls, blacklist, f"Rippling {board}")
