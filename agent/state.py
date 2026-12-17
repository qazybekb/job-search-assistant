"""Pipeline state for the job scraping and scoring pipeline."""

from typing import TypedDict


class PipelineState(TypedDict):
    search_queries: list[str]
    location: str
    raw_jobs: list[dict]
    run_id: int
