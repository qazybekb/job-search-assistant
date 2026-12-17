import logging
import re
from html import unescape

from ._classify import classify_and_filter
from ._errors import BoardError
from ._retry import get as http_get

logger = logging.getLogger(__name__)


def _parse_salary(content: str) -> str:
    decoded = unescape(unescape(content))
    match = re.search(r'<div class="pay-range">(.*?)</div>', decoded)
    if not match:
        return ""
    text = re.sub(r"<[^>]+>", " ", match.group(1))
    text = unescape(text).strip()
    return re.sub(r"\s+", " ", text)


def scrape_greenhouse(token: str, seen_urls: set[str], blacklist: set[str]) -> tuple[list[dict], list[dict]]:
    raw_jobs = []
    try:
        resp = http_get(
            f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true",
        )
        if resp.status_code != 200:
            raise BoardError(f"Greenhouse {token}: HTTP {resp.status_code}")
        for job in resp.json().get("jobs", []):
            content = job.get("content", "")
            salary = _parse_salary(content)
            desc = re.sub(r"<[^>]+>", " ", unescape(unescape(content)))
            desc = re.sub(r"\s+", " ", desc).strip()
            raw_jobs.append({
                "title": job["title"],
                "company": token,
                "url": job["absolute_url"],
                "location": job.get("location", {}).get("name", ""),
                "description": desc,
                "salary_range": salary,
                "source": "greenhouse_direct",
                "ats_type": "greenhouse",
                "ats_org": token,
                "posting_id": str(job["id"]),
                "is_remote": False,
            })
    except BoardError:
        raise
    except Exception as e:
        raise BoardError(f"Greenhouse {token}: {type(e).__name__}: {e}") from e

    return classify_and_filter(raw_jobs, seen_urls, blacklist, f"Greenhouse {token}")


# Standard fields to skip (already filled by name/email/resume upload)
_STANDARD_FIELDS = {"first_name", "last_name", "email", "phone", "resume", "resume_text", "cover_letter"}


def _normalize_greenhouse_questions(raw_questions: list[dict]) -> list[dict]:
    """Convert Greenhouse API question format to canonical form_questions format."""
    normalized = []
    for q in raw_questions:
        label = q.get("label", "").strip()
        required = q.get("required", False)
        for field in q.get("fields", []):
            name = field.get("name", "")
            if name in _STANDARD_FIELDS:
                continue
            ftype = field.get("type", "input_text")
            options = []
            for v in field.get("values", []):
                options.append({
                    "label": v.get("label", str(v.get("value", ""))),
                    "value": v.get("value", v.get("label", "")),
                })
            normalized.append({
                "id": name,
                "label": label or name,
                "type": ftype,
                "required": required,
                "options": options,
            })
    return normalized


class QuestionsUnavailable(Exception):
    """The posting's questions could not be read; status is the HTTP code, if any."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def get_greenhouse_questions(board_token: str, job_id: str) -> list[dict]:
    """Custom application questions for one posting. Raises QuestionsUnavailable."""
    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{job_id}?questions=true"
    try:
        resp = http_get(url)
    except Exception as e:
        raise QuestionsUnavailable(f"Greenhouse questions {board_token}/{job_id}: {e}") from e
    if resp.status_code != 200:
        raise QuestionsUnavailable(
            f"Greenhouse questions {board_token}/{job_id}: HTTP {resp.status_code}", resp.status_code
        )
    try:
        raw_questions = resp.json().get("questions", [])
    except ValueError as e:
        raise QuestionsUnavailable(f"Greenhouse questions {board_token}/{job_id}: bad JSON") from e
    return _normalize_greenhouse_questions(raw_questions)


def fetch_greenhouse_questions(board_token: str, job_id: str) -> list[dict]:
    """Like get_greenhouse_questions, but logs and returns [] on failure."""
    try:
        return get_greenhouse_questions(board_token, job_id)
    except QuestionsUnavailable as e:
        logger.warning("%s", e)
        return []
