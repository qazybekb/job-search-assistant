"""Single-call DeepSeek job classifier: filter + variant pick in one shot.

For each scraped job, one API call decides:
1. Is this job relevant for the candidate?
2. If yes, which of the profile's resumes ("variants") is the best fit?

The prompt is built from the profile: candidate_summary, jobs_i_want and
jobs_i_do_not_want in search.yaml, and the resumes in resumes.yaml.

Every reply is validated: a relevant job must name a configured resume
variant. A failed call or an invalid reply is reported as an error, and the
caller leaves the job for the next run instead of accepting it.

Cost: ~$0.0001 per job (single short call with cache-friendly prompt).
Speed: ~200ms per job, 20 concurrent.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError

from config.profile import get_profile, on_reset, resume_key
from config.settings import DEEPSEEK_MODEL, DEEPSEEK_THINKING

logger = logging.getLogger(__name__)

_API_URL = "https://api.deepseek.com/v1/chat/completions"
_TIMEOUT = 15
_MAX_CONCURRENT = 20

# ---- Heuristic pre-filter (delegates to job_filter.py) ----

from agent.tools.job_filter import _heuristic_reject_reason, description_disqualifier


# ---- DeepSeek classifier prompt ----

def build_system_prompt(profile=None) -> str:
    """The classifier's instructions, built from the profile."""
    profile = profile or get_profile()
    variant_lines = []
    for r in profile.resumes:
        if r.target_roles:
            variant_lines.append(f"- {r.name}: {', '.join(r.target_roles)}")
        elif r.description:
            variant_lines.append(f"- {r.name}: {r.description}")
        else:
            variant_lines.append(f"- {r.name}")
    variants_block = "\n".join(variant_lines)
    not_relevant = "".join(f"- {item}\n" for item in profile.jobs_i_do_not_want)
    relevant = "".join(f"- {item}\n" for item in profile.jobs_i_want)

    return (
        f"You classify jobs for {profile.candidate_summary}.\n\n"
        "Given a job title and description, decide:\n"
        "1. Is this job RELEVANT? (the candidate could realistically apply)\n"
        "2. If relevant, which resume variant is the BEST fit?\n\n"
        f"Resume variants:\n{variants_block}\n\n"
        f"NOT RELEVANT (reject):\n{not_relevant}\n"
        f"RELEVANT (accept):\n{relevant}\n"
        'Respond with ONLY valid JSON: {"relevant": true/false, "variant": "...", '
        '"secondary": "...", "confidence": "high/medium/low", "reason": "one sentence"}\n'
        '"secondary" = second-best variant (or "" if none). '
        '"confidence" = how certain you are about the variant pick.\n'
        'If not relevant, set variant and secondary to "" and explain why in reason.'
    )


_prompt_cache: dict[str, str] = {}


@on_reset
def _clear_prompt_cache() -> None:
    _prompt_cache.clear()


def system_prompt() -> str:
    """The current profile's prompt, built once."""
    if "prompt" not in _prompt_cache:
        _prompt_cache["prompt"] = build_system_prompt()
    return _prompt_cache["prompt"]


_CONFIDENCE_MAP = {"high": 0.9, "medium": 0.6, "low": 0.3}
_RETRY_DELAY = 2.0  # seconds before the single retry of a failed request
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class _Reply(BaseModel):
    """The JSON the classifier must return. Anything else is a failure."""

    model_config = ConfigDict(extra="ignore")

    relevant: StrictBool
    variant: str = ""
    secondary: str = ""
    confidence: Literal["high", "medium", "low"] = "medium"
    reason: str = ""


def _canonical_variant(name: str) -> str:
    """Map a resume name as the model wrote it to the configured name, or ""."""
    key = resume_key(name)
    if not key:
        return ""
    for v in get_profile().active_variants:
        if resume_key(v) == key:
            return v
    return ""


def _error(reason: str) -> dict:
    return {
        "status": "error",
        "relevant": None,
        "variant": "",
        "reason": reason,
        "confidence": None,
        "secondary_variant": "",
    }


def parse_reply(content: str) -> dict:
    """Validate a classifier reply.

    Returns {"status": "ok", relevant, variant, reason, confidence,
    secondary_variant} or {"status": "error", "relevant": None, ...}. A relevant
    job must name a configured resume variant; otherwise the reply is an error
    and the job is tried again on the next run.
    """
    try:
        data = json.loads(content)
    except (TypeError, ValueError) as e:
        return _error(f"invalid JSON: {e}")
    try:
        reply = _Reply.model_validate(data)
    except ValidationError as e:
        return _error(f"invalid reply: {e.errors()[0].get('msg', 'schema mismatch')}")

    variant = secondary = ""
    if reply.relevant:
        variant = _canonical_variant(reply.variant)
        if not variant:
            return _error(f"unknown resume variant {reply.variant!r}")
        secondary = _canonical_variant(reply.secondary)
        if secondary == variant:
            secondary = ""
    return {
        "status": "ok",
        "relevant": reply.relevant,
        "variant": variant,
        "reason": reply.reason,
        "confidence": _CONFIDENCE_MAP[reply.confidence],
        "secondary_variant": secondary,
    }


DESCRIPTION_LIMIT = 3000   # characters of the description sent to the model


def build_user_message(title: str, description: str) -> str:
    desc_truncated = description[:DESCRIPTION_LIMIT] if description else ""
    return f'Title: "{title}"\n\nDescription:\n{desc_truncated}'


def _make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient()


async def _classify_one(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    api_key: str,
    title: str,
    description: str,
) -> dict:
    """Classify one job. Network failures are retried once, then reported as errors."""
    user_msg = build_user_message(title, description)
    payload = {
        "model": DEEPSEEK_MODEL,
        "thinking": DEEPSEEK_THINKING,
        "messages": [
            {"role": "system", "content": system_prompt()},
            {"role": "user", "content": user_msg},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
        "max_tokens": 300,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    async with semaphore:
        last_error = ""
        for attempt in range(2):
            if attempt:
                await asyncio.sleep(_RETRY_DELAY)
            try:
                resp = await client.post(_API_URL, json=payload, headers=headers, timeout=_TIMEOUT)
            except httpx.HTTPError as e:
                last_error = f"{type(e).__name__}: {e}"
                continue
            if resp.status_code in _RETRYABLE_STATUS:
                last_error = f"HTTP {resp.status_code}"
                continue
            if resp.status_code != 200:
                last_error = f"HTTP {resp.status_code}"
                break
            try:
                content = resp.json()["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError) as e:
                last_error = f"unexpected response: {e}"
                break
            result = parse_reply(content)
            if result["status"] == "error":
                logger.warning("Classifier reply rejected for '%s': %s", title[:60], result["reason"])
            return result
        logger.warning("Classifier failed for '%s': %s", title[:60], last_error)
        return _error(f"classify_error: {last_error}")


async def _classify_batch_async(jobs: list[dict]) -> list[dict]:
    """Classify a batch of jobs in parallel. Results are in input order."""
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key:
        logger.error("DEEPSEEK_API_KEY not set: %d jobs left unclassified for the next run", len(jobs))
        return [_error("no_api_key") for _ in jobs]

    semaphore = asyncio.Semaphore(_MAX_CONCURRENT)
    async with _make_client() as client:
        tasks = [
            _classify_one(client, semaphore, api_key, job.get("title", ""), job.get("description", ""))
            for job in jobs
        ]
        return list(await asyncio.gather(*tasks))


def classify_batch(jobs: list[dict]) -> list[dict]:
    """Classify a batch of jobs. Each result matches the input job at the same index.

    Results have status "ok" or "error"; an error means "unknown", never
    "relevant".
    """
    if not jobs:
        return []

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(asyncio.run, _classify_batch_async(jobs))
            return future.result()
    return asyncio.run(_classify_batch_async(jobs))


def local_reject(title: str, description: str = "") -> str | None:
    """Regex reject for obvious non-target roles, before any paid call.

    Checks the title rules, then the description rules (a required
    non-English language, an active security clearance, a professional
    licence). Returns the reason, or None if the job should go to DeepSeek.
    """
    return _heuristic_reject_reason(title, description) or description_disqualifier(description)


def classify_job(title: str, description: str = "") -> dict:
    """Classify a single job. Returns {relevant, variant, reason}.

    Layer 1: Regex heuristic reject (instant, free)
    Layer 2: DeepSeek classify + variant pick (~200ms, ~$0.0001)
    """
    reject_reason = local_reject(title, description)
    if reject_reason:
        return {"status": "ok", "relevant": False, "variant": "", "reason": reject_reason,
                "confidence": None, "secondary_variant": ""}

    results = classify_batch([{"title": title, "description": description}])
    return results[0]
