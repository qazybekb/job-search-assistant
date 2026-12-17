import re

from ._classify import classify_and_filter
from ._errors import BoardError
from ._retry import get as http_get


def _parse_salary(offer: dict) -> str:
    """Extract salary from Recruitee offer if available."""
    salary = offer.get("salary", {})
    if not salary:
        return ""
    smin = salary.get("min")
    smax = salary.get("max")
    currency = salary.get("currency", "")
    if smin and smax:
        try:
            return f"{currency} {int(smin):,} - {int(smax):,}".strip()
        except (ValueError, TypeError):
            return f"{currency} {smin} - {smax}".strip()
    return ""


def scrape_recruitee(slug: str, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    raw_jobs = []
    try:
        resp = http_get(
            f"https://{slug}.recruitee.com/api/offers",
        )
        if resp.status_code != 200:
            raise BoardError(f"Recruitee {slug}: HTTP {resp.status_code}")
        for offer in resp.json().get("offers", []):
            loc_parts = []
            if offer.get("city"):
                loc_parts.append(offer["city"])
            if offer.get("country"):
                loc_parts.append(offer["country"])
            raw_desc = offer.get("description", "")
            desc = re.sub(r"<[^>]+>", " ", raw_desc)
            desc = re.sub(r"\s+", " ", desc).strip()

            raw_jobs.append({
                "title": offer.get("title", ""),
                "company": slug,
                "url": offer.get("careers_url", ""),
                "location": ", ".join(loc_parts),
                "description": desc,
                "salary_range": _parse_salary(offer),
                "source": "recruitee_direct",
                "ats_type": "recruitee",
                "ats_org": slug,
                "posting_id": str(offer.get("id", "")),
                "is_remote": offer.get("remote", False),
            })
    except BoardError:
        raise
    except Exception as e:
        raise BoardError(f"Recruitee {slug}: {type(e).__name__}: {e}") from e

    return classify_and_filter(raw_jobs, seen_urls, blacklist, f"Recruitee {slug}")
