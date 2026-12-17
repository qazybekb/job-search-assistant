"""Workday career sites: https://<company>.<wd>.myworkdayjobs.com/<site>

How this reader stays a polite guest (checked live on 2026-12-16):

- Many Workday sites (Nvidia, Adobe, Walmart on wd5, Intel and Mastercard on
  wd1, PwC on wd3, Accenture on wd103) answered this tool's very first
  request, even for robots.txt, with HTTP 429 and a "checking your browser"
  page from Cloudflare (header "cf-mitigated: challenge", no Retry-After).
  Twelve minutes later Nvidia answered normally and the others still did not.
  Asking again soon does not help, and passing that check would mean
  pretending to be a browser, so such a site gets one request per run and is
  recorded as failed. Sites on wd12 (Salesforce, Capital One) always answered.
- One request starts at most every _GAP seconds per company, however many of
  its career sites are read, and at most _SITES_AT_ONCE sites are read at the
  same time. A Retry-After header is obeyed once, up to _MAX_WAIT seconds; a
  plain "too many requests" is not asked again this run.
- A job whose title or place the profile already turns away needs no detail
  request, and at most _MAX_DETAILS detail pages are read per site per run;
  the rest are left for the next run.
"""

import asyncio
import logging
import re
import threading
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

import httpx

from config.settings import WORKDAY_PAGE_DELAY

from ._classify import choose_to_read, classify_read, title_or_place_reason
from ._errors import BoardError, PartialBoard
from ._pace import PACE
from ._pace import Pace as _Pace  # noqa: F401  (tests make a fresh one)
from ._retry import async_get, async_post

logger = logging.getLogger(__name__)

_SALARY_RE = re.compile(
    r"\$[\d,]+(?:\.\d+)?\s*(?:-|\u2013|\u2014)\s*\$[\d,]+(?:\.\d+)?"
)
_GAP = WORKDAY_PAGE_DELAY  # seconds between two requests to the same company
_SITES_AT_ONCE = 3
_MAX_WAIT = 30.0  # the longest Retry-After obeyed; a longer one fails the site for this run
_MAX_PAGES = 250
_PAGE_SIZE = 20  # the largest page Workday gives (50 is refused with HTTP 400)
_MAX_DETAILS = 40  # detail pages per site per run; the model judges only a few per site anyway
_MAX_DETAIL_FAILURES = 5  # in a row: the site is blocking us, so stop asking this run


class _DetailRefused(Exception):
    """The job's detail page could not be read; it may work next run."""


class _PostingGone(Exception):
    """The posting was removed."""


class _SiteRefuses(Exception):
    """The site will not answer this run; asking again would not help."""


_PACE = PACE      # shared with the other readers, by host (see _pace.py)
_READING = threading.Semaphore(_SITES_AT_ONCE)


@dataclass
class _Conn:
    client: httpx.AsyncClient
    gap: float = 0.0


def _browser_check(resp) -> bool:
    """True for Cloudflare's "checking your browser" answer."""
    value = resp.headers.get("cf-mitigated")
    return isinstance(value, str) and value.lower() == "challenge"


def _retry_after(resp) -> float | None:
    """Seconds the site asks us to wait (Retry-After), or None if it does not say."""
    value = resp.headers.get("retry-after")
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - time.time())


async def _ask(conn: _Conn, method: str, url: str, **kwargs) -> httpx.Response:
    """One paced request.

    Asks again only when the site says how long to wait (Retry-After, at most
    _MAX_WAIT seconds). Raises _SiteRefuses for a browser check or a longer
    wait.
    """
    send = async_post if method == "POST" else async_get
    for attempt in (1, 2):
        wait = _PACE.wait_for(httpx.URL(url).host, conn.gap)
        if wait > 0:
            await asyncio.sleep(wait)
        # retries=1: no quick retries; a request that fails is tried next run.
        resp = await send(conn.client, url, retries=1, **kwargs)
        if _browser_check(resp):
            raise _SiteRefuses(
                f"HTTP {resp.status_code}: the site only lets web browsers in (it showed a "
                f"\"checking your browser\" page), so it cannot be read; tried again next run"
            )
        wait = _retry_after(resp) if resp.status_code in (429, 503) else None
        if wait is not None and wait > _MAX_WAIT:
            raise _SiteRefuses(
                f"HTTP {resp.status_code}: the site asks us to wait {int(wait)} seconds; tried again next run"
            )
        if wait is not None and attempt == 1:
            await asyncio.sleep(wait)
            continue
        return resp
    raise AssertionError("unreachable: the second attempt always returns or raises")


async def _fetch_detail(
    conn: _Conn, base: str, company: str, site: str, ext_path: str
) -> tuple[str, str]:
    """Fetch salary and description from Workday job detail.

    Raises _PostingGone or _DetailRefused instead of returning an empty
    description: a job saved without one is never read again, because its
    URL then counts as seen. _SiteRefuses passes through, so no more detail
    pages are asked for.
    """
    if not ext_path:
        return "", ""
    try:
        resp = await _ask(conn, "GET", f"{base}/wday/cxs/{company}/{site}{ext_path}", timeout=10)
        if resp.status_code in (404, 410):
            raise _PostingGone(f"HTTP {resp.status_code}")
        if resp.status_code != 200:
            raise _DetailRefused(f"HTTP {resp.status_code}")
        raw_desc = resp.json()["jobPostingInfo"].get("jobDescription") or ""
    except (_PostingGone, _DetailRefused, _SiteRefuses):
        raise
    except Exception as e:
        raise _DetailRefused(f"{type(e).__name__}: {e}") from e
    desc = re.sub(r"<[^>]+>", " ", raw_desc)
    desc = re.sub(r"\s+", " ", desc).strip()
    match = _SALARY_RE.search(raw_desc)
    salary = match.group() if match else ""
    return salary, desc


async def _scrape_async(
    entry: dict,
    seen_urls=frozenset(),
    gap: float = 0.0,
    *,
    rule_out=None,
    max_details: int = 10_000,
) -> list[dict]:
    """Page through the listings and fetch each new job's details.

    A failure on the first page raises BoardError. A failure on a later
    page still reads the jobs already fetched, then raises PartialBoard
    so the board is recorded as partial rather than silently truncated.
    A job whose detail page is refused is left out, so the next run asks
    for it again, and the board is partial too.

    rule_out(job) gives a reason to turn a job away without reading its page.
    Those jobs, and the ones past max_details, come back marked and without a
    description (see choose_to_read).
    """
    company = entry["company"]
    wd = entry["wd"]
    site = entry["site"]
    base = f"https://{company}.{wd}.myworkdayjobs.com"
    api = f"{base}/wday/cxs/{company}/{site}/jobs"
    label = f"{company}/{site}"
    seen = frozenset(seen_urls) if seen_urls else frozenset()

    def job_url_for(ext_path: str) -> str:
        return f"{base}/en-US/{site}{ext_path}" if ext_path else ""

    async with httpx.AsyncClient() as client:
        conn = _Conn(client, gap)
        listings = []
        offset = 0
        # Some sites report "total" only on the first page and 0 afterwards,
        # so remember the largest positive total seen instead of trusting
        # each page's own total.
        remembered_total = 0
        pages = 0
        partial_error = None
        while pages < _MAX_PAGES:
            try:
                resp = await _ask(
                    conn,
                    "POST",
                    api,
                    json={"limit": _PAGE_SIZE, "offset": offset, "appliedFacets": {}},
                    headers={"Content-Type": "application/json"},
                )
                if resp.status_code != 200:
                    raise _SiteRefuses(f"HTTP {resp.status_code}")
                data = resp.json()
                postings = data.get("jobPostings", [])
            except _SiteRefuses as e:
                if pages == 0:
                    raise BoardError(f"Workday {label}: {e}") from e
                logger.warning("Workday %s: page %d refused - %s", label, pages + 1, e)
                partial_error = f"Workday {label}: {e} on page {pages + 1}"
                break
            except Exception as e:
                if pages == 0:
                    raise BoardError(f"Workday {label}: {type(e).__name__}: {e}") from e
                logger.warning("Workday %s: page %d failed - %s", label, pages + 1, e)
                partial_error = (
                    f"Workday {label}: {type(e).__name__}: {e} on page {pages + 1}"
                )
                break
            pages += 1
            if not postings:
                break
            listings.extend(postings)
            total = data.get("total") or 0
            if total > remembered_total:
                remembered_total = total
            offset += _PAGE_SIZE
            # Stop at the remembered total; if no page ever reported a
            # positive total, only an empty page stops the loop.
            if remembered_total > 0 and offset >= remembered_total:
                break

        def job_for(listing: dict) -> dict:
            bullet = listing.get("bulletFields", [])
            return {
                "title": listing.get("title", ""),
                "company": company,
                "url": job_url_for(listing.get("externalPath", "")),
                "location": listing.get("locationsText", ""),
                "description": "",
                "salary_range": "",
                "source": "workday_direct",
                "ats_type": "workday",
                "ats_org": f"{company}.{wd}/{site}",
                "posting_id": bullet[0] if bullet else "",
                "is_remote": listing.get("remoteType", "") == "Remote",
            }

        # Skip already-known jobs, and jobs the profile turns away by title or
        # place, before spending a detail request on them.
        paths = {job_url_for(p): p for p in (listing.get("externalPath", "") for listing in listings)}
        new = [job for job in map(job_for, listings) if job["url"] not in seen]
        to_read, raw_jobs = choose_to_read(new, max_details, rule_out)

        failures_in_a_row = 0
        stop = None
        refused: list[str] = []
        for job in to_read:
            if stop:
                refused.append(f"not asked: {stop}")
                continue
            try:
                salary, desc = await _fetch_detail(conn, base, company, site, paths[job["url"]])
            except _PostingGone:
                continue
            except _SiteRefuses as e:
                refused.append(str(e))
                stop = "the site is refusing requests"
                continue
            except Exception as e:  # _DetailRefused, or a bug
                failures_in_a_row += 1
                refused.append(str(e) if isinstance(e, _DetailRefused) else f"{type(e).__name__}: {e}")
                if failures_in_a_row >= _MAX_DETAIL_FAILURES:
                    stop = "the site is refusing requests"
                continue
            failures_in_a_row = 0
            raw_jobs.append({**job, "salary_range": salary, "description": desc})

        if refused:
            count = f"{len(refused)} job{'s' if len(refused) != 1 else ''}"
            detail_error = f"could not read {count}, left for the next run (first: {refused[0]})"
            partial_error = f"{partial_error}; {detail_error}" if partial_error else f"Workday {label}: {detail_error}"

    if partial_error:
        raise PartialBoard(partial_error, jobs=raw_jobs)
    return raw_jobs


def scrape_workday(entry: dict, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    """Scrape a Workday board and classify the jobs read.

    A board only partly read raises PartialBoard carrying the jobs
    classified from what was read before the failure. Jobs left for the
    next run are returned as rejected with "retry": True, so they are not
    stored.
    """
    label = f"{entry['company']}/{entry['site']}"
    try:
        with _READING:
            raw_jobs = asyncio.run(
                _scrape_async(
                    entry, seen_urls=seen_urls, gap=_GAP, rule_out=title_or_place_reason(),
                    max_details=_MAX_DETAILS,
                )
            )
    except PartialBoard as e:
        relevant, rejected = classify_read(e.jobs, seen_urls, blacklist, f"Workday {label}")
        raise PartialBoard(str(e), relevant=relevant, rejected=rejected) from e
    return classify_read(raw_jobs, seen_urls, blacklist, f"Workday {label}")
