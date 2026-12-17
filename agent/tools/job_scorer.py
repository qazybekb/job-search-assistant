"""Queue planning: company limits, resume overlap and the run limit.

Every scored job gets a decision: queued ("new") or held with a reason.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from config.profile import get_profile
from config.settings import ATS_DEFAULT_TIER, COMPANY_SIZE_THRESHOLDS

logger = logging.getLogger(__name__)


def determine_company_tier(
    company: str,
    ats_type: str | None = None,
    job_counts: dict[str, int] | None = None,
) -> str:
    """3-layer tier resolution: profile company_sizes -> DB job count -> ATS default."""
    key = company.lower().strip()

    # Layer 1: the profile names the company's size (companies.yaml)
    overrides = get_profile().company_sizes
    if key in overrides:
        return overrides[key]

    # Layer 2: DB job count heuristic
    if job_counts and key in job_counts:
        count = job_counts[key]
        if count >= COMPANY_SIZE_THRESHOLDS["large"]:
            return "large"
        if count >= COMPANY_SIZE_THRESHOLDS["mid"]:
            return "mid"

    # Layer 3: ATS default
    if ats_type and ats_type.lower() in ATS_DEFAULT_TIER:
        return ATS_DEFAULT_TIER[ats_type.lower()]

    return "small"


def _variant_overlaps(v1: str, v2: str) -> bool:
    """Check if two resumes are in the same one_per_company_groups entry."""
    for group in get_profile().one_per_company_groups:
        if v1 in group and v2 in group:
            return True
    return False


# Company saved for postings that name none. Each such job counts as its own
# employer, so company limits never hold them back as if they were one company.
COMPANY_NOT_LISTED = "Company not listed"


def company_key(company: str | None, job_id) -> str:
    key = (company or "").lower().strip()
    if not key or key == COMPANY_NOT_LISTED.lower():
        return f"{COMPANY_NOT_LISTED.lower()}#{job_id}"
    return key


# Reasons shown on held jobs in the dashboard.
HOLD_STALE = "found more than {days} days ago (queue_window_days in search.yaml)"
# Each names the setting that caused it, so the person knows what to change.
HOLD_SAME_VARIANT = ("same resume already queued at this company "
                     "(same_resume_per_company: {n} in companies.yaml)")
HOLD_OVERLAP = ("overlapping resume already queued at this company "
                "(one_per_company_groups in resumes.yaml)")
HOLD_COMPANY_LIMIT = "company limit (most_per_company {tier}: {cap} in companies.yaml)"
HOLD_RUN_LIMIT = "run limit (max_queued_per_run: {limit} in search.yaml)"


def _as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def plan_queue(
    candidates: list[dict],
    existing_apps: dict[str, list[str]] | None = None,
    job_counts: dict[str, int] | None = None,
    *,
    max_new: int,
    window_days: int,
    now: datetime | None = None,
) -> list[dict]:
    """Decide, for every scored candidate, whether it is queued or held.

    Nothing is dropped: each candidate gets a decision with status "new" or
    "held" and, when held, the reason. Held jobs are planned again on the next
    run, so a job held by a limit is queued once there is room.

    Args:
        candidates: dicts with job_id, company, resume_variant, composite_score,
            and optionally ats_type, source and scraped_at.
        existing_apps: {company: [variant, ...]} for applications that count
            toward limits (not held, not declined).
        job_counts: {company: job count} for company-size tiers.
        max_new: most jobs to queue in this run.
        window_days: jobs found longer ago than this are held as stale.
        now: current time (for tests).

    Returns:
        [{job_id, resume_variant, platform, status, reason}] in score order.
    """
    existing_apps = existing_apps or {}
    profile = get_profile()
    caps = profile.most_per_company
    same_resume = profile.same_resume_per_company
    default_variant = profile.default_variant
    now = _as_aware(now) or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)

    def score(c: dict) -> float:
        value = c.get("composite_score")
        return float(value) if value is not None else float("-inf")

    ordered = sorted(candidates, key=score, reverse=True)
    queued_per_company: dict[str, list[str]] = {}
    decisions: list[dict] = []
    queued = 0

    for c in ordered:
        company = company_key(c.get("company"), c["job_id"])
        variant = c.get("resume_variant") or default_variant
        reason = None

        scraped_at = _as_aware(c.get("scraped_at"))
        if scraped_at is not None and scraped_at < cutoff:
            reason = HOLD_STALE.format(days=window_days)
        else:
            taken = existing_apps.get(company, []) + queued_per_company.get(company, [])
            tier = determine_company_tier(company, c.get("ats_type"), job_counts)
            cap = caps.get(tier, 1)
            if taken.count(variant) >= same_resume:
                reason = HOLD_SAME_VARIANT.format(n=same_resume)
            elif len(taken) >= cap:
                reason = HOLD_COMPANY_LIMIT.format(tier=tier, cap=cap)
            elif any(v != variant and _variant_overlaps(variant, v) for v in taken):
                reason = HOLD_OVERLAP
            elif queued >= max_new:
                reason = HOLD_RUN_LIMIT.format(limit=max_new)

        if reason is None:
            queued += 1
            queued_per_company.setdefault(company, []).append(variant)
        decisions.append({
            "job_id": c["job_id"],
            "resume_variant": variant,
            "platform": c.get("ats_type") or c.get("source"),
            "status": "held" if reason else "new",
            "reason": reason,
        })

    return decisions
