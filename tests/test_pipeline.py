"""Pipeline wiring, without a database."""

from unittest.mock import patch

from agent import graph


@patch("agent.graph.queue_node", return_value={"queued": 3, "held": 4})
@patch("agent.graph.recover_node", return_value={"scored": 1, "rejected": 0, "failed": 1})
@patch("agent.graph.save_node", return_value={"saved": 5, "failed": 2, "skipped": 0})
@patch(
    "agent.graph.scrape_node",
    return_value={"raw_jobs": [{}] * 7, "rejected_count": 9, "retry_count": 6, "boards_failed": 2},
)
def test_run_pipeline_counts(scrape, save, recover, queue):
    state = {"search_queries": ["ml"], "location": "US", "raw_jobs": [], "run_id": 1}
    stats = graph.run_pipeline(state)
    assert stats == {
        "jobs_scraped": 7,
        "jobs_filtered": 9,
        "jobs_matched": 6,
        "jobs_queued": 3,
        "jobs_held": 4,
        "jobs_retry": 6,
        "jobs_failed": 3,
        "boards_failed": 2,
        "jobs_over_limit": 0,
    }
    assert save.call_args.args[0]["raw_jobs"] == [{}] * 7


def test_worker_rejects_unknown_command(capsys):
    from agent import worker

    assert worker.main(["bogus"]) == 2
    assert "Unknown command" in capsys.readouterr().err
