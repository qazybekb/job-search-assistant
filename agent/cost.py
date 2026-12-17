"""What a run costs: count the jobs that would go to the model, without calling it.

Prices for deepseek-flash, read on 16 December 2026 from
https://api-docs.deepseek.com/quick_start/pricing (US dollars per million
tokens). Peak hours are 01:00-04:00 and 06:00-10:00 UTC on weekdays.

The estimate does not count cached input, which DeepSeek charges less for,
so real costs are lower: one real first run classified about 4,700
jobs for $0.64 (about $0.14 per 1,000 jobs) in 13 minutes.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

PRICE_DATE = "16 December 2026"
PRICE_URL = "https://api-docs.deepseek.com/quick_start/pricing"
INPUT_PER_MILLION = {"off_peak": 0.15, "peak": 0.30}
OUTPUT_PER_MILLION = {"off_peak": 0.60, "peak": 1.20}
PEAK_HOURS_UTC = ((1, 4), (6, 10))       # [start, end) on Monday to Friday

CHARS_PER_TOKEN = 4.0          # English text; the classifier prompt measured 4.25
OUTPUT_TOKENS_PER_JOB = 55     # measured
MEASURED_RUN = {"jobs": 4700, "dollars": 0.64, "minutes": 13}


def is_peak(now: datetime | None = None) -> bool:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if now.weekday() >= 5:
        return False
    return any(start <= now.hour < end for start, end in PEAK_HOURS_UTC)


def input_tokens(system_prompt: str, user_message: str) -> int:
    return math.ceil((len(system_prompt) + len(user_message)) / CHARS_PER_TOKEN)


def dollars(tokens_in: int, tokens_out: int, *, peak: bool) -> float:
    band = "peak" if peak else "off_peak"
    return (tokens_in * INPUT_PER_MILLION[band] + tokens_out * OUTPUT_PER_MILLION[band]) / 1_000_000


@dataclass
class BoardCount:
    name: str
    read: int
    to_model: int
    error: str | None = None
    left: int = 0                  # found, but not read yet: read on a later run (Workday, Oracle)


@dataclass
class Estimate:
    boards: list[BoardCount] = field(default_factory=list)
    to_model: int = 0              # passed the free filters
    sent: int = 0                  # within the limit
    left: int = 0                  # over the limit, tried next run
    limit: int | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    used_database: bool = False
    notes: list[str] = field(default_factory=list)

    def cost(self, peak: bool) -> float:
        return dollars(self.tokens_in, self.tokens_out, peak=peak)


def estimate_run(use_database: bool = True) -> Estimate:
    """Read the boards like a real run and count what would go to the model.

    Nothing is written anywhere and the model is never called. With a
    database, jobs already seen and boards read recently are skipped, as in
    a real run; without one, every job counts as new.
    """
    from agent.nodes.scrape import choose_for_model, collect_candidates
    from agent.nodes.scrapers._classify import LEFT_REASON
    from agent.tools.job_classifier import build_user_message, system_prompt
    from config.profile import get_profile

    profile = get_profile()
    est = Estimate(limit=profile.max_jobs_to_model)
    seen: set[str] = set()
    earlier: list[dict] = []
    skip = set(profile.skip_companies)
    if use_database and os.environ.get("DATABASE_URL"):
        try:
            from agent.nodes.scrape import SAVED_JOBS_DAYS
            from db.database import get_blacklisted_companies, get_existing_job_urls, get_recent_saved_jobs

            seen = get_existing_job_urls()
            skip |= get_blacklisted_companies()
            earlier = get_recent_saved_jobs(SAVED_JOBS_DAYS)
            est.used_database = True
        except Exception as e:
            est.notes.append(f"Could not read the database ({type(e).__name__}); every job counts as new.")
    else:
        est.notes.append("No database used: every job counts as new.")

    state = {"search_queries": list(profile.search_words), "location": profile.location}
    results, _failed = collect_candidates(state, seen, skip, skip_fresh=est.used_database, earlier=earlier)
    for r in results:
        later = sum(1 for x in r.rejected if x.get("reason") == LEFT_REASON)
        est.boards.append(BoardCount(r.key, len(r.passed) + len(r.rejected), len(r.passed), r.error, later))
    taken, left = choose_for_model(results, profile.max_jobs_to_model)
    est.to_model = len(taken) + len(left)
    est.sent, est.left = len(taken), len(left)
    prompt = system_prompt()
    est.tokens_in = sum(
        input_tokens(prompt, build_user_message(job.get("title") or "", job.get("description") or ""))
        for job in taken
    )
    est.tokens_out = OUTPUT_TOKENS_PER_JOB * len(taken)
    return est
