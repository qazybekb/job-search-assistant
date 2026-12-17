"""The pipeline: scrape -> save (score each job) -> recover -> queue.

Each stage handles its own failures:
  * a board that cannot be read is recorded and retried next run;
  * a job the classifier could not judge is retried next run, and so is a
    job over the run's limit on jobs sent to the model;
  * a job that cannot be scored or saved is skipped and retried next run;
  * every scored job is queued or held with a reason.
"""

from __future__ import annotations

import logging

from agent.nodes.queue import queue_node
from agent.nodes.save import recover_node, save_node
from agent.nodes.scrape import scrape_node
from agent.state import PipelineState
from config.profile import get_profile

logger = logging.getLogger(__name__)


def run_pipeline(state: PipelineState) -> dict:
    """Run one pipeline pass. Returns the counts stored in pipeline_runs."""
    logger.info("Pipeline starting: %d queries, location=%s",
                len(state["search_queries"]), state["location"])

    scraped = scrape_node(state)
    state["raw_jobs"] = scraped["raw_jobs"]

    saved = save_node(state)
    limit = get_profile().max_jobs_to_model
    left = None if limit is None else max(0, limit - scraped.get("sent_to_model", 0))
    recovered = recover_node(model_limit=left) if left is not None else recover_node()
    queued = queue_node()

    return {
        "jobs_scraped": len(state["raw_jobs"]),
        "jobs_filtered": scraped.get("rejected_count", 0),
        "jobs_matched": saved["saved"] + recovered["scored"],
        "jobs_queued": queued["queued"],
        "jobs_held": queued["held"],
        "jobs_retry": scraped.get("retry_count", 0),
        "jobs_failed": saved["failed"] + recovered["failed"],
        "boards_failed": scraped.get("boards_failed", 0),
        "jobs_over_limit": scraped.get("over_limit", 0),   # logged, not stored
    }
