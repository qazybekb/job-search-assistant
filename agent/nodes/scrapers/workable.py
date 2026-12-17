from ._classify import classify_and_filter
from ._errors import BoardError
from ._pace import PACE
from .open_sites import items, understood
from ._retry import get as http_get
from ._text import html_to_text


_GAP = 1.0      # seconds between two requests to www.workable.com


def _places(job: dict) -> str:
    """"Paris, Île-de-France, France", with "; " between several places."""
    places = []
    for loc in job.get("locations") or [job]:
        parts = [loc.get("city"), loc.get("region") or loc.get("state"), loc.get("country")]
        place = ", ".join(dict.fromkeys(p for p in parts if p))
        if place and place not in places:
            places.append(place)
    return "; ".join(places)


def scrape_workable(slug: str, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    """Every open job of one company on Workable (https://apply.workable.com/<slug>)."""
    raw_jobs = []
    try:
        # Every company's page is on www.workable.com: one request at a time for all of them.
        PACE.wait("www.workable.com", _GAP)
        resp = http_get(f"https://www.workable.com/api/accounts/{slug}", params={"details": "true"},
                        follow_redirects=True)
        if resp.status_code != 200:
            raise BoardError(f"Workable {slug}: HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError:
            data = None
        for job in items(f"Workable {slug}", data, "jobs"):
            raw_jobs.append({
                "title": job.get("title", ""),
                "company": slug,
                "url": job.get("url", ""),
                "location": _places(job) or ("Remote" if job.get("telecommuting") else ""),
                "description": html_to_text(job.get("description")),
                "salary_range": "",
                "source": "workable_direct",
                "ats_type": "workable",
                "ats_org": slug,
                "posting_id": str(job.get("shortcode") or "") or None,
                "is_remote": bool(job.get("telecommuting")),
            })
        understood(f"Workable {slug}", raw_jobs)
    except BoardError:
        raise
    except Exception as e:
        raise BoardError(f"Workable {slug}: {type(e).__name__}: {e}") from e

    return classify_and_filter(raw_jobs, seen_urls, blacklist, f"Workable {slug}")
