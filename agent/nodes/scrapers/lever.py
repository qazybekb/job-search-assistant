import re

from ._classify import classify_and_filter
from ._errors import BoardError
from ._retry import get as http_get
from ._text import html_to_text


def _content_to_text(content) -> str:
    """List content may be an HTML string (current API) or a list of strings
    (older payloads); convert either to readable text."""
    if isinstance(content, str):
        return html_to_text(content)
    if isinstance(content, (list, tuple)):
        return " ".join(html_to_text(item) for item in content if item)
    return ""


def _posting_text(posting: dict) -> str:
    """Readable text for a posting: plain fields plus list text/content."""
    parts = [posting.get("descriptionPlain", ""), posting.get("additionalPlain", "")]
    for lst in posting.get("lists", []):
        parts.append(lst.get("text", ""))
        parts.append(_content_to_text(lst.get("content", "")))
    return " ".join(p for p in parts if p and p.strip()).strip()


def _parse_salary(posting: dict) -> str:
    all_text = _posting_text(posting)
    match = re.search(r"\$[\d,]+\s*[-\u2013\u2014]\s*\$[\d,]+", all_text)
    return match.group() if match else ""


def scrape_lever(slug: str, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    raw_jobs = []
    try:
        resp = http_get(f"https://api.lever.co/v0/postings/{slug}")
        if resp.status_code != 200:
            raise BoardError(f"Lever {slug}: HTTP {resp.status_code}")
        for posting in resp.json():
            desc = _posting_text(posting)
            raw_jobs.append({
                "title": posting["text"],
                "company": slug,
                "url": posting["hostedUrl"],
                "location": posting.get("categories", {}).get("location", ""),
                "description": desc,
                "salary_range": _parse_salary(posting),
                "source": "lever_direct",
                "ats_type": "lever",
                "ats_org": slug,
                "posting_id": posting["id"],
                "is_remote": False,
            })
    except BoardError:
        raise
    except Exception as e:
        raise BoardError(f"Lever {slug}: {type(e).__name__}: {e}") from e

    return classify_and_filter(raw_jobs, seen_urls, blacklist, f"Lever {slug}")
