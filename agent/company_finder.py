"""Find a company's career page system and add it to companies.yaml.

A company's jobs can be read only when we know which hiring system its career
page uses (Greenhouse, Lever, Workday, ...) and the name it has there. People
rarely know either, so this module works them out from what they have:

  * an address pasted from the browser: the career page or one job;
  * the company's own career page: that one page is read (if its robots.txt
    allows it) and searched for links to a known system;
  * a plain name, like "Stripe": the likely spellings are tried on the
    systems that take a simple name.

Before a company is added its board is read once with the project's own
reader, to count its open jobs and how many pass the person's free filters.
The paid model is never called here.

companies.yaml is changed as text, so every comment and the person's own
layout stay as they were. The result is checked like any profile; if it is
not valid, the old file is put back.

Adding a hiring system means adding one entry to SYSTEMS below.
"""

from __future__ import annotations

import ipaddress
import os
import re
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from html import unescape
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
import yaml

from agent.nodes.scrapers._retry import get as http_get

# Company web sites often refuse the default "python-httpx" name. This one is
# honest and generic: it names no person and no project.
USER_AGENT = "Mozilla/5.0 (compatible; job-search-helper/1.0)"
ROBOTS_NAME = "job-search-helper"
PAUSE = 1.0              # seconds between two requests to the same site
SAMPLE_TITLES = 3

COMPANY_LIST = Path(__file__).resolve().parent.parent / "config" / "company_list.yaml"


class ProbeError(Exception):
    """A system could not be asked (refused, down, or an answer we do not understand)."""


class Refused(ProbeError):
    """The site would not let this tool in just now (a "checking your browser"
    page, a long wait asked for, or HTTP 403/429/503). It may answer at another hour."""

    def __init__(self, reason: str, browser_check: bool = False):
        super().__init__(reason)
        self.browser_check = browser_check


@dataclass(frozen=True)
class Probe:
    """What a light look at one board found: its open jobs, as (title, place)."""
    jobs: tuple[tuple[str, str], ...]
    total: int | None = None  # when the system says how many there are in all (only a page was read)

    @property
    def count(self) -> int:
        return len(self.jobs) if self.total is None else self.total


# ---------------------------------------------------------------------------
# Light looks at a board by name: one request, listing only.
# Each returns None when the system has no board of that name.
# ---------------------------------------------------------------------------

def private_host(host: str) -> bool:
    """True for this computer or a private network: such addresses are never asked."""
    host = (host or "").strip().strip("[]").rstrip(".").lower()
    if not host or host == "localhost" or host.endswith((".localhost", ".local")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # Not a plain address. Numbers in another form ("127.1", "0x7f.1", "2130706433")
        # can still mean this computer, so they are refused too.
        return bool(re.fullmatch(r"(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+)){0,3}", host))
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global


class WrongSite(ProbeError):
    """The company is there, but not a career site of this name; ``board`` is its main site."""

    def __init__(self, reason: str, board: "Board"):
        super().__init__(reason)
        self.board = board


class PrivateAddress(Exception):
    """An address on this computer or a private network: not asked."""


_REDIRECTS = (301, 302, 303, 307, 308)
_MAX_HOPS = 5


def _public_get(url: str, *, timeout: float = 20, **kwargs):
    """GET that follows redirects by hand, refusing any step to a private
    address. Returns (answer, the address it came from)."""
    for _hop in range(_MAX_HOPS + 1):
        host = urlsplit(url).hostname or ""
        if private_host(host):
            raise PrivateAddress(host)
        resp = http_get(url, retries=1, headers={"User-Agent": USER_AGENT}, follow_redirects=False,
                        timeout=timeout, **kwargs)
        location = resp.headers.get("location") if resp.status_code in _REDIRECTS else None
        if not location:
            return resp, url
        url = urljoin(url, location)
        kwargs.pop("params", None)           # the new address carries its own
    raise httpx.TooManyRedirects(f"more than {_MAX_HOPS} redirects")


def _answer(url: str, **kwargs):
    """One GET (redirects followed, never to a private address); ProbeError when it fails."""
    try:
        return _public_get(url, **kwargs)[0]
    except Exception as e:  # noqa: BLE001 - any failure means "could not ask"
        raise ProbeError(f"{type(e).__name__}") from e


def _json_or_none(url: str, **kwargs):
    resp = _answer(url, **kwargs)
    if resp.status_code in (404, 410):
        return None
    if resp.status_code != 200:
        raise ProbeError(f"HTTP {resp.status_code}")
    try:
        return resp.json()
    except ValueError as e:
        raise ProbeError("the answer was not understood") from e


def _probe_greenhouse(name: str) -> Probe | None:
    data = _json_or_none(f"https://boards-api.greenhouse.io/v1/boards/{name}/jobs")
    if data is None:
        return None
    return Probe(tuple((j.get("title") or "", (j.get("location") or {}).get("name") or "")
                       for j in data.get("jobs") or []))


def _probe_ashby(name: str) -> Probe | None:
    data = _json_or_none(f"https://api.ashbyhq.com/posting-api/job-board/{name}")
    if data is None:
        return None
    return Probe(tuple((j.get("title") or "", j.get("location") or "")
                       for j in data.get("jobs") or [] if j.get("isListed", True)))


def _probe_lever(name: str) -> Probe | None:
    data = _json_or_none(f"https://api.lever.co/v0/postings/{name}", params={"mode": "json"})
    if data is None:
        return None
    if not isinstance(data, list):
        raise ProbeError("the answer was not understood")
    return Probe(tuple((j.get("text") or "", (j.get("categories") or {}).get("location") or "") for j in data))


def _probe_rippling(name: str) -> Probe | None:
    data = _json_or_none(f"https://api.rippling.com/platform/api/ats/v1/board/{name}/jobs")
    if data is None:
        return None
    if not isinstance(data, list):
        raise ProbeError("the answer was not understood")
    return Probe(tuple((j.get("name") or "", (j.get("workLocation") or {}).get("label") or "") for j in data))


def _probe_recruitee(name: str) -> Probe | None:
    data = _json_or_none(f"https://{name}.recruitee.com/api/offers")
    if data is None:
        return None
    return Probe(tuple((o.get("title") or "", ", ".join(filter(None, (o.get("city"), o.get("country")))))
                       for o in data.get("offers") or []))


def _probe_workable(name: str) -> Probe | None:
    data = _json_or_none(f"https://www.workable.com/api/accounts/{name}")
    if data is None:
        return None
    return Probe(tuple((j.get("title") or "", ", ".join(filter(None, (j.get("city"), j.get("country")))))
                       for j in data.get("jobs") or []))


def _probe_teamtailor(name: str) -> Probe | None:
    host = name if "." in name else f"{name}.teamtailor.com"
    resp = _answer(f"https://{host}/jobs.rss")
    if resp.status_code in (404, 410):
        return None
    if resp.status_code != 200:
        raise ProbeError(f"HTTP {resp.status_code}")
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError:
        return None          # a web page, not a job feed: no Teamtailor board here
    return Probe(tuple(((i.findtext("title") or "").strip(), "") for i in root.iter("item")))


def _probe_pinpoint(name: str) -> Probe | None:
    host = name if "." in name else f"{name}.pinpointhq.com"
    data = _json_or_none(f"https://{host}/postings.json")
    if data is None:
        return None
    jobs = data.get("data") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        raise ProbeError("the answer was not understood")
    return Probe(tuple(((j.get("title") or "").strip(),
                        ", ".join(filter(None, ((j.get("location") or {}).get(k) for k in ("city", "province")))))
                       for j in jobs))


def _probe_oracle(name: str) -> Probe | None:
    """The first page of the list the career site itself shows, and the total."""
    import asyncio

    from agent.nodes.scrapers import BoardError, oracle

    try:
        host, site = oracle.split_name(name)          # the site keeps its case
    except BoardError as e:
        raise ProbeError(str(e)) from e
    if private_host(host):
        raise ProbeError(f"{host} is on this computer or a private network")

    # Oracle answers a search for a site that does not exist with the jobs of
    # the company's main site, so the site is checked first, as the reader does.
    async def check_site():
        async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}) as client:
            await oracle._site_title(client, host, site, name)

    try:
        asyncio.run(check_site())
    except BoardError as e:
        main = re.search(r"main site is '([^']+)'", str(e))
        if main:
            raise WrongSite(str(e).removeprefix(f"Oracle {name}: "), Board("oracle", f"{host}/{main.group(1)}")) from e
        if "HTTP 404" in str(e):
            return None
        raise ProbeError(str(e).removeprefix(f"Oracle {name}: ")) from e
    except Exception as e:  # noqa: BLE001 - any failure means "could not ask"
        raise ProbeError(type(e).__name__) from e
    time.sleep(PAUSE)
    data = _json_or_none(
        f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions",
        params={"onlyData": "true", "expand": "requisitionList",
                "finder": f"findReqs;siteNumber={site},limit=25,offset=0"})
    if data is None:
        return None
    try:
        search = data["items"][0]
        jobs = search["requisitionList"]
        total = int(search.get("TotalJobsCount") or 0)
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise ProbeError("the answer was not understood") from e
    return Probe(tuple(((j.get("Title") or "").strip(), (j.get("PrimaryLocation") or "").strip()) for j in jobs),
                 total=total)


def _probe_workday(entry: dict) -> Probe | None:
    """The first page of the site's list, and the total, asked the way the reader asks."""
    import asyncio

    from agent.nodes.scrapers import workday

    url = f"https://{entry['company']}.{entry['wd']}.myworkdayjobs.com/wday/cxs/{entry['company']}/{entry['site']}/jobs"

    async def first_page():
        async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}) as client:
            return await workday._ask(workday._Conn(client), "POST", url,
                                      json={"limit": workday._PAGE_SIZE, "offset": 0, "appliedFacets": {}},
                                      headers={"Content-Type": "application/json"}, timeout=30)

    try:
        resp = asyncio.run(first_page())
    except workday._SiteRefuses as e:
        raise Refused(str(e), browser_check="checking your browser" in str(e)) from e
    except Exception as e:  # noqa: BLE001 - any failure means "could not ask"
        raise ProbeError(type(e).__name__) from e
    if resp.status_code in (404, 410):
        return None
    if resp.status_code in (403, 429, 503):
        raise Refused(f"HTTP {resp.status_code}")
    if resp.status_code != 200:
        raise ProbeError(f"HTTP {resp.status_code}")
    try:
        data = resp.json()
        postings = data.get("jobPostings") or []
        total = int(data.get("total") or 0) or len(postings)
    except (ValueError, TypeError, AttributeError) as e:
        raise ProbeError("the answer was not understood") from e
    return Probe(tuple(((j.get("title") or "").strip(), (j.get("locationsText") or "").strip()) for j in postings),
                 total=total)


def _probe_personio(entry: dict) -> Probe | None:
    resp = _answer(f"https://{entry['slug']}.jobs.{entry['domain']}/xml", params={"language": "en"})
    if resp.status_code in (404, 410):
        return None
    if resp.status_code != 200:
        raise ProbeError(f"HTTP {resp.status_code}")
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError:
        return None
    return Probe(tuple(((p.findtext("name") or "").strip(), (p.findtext("office") or "").strip())
                       for p in root.iter("position")))


# ---------------------------------------------------------------------------
# The hiring systems. One entry per system.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class System:
    key: str                  # the list's name in companies.yaml
    label: str                # shown to people
    domain: str               # shown in the "do it by hand" help
    patterns: tuple[str, ...] # matched against "host/path?query" (host in lower case)
    page: str | Callable      # the career page, for people to open: a pattern, or a function of the entry
    reader: str               # the reader in agent.nodes.scrapers
    fields: tuple[str, ...] = ()               # parts of an entry; () means a plain name
    probe: Callable | None = None              # a light look at a board by name
    by_name: bool = False                      # try a plain company name on it
    name_spellings: Callable[[str], list] | None = None   # for systems whose entries have parts
    name_from: str = ""                        # build the name from several parts, like "{host}/{site}"
    own_host: str = ""        # "{name}.teamtailor.com": a name with a dot in it is the company's own address
    marker: str = ""          # text in a page showing the system runs on the company's own address
    key_of: Callable[[str], str] | None = None # two spellings of one name give the same key
    # Its reader asks once more for every job, so reading a big site takes
    # minutes; "add" looks at the first page only.
    one_request_per_job: bool = False


def _oracle_parts(name: str) -> tuple[str, str]:
    from agent.nodes.scrapers import BoardError, oracle

    try:
        return oracle.split_name(name)
    except BoardError:
        return name.strip().lower(), ""


def _oracle_key(name: str) -> str:
    """"EIMY.fa.us6/cx_1" and "eimy.fa.us6.oraclecloud.com/CX_1" are one site."""
    host, site = _oracle_parts(name)
    return f"{host}/{site.lower()}"


def _oracle_page(name: str) -> str:
    host, site = _oracle_parts(name)
    return f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}"


def _personio_spellings(name: str) -> list[dict]:
    return [{"slug": name, "domain": d} for d in ("personio.de", "personio.com")]


_NAME = r"(?P<name>[\w.-]+)"
_LOCALE = r"(?:[a-z]{2}(?:-[a-zA-Z]{2})?/)?"
_NOT_SUBDOMAIN = r"(?!(?:www|app|api|help|support|blog|docs|status|jobs|apply|careers|resources)\.)"

SYSTEMS: dict[str, System] = {s.key: s for s in (
    System(
        "greenhouse", "Greenhouse", "greenhouse.io",
        (r"^(?:job-)?boards(?:\.eu)?\.greenhouse\.io/embed/job_(?:board|app)(?:/js)?\?(?:.*&)?for=" + _NAME,
         r"^(?:job-boards|boards|boards-api)(?:\.eu)?\.greenhouse\.io/v1/boards/" + _NAME,
         r"^(?:job-)?boards(?:\.eu)?\.greenhouse\.io/(?!embed/|v1/)" + _NAME),
        "https://job-boards.greenhouse.io/{name}", "scrape_greenhouse", probe=_probe_greenhouse, by_name=True),
    System(
        "ashby", "Ashby", "ashbyhq.com",
        (r"^jobs\.ashbyhq\.com/(?!api/)(?P<name>[^/?#&]+)",
         r"^api\.ashbyhq\.com/posting-api/job-board/(?P<name>[^/?#&]+)"),
        "https://jobs.ashbyhq.com/{name}", "scrape_ashby", probe=_probe_ashby, by_name=True),
    System(
        "lever", "Lever", "lever.co",
        (r"^jobs\.(?:eu\.)?lever\.co/" + _NAME,
         r"^api\.(?:eu\.)?lever\.co/v0/postings/" + _NAME),
        "https://jobs.lever.co/{name}", "scrape_lever", probe=_probe_lever, by_name=True),
    # Not tried by name: its robots.txt asks programs not to read its API
    # (https://api.smartrecruiters.com/robots.txt). Addresses are still recognised.
    System(
        "smartrecruiters", "SmartRecruiters", "smartrecruiters.com",
        (r"^jobs\.smartrecruiters\.com/oneclick-ui/company/" + _NAME,
         r"^(?:jobs|careers)\.smartrecruiters\.com/(?!oneclick-ui/)" + _NAME,
         r"^api\.smartrecruiters\.com/v1/companies/" + _NAME),
        "https://jobs.smartrecruiters.com/{name}", "scrape_smartrecruiters"),
    System(
        "rippling", "Rippling", "rippling.com",
        (r"^ats\.rippling\.com/" + _LOCALE + r"(?!api/|internal/)(?P<name>[\w-]+)",
         r"^api\.rippling\.com/platform/api/ats/v1/board/(?P<name>[\w-]+)"),
        "https://ats.rippling.com/{name}/jobs", "scrape_rippling", probe=_probe_rippling, by_name=True),
    System(
        "recruitee", "Recruitee", "recruitee.com",
        (r"^" + _NOT_SUBDOMAIN + r"(?P<name>[\w-]+)\.recruitee\.com(?:/|$)",),
        "https://{name}.recruitee.com", "scrape_recruitee", probe=_probe_recruitee, by_name=True),
    System(
        "workable", "Workable", "workable.com",
        (r"^apply\.workable\.com/(?!j/|api/)(?P<name>[\w-]+)",
         r"^(?:www\.)?workable\.com/api/accounts/(?P<name>[\w-]+)",
         r"^" + _NOT_SUBDOMAIN + r"(?P<name>[\w-]+)\.workable\.com(?:/|$)"),
        "https://apply.workable.com/{name}", "scrape_workable", probe=_probe_workable, by_name=True),
    System(
        "teamtailor", "Teamtailor", "teamtailor.com",
        (r"^(?P<name>[\w-]+\.[a-z]{2}\.teamtailor\.com)(?:/|$)",
         r"^" + _NOT_SUBDOMAIN + r"(?P<name>[\w-]+)\.teamtailor\.com(?:/|$)"),
        "https://{host}", "scrape_teamtailor", probe=_probe_teamtailor, by_name=True,
        own_host="{name}.teamtailor.com",
        marker=r"teamtailor-cdn|teamtailor\.com/(?:assets|static)|content=\"Teamtailor"),
    System(
        "pinpoint", "Pinpoint", "pinpointhq.com",
        (r"^" + _NOT_SUBDOMAIN + r"(?P<name>[\w-]+)\.pinpointhq\.com(?:/|$)",),
        "https://{host}", "scrape_pinpoint", probe=_probe_pinpoint, by_name=True,
        own_host="{name}.pinpointhq.com",
        marker=r"pinpoint-production\.s3|app\.pinpointhq\.com|content=\"@pinpointhq\""),
    # The name has two parts, the host and the site: "eimy.fa.us6.oraclecloud.com/CX_1".
    # The site keeps its upper and lower case. Not tried by name: the host cannot be guessed.
    System(
        "oracle", "Oracle", "oraclecloud.com",
        (r"^(?P<host>[a-z0-9-]+\.fa(?:\.[a-z0-9-]+)?\.oraclecloud\.com)/(?i:hcmUI/CandidateExperience)/"
         + _LOCALE + r"(?i:sites)/(?P<site>[\w-]+)",),
        _oracle_page, "scrape_oracle", probe=_probe_oracle, name_from="{host}/{site}", key_of=_oracle_key,
        one_request_per_job=True),
    System(
        "workday", "Workday", "myworkdayjobs.com",
        (r"^[\w-]+\.(?P<wd>wd\d+)\.myworkdayjobs\.com/wday/cxs/(?P<company>[\w-]+)/(?P<site>[\w-]+)",
         r"^(?P<company>[\w-]+)\.(?P<wd>wd\d+)\.myworkdayjobs\.com/" + _LOCALE + r"(?!wday/)(?P<site>[\w-]+)",
         r"^(?P<wd>wd\d+)\.myworkdaysite\.com/" + _LOCALE + r"recruiting/(?P<company>[\w-]+)/(?P<site>[\w-]+)"),
        "https://{company}.{wd}.myworkdayjobs.com/{site}", "scrape_workday", fields=("company", "wd", "site"),
        probe=_probe_workday, one_request_per_job=True),
    System(
        "personio", "Personio", "jobs.personio.de",
        (r"^(?P<slug>[\w-]+)\.jobs\.(?P<domain>personio\.(?:de|com))(?:/|$)",),
        "https://{slug}.jobs.{domain}", "scrape_personio", fields=("slug", "domain"),
        probe=_probe_personio, by_name=True, name_spellings=_personio_spellings),
)}


# ---------------------------------------------------------------------------
# Boards
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Board:
    system: str
    value: object             # a plain name, or a dict with the system's fields

    @property
    def label(self) -> str:
        return SYSTEMS[self.system].label

    @property
    def name(self) -> str:
        """What people call it: the name, or the company part."""
        if isinstance(self.value, dict):
            v = self.value
            return f"{v['company']} ({v['site']})" if self.system == "workday" else v.get("slug", str(v))
        return str(self.value)

    @property
    def address(self) -> str:
        v = self.value
        if callable(SYSTEMS[self.system].page):
            return SYSTEMS[self.system].page(v)
        if isinstance(v, dict):
            return SYSTEMS[self.system].page.format(**v)
        own = SYSTEMS[self.system].own_host
        host = v if "." in v or not own else own.format(name=v)
        return SYSTEMS[self.system].page.format(name=v, host=host)

    def same_as(self, other: "Board") -> bool:
        return self.system == other.system and same_entry(self.system, self.value, other.value)


def same_entry(system: str, a, b) -> bool:
    """Two entries name the same board (case does not matter)."""
    if isinstance(a, dict) or isinstance(b, dict):
        if not (isinstance(a, dict) and isinstance(b, dict)):
            return False
        keys = ("company", "site") if system == "workday" else ("slug",)
        return all(str(a.get(k) or "").lower() == str(b.get(k) or "").lower() for k in keys)
    system_row = SYSTEMS.get(system)
    if system_row and system_row.key_of:
        return system_row.key_of(str(a)) == system_row.key_of(str(b))
    a, b = str(a).strip().lower(), str(b).strip().lower()
    own = system_row.own_host if system_row else ""
    if own:
        a = a if "." in a else own.format(name=a)
        b = b if "." in b else own.format(name=b)
    return a == b


def _split(address: str) -> tuple[str, str, dict]:
    """("host/path?query" with the host in lower case, host, query values)."""
    text = address.strip().strip("<>\"'")
    if not re.match(r"^[a-z][a-z0-9+.-]*://", text, re.I):
        text = "https://" + text.lstrip("/")
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    path = unquote(parts.path or "/")
    query = f"?{parts.query}" if parts.query else ""
    return f"{host}{path}{query}", host, parse_qs(parts.query)


def recognise(address: str) -> Board | None:
    """The board an address belongs to, or None when it is not a known system."""
    where, _host, _query = _split(address)
    for system in SYSTEMS.values():
        for pattern in system.patterns:
            m = re.match(pattern, where)
            if not m:
                continue
            parts = {k: v for k, v in m.groupdict().items() if v}
            if system.fields:
                if all(parts.get(f) for f in system.fields):
                    return Board(system.key, {f: parts[f] for f in system.fields})
            elif system.name_from:
                try:
                    return Board(system.key, system.name_from.format(**parts))
                except KeyError:
                    continue
            elif parts.get("name"):
                return Board(system.key, parts["name"].strip())
    return None


# Job sites and social sites show other companies' jobs: their addresses are
# never a company's career page. Any subdomain and country ending counts
# (uk.indeed.com, indeed.co.uk, builtinnyc.com).
_JOB_SITES = {
    "linkedin", "indeed", "glassdoor", "ziprecruiter", "google", "joinhandshake", "handshake", "monster",
    "simplyhired", "dice", "wellfound", "angel", "careerbuilder", "snagajob", "jooble", "adzuna", "talent",
    "totaljobs", "reed", "stepstone", "xing", "otta", "welcometothejungle", "himalayas", "remoteok",
    "weworkremotely", "jobicy", "arbeitnow", "usajobs", "idealist", "facebook", "instagram", "twitter", "x",
    "tiktok", "youtube", "reddit", "lnkd", "jobright", "hiringcafe", "levels",
}
_JOB_SITE_PREFIXES = ("builtin",)


def job_site(address: str) -> str | None:
    """The job site an address belongs to ("LinkedIn"), or None."""
    _where, host, _query = _split(address)
    if host == "jobs.workable.com":            # Workable's search of all companies
        return "jobs.workable.com"
    for label in host.split(".")[:-1]:         # the last part is the country or .com
        if label in _JOB_SITES or label.startswith(_JOB_SITE_PREFIXES):
            return host.removeprefix("www.")
    return None


_TEST_WORDS = re.compile(
    r"(?:^|[\W_])(?:test|testing|demo|sandbox|sample|example|dummy|fake|staging|bug ?bash|placeholder)(?:$|[\W_\d])",
    re.I)
FEW_JOBS = 10        # a one-word name with fewer open jobs than this is checked by the person first


def doubt(found: "Found", typed: str) -> str:
    """Why a single match for a typed name may be another company ("" if none).

    Cheap signs only: a test board, or a one-word name (Atlas, Nova) found on
    a small board, which many unrelated companies could share.
    """
    test_titles = sum(bool(_TEST_WORDS.search(t)) for t in found.titles)
    if _TEST_WORDS.search(found.board.name) or (found.titles and test_titles * 2 >= len(found.titles)):
        return "it looks like a test board, not a real career page"
    if len(re.findall(r"[a-z0-9]+", typed.lower())) == 1 and found.jobs < FEW_JOBS:
        return (f"\"{typed}\" is a single word and this board has only {found.jobs} open jobs, "
                "so it may be another company with the same name")
    return ""


def looks_like_address(text: str) -> bool:
    text = text.strip()
    return bool(re.match(r"^[a-z]+://", text, re.I)) or (" " not in text and bool(re.search(r"\.[a-z]{2,}(?:[/:?#]|$)", text, re.I)))


# ---------------------------------------------------------------------------
# The company's own career page
# ---------------------------------------------------------------------------

_URL_RE = re.compile(r"(?:https?:)?//[a-z0-9.-]+\.[a-z]{2,}[^\s\"'<>()\\]*", re.I)
_PREFIXES = {"www", "careers", "career", "jobs", "job", "join", "work", "apply", "about"}
_SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu"}


@dataclass
class PageResult:
    boards: list[Board] = field(default_factory=list)
    problem: str = ""         # why the page could not be read or searched


def name_guesses(host: str) -> list[str]:
    """"careers.acme-foods.co.uk" -> ["acme-foods", "acmefoods"]."""
    labels = [x for x in host.lower().split(".") if x]
    while len(labels) > 2 and labels[0] in _PREFIXES:
        labels.pop(0)
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        labels = labels[:-2]
    else:
        labels = labels[:-1]
    if not labels:
        return []
    main = labels[-1]
    return list(dict.fromkeys([main, main.replace("-", "")]))


def _robots_allow(url: str) -> bool | None:
    """True or False from the site's robots.txt; None when it could not be read."""
    parts = urlsplit(url)
    robots = f"{parts.scheme}://{parts.netloc}/robots.txt"
    try:
        resp, _where = _public_get(robots, timeout=10)
    except Exception:  # noqa: BLE001 - a private address on the way included
        return None
    parser = RobotFileParser()
    if resp.status_code in (401, 403):
        return False
    if resp.status_code >= 400:
        return True          # no robots.txt: nothing is asked of us
    parser.parse(resp.text.splitlines())
    return parser.can_fetch(ROBOTS_NAME, url)


def _embedded_job(system: str, guesses: list[str], job_id: str) -> Board | None:
    """A job shown inside the company's own site (?gh_jid=, ?ashby_jid=): try the
    names the site's address suggests and keep the one that has this very job."""
    for i, name in enumerate(guesses):
        if i:
            time.sleep(PAUSE)
        try:
            if system == "greenhouse":
                resp = _answer(f"https://boards-api.greenhouse.io/v1/boards/{name}/jobs/{job_id}")
                if resp.status_code == 200:
                    return Board("greenhouse", name)
            else:
                found = _json_or_none(f"https://api.ashbyhq.com/posting-api/job-board/{name}")
                if found and any(str(j.get("id")) == job_id for j in found.get("jobs") or []):
                    return Board("ashby", name)
        except ProbeError:
            continue
    return None


def boards_in_html(html: str) -> list[Board]:
    """Every board a page links to or embeds, once each."""
    text = unescape(html).replace("\\/", "/")
    found: list[Board] = []
    for m in _URL_RE.finditer(text):
        board = recognise(m.group(0))
        if board and not any(board.same_as(b) for b in found):
            found.append(board)
    return found


def _own_address_boards(html: str, host: str) -> list[Board]:
    """A system running on the company's own address (jobs.acme.com), shown by
    a mark in the page and confirmed by asking that address for its jobs."""
    found = []
    for system in SYSTEMS.values():
        if not (system.marker and re.search(system.marker, html, re.I)):
            continue
        try:
            if system.probe is None or system.probe(host) is not None:
                found.append(Board(system.key, host))
        except ProbeError:
            continue
    return found


PRIVATE = ("{host} is on this computer or a private network, not a company's public career page, "
           "so it was not read.")


def find_on_page(address: str) -> PageResult:
    """Read one page of the company's own site and look for a known system."""
    where, host, query = _split(address)
    url = "https://" + where
    if private_host(host):
        return PageResult(problem=PRIVATE.format(host=host))
    guesses = name_guesses(host)
    for key, system in (("gh_jid", "greenhouse"), ("ashby_jid", "ashby")):
        if query.get(key):
            board = _embedded_job(system, guesses, query[key][0])
            if board:
                return PageResult([board])
    allowed = _robots_allow(url)
    if allowed is False:
        return PageResult(problem=f"{host} asks programs not to read this page (its robots.txt), so it was not read.")
    try:
        resp, final_url = _public_get(url, timeout=15)
    except PrivateAddress as e:
        return PageResult(problem=f"{host} sends programs on to {e}, an address on this computer or a private "
                                  "network, so it was not followed.")
    except Exception as e:  # noqa: BLE001
        return PageResult(problem=f"{host} could not be reached ({type(e).__name__}).")
    final = recognise(final_url)
    if final:
        return PageResult([final])
    if resp.status_code != 200:
        return PageResult(problem=f"{host} answered HTTP {resp.status_code}, so the page could not be read.")
    boards = boards_in_html(resp.text)
    if not boards:
        boards = _own_address_boards(resp.text, (urlsplit(final_url).hostname or host).lower())
    if not boards:
        return PageResult(problem=f"No link to a hiring system this tool can read was found on {host}.")
    return PageResult(boards)


# ---------------------------------------------------------------------------
# A plain company name
# ---------------------------------------------------------------------------

_SUFFIXES = {"inc", "llc", "ltd", "limited", "gmbh", "ag", "plc", "corp", "corporation", "co", "company", "group",
             "sa", "se", "bv", "the"}


def spellings(name: str) -> list[str]:
    """"Capital One, Inc." -> ["capitalone", "capital-one"]. At most three."""
    words = re.findall(r"[a-z0-9]+", name.lower().replace("&", " and "))
    core = [w for w in words if w not in _SUFFIXES] or words
    if not core:
        return []
    no_and = [w for w in core if w != "and"] or core
    out = ["".join(no_and), "".join(core), "-".join(core)]
    return list(dict.fromkeys(s for s in out if s))[:3]


@dataclass
class Found:
    board: Board
    jobs: int
    titles: list[str]
    places: list[str]


@dataclass
class NameResult:
    found: list[Found] = field(default_factory=list)      # boards with open jobs
    empty: list[Board] = field(default_factory=list)      # boards with none open now
    could_not_ask: list[str] = field(default_factory=list)


def _tidy(text) -> str:
    return " ".join(str(text or "").split())


def _look(system: System, name: str) -> tuple[list[Found], list[Board], list[str]]:
    found, empty, failed = [], [], []
    values = system.name_spellings(name) if system.name_spellings else [name]
    for i, value in enumerate(values):
        if i:
            time.sleep(PAUSE)
        try:
            probe = system.probe(value)
        except ProbeError as e:
            failed.append(f"{system.label} ({e})")
            continue
        if probe is None:
            continue
        board = Board(system.key, value)
        if not probe.count:
            empty.append(board)
            continue
        found.append(_found(board, probe))
        break
    return found, empty, failed


def _found(board: Board, probe: Probe) -> Found:
    titles = [_tidy(t) for t, _p in probe.jobs if _tidy(t)][:SAMPLE_TITLES]
    # One job may list several places ("New York, NY; Pittsburgh, PA"): count each once.
    each = (_tidy(part) for _t, p in probe.jobs for part in re.split(r"[;|]", str(p or "")))
    places = list(dict.fromkeys(p for p in each if p))[:SAMPLE_TITLES]
    return Found(board, probe.count, titles, places)


def look_at(board: Board) -> Found | None:
    """One light request: the board's total and a few titles, or None when
    nothing answers at its address. Raises ProbeError (Refused when the site
    would not let this tool in)."""
    probe = SYSTEMS[board.system].probe(board.value)
    return None if probe is None else _found(board, probe)


def search_name(name: str) -> NameResult:
    """Try the likely spellings of a name on every system that takes a simple name.

    Each system is asked in its own thread, its spellings one after another
    with a pause, so no site gets more than one request a second.
    """
    result = NameResult()
    systems = [s for s in SYSTEMS.values() if s.by_name and s.probe]
    tries = spellings(name)
    if not tries:
        return result

    def per_system(system: System):
        found, empty, failed = [], [], []
        for i, spelling in enumerate(tries):
            if i:
                time.sleep(PAUSE)
            f, e, x = _look(system, spelling)
            found += f
            empty += e
            failed += x
        return found, empty, failed

    with ThreadPoolExecutor(max_workers=len(systems)) as pool:
        for found, empty, failed in pool.map(per_system, systems):
            for f in found:
                if not any(f.board.same_as(g.board) for g in result.found):
                    result.found.append(f)
            result.empty += [b for b in empty if not any(b.same_as(c) for c in result.empty)]
            result.could_not_ask += [x for x in failed if x not in result.could_not_ask]
    result.found.sort(key=lambda f: -f.jobs)
    return result


# ---------------------------------------------------------------------------
# Reading a board with the project's own reader (free filters only)
# ---------------------------------------------------------------------------

@dataclass
class Reading:
    jobs: int = 0             # open jobs read
    passed: int = 0           # of those, how many pass the person's free filters
    titles: list[str] = field(default_factory=list)
    error: str = ""           # set when the board could not be read
    partial: bool = False     # read only in part (the numbers are what was read)


def check_board(board: Board) -> Reading:
    """Is the board still there, and how many jobs does it have? One light
    request where the system allows it; otherwise the project's reader."""
    system = SYSTEMS[board.system]
    if system.probe is None:
        return read_board(board)
    try:
        probe = system.probe(board.value)
    except ProbeError as e:
        return Reading(error=f"{system.label} {board.name}: {e}")
    if probe is None:
        return Reading(error=f"{system.label} {board.name}: no career page has this name any more")
    return Reading(jobs=probe.count, passed=probe.count, titles=[t for t, _p in probe.jobs[:SAMPLE_TITLES]])


def read_board(board: Board, skip_companies=frozenset()) -> Reading:
    """Read the whole board once, as a search would, and apply the free filters.

    Runs inside deferred_classification, so the language model is not asked.
    """
    from agent.nodes import scrapers
    from agent.nodes.scrapers._classify import deferred_classification

    reader = getattr(scrapers, SYSTEMS[board.system].reader)
    out = Reading()
    with deferred_classification():
        try:
            passed, rejected = reader(board.value, set(), set(skip_companies))
        except scrapers.PartialBoard as e:
            passed, rejected = e.relevant, e.rejected
            out.error, out.partial = str(e), True
        except scrapers.BoardError as e:
            out.error = str(e)
            return out
        except Exception as e:  # noqa: BLE001 - a bug in one reader must not stop the command
            out.error = f"{type(e).__name__}: {e}"
            return out
    out.jobs = len(passed) + len(rejected)
    out.passed = len(passed)
    out.titles = [_tidy(j.get("title")) for j in (passed or rejected)[:SAMPLE_TITLES]]
    return out


# ---------------------------------------------------------------------------
# companies.yaml, changed as text
# ---------------------------------------------------------------------------

class CompaniesFileError(Exception):
    """companies.yaml could not be changed; it was left as it was."""


def yaml_scalar(text: str) -> str:
    """A name as YAML reads it back unchanged: plain when safe, else in quotes."""
    text = str(text)
    if re.fullmatch(r"[A-Za-z0-9][\w.\-/]*", text):
        try:
            if yaml.safe_load(text) == text:
                return text
        except yaml.YAMLError:
            pass
    return "'" + text.replace("'", "''") + "'"


def entry_text(board: Board) -> str:
    if isinstance(board.value, dict):
        inner = ", ".join(f"{k}: {yaml_scalar(board.value[k])}" for k in SYSTEMS[board.system].fields)
        return "{" + inner + "}"
    return yaml_scalar(board.value)


def _split_comment(rest: str) -> tuple[str, str]:
    """("value", "  # comment") from the text after "key:"."""
    quote = ""
    for i, ch in enumerate(rest):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (i == 0 or rest[i - 1] in " \t"):
            j = i
            while j > 0 and rest[j - 1] in " \t":
                j -= 1
            return rest[:j], rest[j:]
    return rest, ""


def _flow_list(text: str, start: int) -> tuple[int, int]:
    """For the "[" at ``start``: the index of its "]" (-1 when missing), and
    the index just after the list's last entry (comments and spaces skipped)."""
    depth, quote, last = 0, "", start + 1
    i = start
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = ""
            last = i + 1
        elif ch == "#" and text[i - 1] in " \t\n":
            while i < len(text) and text[i] != "\n":       # a comment, to the end of its line
                i += 1
            continue
        elif ch in "'\"" and text[:i].rstrip(" \t\n")[-1:] in ("[", "{", ",", ":"):
            quote = ch                                     # a quoted name starts here
            last = i + 1
        elif ch in "[{":
            depth += 1
            if i != start:
                last = i + 1
        elif ch in "]}":
            depth -= 1
            if depth == 0:
                return (i if ch == "]" else -1), last
            last = i + 1
        elif not ch.isspace():
            last = i + 1
        i += 1
    return -1, last


def _add_to_flow(text: str, offset: int, key: str, item: str) -> str:
    close, last = _flow_list(text, offset)
    if close < 0:
        raise CompaniesFileError(f"the list '{key}' has a '[' without its ']'.")
    if not text[offset + 1:close].strip():        # "[]" or "[ ]"
        return text[:offset + 1] + item + text[close:]
    if last == offset + 1:                        # empty, with a comment inside
        return text[:offset + 1] + item + text[offset + 1:]
    sep = " " if text[last - 1] == "," else ", "
    return text[:last] + sep + item + text[last:]


def add_entry_to_text(text: str, key: str, item: str) -> str:
    """Add one entry to the list ``key`` in the text of companies.yaml.

    Keeps the list's own style: "[]" and "[a, b]" stay as they are written
    (on one line or several), a list of "- " lines gets a new line with the
    same indent, and a missing list is added at the end of the file. The
    list's name may be in quotes. Everything else is left as it was.
    """
    lines = text.split("\n")
    name = re.escape(key)
    key_re = re.compile(rf"^(?P<key>{name}|\"{name}\"|'{name}')[ \t]*:(?P<rest>.*)$")
    found = [i for i, line in enumerate(lines) if key_re.match(line)]
    if not found:
        body = text if text.endswith("\n") or not text else text + "\n"
        gap = "" if not body or body.endswith("\n\n") else "\n"
        return f"{body}{gap}{key}:\n  - {item}\n"
    i = found[-1]           # YAML keeps the last of two equal keys
    match = key_re.match(lines[i])
    written_key, rest = match.group("key"), match.group("rest")
    value, comment = _split_comment(rest)
    stripped = value.strip()
    line_start = sum(len(line) + 1 for line in lines[:i])

    if stripped.startswith("["):
        return _add_to_flow(text, line_start + len(lines[i]) - len(rest) + value.index("["), key, item)
    if stripped in ("~", "null", "Null", "NULL"):
        lines[i] = f"{written_key}: [{item}]{comment}"
        return "\n".join(lines)
    if stripped:
        if stripped.startswith(("{", "|", ">", "&", "*", "!")):
            raise CompaniesFileError(f"'{key}' is not written as a list, so it was not changed.")
        lines[i] = f"{written_key}: [{stripped}, {item}]{comment}"
        return "\n".join(lines)

    # A list over several lines (or nothing yet): find where it ends.
    last_content, indent = i, None
    for j in range(i + 1, len(lines)):
        line = lines[j]
        bare = line.strip()
        if not bare or bare.startswith("#"):
            continue
        if last_content == i and line[0].isspace() and bare.startswith("["):
            # "key:" with its "[...]" on the next line
            return _add_to_flow(text, sum(len(x) + 1 for x in lines[:j]) + line.index("["), key, item)
        if not line[0].isspace() and not bare.startswith("-"):
            break           # the next setting
        if bare.startswith("-") and indent is None:
            indent = len(line) - len(line.lstrip())
        last_content = j
    pad = " " * (2 if indent is None else indent)
    lines.insert(last_content + 1, f"{pad}- {item}")
    return "\n".join(lines)


def _settings(text: str) -> tuple[dict, set[str]]:
    """The file's settings, and the names written twice (YAML keeps only the last)."""
    node = yaml.compose(text)
    names = [k.value for k, _v in node.value] if isinstance(node, yaml.MappingNode) else []
    twice = {n for n in names if names.count(n) > 1}
    return yaml.safe_load(text) or {}, twice


def _as_list(value) -> list:
    if value is None or value == "":
        return []
    return list(value) if isinstance(value, list) else [value]


def unexpected_change(old_text: str, new_text: str, added: list[Board]) -> str:
    """What changed between the two texts besides the new entries ("" when nothing did)."""
    try:
        old, old_twice = _settings(old_text)
        new, new_twice = _settings(new_text)
    except yaml.YAMLError:
        return "the result could not be read as YAML"
    if not isinstance(new, dict):
        return "the result is not a list of settings"
    for name in sorted(new_twice - old_twice):
        return f"the list name '{name}' would appear twice, and the first one would be ignored"
    new_entries: dict[str, list] = {}
    for board in added:
        new_entries.setdefault(board.system, []).append(yaml.safe_load(entry_text(board)))
    for name in sorted(set(old) | set(new) | set(new_entries), key=str):
        if name in new_entries:
            expected = _as_list(old.get(name)) + new_entries[name]
            if _as_list(new.get(name)) != expected:
                return f"the list '{name}' would not keep its old entries plus only the new ones"
        elif name not in new:
            return f"the setting '{name}' would be lost"
        elif name not in old or new[name] != old[name]:
            return f"the setting '{name}' would change"
    return ""


def _read_raw(path: Path) -> tuple[bytes, str, str, bool]:
    """(bytes, text with "\\n" line ends, the file's line end, had a BOM)."""
    raw = path.read_bytes() if path.exists() else b""
    text = raw.decode("utf-8")
    bom = text.startswith("﻿")
    if bom:
        text = text[1:]
    newline = "\r\n" if "\r\n" in text else "\n"
    return raw, text.replace("\r\n", "\n"), newline, bom


def _write_safely(path: Path, data: bytes) -> None:
    """Write to a temporary file next to it, then swap it in, so a crash never
    leaves half a file."""
    fd, tmp = tempfile.mkstemp(prefix=".companies-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def current_entries(folder: Path) -> dict:
    """The lists in companies.yaml as written ({} when the file is missing)."""
    from config.profile import COMPANIES_FILE

    path = folder / COMPANIES_FILE
    if not path.exists():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        raise CompaniesFileError(f"{COMPANIES_FILE} cannot be read: {e}") from e
    if not isinstance(data, dict):
        raise CompaniesFileError(f"{COMPANIES_FILE} must be a list of settings written as 'name: value'.")
    return data


def already_listed(board: Board, entries: dict) -> bool:
    listed = entries.get(board.system) or []
    if not isinstance(listed, list):
        listed = [listed]
    return any(same_entry(board.system, board.value, x) for x in listed if x is not None)


def add_boards(folder: Path, boards: list[Board]) -> tuple[list[Board], list[Board]]:
    """Add the boards not yet in companies.yaml. Returns (added, already there).

    Raises CompaniesFileError, with the old file back in place, when the
    result would not be a valid profile.
    """
    from config.profile import COMPANIES_FILE, validate_profile

    path = folder / COMPANIES_FILE
    entries = current_entries(folder)
    added, already = [], []
    for board in boards:
        if already_listed(board, entries) or any(board.same_as(b) for b in added):
            already.append(board)
        else:
            added.append(board)
    if not added:
        return added, already

    def company_errors() -> set[str]:
        _profile, problems = validate_profile(folder)
        return {str(p) for p in problems if not p.warning and p.file == COMPANIES_FILE}

    before = company_errors()
    raw, old_text, newline, bom = _read_raw(path)
    text = old_text
    for board in added:
        text = add_entry_to_text(text, board.system, entry_text(board))
    by_hand = "\n".join(f"    {b.system}:  - {entry_text(b)}" for b in added)
    # The whole file is compared, before anything is written: only the new entries may differ.
    change = unexpected_change(old_text, text, added)
    if change:
        raise CompaniesFileError(
            f"{COMPANIES_FILE} was not changed: adding to it the way it is written would change more than the\n"
            f"new entries ({change}). Add them by hand instead, in the list named before each:\n{by_hand}")
    data = ("﻿" if bom else "") + text.replace("\n", newline)
    _write_safely(path, data.encode("utf-8"))

    # Read back from the disk: the same check, and the project's own check of the profile.
    _raw, written, _nl, _bom = _read_raw(path)
    change = unexpected_change(old_text, written, added)
    new_errors = company_errors() - before
    if change or new_errors:
        if raw:
            _write_safely(path, raw)
        else:
            path.unlink(missing_ok=True)
        why = change or "; ".join(sorted(new_errors))
        raise CompaniesFileError(f"{COMPANIES_FILE} was not changed, because the result would not be valid: {why}")
    return added, already


# ---------------------------------------------------------------------------
# The starter list (config/company_list.yaml)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Suggestion:
    name: str
    board: Board
    fields: tuple[str, ...]
    places: tuple[str, ...]
    jobs: int
    checked: str


@dataclass(frozen=True)
class CompanyList:
    fields: dict              # key -> description
    companies: tuple[Suggestion, ...]

    def in_field(self, key: str) -> list[Suggestion]:
        return [c for c in self.companies if key in c.fields]

    def field_key(self, text: str) -> str | None:
        """The field meant by "health", "Finance and banking", ...: None when unclear."""
        word = re.sub(r"[^a-z]+", " ", text.lower()).strip()
        if word in self.fields:
            return word
        hits = [k for k, desc in self.fields.items()
                if k.startswith(word) or word in desc.lower()]
        return hits[0] if len(hits) == 1 else None


def load_company_list(path: Path = COMPANY_LIST) -> CompanyList:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    fields = {str(k): str(v) for k, v in (data.get("fields") or {}).items()}
    companies = []
    for raw in data.get("companies") or []:
        system = raw["system"]
        board = raw["board"]
        value = {k: str(board[k]) for k in SYSTEMS[system].fields} if SYSTEMS[system].fields else str(board)
        companies.append(Suggestion(
            name=str(raw["name"]), board=Board(system, value),
            fields=tuple(raw.get("fields") or ()), places=tuple(raw.get("places") or ()),
            jobs=int(raw.get("jobs") or 0), checked=str(raw.get("checked") or ""),
        ))
    return CompanyList(fields, tuple(companies))


def today() -> str:
    return date.today().isoformat()
