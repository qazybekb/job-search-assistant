"""More job sites that publish their jobs openly, with no key and no sign-up.

They add on-site jobs outside technology. Each one is for one country or
city, and is skipped with a message when your search is somewhere else.
Turn them on in job_sites (search.yaml):

  nhs_jobs  the National Health Service in England and Wales: nursing, care,
            finance, data, admin and more (https://www.jobs.nhs.uk). Read
            through the open XML search it offers (its "Self-Serve Job
            Adverts API"), the same search as on its site.
  nyc_jobs  jobs with the City of New York government, from the city's open
            data ("Jobs NYC Postings", https://data.cityofnewyork.us/d/kpav-sd4t)

Each job keeps the site's own link. Use them for your own search only.

Like the other open sites, a job is kept only if its title has more than half
of the words of one of your search words, and at most results_per_search jobs
are kept for each search word, the best matches first.
"""

import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from agent.tools.location import _COUNTRY_ALIASES, parse_location
from config.profile import COUNTRY_JOB_SITES, get_profile

from ._classify import classify_and_filter
from ._errors import BoardError, PartialBoard
from ._retry import get as http_get
from ._text import html_to_text
from .open_sites import _PAUSE, _country_code, _job, _recent, _salary, best_matches, understood


@dataclass(frozen=True)
class Site:
    name: str
    about: str
    countries: tuple[str, ...]      # two-letter codes; empty means worldwide
    home: str


MORE_SITES: dict[str, Site] = {
    "nhs_jobs": Site(
        "nhs_jobs", "Jobs in the National Health Service in England and Wales, nearly all on site: "
        "nursing, care, finance, data, admin and more.", ("GB",), "https://www.jobs.nhs.uk"),
    "nyc_jobs": Site(
        "nyc_jobs", "Jobs with the City of New York government, from the city's open data.",
        ("US",), "https://cityjobs.nyc.gov"),
}

_NHS_PAGE_SIZE = 100        # the most it gives on one page
_NHS_PAGES = 2              # pages read at most for one search word, best matches first
_NYC_PAGE_SIZE = 1000
_NYC_PAGES = 3

# Place names that mean "the whole country" or "anywhere", not a town.
_NOT_A_TOWN = {alias.lower() for alias, _code, _upper in _COUNTRY_ALIASES} | {"remote", "anywhere", "worldwide"}
_COUNTRY_NAMES = {"GB": "the United Kingdom", "US": "the United States"}
_NYC = re.compile(r"\b(new york|nyc|manhattan|brooklyn|queens|bronx|staten island)\b", re.IGNORECASE)


def _town(location: str) -> str:
    """The town part of a location: "Toronto, ON, Canada" -> "Toronto, ON".
    "" when it names only a country, so the whole country is searched."""
    parts = [p.strip() for p in (location or "").split(",") if p.strip()]
    return ", ".join(p for p in parts if p.lower() not in _NOT_A_TOWN)


def _stable(url) -> str:
    """The address without its query part, so it stays the same at every search."""
    parts = urlsplit(str(url or "").strip())
    return f"{parts.scheme}://{parts.netloc}{parts.path}" if parts.scheme and parts.netloc else ""


# ---------------------------------------------------------------------------
# NHS Jobs
# ---------------------------------------------------------------------------

def _nhs_salary(text: str) -> str:
    """"£38000.00 to £46946.00" -> "38,000 - 46,946 GBP". Hourly pay ("£22.27")
    and words ("Negotiable") are kept as written, since the period is not given."""
    text = (text or "").strip()
    amounts = [float(a) for a in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))]
    if amounts and min(amounts) >= 1000:
        return _salary(amounts[0], amounts[1] if len(amounts) > 1 else None, "GBP", "")
    return text


def _nhs_job(v: ET.Element) -> dict:
    def text(tag: str) -> str:
        return (v.findtext(tag) or "").strip()

    places = [p.text.strip() for p in v.iter("location") if p.text and p.text.strip()]
    place = "; ".join(dict.fromkeys(places))
    if "GB" not in parse_location(place).countries:
        place = f"{place} (United Kingdom)" if place else "United Kingdom"
    # The search gives only the first lines of the description. Saying so keeps
    # the model from reading a short text as a poor posting. An empty text stays
    # empty, so the profile's rule for jobs without a description still works.
    description = html_to_text(text("description"))
    if description:
        description += " [NHS Jobs shows only the start of the description.]"
        if text("type"):
            description += f" Contract: {text('type')}."
    return _job("nhs_jobs", title=text("title"), company=text("employer"), url=_stable(text("url")),
                location=place, description=description, salary=_nhs_salary(text("salary")))


def _nhs(out: list, queries, location, hours_old, limit, seen) -> None:
    town = _town(location)
    for query in queries:
        found = []
        for page in range(1, _NHS_PAGES + 1):
            # Its search is loose: "data analyst" finds any job that says "data" or "analyst"
            # anywhere, so sorting by date would bury the good titles. Its own order
            # (best match first) puts them on the first pages.
            params = {"keyword": query, "limit": _NHS_PAGE_SIZE, "page": page}
            if town:
                params["location"] = town
            resp = http_get("https://www.jobs.nhs.uk/api/v1/search_xml", params=params)
            if resp.status_code != 200:
                raise BoardError(f"nhs_jobs: HTTP {resp.status_code}")
            try:
                root = ET.fromstring(resp.content)
            except ET.ParseError:
                root = None
            if root is None or root.tag != "nhsJobs":
                raise BoardError("nhs_jobs: the answer was not understood")
            jobs = root.findall("vacancyDetails")
            # A real empty search says totalResults 0; jobs it does not show mean a changed format.
            total = (root.findtext("totalResults") or "").strip()
            if not jobs and (not total.isdigit() or int(total) > (page - 1) * _NHS_PAGE_SIZE):
                raise BoardError("nhs_jobs: the answer was not understood (no list of jobs)")
            page_jobs = [_nhs_job(v) for v in jobs if _recent(v.findtext("postDate"), hours_old)]
            understood("nhs_jobs", page_jobs)
            found += page_jobs
            time.sleep(_PAUSE)
            if len(jobs) < _NHS_PAGE_SIZE or len(best_matches(found, query, limit, seen)) >= limit:
                break
        out += best_matches(found, query, limit, seen)


# ---------------------------------------------------------------------------
# NYC Jobs (NYC Open Data, https://dev.socrata.com/foundry/data.cityofnewyork.us/kpav-sd4t)
# ---------------------------------------------------------------------------

def _nyc_job(j: dict) -> dict:
    parts = []
    if j.get("residency_requirement"):
        parts.append(f"Residency: {j['residency_requirement']}")
    if str(j.get("title_classification") or "").lower().startswith("competitive"):
        # The model and the student should know: such titles are filled through exams.
        parts.append(f"Civil service title: {j.get('civil_service_title') or ''} ({j['title_classification']}); "
                     "competitive titles are usually filled from a civil service exam list.")
    parts += [j.get("job_description"), j.get("minimum_qual_requirements") and
              f"Minimum qualifications: {j['minimum_qual_requirements']}",
              j.get("preferred_skills") and f"Preferred skills: {j['preferred_skills']}"]
    period = {"annual": "", "hourly": "hourly", "daily": "daily"}.get(str(j.get("salary_frequency") or "").lower(), "")
    where = str(j.get("work_location") or "").strip()
    job_id = str(j.get("job_id") or "").strip()
    return _job(
        "nyc_jobs", title=j.get("business_title") or j.get("civil_service_title"),
        company=f"NYC {str(j.get('agency') or '').title()}".strip(),
        # The city's own job page: this address leads to the posting for this job number.
        url=f"https://cityjobs.nyc.gov/job/{job_id}" if job_id else "",
        # The country rules must see the US: "42 Broadway, N.Y." alone names none.
        location=where if "US" in parse_location(where).countries else ", ".join(filter(None, (where, "New York, NY"))),
        description=" ".join(str(p) for p in parts if p),
        salary=_salary(j.get("salary_range_from"), j.get("salary_range_to"), "USD", period),
    )


def _nyc(out: list, queries, location, hours_old, limit, seen) -> None:
    town = _town(location)
    if town and not _NYC.search(town):
        raise BoardError(f"nyc_jobs: has only jobs with the City of New York, and your location is '{location}'.")
    # It has no search: read the recent jobs once and look for the search words here.
    # Dates have no time of day, so a whole day is counted.
    since = (datetime.now(timezone.utc) - timedelta(hours=hours_old)).date().isoformat()
    found = []
    for page in range(_NYC_PAGES):
        params = {"$where": f"posting_type = 'External' AND posting_date >= '{since}'",
                  "$order": "posting_date DESC, job_id", "$limit": _NYC_PAGE_SIZE, "$offset": page * _NYC_PAGE_SIZE}
        resp = http_get("https://data.cityofnewyork.us/resource/kpav-sd4t.json", params=params)
        if resp.status_code != 200:
            raise BoardError(f"nyc_jobs: HTTP {resp.status_code}")
        try:
            rows = resp.json()
        except ValueError:
            rows = None
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise BoardError("nyc_jobs: the answer was not understood")
        page_jobs = [_nyc_job(r) for r in rows]
        understood("nyc_jobs", page_jobs)
        found += page_jobs
        time.sleep(_PAUSE)
        if len(rows) < _NYC_PAGE_SIZE:
            break
    found = list({j["url"]: j for j in reversed(found)}.values())[::-1]     # one row per job
    for query in queries:
        out += best_matches(found, query, limit, seen)


_READERS = {"nhs_jobs": _nhs, "nyc_jobs": _nyc}
assert set(_READERS) == set(MORE_SITES) == set(COUNTRY_JOB_SITES)


def scrape_more_site(
    site: str, queries: list[str], location: str, hours_old: int,
    seen_urls: set[str], blacklist: set[str],
) -> tuple[list[dict], list[dict]]:
    """Search one site with every search word. A job found twice counts once."""
    info = MORE_SITES[site]
    profile = get_profile()
    code = _country_code(profile.indeed_country)
    if info.countries and code not in info.countries:
        names = " and ".join(_COUNTRY_NAMES.get(c, c) for c in info.countries)
        raise BoardError(f"{site}: has only jobs in {names}, and your country (indeed_country) is "
                         f"'{profile.indeed_country}'. Take it out of job_sites.")
    found: list[dict] = []
    error = None
    try:
        _READERS[site](found, list(queries), location, hours_old, profile.results_per_search, frozenset(seen_urls or ()))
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
