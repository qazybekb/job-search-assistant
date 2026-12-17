"""Shared 2-layer classify+filter for all scrapers.

Layer 1: Skip seen URLs + skipped companies + hard rules
         (agent/ranking/rules.py: title, language, clearance, licence, "no visa
         sponsorship" when the user needs it, countries the user set)
Layer 2: DeepSeek classify survivors (filter + resume pick)

Jobs that say they do not sponsor visas get the flag "no visa sponsorship".
While the user's sponsorship answer is unset they are flagged, not rejected.

Returns (relevant_jobs, rejected_jobs). A job the classifier could not judge
(no key, network failure, invalid reply) is returned in rejected_jobs with
"retry": True. The caller must not store those, so the next run tries again.

During a pipeline run, layer 2 is deferred (see ``deferred_classification``):
each scraper returns the jobs that passed layer 1 as "pending", and the
scrape node sends them to the model together, so the per-run limit on jobs
sent to the model (max_jobs_to_model_per_run) is shared fairly by all boards.
"""

import contextlib
import contextvars
import logging
import re

logger = logging.getLogger(__name__)

PENDING = "_pending_classification"

_DEFER: contextvars.ContextVar[bool] = contextvars.ContextVar("defer_classification", default=False)


@contextlib.contextmanager
def deferred_classification():
    """Within this block, classify_and_filter only runs layer 1.

    Threads started with contextvars.copy_context() inside the block see it.
    """
    token = _DEFER.set(True)
    try:
        yield
    finally:
        _DEFER.reset(token)


def _rejected(job: dict, reason: str, **extra) -> dict:
    return {
        "url": job.get("url", ""),
        "title": job.get("title", ""),
        "company": job.get("company", ""),
        "reason": reason,
        **extra,
    }


def prefilter(
    raw_jobs: list[dict],
    seen_urls: set[str],
    blacklist: set[str],
    label: str,
) -> tuple[list[dict], list[dict]]:
    """Layer 1. Returns (jobs to send to the model, rejected jobs)."""
    from agent.ranking.rules import check_hard_rules
    from config.candidate import needs_visa_sponsorship, work_countries
    from config.profile import get_profile

    if not raw_jobs:
        return [], []
    needs_sponsorship = needs_visa_sponsorship()
    countries = work_countries()
    places = get_profile().only_places

    to_classify = []
    skipped = 0
    rejected_jobs = []
    for job in raw_jobs:
        url = job.get("url", "")
        if not url or url in seen_urls or not str(job.get("title") or "").strip():
            # No URL or no title: it could never be saved, so it is not paid for.
            skipped += 1
            continue
        if (job.get("company") or "").lower() in blacklist:
            skipped += 1
            continue

        rules = check_hard_rules(job, needs_sponsorship=needs_sponsorship, work_countries=countries,
                                 only_places=places)
        if rules.flags:
            job["flags"] = rules.flags
        if rules.reason:
            rejected_jobs.append(_rejected(job, f"local: {rules.reason}"))
        else:
            to_classify.append(job)

    logger.info(
        "%s: %s scraped, %s seen, %s local-rejected, %s for the model",
        label, len(raw_jobs), skipped, len(rejected_jobs), len(to_classify),
    )
    return to_classify, rejected_jobs


def classify_jobs(to_classify: list[dict], label: str) -> tuple[list[dict], list[dict]]:
    """Layer 2: ask the model. Returns (relevant jobs, rejected jobs)."""
    from agent.tools.job_classifier import classify_batch

    if not to_classify:
        return [], []
    results = classify_batch(to_classify)

    relevant = []
    rejected_jobs = []
    ds_rejected = 0
    retry = 0
    for job, cls in zip(to_classify, results):
        job.pop(PENDING, None)
        if cls.get("status") == "error":
            retry += 1
            rejected_jobs.append(_rejected(job, cls.get("reason", "classify_error"), retry=True))
        elif cls["relevant"]:
            job["resume_variant"] = cls["variant"]
            job["classify_reason"] = cls["reason"]
            job["classify_confidence"] = cls.get("confidence")
            job["secondary_variant"] = cls.get("secondary_variant", "")
            relevant.append(job)
        else:
            ds_rejected += 1
            rejected_jobs.append(_rejected(job, f"deepseek: {cls['reason']}"))

    logger.info(
        "%s: %s sent to the model, %s deepseek-rejected, %s left for next run, %s relevant",
        label, len(to_classify), ds_rejected, retry, len(relevant),
    )
    return relevant, rejected_jobs


def classify_and_filter(
    raw_jobs: list[dict],
    seen_urls: set[str],
    blacklist: set[str],
    label: str,
) -> tuple[list[dict], list[dict]]:
    to_classify, rejected = prefilter(raw_jobs, seen_urls, blacklist, label)
    if _DEFER.get():
        for job in to_classify:
            job[PENDING] = True
        return to_classify, rejected
    relevant, rejected_by_model = classify_jobs(to_classify, label)
    return relevant, rejected + rejected_by_model


# --- Titles the user asked for ----------------------------------------------------

def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", (text or "").lower()))


def title_match(query: str, title: str) -> float:
    """Share of the query's words that are in the title, 0 to 1."""
    wanted = _words(query)
    return len(wanted & _words(title)) / len(wanted) if wanted else 0.0


def wanted_titles() -> list[str]:
    """The titles the user asked for: search_words, and the target_roles of the resumes.

    Target roles count too: they are titles the user wants just as much, and
    often name some that search_words leaves out ("BI Analyst").
    """
    from config.profile import get_profile

    profile = get_profile()
    titles = list(profile.search_words) + [role for r in profile.resumes for role in r.target_roles]
    return list(dict.fromkeys(t for t in titles if t.strip()))


def is_wanted(title: str, titles: list[str]) -> bool:
    """True when the title has more than half of the words of one of ``titles``."""
    return any(title_match(t, title or "") > 0.5 for t in titles)


# --- Systems where each job's description costs one more request ---------------

RULED_OUT = "_ruled_out"     # set on a job turned away before its page was read: the reason
LEFT = "_left"               # set on a job whose page is left for the next run
LEFT_REASON = "left for the next run: only so many new jobs are read per company"


def title_or_place_reason():
    """A function giving the reason a job is turned away by its title or place, or None.

    Only rules that never read the description: a description can add reasons
    to turn a job away but never saves one that these rules turn away, so its
    page does not have to be read.
    """
    from agent.ranking.places import place_reject_reason
    from agent.ranking.rules import location_reject_reason
    from agent.tools.job_filter import title_reject_reason
    from config.candidate import work_countries
    from config.profile import get_profile

    countries, places = work_countries(), get_profile().only_places

    def reason(job: dict) -> str | None:
        where = job.get("location") or ""
        return (title_reject_reason(job.get("title") or "") or location_reject_reason(where, countries)
                or place_reject_reason(where, bool(job.get("is_remote")), places))

    return reason


def choose_to_read(jobs: list[dict], most: int, rule_out=None, titles: list[str] | None = None,
                   ) -> tuple[list[dict], list[dict]]:
    """Returns (jobs whose pages to read, the others, marked with RULED_OUT or LEFT).

    Jobs whose title matches one of ``titles`` (default: wanted_titles()) are
    read first, then the others. ``jobs`` come newest first, and that order is
    kept within each group, so the oldest are the ones left for later.
    A job listed twice (the list moved while it was read) is kept once.
    """
    titles = wanted_titles() if titles is None else titles
    first, then, others, urls = [], [], [], set()
    for job in jobs:
        if job.get("url") in urls:
            continue
        urls.add(job.get("url"))
        reason = rule_out(job) if rule_out else None
        if reason:
            others.append({**job, RULED_OUT: reason})
        else:
            (first if is_wanted(job.get("title"), titles) else then).append(job)
    candidates = first + then
    return candidates[:most], others + [{**job, LEFT: True} for job in candidates[most:]]


def classify_read(raw_jobs: list[dict], seen_urls: set[str], blacklist: set[str], label: str) -> tuple[list[dict], list[dict]]:
    """classify_and_filter for jobs that went through choose_to_read.

    Jobs left for the next run come back as rejected with "retry": True, so
    they are not stored.
    """
    read, turned_away, left = [], [], 0
    for job in raw_jobs:
        reason, later = job.pop(RULED_OUT, None), job.pop(LEFT, False)
        if not (reason or later):
            read.append(job)
        elif (not job.get("url") or job["url"] in seen_urls or not str(job.get("title") or "").strip()
              or (job.get("company") or "").lower() in blacklist):
            continue      # as prefilter does: skipped, not recorded
        elif reason:
            turned_away.append(_rejected(job, f"local: {reason}"))
        else:
            left += 1
            turned_away.append(_rejected(job, LEFT_REASON, retry=True))
    if turned_away:
        # prefilter's own line counts only the jobs whose pages were read.
        logger.info("%s: %d new jobs: %d pages read, %d turned away by title or place without reading, "
                    "%d left for the next run", label, len(read) + len(turned_away), len(read),
                    len(turned_away) - left, left)
    relevant, rejected = classify_and_filter(read, seen_urls, blacklist, label)
    return relevant, rejected + turned_away
