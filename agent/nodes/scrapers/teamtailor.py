import re
import xml.etree.ElementTree as ET

from ._classify import classify_and_filter
from ._errors import BoardError
from ._retry import get as http_get
from .open_sites import understood
from ._text import html_to_text

_TT = "{https://teamtailor.com/locations}"
_CAREERS_WORDS = re.compile(r"^(?:jobs|careers?) (?:at|with) |\s+(?:careers?|jobs)$", re.IGNORECASE)


def _text(node, tag: str) -> str:
    found = node.find(tag)
    return (found.text or "").strip() if found is not None else ""


def scrape_teamtailor(name: str, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    """Every job in the RSS feed of one Teamtailor career site.

    ``name`` is "polestar" for polestar.teamtailor.com, or the whole address
    when the company uses its own, like "career.teamtailor.com".
    """
    host = name if "." in name else f"{name}.teamtailor.com"
    raw_jobs = []
    try:
        resp = http_get(f"https://{host}/jobs.rss", follow_redirects=True)
        if resp.status_code != 200:
            raise BoardError(f"Teamtailor {name}: HTTP {resp.status_code}")
        channel = ET.fromstring(resp.content).find("channel")
        if channel is None:
            raise BoardError(f"Teamtailor {name}: the answer was not understood (not a job feed)")
        # A whole address says little about who the company is; the feed's own title does ("Teamtailor").
        company = (_CAREERS_WORDS.sub("", _text(channel, "title")).strip() or name) if "." in name else name
        for item in channel.iter("item"):
            url = _text(item, "link")
            places = []
            for loc in item.iter(f"{_TT}location"):
                parts = [_text(loc, f"{_TT}city") or _text(loc, f"{_TT}name"), _text(loc, f"{_TT}country")]
                place = ", ".join(dict.fromkeys(p for p in parts if p))
                if place and place not in places:
                    places.append(place)
            remote = _text(item, "remoteStatus") == "fully"
            number = re.search(r"/jobs/(\d+)", url)
            raw_jobs.append({
                "title": _text(item, "title"),
                "company": company,
                "url": url,
                "location": "; ".join(places) or ("Remote" if remote else ""),
                "description": html_to_text(_text(item, "description")),
                "salary_range": "",
                "source": "teamtailor_direct",
                "ats_type": "teamtailor",
                "ats_org": name,
                "posting_id": number.group(1) if number else None,
                "is_remote": remote,
            })
        understood(f"Teamtailor {name}", raw_jobs)
    except BoardError:
        raise
    except Exception as e:
        raise BoardError(f"Teamtailor {name}: {type(e).__name__}: {e}") from e

    return classify_and_filter(raw_jobs, seen_urls, blacklist, f"Teamtailor {name}")
