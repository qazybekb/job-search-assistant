"""Read every job board in the profile, filter, and classify.

A run has two steps:

1. Read the boards (in parallel) and apply the free filters
   (``collect_candidates``). Nothing is sent to the model yet.
2. Send the jobs that passed to the model, at most
   max_jobs_to_model_per_run (search.yaml) of them, shared fairly: one job
   from each board in turn, so no board is starved. Jobs over the limit are
   not stored, so the next run tries them again, like jobs the model could
   not judge.
"""

import contextvars
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from config.profile import COUNTRY_JOB_SITES, OPEN_JOB_SITES, get_profile
from agent.ranking.places import same_place
from config.settings import SCRAPE_FRESHNESS_HOURS
from db.database import (
    get_existing_job_urls,
    get_recent_saved_jobs,
    get_blacklisted_companies,
    get_board_last_scraped,
    insert_rejected_jobs,
    cleanup_old_data,
    upsert_board_scrape,
)

from .scrapers import (
    BoardError,
    PartialBoard,
    scrape_ashby,
    scrape_greenhouse,
    scrape_jobspy,
    scrape_lever,
    scrape_more_site,
    scrape_open_site,
    scrape_oracle,
    scrape_personio,
    scrape_pinpoint,
    scrape_recruitee,
    scrape_rippling,
    scrape_smartrecruiters,
    scrape_teamtailor,
    scrape_workable,
    scrape_workday,
)
from .scrapers._classify import classify_jobs, deferred_classification, is_wanted, wanted_titles

logger = logging.getLogger(__name__)

_MAX_WORKERS = 8

# Searches over many companies, by search word. They run every time, so they
# are not recorded in scrape_boards like a company page.
_SEARCHES = ("jobspy", "site")

SAVED_JOBS_DAYS = 7       # a job site showing a job saved this recently is not paid for again

OVER_LIMIT_REASON = "over_limit: max_jobs_to_model_per_run reached; tried next run"


def _is_fresh(ats_type: str, board_id: str) -> bool:
    """Check if a board was scraped recently enough to skip."""
    last = get_board_last_scraped(ats_type, board_id)
    if last is None:
        return False
    cutoff = datetime.now(timezone.utc) - timedelta(hours=SCRAPE_FRESHNESS_HOURS)
    # Handle naive datetimes from DB
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return last >= cutoff


def _board_id_for_entry(entry) -> str:
    """Extract a board identifier string from various config formats."""
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        if "site" in entry:      # Workday: one company can have several career sites
            return f"{entry['company']}/{entry['site']}"
        return entry.get("company", entry.get("slug", str(entry)))
    return str(entry)


@dataclass
class BoardResult:
    ats_type: str
    board_id: str
    passed: list[dict] = field(default_factory=list)      # relevant, or pending for the model
    rejected: list[dict] = field(default_factory=list)
    error: str | None = None
    partial: bool = False
    duration_ms: int = 0

    @property
    def key(self) -> str:
        return f"{self.ats_type}/{self.board_id}"


def _read_board(fn, args, ats_type: str, board_id: str) -> BoardResult:
    """Run one board's scraper. A board that cannot be read reports its error."""
    t0 = time.monotonic()
    result = BoardResult(ats_type, board_id)
    try:
        result.passed, result.rejected = fn(*args)
    except PartialBoard as e:
        result.passed, result.rejected = e.relevant, e.rejected
        result.error = str(e)
        result.partial = True
        logger.warning("%s/%s only partly read: %s", ats_type, board_id, result.error)
    except Exception as e:  # BoardError, or a bug in one scraper
        result.error = str(e) if isinstance(e, BoardError) else f"{type(e).__name__}: {e}"
        logger.warning("%s/%s failed: %s", ats_type, board_id, result.error)
    result.duration_ms = int((time.monotonic() - t0) * 1000)
    return result


def _record_board(result: BoardResult, relevant: int) -> None:
    """Record a board in scrape_boards. A failed or partial board is not fresh."""
    try:
        upsert_board_scrape(
            result.ats_type, result.board_id, len(result.passed) + len(result.rejected), relevant,
            result.duration_ms, error=result.error, partial=result.partial,
        )
    except Exception as e:
        logger.warning("Could not record board %s/%s: %s", result.ats_type, result.board_id, e)


def _timed_scrape(fn, args, ats_type: str, board_id: str) -> tuple[list[dict], list[dict], str | None]:
    """Run one board's scraper and record the result in scrape_boards.

    Returns (relevant, rejected, error). A board that cannot be read is
    recorded as failed, so it is retried next run and shows up as broken
    instead of empty. A board read only in part keeps the jobs it did
    read but is recorded as partial, so it is not counted as OK.
    """
    result = _read_board(fn, args, ats_type, board_id)
    _record_board(result, len(result.passed))
    return result.passed, result.rejected, result.error


def _board_tasks(seen_urls: set[str], blacklist: set[str], *, skip_fresh: bool) -> tuple[list, int]:
    """(scraper, args, ats_type, board_id) for every board in the profile."""
    profile = get_profile()
    tasks = []
    skipped_fresh = 0

    def add(fn, entry, ats_type: str):
        nonlocal skipped_fresh
        bid = _board_id_for_entry(entry)
        if skip_fresh and _is_fresh(ats_type, bid):
            skipped_fresh += 1
        else:
            tasks.append((fn, (entry, seen_urls, blacklist), ats_type, bid))

    for ats_type, fn in (
        ("greenhouse", scrape_greenhouse),
        ("ashby", scrape_ashby),
        ("lever", scrape_lever),
        ("smartrecruiters", scrape_smartrecruiters),
        ("workday", scrape_workday),
        ("rippling", scrape_rippling),
        ("recruitee", scrape_recruitee),
        ("personio", scrape_personio),
        ("workable", scrape_workable),
        ("teamtailor", scrape_teamtailor),
        ("pinpoint", scrape_pinpoint),
        ("oracle", scrape_oracle),
    ):
        for entry in profile.board_list(ats_type):
            add(fn, entry, ats_type)
    return tasks, skipped_fresh


def skipped_companies() -> set[str]:
    """Companies never to show: the database blacklist plus skip_companies in the profile."""
    return set(get_blacklisted_companies()) | set(get_profile().skip_companies)


def _same(text: str | None) -> str:
    """"Capital One" and "capitalone" are the same company."""
    return re.sub(r"[\W_]+", "", (text or "").lower())


SAME_AS = "_same_as"      # on a repeat: the job it repeats, until we know whether that one was judged


# Names job sites show instead of the employer's: two such jobs are not known to be one.
_NO_NAME = re.compile(r"confidential|undisclosed|anonymous|notdisclosed|^(?:private|hidden|unknown|none|na|"
                      r"privatecompany|hiddencompany|stealth|stealthstartup)$")


def drop_repeats(results: list[BoardResult], earlier: list[dict] | tuple = ()) -> None:
    """Keep one copy of a job that several sources or search words found.

    The same address is simply left out. A job-site copy is a repeat only when
    all of these hold, since showing a job twice costs little and losing one
    costs a lot:

    1. it comes from another source than the first copy (within one source,
       another address is another job);
    2. same company and title, and the company is a real name, not
       "Confidential" or the like;
    3. the places clearly agree (places.same_place): both remote, or the same
       towns with the same state and country whenever both name one;
    4. one first copy takes away at most one repeat from each other source.

    Company-page copies are never dropped, not even against a job-site copy
    saved earlier: the company's own page is the better link, and judging a
    job twice costs a fraction of a cent.

    ``earlier`` are jobs saved in recent runs (company, title, location,
    source, is_remote), compared by the same rule; a repeat of one of them is
    stored as rejected. A repeat of a job from this run waits with
    "retry": True until settle_repeats knows that the other copy was judged.
    """
    copies: dict[tuple[str, str], list[dict]] = {}

    def remember(who_what, job, label, source, original):
        copies.setdefault(who_what, []).append({"job": job, "label": label, "source": source,
                                                "original": original, "took": set()})

    for job in earlier:
        if job.get("source"):          # without its source, rule 1 cannot be checked: never a repeat
            remember((_same(job.get("company")), _same(job.get("title"))), job, "an earlier run", job["source"], None)
    urls: set[str] = set()
    for result in sorted(results, key=lambda r: (r.ats_type in _SEARCHES, r.key)):
        kept = []
        for job in result.passed:
            url = job.get("url", "")
            if url in urls:
                continue
            urls.add(url)
            who_what = (_same(job.get("company")), _same(job.get("title")))
            source = job.get("source") or result.key
            same = None
            if result.ats_type in _SEARCHES and all(who_what) and not _NO_NAME.search(who_what[0]):
                same = next((c for c in copies.get(who_what, [])
                             if c["source"] != source and source not in c["took"]
                             and same_place(job.get("location") or "", c["job"].get("location") or "",
                                            remote_a=bool(job.get("is_remote")),
                                            remote_b=bool(c["job"].get("is_remote")))), None)
            if same is None:
                remember(who_what, job, result.key, source, job)
                kept.append(job)
                continue
            same["took"].add(source)
            repeat = {"url": url, "title": job.get("title", ""), "company": job.get("company", ""),
                      "reason": f"local: same job as in {same['label']}"}
            if same["original"] is not None:
                repeat.update({"retry": True, SAME_AS: same["original"]})
            result.rejected.append(repeat)
        result.passed = kept


def settle_repeats(results: list[BoardResult], judged_urls: set[str]) -> None:
    """A repeat is stored as rejected only when the copy it repeats was judged in this run.

    Otherwise (that copy was over the limit, or the model could not judge it)
    the repeat keeps "retry": True and is looked at again next run.
    """
    for result in results:
        for rejected in result.rejected:
            original = rejected.pop(SAME_AS, None)
            if original is not None and original.get("url") in judged_urls:
                rejected.pop("retry", None)


def collect_candidates(
    state: dict,
    seen_urls: set[str],
    blacklist: set[str],
    *,
    skip_fresh: bool = True,
    earlier: list[dict] | tuple = (),
) -> tuple[list[BoardResult], list[str]]:
    """Step 1: read every board and apply the free filters, without the model.

    Returns (one BoardResult per board read, failed board names). A board's
    ``passed`` jobs are waiting for the model.
    """
    profile = get_profile()
    results: list[BoardResult] = []
    failed: list[str] = []
    with deferred_classification():
        tasks, skipped_fresh = _board_tasks(seen_urls, blacklist, skip_fresh=skip_fresh)
        if skipped_fresh:
            logger.info("Scrape: skipped %d fresh boards, running %d", skipped_fresh, len(tasks))

        queries = state.get("search_queries") or []
        location = state.get("location", profile.location)
        for site in profile.job_sites:
            if site in OPEN_JOB_SITES:
                read = scrape_more_site if site in COUNTRY_JOB_SITES else scrape_open_site
                tasks.append((read, (site, queries, location, profile.hours_old, seen_urls, blacklist),
                              "site", site))

        # Run all boards in parallel (each thread gets its own context copy)
        with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
            futures = [
                pool.submit(contextvars.copy_context().run, _read_board, fn, args, ats_type, board_id)
                for fn, args, ats_type, board_id in tasks
            ]
            for future in as_completed(futures):
                result = future.result()
                results.append(result)
                if result.error:
                    failed.append(result.key)

        # JobSpy (Indeed, ...) with the profile's search words.
        if set(profile.job_sites) - set(OPEN_JOB_SITES):
            jobspy = BoardResult("jobspy", "search")
            try:
                jobspy.passed, jobspy.rejected = scrape_jobspy(
                    queries,
                    location,
                    profile.hours_old,
                    seen_urls,
                    blacklist,
                )
            except Exception as e:
                jobspy.error = f"{type(e).__name__}: {e}"
                failed.append("jobspy")
                logger.warning("JobSpy failed: %s", e)
            results.append(jobspy)
    # A stable order, so sharing the limit does not depend on thread timing.
    results.sort(key=lambda r: r.key)
    drop_repeats(results, earlier)
    return results, failed


def fair_share(groups: list[list], limit: int | None) -> tuple[list, list]:
    """Take one item from each group in turn until ``limit`` items are taken.

    Returns (taken, left). Order within a group is kept. With no limit, all
    items are taken.
    """
    if limit is None:
        return [item for group in groups for item in group], []
    taken, left = [], []
    queues = [list(g) for g in groups]
    position = 0
    while any(position < len(q) for q in queues):
        for q in queues:
            if position < len(q):
                (taken if len(taken) < limit else left).append(q[position])
        position += 1
    return taken, left


def choose_for_model(results: list[BoardResult], limit: int | None) -> tuple[list, list]:
    """The jobs to send to the model now, and the ones left for the next run.

    Jobs whose title has more than half of the words of a wanted title go
    first, shared fairly by board; the places left are then shared fairly
    among the other jobs. Nothing is turned away here. The real run and the
    practice run (agent/cost.py) both choose with this.
    """
    titles = wanted_titles()

    def matches(job: dict) -> bool:
        return is_wanted(job.get("title"), titles)

    first = [[j for j in r.passed if matches(j)] for r in results]
    then = [[j for j in r.passed if not matches(j)] for r in results]
    taken, left_first = fair_share(first, limit)
    more, left_then = fair_share(then, None if limit is None else limit - len(taken))
    return taken + more, left_first + left_then


def classify_candidates(results: list[BoardResult], limit: int | None) -> dict:
    """Step 2: send at most ``limit`` jobs to the model (see choose_for_model).

    Returns {"relevant", "rejected", "sent", "over_limit", "relevant_by_board"}.
    """
    selected, left = choose_for_model(results, limit)
    board_of = {id(job): r.key for r in results for job in r.passed}
    try:
        relevant, rejected = classify_jobs(selected, "All boards")
    except Exception as e:  # never lose the run's jobs to a classifier bug
        logger.warning("Classifier failed: %s: %s", type(e).__name__, e)
        relevant = []
        rejected = [{"url": j.get("url", ""), "title": j.get("title", ""), "company": j.get("company", ""),
                     "reason": f"classify_error: {type(e).__name__}", "retry": True} for j in selected]
    for job in left:
        rejected.append({"url": job.get("url", ""), "title": job.get("title", ""),
                         "company": job.get("company", ""), "reason": OVER_LIMIT_REASON, "retry": True})
    relevant_by_board: dict[str, int] = {}
    for job in relevant:
        key = board_of.get(id(job), "")
        relevant_by_board[key] = relevant_by_board.get(key, 0) + 1
    if left:
        logger.warning(
            "Limit reached: %d jobs sent to the language model (max_jobs_to_model_per_run = %d); "
            "%d jobs left for the next run.", len(selected), limit, len(left),
        )
    return {"relevant": relevant, "rejected": rejected, "sent": len(selected),
            "over_limit": len(left), "relevant_by_board": relevant_by_board}


def scrape_node(state: dict) -> dict:
    """Scrape jobs from direct ATS APIs + JobSpy.

    Loads known URLs (accepted + rejected) upfront so scrapers can skip
    already-seen jobs before calling DeepSeek classifier.
    Boards run in parallel (up to 8 threads); fresh boards (scraped within
    SCRAPE_FRESHNESS_HOURS) are skipped.
    """
    cleanup_old_data()
    seen_urls = get_existing_job_urls()
    blacklist = skipped_companies()
    limit = get_profile().max_jobs_to_model

    results, failed_boards = collect_candidates(state, seen_urls, blacklist,
                                                earlier=get_recent_saved_jobs(SAVED_JOBS_DAYS))
    classified = classify_candidates(results, limit)
    judged = {j.get("url") for j in classified["relevant"]} | {
        r.get("url") for r in classified["rejected"] if not r.get("retry")}
    settle_repeats(results, judged)
    for result in results:
        if result.ats_type not in _SEARCHES:
            _record_board(result, classified["relevant_by_board"].get(result.key, 0))

    all_jobs = classified["relevant"]
    all_rejected = [r for result in results for r in result.rejected] + classified["rejected"]

    # Persist rejected jobs so they won't be re-evaluated next run. Jobs the
    # classifier could not judge, or that were over the limit, are not stored,
    # so the next run retries them.
    retry = [r for r in all_rejected if r.get("retry")]
    final = [r for r in all_rejected if not r.get("retry")]
    if final:
        insert_rejected_jobs(final)
        logger.info("Stored %d rejected jobs in DB", len(final))
    if retry:
        logger.warning("%d jobs will be tried again next run (%d over the limit)", len(retry), classified["over_limit"])

    if failed_boards:
        logger.warning("%d boards failed: %s", len(failed_boards), ", ".join(sorted(failed_boards)))
    logger.info("Scrape complete: %d relevant, %d rejected, %d to retry, %d sent to the model",
                len(all_jobs), len(final), len(retry), classified["sent"])
    return {
        "raw_jobs": all_jobs,
        "rejected_count": len(final),
        "retry_count": len(retry),
        "boards_failed": len(failed_boards),
        "sent_to_model": classified["sent"],
        "over_limit": classified["over_limit"],
    }
