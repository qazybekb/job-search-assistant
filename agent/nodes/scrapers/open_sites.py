"""Job sites that publish their jobs for anyone to read, without a key.

Each one searches many companies at once with the profile's search_words,
like Indeed. Turn them on in job_sites (search.yaml):

  himalayas   remote jobs worldwide (https://himalayas.app/docs/remote-jobs-api)
  workable    every company that uses Workable (https://jobs.workable.com)
  jobicy      remote jobs (https://jobicy.com/jobs-rss-feed)
  arbeitnow   mostly jobs in Europe (https://www.arbeitnow.com/blog/job-board-api)

They ask to be credited: the job keeps the site's own link, and the dashboard
shows the site's name as the platform. Use them for your own search only and
do not republish their jobs.

Their searches are loose ("data analyst" also finds "Legal Analyst"), so a job
is kept only if its title has more than half of the words of one of your
search words: both of "Data Analyst", two of "AI Product Manager". At most
results_per_search jobs are kept for each search word, the best matches first.
"""

import html
import logging
import math
import re
import time
from datetime import datetime, timezone

from agent.tools.job_filter import title_reject_reason
from agent.tools.location import parse_location
from config.profile import COUNTRY_JOB_SITES, OPEN_JOB_SITES, get_profile

from ._classify import classify_and_filter, title_match
from ._errors import BoardError, PartialBoard
from ._retry import get as http_get
from ._text import html_to_text

logger = logging.getLogger(__name__)

_PAUSE = 1.0                  # seconds between two requests to the same site
_HIMALAYAS_PAGES = 3          # 20 jobs a page, newest first
_ARBEITNOW_PAGES = 5          # 300 jobs a page, newest first
_WORKABLE_PAGES = 10          # 20 jobs a page
_WORKABLE_DAYS = (1, 2, 3, 7, 14, 30)     # the ages its search understands


def best_matches(jobs: list[dict], query: str, limit: int, seen=frozenset()) -> list[dict]:
    """The ``limit`` jobs whose titles match ``query`` best, in their old order for ties.

    A title needs more than half of the query's words. Jobs already seen and
    titles the profile skips (skip_titles) do not use up the limit, so new
    jobs still show when the site lists old ones first.
    """
    scored = [(title_match(query, j["title"]), j) for j in jobs if j.get("url") not in seen]
    good = [(s, j) for s, j in scored if s > 0.5 and not title_reject_reason(j["title"])]
    return [j for _s, j in sorted(good, key=lambda x: -x[0])][:limit]


def items(site: str, data, key: str) -> list:
    """The list ``data[key]``. A changed answer is an error, not "no jobs": only a real empty list is empty."""
    value = data.get(key) if isinstance(data, dict) else None
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        raise BoardError(f"{site}: the answer was not understood (no list of jobs called '{key}')")
    return value


def understood(site: str, jobs: list[dict]) -> None:
    """Jobs came back, but none has a title and an address: the site changed its format."""
    if jobs and not any(j["title"] and j["url"] for j in jobs):
        raise BoardError(f"{site}: the answer was not understood (jobs without a title or an address)")


def _when(value) -> datetime | None:
    """A time from a site: seconds since 1970, or ISO text. None if unreadable."""
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, tz=timezone.utc)
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _recent(value, hours_old: int) -> bool:
    """False only when the job is known to be older than ``hours_old``."""
    t = _when(value)
    return t is None or (datetime.now(timezone.utc) - t).total_seconds() <= hours_old * 3600


def _salary(low, high, currency: str, period: str) -> str:
    """"$90,000 - $120,000". Other currencies keep their code, so a salary in
    euros is not read as a US salary."""
    try:
        amounts = [f"{int(float(v)):,}" for v in (low, high) if v and float(v) > 0]
    except (TypeError, ValueError):
        return ""
    if not amounts:
        return ""
    currency = (currency or "").upper()
    text = " - ".join(f"${a}" if currency == "USD" else a for a in amounts)
    if currency and currency != "USD":
        text += f" {currency}"
    period = (period or "").lower()
    return text if period in {"", "annual", "yearly", "year"} else f"{text} ({period})"


def _job(site: str, *, title, company, url, location, description, salary="", remote=False) -> dict:
    return {
        "title": html.unescape(title or "").strip(), "company": html.unescape(company or "").strip(), "url": url or "",
        "location": location or "", "description": html_to_text(description), "salary_range": salary,
        "source": site, "ats_type": None, "ats_org": None, "posting_id": None, "is_remote": bool(remote),
    }


def _country_code(country: str) -> str | None:
    """"USA" -> "US". None when the text does not name exactly one country."""
    found = parse_location(country or "").countries
    return next(iter(found)) if len(found) == 1 else None


def _where(places: list[str], code: str | None) -> str:
    """The countries a remote job is open to. A long list is shortened to the
    person's own country, so it stays readable and is still recognised."""
    if len(places) <= 4:
        return "; ".join(places) or "Remote"
    own = next((p for p in places if code and _country_code(p) == code), None)
    return f"{own} (and {len(places) - 1} other countries)" if own else f"Remote ({len(places)} countries)"


def _json(site: str, url: str, params: dict) -> dict:
    resp = http_get(url, params=params)
    if resp.status_code != 200:
        raise BoardError(f"{site}: HTTP {resp.status_code}")
    data = resp.json()
    if not isinstance(data, dict):
        raise BoardError(f"{site}: the answer was not understood")
    return data


# Each reader adds the jobs it finds to ``out``, so the jobs read before a
# failure are kept.

def _himalayas(out: list, queries, location, country, hours_old, limit, seen) -> None:
    code = _country_code(country) or _country_code(location)
    for query in queries:
        found = []
        for page in range(1, _HIMALAYAS_PAGES + 1):
            params = {"q": query, "sort": "recent", "page": page}
            if code:
                params["country"] = code
            jobs = items("himalayas", _json("himalayas", "https://himalayas.app/jobs/api/search", params), "jobs")
            page_jobs = []
            for j in jobs:
                if _recent(j.get("pubDate"), hours_old):
                    page_jobs.append(_job(
                        "himalayas", title=j.get("title"), company=j.get("companyName"),
                        # The site's own page for the job (the same address without its tracking part).
                        url=j.get("guid") or j.get("applicationLink"),
                        location=_where(j.get("locationRestrictions") or [], code), description=j.get("description"),
                        salary=_salary(j.get("minSalary"), j.get("maxSalary"), j.get("currency"), j.get("salaryPeriod")),
                        remote=True,
                    ))
            understood("himalayas", page_jobs)
            found += page_jobs
            time.sleep(_PAUSE)
            if len(jobs) < 20 or not any(_recent(j.get("pubDate"), hours_old) for j in jobs):
                break
        out += best_matches(found, query, limit, seen)


def _workable(out: list, queries, location, country, hours_old, limit, seen) -> None:
    days = next((d for d in _WORKABLE_DAYS if d >= math.ceil(hours_old / 24)), None)
    for query in queries:
        found, token = [], None
        for _page in range(_WORKABLE_PAGES):
            params = {"query": query, "location": location}
            if days:
                params["day_range"] = days
            if token:
                params["pageToken"] = token
            data = _json("workable", "https://jobs.workable.com/api/v1/jobs", params)
            jobs = items("workable", data, "jobs")
            page_jobs = []
            for j in jobs:
                if not _recent(j.get("created"), hours_old):
                    continue
                remote = j.get("workplace") == "remote"
                places = [p for p in j.get("locations") or [] if p and p != "TELECOMMUTE"]
                page_jobs.append(_job(
                    "workable", title=j.get("title"), company=(j.get("company") or {}).get("title"), url=j.get("url"),
                    location="; ".join(places) or ("Remote" if remote else ""),
                    description=" ".join(filter(None, (j.get("description"), j.get("requirementsSection")))),
                    remote=remote,
                ))
            understood("workable", page_jobs)
            found += page_jobs
            token = data.get("nextPageToken")
            time.sleep(_PAUSE)
            if not token or sum(j["url"] not in seen for j in found) >= limit * 3:
                break
        out += best_matches(found, query, limit, seen)


def _jobicy(out: list, queries, location, country, hours_old, limit, seen) -> None:
    code = _country_code(country)
    place = re.sub(r"\s+", "-", (country or "").strip().lower())
    for query in queries:
        params = {"count": 100, "tag": query}
        if place:
            params["geo"] = place
        resp = http_get("https://jobicy.com/api/jobs", params=params)
        if resp.status_code == 400 and "geo" in resp.text:
            raise BoardError(f"jobicy: has no jobs for the country '{country}' (indeed_country)")
        if resp.status_code != 200:
            raise BoardError(f"jobicy: HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError:
            data = None
        jobs = items("jobicy", data, "jobs")
        found = []
        for j in jobs:
            if _recent(j.get("pubDate"), hours_old):
                places = [p.strip() for p in str(j.get("jobGeo") or "").split(",") if p.strip()]
                found.append(_job(
                    "jobicy", title=j.get("jobTitle"), company=j.get("companyName"),
                    url=j.get("url"), location=_where(places, code), description=j.get("jobDescription"),
                    salary=_salary(j.get("salaryMin"), j.get("salaryMax"), j.get("salaryCurrency"), j.get("salaryPeriod")),
                    remote=True,
                ))
        understood("jobicy", found)
        out += best_matches(found, query, limit, seen)
        time.sleep(_PAUSE)


def _arbeitnow(out: list, queries, location, country, hours_old, limit, seen) -> None:
    # It has no search: read the newest jobs once and look for the search words here.
    found = []
    for page in range(1, _ARBEITNOW_PAGES + 1):
        jobs = items("arbeitnow", _json("arbeitnow", "https://www.arbeitnow.com/api/job-board-api", {"page": page}), "data")
        recent = [j for j in jobs if _recent(j.get("created_at"), hours_old)]
        page_jobs = []
        for j in recent:
            remote = bool(j.get("remote"))
            page_jobs.append(_job(
                "arbeitnow", title=j.get("title"), company=j.get("company_name"), url=j.get("url"),
                location=j.get("location") or ("Remote" if remote else ""), description=j.get("description"),
                remote=remote,
            ))
        understood("arbeitnow", page_jobs)
        found += page_jobs
        if not jobs or len(recent) < len(jobs) / 2:      # the rest is older
            break
        time.sleep(_PAUSE)
    for query in queries:
        out += best_matches(found, query, limit, seen)


_READERS = {"himalayas": _himalayas, "workable": _workable, "jobicy": _jobicy, "arbeitnow": _arbeitnow}
assert {*_READERS, *COUNTRY_JOB_SITES} == set(OPEN_JOB_SITES)


def scrape_open_site(
    site: str, queries: list[str], location: str, hours_old: int,
    seen_urls: set[str], blacklist: set[str],
) -> tuple[list[dict], list[dict]]:
    """Search one site with every search word. A job found twice counts once."""
    profile = get_profile()
    found: list[dict] = []
    error = None
    try:
        _READERS[site](found, list(queries), location, profile.indeed_country, hours_old, profile.results_per_search,
                       frozenset(seen_urls or ()))
    except BoardError as e:
        error = str(e)
    except Exception as e:
        error = f"{site}: {type(e).__name__}: {e}"
    jobs = list({j["url"]: j for j in reversed(found)}.values())[::-1]
    if error and not jobs:
        raise BoardError(error)
    relevant, rejected = classify_and_filter(jobs, seen_urls, blacklist, site)
    if error:
        raise PartialBoard(error, relevant=relevant, rejected=rejected)
    return relevant, rejected
