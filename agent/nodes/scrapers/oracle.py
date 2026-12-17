"""Career sites on Oracle Recruiting Cloud.

Their address looks like
  https://eimy.fa.us6.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/jobs
and the name to write is the host and the site: "eimy.fa.us6.oraclecloud.com/CX_1".

The career site itself reads its jobs from Oracle's documented job search
(https://docs.oracle.com/en/cloud/saas/human-resources/farws/op-recruitingcejobrequisitions-get.html),
which anyone can read. The list has no descriptions, so each new job costs one
more request; jobs already seen, and jobs whose title or place your profile
skips, are not asked for. One request is sent at a time, about one a second,
so a site with many new jobs takes a minute or two to read.
"""

import asyncio
import logging
import re

import httpx

from ._classify import choose_to_read, classify_read, title_or_place_reason
from ._errors import BoardError, PartialBoard
from ._pace import PACE
from ._retry import async_get
from ._text import html_to_text

logger = logging.getLogger(__name__)

_PAGE_SIZE = 200
_MAX_PAGES = 50                # 10,000 jobs
_MAX_DETAILS = 100             # new jobs whose details are read in one run; the rest wait for the next
_GAP = 1.0                     # seconds between two requests to the site, to be a polite guest
_MAX_DETAIL_FAILURES = 5       # in a row: the site is refusing, so stop asking this run
_HOST_CODE = re.compile(r"[a-z0-9-]+\.fa(\.[a-z0-9-]+)?", re.I)   # "eimy.fa.us6" without ".oraclecloud.com"
_CAREERS_WORDS = re.compile(r"\s+(?:careers?|career site|jobs)$", re.I)   # "UW Health Careers" -> "UW Health"
_PAY_PROMPT = re.compile(r"pay|salary|compensation|wage", re.I)
_SALARY_RE = re.compile(r"\$[\d,]+(?:\.\d+)?\s*(?:-|to|–|—)\s*\$[\d,]+(?:\.\d+)?(?:\s*(?:/|per)\s*(?:hour|hr|year|yr))?", re.I)


async def _get(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    """One request, at most one every _GAP seconds per host, shared with every other reader of the run."""
    await PACE.wait_async(httpx.URL(url).host, _GAP)
    return await async_get(client, url, **kwargs)


class _DetailRefused(Exception):
    """The job's details could not be read; it may work next run."""


def split_name(name: str) -> tuple[str, str]:
    """"eimy.fa.us6.oraclecloud.com/CX_1" -> (host, site). "eimy.fa.us6/CX_1" works too."""
    host, _, site = name.strip().strip("/").partition("/")
    host, site = host.strip().lower(), site.strip()
    if not host or not site or "/" in site:
        raise BoardError(
            f"Oracle {name}: write the host and the site from the career page address, "
            "like eimy.fa.us6.oraclecloud.com/CX_1"
        )
    if _HOST_CODE.fullmatch(host):
        host += ".oraclecloud.com"
    return host, site


def _description(detail: dict) -> str:
    parts = (detail.get(k) for k in ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr"))
    return " ".join(filter(None, (html_to_text(p) for p in parts)))


def _salary(detail: dict) -> str:
    """The pay field when the company has one ("$41.04 - $61.57 / hour"), else a range in the text."""
    for field in detail.get("requisitionFlexFields") or []:
        if _PAY_PROMPT.search(str(field.get("Prompt") or "")) and str(field.get("Value") or "").strip():
            return str(field["Value"]).strip()
    for key in ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr"):
        match = _SALARY_RE.search(html_to_text(detail.get(key)))
        if match:
            return match.group()
    return ""


def _places(job: dict) -> str:
    places = [job.get("PrimaryLocation")] + [p.get("Name") for p in job.get("secondaryLocations") or []]
    return "; ".join(dict.fromkeys(str(p).strip() for p in places if p and str(p).strip()))


async def _site_title(client: httpx.AsyncClient, host: str, site: str, name: str) -> str:
    """The career site's own name ("UW Health Careers"), after checking the site exists.

    Oracle answers a search for a site that does not exist with the jobs of
    the company's main site, so the site is checked on its own page first:
    a wrong site is sent on to another one.
    """
    try:
        resp = await _get(client, f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/jobs")
    except Exception as e:
        raise BoardError(f"Oracle {name}: {type(e).__name__}: {e}") from e
    if resp.status_code in (301, 302, 303, 307, 308):
        moved = resp.headers.get("location", "")
        other = re.search(r"/sites/([^/?#]+)", moved)
        if other and other.group(1) != site:
            raise BoardError(
                f"Oracle {name}: this company has no career site called '{site}' "
                f"(its main site is '{other.group(1)}')"
            )
        return ""
    elif resp.status_code == 404:
        raise BoardError(f"Oracle {name}: no career site at this address (HTTP 404)")
    elif resp.status_code != 200:
        raise BoardError(f"Oracle {name}: HTTP {resp.status_code} (check the address)")
    found = re.search(r"<title>([^<]*)</title>", resp.text or "")
    return html_to_text(found.group(1)) if found else ""


async def _list_jobs(client: httpx.AsyncClient, host: str, site: str, name: str) -> tuple[list[dict], str | None]:
    """All jobs in the site's list, and the error that stopped it early, if any."""
    jobs: list[dict] = []
    total = 0
    for page in range(_MAX_PAGES):
        finder = f"findReqs;siteNumber={site},limit={_PAGE_SIZE},offset={len(jobs)},sortBy=POSTING_DATES_DESC"
        try:
            resp = await _get(
                client, f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions",
                params={"onlyData": "true", "expand": "requisitionList.secondaryLocations", "finder": finder},
                timeout=40,
            )
            if resp.status_code != 200:
                raise BoardError(f"HTTP {resp.status_code}")
            try:
                search = resp.json()["items"][0]
                found = search["requisitionList"]
                total = search.get("TotalJobsCount") or 0
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                found = None
            if not isinstance(found, list):
                raise BoardError("the answer was not understood")
        except Exception as e:
            reason = str(e) if isinstance(e, BoardError) else f"{type(e).__name__}: {e}"
            if page == 0:
                raise BoardError(f"Oracle {name}: {reason}") from e
            return jobs, f"Oracle {name}: {reason} on page {page + 1}"
        jobs += found
        if not found or (total and len(jobs) >= total):
            break
    else:
        if total > len(jobs):
            return jobs, f"Oracle {name}: only the newest {len(jobs):,} of its {total:,} jobs are read"
    return jobs, None


async def _detail(client: httpx.AsyncClient, host: str, site: str, job_id: str) -> dict | None:
    """The job's full details, or None when it was taken down."""
    try:
        resp = await _get(
            client, f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails",
            params={"expand": "all", "onlyData": "true", "finder": f'ById;Id="{job_id}",siteNumber={site}'},
            timeout=20,
        )
        if resp.status_code in (404, 410):
            return None
        if resp.status_code != 200:
            raise _DetailRefused(f"HTTP {resp.status_code}")
        items = resp.json()["items"]
    except _DetailRefused:
        raise
    except Exception as e:
        raise _DetailRefused(f"{type(e).__name__}: {e}") from e
    return items[0] if items else None


async def _scrape_async(name: str, seen_urls=frozenset()) -> list[dict]:
    """Read the list, then the details of each new job.

    A failure on the first page raises BoardError. A later failure, or jobs
    whose details could not be read, raise PartialBoard with the jobs read:
    the jobs left out are asked for again on the next run.
    """
    host, site = split_name(name)
    seen = frozenset(seen_urls or ())
    sem = asyncio.Semaphore(1)
    refused: list[str] = []
    failures_in_a_row = 0

    async with httpx.AsyncClient() as client:
        title = await _site_title(client, host, site, name)
        company = _CAREERS_WORDS.sub("", title).strip() or host.split(".")[0]
        listing, partial_error = await _list_jobs(client, host, site, name)

        def job_from(item: dict) -> dict:
            job_id = str(item.get("Id") or "")
            remote = item.get("WorkplaceTypeCode") == "ORA_REMOTE"
            return {
                "title": (item.get("Title") or "").strip(),
                "company": company,
                "url": f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{job_id}",
                "location": _places(item) or ("Remote" if remote else ""),
                "description": "",
                "salary_range": "",
                "source": "oracle_direct",
                "ats_type": "oracle",
                "ats_org": f"{host}/{site}",
                "posting_id": job_id or None,
                "is_remote": remote,
            }

        new = [job_from(item) for item in listing if item.get("Id")]
        new = [j for j in new if j["url"] not in seen]
        to_ask, raw_jobs = choose_to_read(new, _MAX_DETAILS, title_or_place_reason())     # newest first

        async def read(job: dict) -> dict | None:
            nonlocal failures_in_a_row
            async with sem:
                if failures_in_a_row >= _MAX_DETAIL_FAILURES:
                    refused.append("not asked: the site is refusing requests")
                    return None
                try:
                    detail = await _detail(client, host, site, job["posting_id"])
                except _DetailRefused as e:
                    failures_in_a_row += 1
                    refused.append(str(e))
                    return None
                failures_in_a_row = 0
            if detail is None:
                return None
            return {**job, "description": _description(detail), "salary_range": _salary(detail)}

        results = await asyncio.gather(*(read(j) for j in to_ask), return_exceptions=True)

    for r in results:
        if isinstance(r, Exception):
            refused.append(f"{type(r).__name__}: {r}")
        elif r is not None:
            raw_jobs.append(r)
    problems = [partial_error] if partial_error else []
    if refused:
        count = f"{len(refused)} job{'s' if len(refused) != 1 else ''}"
        problems.append(f"could not read {count}, left for the next run (first: {refused[0]})")
    if problems:
        text = "; ".join(problems)
        raise PartialBoard(text if text.startswith("Oracle ") else f"Oracle {name}: {text}", jobs=raw_jobs)
    return raw_jobs


def scrape_oracle(name: str, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    """Every open job of one Oracle Recruiting Cloud career site, classified."""
    label = f"Oracle {name}"
    try:
        raw_jobs = asyncio.run(_scrape_async(name, seen_urls=seen_urls))
    except PartialBoard as e:
        relevant, rejected = classify_read(e.jobs, seen_urls, blacklist, label)
        raise PartialBoard(str(e), relevant=relevant, rejected=rejected) from e
    except BoardError:
        raise
    except Exception as e:
        raise BoardError(f"{label}: {type(e).__name__}: {e}") from e
    return classify_read(raw_jobs, seen_urls, blacklist, label)
