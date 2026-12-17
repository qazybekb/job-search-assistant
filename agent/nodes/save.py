"""Score scraped jobs and save each one on its own.

A job is saved together with its score in one transaction. If scoring or
saving fails, nothing is written for that job: it stays unseen, the run goes
on, and the next run tries it again. This replaces the old flow, where a job
was saved before scoring and one bad row ended the run (finding A1).
"""

from __future__ import annotations

import logging
import math
import time

from agent.ranking.judge import judge_batch
from agent.tools.composite_scorer import reset_calibration_cache, score_candidate
from agent.tools.job_scorer import COMPANY_NOT_LISTED
from agent.tools.resume_matcher import jd_resume_match
from config.profile import get_profile
from config.settings import RANKER, RECOVER_PER_RUN
from db.database import (
    get_all_matched_jobs,
    get_blacklisted_companies,
    get_existing_job_urls,
    get_jobs_missing_score,
    get_unmatched_jobs,
    insert_match,
    insert_rejected_jobs,
    save_scored_job,
)

logger = logging.getLogger(__name__)


def _clean(val) -> str:
    """Convert a value to string, handling pandas NaN and None."""
    if val is None:
        return ""
    if isinstance(val, float) and math.isnan(val):
        return ""
    return str(val)


def normalize_job(job: dict) -> dict:
    """The jobs-table fields of a scraped job, with missing values cleaned.

    A job without a company (some job-site postings) is saved with the
    company COMPANY_NOT_LISTED, so it reaches a final state instead of being
    sent to the model again on every run. Raises ValueError for a job
    without a title or URL (those are dropped before the model call).
    """
    for field in ("title", "url"):
        if not _clean(job.get(field)).strip():
            raise ValueError(f"job has no {field}")
    return {
        "title": _clean(job.get("title")),
        "company": _clean(job.get("company")).strip() or COMPANY_NOT_LISTED,
        "location": _clean(job.get("location")),
        "url": _clean(job.get("url")),
        "description": _clean(job.get("description")),
        "salary_range": _clean(job.get("salary_range") or job.get("min_amount")),
        "source": _clean(job.get("source", job.get("site"))),
        "ats_type": job.get("ats_type") or None,
        "ats_org": job.get("ats_org") or None,
        "posting_id": _clean(job.get("posting_id")) or None,
        "is_remote": bool(job.get("is_remote", False)),
    }


def score_job(job: dict, variant: str) -> dict:
    """Score a job against one resume. Returns the job_matches fields."""
    if variant not in get_profile().all_variants:
        raise ValueError(f"unknown resume variant {variant!r}")
    description = job.get("description") or ""
    match = {
        "resume_variant": variant,
        "reasoning": job.get("classify_reason") or job.get("reasoning") or "",
        "secondary_variant": job.get("secondary_variant") or None,
        "flags": list(job.get("flags") or []),
        "match_score": jd_resume_match(description, variant) if description else 0.0,
    }
    match.update(
        score_candidate(
            description,
            variant,
            job.get("title") or "",
            location=job.get("location") or "",
            salary_range=job.get("salary_range") or "",
            is_remote=bool(job.get("is_remote")),
            run_cross_encoder=True,
        )
    )
    return match


def match_from_verdict(job: dict, verdict: dict) -> dict:
    """job_matches fields from a valid judge verdict."""
    return {
        "resume_variant": verdict["best_resume"],
        "reasoning": " ".join(verdict["reasons"]),
        "secondary_variant": job.get("secondary_variant") or None,
        "flags": list(job.get("flags") or []),
        "match_score": verdict["score"],
        "composite_score": verdict["score"],
        "ranker": "judge",
        "judge": {k: verdict[k] for k in (
            "fit", "decision", "best_resume", "reasons", "concerns", "model", "prompt")},
    }


def save_node(state: dict, ranker: str | None = None) -> dict:
    """Score and save each new relevant job. Returns counts.

    ranker is "embedding" or "judge" (default: settings.RANKER). With the
    judge, a job it could not judge is not saved, so the next run tries again.

    Returns {"saved": n, "failed": n, "skipped": n}.
    """
    ranker = (ranker or RANKER).lower()
    if ranker not in ("embedding", "judge"):
        raise ValueError(f"unknown ranker {ranker!r}")
    reset_calibration_cache()
    blacklist = get_blacklisted_companies() | set(get_profile().skip_companies)
    seen_urls = get_existing_job_urls()

    saved = failed = skipped = 0
    t0 = time.time()
    todo = []
    for raw in state["raw_jobs"]:
        url = raw.get("url") or ""
        if not url or url in seen_urls or (raw.get("company") or "").lower() in blacklist:
            skipped += 1
            continue
        seen_urls.add(url)
        todo.append(raw)

    verdicts = judge_batch(todo) if ranker == "judge" and todo else [None] * len(todo)
    for raw, verdict in zip(todo, verdicts):
        url = raw.get("url") or ""
        try:
            job = normalize_job(raw)
            if verdict is None:
                match = score_job(raw, raw.get("resume_variant") or "")
            elif verdict["status"] != "ok":
                raise ValueError(verdict["reason"])
            else:
                match = match_from_verdict(raw, verdict)
            save_scored_job(job, match)
            saved += 1
        except Exception as e:
            failed += 1
            logger.warning(
                "Could not save %s (%s); it will be tried again next run: %s",
                url, raw.get("title", ""), e,
            )

    logger.info(
        "Save: %d saved, %d failed (retry next run), %d skipped in %.1fs",
        saved, failed, skipped, time.time() - t0,
    )
    return {"saved": saved, "failed": failed, "skipped": skipped}


def recover_node(limit: int = RECOVER_PER_RUN, model_limit: int | None = None) -> dict:
    """Repair jobs stranded by earlier versions.

    1. Matched jobs without an overall score (saved by the removed scripts)
       are scored with the resume already chosen.
    2. Jobs saved without any match (an earlier run crashed between saving
       and scoring) are classified again, then scored or marked rejected.
       At most ``model_limit`` of them go to the model (None: no limit); the
       rest wait for the next run.
    """
    from agent.tools.job_classifier import classify_batch, local_reject

    scored = rejected = failed = 0

    for row in get_jobs_missing_score(limit):
        try:
            insert_match(row["job_id"], score_job(row, row["resume_variant"]))
            scored += 1
        except Exception as e:
            failed += 1
            logger.warning("Could not score job %s: %s", row["job_id"], e)

    stranded = get_unmatched_jobs(limit)
    to_classify = []
    rejected_rows = []
    for row in stranded:
        reason = local_reject(row.get("title") or "", row.get("description") or "")
        if reason:
            rejected_rows.append({**row, "reason": f"local: {reason}"})
        else:
            to_classify.append(row)
    if model_limit is not None and len(to_classify) > model_limit:
        logger.info("Recover: %d stranded jobs wait for the next run (model limit)",
                    len(to_classify) - model_limit)
        to_classify = to_classify[:model_limit]
    results = classify_batch(to_classify) if to_classify else []
    for row, cls in zip(to_classify, results):
        if cls.get("status") != "ok":
            failed += 1
            continue
        if not cls["relevant"]:
            rejected_rows.append({**row, "reason": f"deepseek: {cls.get('reason', '')}"})
            continue
        try:
            row = {**row, "classify_reason": cls["reason"], "secondary_variant": cls.get("secondary_variant")}
            insert_match(row["job_id"], score_job(row, cls["variant"]))
            scored += 1
        except Exception as e:
            failed += 1
            logger.warning("Could not score stranded job %s: %s", row["job_id"], e)
    if rejected_rows:
        insert_rejected_jobs(rejected_rows)
        rejected += len(rejected_rows)

    if scored or rejected or failed:
        logger.info("Recover: %d scored, %d rejected, %d failed", scored, rejected, failed)
    return {"scored": scored, "rejected": rejected, "failed": failed}


def rescore_all() -> dict:
    """Score every matched job again with the current scorer.

    Use after a scoring change. The chosen resume is kept unless it is no
    longer configured, in which case the job keeps its old score.
    """
    reset_calibration_cache()
    scored = skipped = failed = 0
    for row in get_all_matched_jobs():
        if row["resume_variant"] not in get_profile().active_variants:
            skipped += 1
            continue
        try:
            insert_match(row["job_id"], score_job(row, row["resume_variant"]))
            scored += 1
        except Exception as e:
            failed += 1
            logger.warning("Could not rescore job %s: %s", row["job_id"], e)
    logger.info("Rescore: %d scored, %d skipped (retired resume), %d failed", scored, skipped, failed)
    return {"scored": scored, "skipped": skipped, "failed": failed}
