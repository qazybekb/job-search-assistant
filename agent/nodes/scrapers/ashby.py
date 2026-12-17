from ._classify import classify_and_filter
from ._errors import BoardError
from ._retry import get as http_get


def _parse_compensation(job: dict) -> str:
    comp = job.get("compensation")
    if not comp:
        return ""
    summary = comp.get("compensationTierSummary") or ""
    if summary:
        return summary
    for component in comp.get("summaryComponents", []):
        if component.get("compensationType") == "Salary":
            lo = component.get("minValue")
            hi = component.get("maxValue")
            currency = component.get("currencyCode", "USD")
            if lo and hi:
                return f"${lo:,.0f} - ${hi:,.0f} {currency}"
            elif lo:
                return f"${lo:,.0f}+ {currency}"
    return ""


def scrape_ashby(board: str, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    raw_jobs = []
    try:
        resp = http_get(
            f"https://api.ashbyhq.com/posting-api/job-board/{board}",
            params={"includeCompensation": "true"},
        )
        if resp.status_code != 200:
            raise BoardError(f"Ashby {board}: HTTP {resp.status_code}")
        for job in resp.json().get("jobs", []):
            if not job.get("isListed", True):
                continue
            raw_jobs.append({
                "title": job["title"],
                "company": board,
                "url": job["jobUrl"],
                "location": job.get("location", ""),
                "description": job.get("descriptionPlain", ""),
                "salary_range": _parse_compensation(job),
                "source": "ashby_direct",
                "ats_type": "ashby",
                "ats_org": board,
                "posting_id": job["id"],
                "is_remote": job.get("isRemote", False),
            })
    except BoardError:
        raise
    except Exception as e:
        raise BoardError(f"Ashby {board}: {type(e).__name__}: {e}") from e

    return classify_and_filter(raw_jobs, seen_urls, blacklist, f"Ashby {board}")
