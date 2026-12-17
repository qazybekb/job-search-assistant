"""Decide which scored jobs are queued for review and which are held.

Every scored job ends with an application row: "new" (queued) or "held"
with a reason, such as a company limit. Held jobs are planned again on every
run. Rows the user has changed are never touched (finding A2).
"""

from __future__ import annotations

import logging

from agent.tools.job_scorer import plan_queue
from config.profile import get_profile
from db.database import (
    apply_queue_decisions,
    count_jobs_by_company,
    get_queue_candidates,
    get_recent_applications_by_company,
)

logger = logging.getLogger(__name__)


def queue_node(max_new: int | None = None, window_days: int | None = None) -> dict:
    """Plan and write queue decisions. Returns {"queued": n, "held": n}.

    Limits default to max_queued_per_run and queue_window_days in the
    profile's search.yaml.

    "queued" counts jobs newly queued in this run; "held" counts every job
    that is held after it.
    """
    profile = get_profile()
    max_new = profile.max_queued_per_run if max_new is None else max_new
    window_days = profile.queue_window_days if window_days is None else window_days
    candidates = get_queue_candidates()
    decisions = plan_queue(
        candidates,
        get_recent_applications_by_company(days=window_days),
        count_jobs_by_company(),
        max_new=max_new,
        window_days=window_days,
    )
    written = apply_queue_decisions(decisions)
    queued = written.get("new", 0)
    held = sum(1 for d in decisions if d["status"] == "held")
    logger.info("Queue: %d candidates, %d queued, %d held", len(candidates), queued, held)
    return {"queued": queued, "held": held}
