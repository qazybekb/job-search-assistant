"""Career pages on Pinpoint (https://<name>.pinpointhq.com).

Pinpoint publishes every open job of a company as one list, for other sites
to show: https://developers.pinpointhq.com/docs/jobs-json-endpoint
"""

from ._classify import classify_and_filter
from ._errors import BoardError
from ._retry import get as http_get
from ._text import html_to_text
from .open_sites import understood

# The parts of a posting, in the order the career page shows them.
_SECTIONS = (
    ("description", None),
    ("key_responsibilities", "key_responsibilities_header"),
    ("skills_knowledge_expertise", "skills_knowledge_expertise_header"),
    ("benefits", "benefits_header"),
)


def _place(location: dict | None) -> str:
    """"Nottingham, PA". Pinpoint gives no country; the place's own name is
    used when it has no city ("Various Locations")."""
    location = location or {}
    parts = [str(location.get(k) or "").strip() for k in ("city", "province")]
    place = ", ".join(dict.fromkeys(p for p in parts if p))
    return place or str(location.get("name") or "").strip()


def _description(job: dict) -> str:
    texts = []
    for key, header in _SECTIONS:
        body = html_to_text(job.get(key))
        if body:
            title = html_to_text(job.get(header)) if header else ""
            texts.append(f"{title} {body}" if title else body)
    return " ".join(texts)


def scrape_pinpoint(name: str, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    """Every open job of one company on Pinpoint.

    ``name`` is "herrs" for herrs.pinpointhq.com, or the whole address when
    the company uses its own, like "careers.example.com". The list gives no
    company name, so ``name`` is shown as the company, whole address included.
    """
    host = name if "." in name else f"{name}.pinpointhq.com"
    raw_jobs = []
    try:
        resp = http_get(f"https://{host}/postings.json", follow_redirects=True)
        if resp.status_code == 404:
            raise BoardError(f"Pinpoint {name}: no career page has this name (HTTP 404)")
        if resp.status_code != 200:
            raise BoardError(f"Pinpoint {name}: HTTP {resp.status_code}")
        try:
            postings = resp.json()["data"]
        except (ValueError, KeyError, TypeError):
            raise BoardError(f"Pinpoint {name}: the answer was not understood (is this a Pinpoint career page?)")
        if not isinstance(postings, list) or not all(isinstance(p, dict) for p in postings):
            raise BoardError(f"Pinpoint {name}: the answer was not understood")
        for job in postings:
            remote = job.get("workplace_type") == "remote"
            # compensation is the pay as the page shows it ("$20.00 - $23.78 / hour"),
            # and the company decides whether it is shown.
            salary = (job.get("compensation") or "") if job.get("compensation_visible") else ""
            raw_jobs.append({
                "title": (job.get("title") or "").strip(),
                "company": name,
                "url": job.get("url") or "",
                "location": _place(job.get("location")) or ("Remote" if remote else ""),
                "description": _description(job),
                "salary_range": salary.strip(),
                "source": "pinpoint_direct",
                "ats_type": "pinpoint",
                "ats_org": name,
                "posting_id": str(job.get("id") or "") or None,
                "is_remote": remote,
            })
        understood(f"Pinpoint {name}", raw_jobs)
    except BoardError:
        raise
    except Exception as e:
        raise BoardError(f"Pinpoint {name}: {type(e).__name__}: {e}") from e

    return classify_and_filter(raw_jobs, seen_urls, blacklist, f"Pinpoint {name}")
