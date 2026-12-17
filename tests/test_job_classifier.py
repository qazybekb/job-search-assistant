"""Classifier replies are validated, and failures are retried, not accepted (B5)."""

import json

import httpx
import pytest

from agent.tools import job_classifier
from agent.tools.job_classifier import parse_reply
from config.variants import ACTIVE_VARIANTS

GOOD_VARIANT = ACTIVE_VARIANTS[0]
OTHER_VARIANT = ACTIVE_VARIANTS[1]


def _reply(**fields):
    base = {
        "relevant": True,
        "variant": GOOD_VARIANT,
        "secondary": OTHER_VARIANT,
        "confidence": "high",
        "reason": "fits",
    }
    base.update(fields)
    return json.dumps(base)


def test_valid_reply():
    r = parse_reply(_reply())
    assert r["status"] == "ok"
    assert r["relevant"] is True
    assert r["variant"] == GOOD_VARIANT
    assert r["secondary_variant"] == OTHER_VARIANT
    assert r["confidence"] == 0.9


def test_variant_name_is_normalised():
    r = parse_reply(_reply(variant=GOOD_VARIANT.lower().replace("_", " ")))
    assert r["status"] == "ok"
    assert r["variant"] == GOOD_VARIANT


def test_irrelevant_reply_needs_no_variant():
    r = parse_reply(_reply(relevant=False, variant="", secondary="", reason="sales role"))
    assert r["status"] == "ok"
    assert r["relevant"] is False


@pytest.mark.parametrize(
    "content",
    [
        _reply(variant=""),                 # empty variant on a relevant job (finding A1)
        _reply(variant="Data_Wizard"),      # unknown variant
        _reply(relevant="yes"),             # not a boolean
        _reply(confidence="very"),          # unknown confidence
        '{"relevant": true, "variant": "AI_Arch',  # truncated JSON
        "not json at all",
        "[]",
    ],
)
def test_invalid_replies_are_errors(content):
    r = parse_reply(content)
    assert r["status"] == "error"
    assert r["relevant"] is None


def test_unknown_secondary_is_dropped():
    r = parse_reply(_reply(secondary="Nope"))
    assert r["status"] == "ok"
    assert r["secondary_variant"] == ""


def test_missing_api_key_is_an_error_not_relevant(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    results = job_classifier.classify_batch([{"title": "Data Scientist", "description": "ML"}])
    assert results[0]["status"] == "error"
    assert results[0]["relevant"] is None


def _transport(handler):
    return httpx.MockTransport(handler)


def test_http_failure_is_an_error(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setattr(job_classifier, "_RETRY_DELAY", 0)
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503)

    monkeypatch.setattr(job_classifier, "_make_client", lambda: httpx.AsyncClient(transport=_transport(handler)))
    results = job_classifier.classify_batch([{"title": "Data Scientist", "description": "ML"}])
    assert results[0]["status"] == "error"
    assert len(calls) == 2  # one retry


def test_http_success(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    def handler(request):
        # With thinking on, the reasoning can use up max_tokens and cut the reply short.
        assert json.loads(request.content)["thinking"] == {"type": "disabled"}
        body = {"choices": [{"message": {"content": _reply()}}]}
        return httpx.Response(200, json=body)

    monkeypatch.setattr(job_classifier, "_make_client", lambda: httpx.AsyncClient(transport=_transport(handler)))
    results = job_classifier.classify_batch([{"title": "Data Scientist", "description": "ML"}])
    assert results[0]["status"] == "ok"
    assert results[0]["variant"] == GOOD_VARIANT


def test_classify_and_filter_retries_failures_next_run(monkeypatch):
    from agent.nodes.scrapers._classify import classify_and_filter

    jobs = [
        {"url": "u1", "title": "Data Scientist", "company": "a", "description": "ML models"},
        {"url": "u2", "title": "Data Engineer", "company": "b", "description": "pipelines"},
        {"url": "u3", "title": "ML Engineer", "company": "c", "description": "training"},
    ]
    replies = [
        parse_reply(_reply()),
        parse_reply(_reply(variant="")),  # invalid
        parse_reply(_reply(relevant=False, variant="", secondary="")),
    ]
    monkeypatch.setattr(job_classifier, "classify_batch", lambda js: replies[: len(js)])
    relevant, rejected = classify_and_filter(jobs, set(), set(), "test")
    assert [j["url"] for j in relevant] == ["u1"]
    retry = [r for r in rejected if r.get("retry")]
    final = [r for r in rejected if not r.get("retry")]
    assert [r["url"] for r in retry] == ["u2"]
    assert [r["url"] for r in final] == ["u3"]


def test_scrape_node_does_not_store_retry_jobs(monkeypatch, boards_profile):
    from agent.nodes import scrape

    stored = []
    monkeypatch.setattr(scrape, "cleanup_old_data", lambda: None)
    monkeypatch.setattr(scrape, "get_existing_job_urls", lambda: set())
    monkeypatch.setattr(scrape, "get_blacklisted_companies", lambda: set())
    monkeypatch.setattr(scrape, "insert_rejected_jobs", lambda rows: stored.extend(rows))
    boards_profile()
    monkeypatch.setattr(
        scrape,
        "scrape_jobspy",
        lambda *a: ([], [{"url": "u1", "reason": "sales"}, {"url": "u2", "reason": "x", "retry": True}]),
    )
    result = scrape.scrape_node({"search_queries": [], "location": "United States"})
    assert [r["url"] for r in stored] == ["u1"]
    assert result["retry_count"] == 1


def test_jobs_without_title_or_url_never_reach_the_model(monkeypatch):
    from agent.nodes.scrapers._classify import classify_and_filter

    sent = []
    monkeypatch.setattr(job_classifier, "classify_batch", lambda js: sent.extend(js) or [
        parse_reply(_reply()) for _ in js])
    jobs = [
        {"url": "u1", "title": "Data Analyst", "company": "", "description": "SQL"},
        {"url": "u2", "title": "  ", "company": "acme", "description": "SQL"},
        {"url": "", "title": "Data Analyst", "company": "acme", "description": "SQL"},
    ]
    relevant, rejected = classify_and_filter(jobs, set(), set(), "test")
    assert [j["url"] for j in sent] == ["u1"]           # a missing company is fine
    assert [j["url"] for j in relevant] == ["u1"] and rejected == []
