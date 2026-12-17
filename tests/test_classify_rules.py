"""Description rules run before the paid classifier (finding B4)."""

import pytest

from agent.nodes.scrapers._classify import classify_and_filter
from agent.tools import job_classifier
from config import candidate
from config.variants import ACTIVE_VARIANTS

pytestmark = pytest.mark.usefixtures("ai_data_profile")

OK = {"status": "ok", "relevant": True, "variant": ACTIVE_VARIANTS[0], "reason": "fits",
      "confidence": 0.9, "secondary_variant": ""}


def _job(n, description):
    return {"url": f"u{n}", "title": "Senior Data Scientist", "company": "acme", "description": description}


@pytest.fixture
def classified(monkeypatch):
    seen = []

    def fake(jobs):
        seen.extend(j["url"] for j in jobs)
        return [dict(OK) for _ in jobs]

    monkeypatch.setattr(job_classifier, "classify_batch", fake)
    monkeypatch.setattr(candidate, "PERSONAL_INFO_PATH", candidate.PERSONAL_INFO_PATH.with_name("absent.yaml"))
    monkeypatch.setattr(candidate, "SCREENING_ANSWERS_PATH", candidate.PERSONAL_INFO_PATH.with_name("absent.yaml"))
    monkeypatch.delenv("NEEDS_VISA_SPONSORSHIP", raising=False)
    return seen


def test_disqualified_descriptions_never_reach_the_classifier(classified):
    jobs = [
        _job(1, "Build ML models. Active TS/SCI clearance required."),
        _job(2, "Build ML models. Fluency in German is required."),
        _job(3, "Build ML models in Python."),
    ]
    relevant, rejected = classify_and_filter(jobs, set(), set(), "test")
    assert classified == ["u3"]
    assert [j["url"] for j in relevant] == ["u3"]
    reasons = {r["url"]: r["reason"] for r in rejected}
    assert "clearance" in reasons["u1"] and "language" in reasons["u2"]


def test_no_sponsorship_is_flagged_while_the_answer_is_unset(classified):
    relevant, rejected = classify_and_filter(
        [_job(1, "Build ML models. We are unable to sponsor visas.")], set(), set(), "test"
    )
    assert rejected == []
    assert relevant[0]["flags"] == ["no visa sponsorship"]


def test_no_sponsorship_rejects_once_the_user_says_they_need_it(classified, monkeypatch):
    monkeypatch.setenv("NEEDS_VISA_SPONSORSHIP", "true")
    relevant, rejected = classify_and_filter(
        [_job(1, "Build ML models. We are unable to sponsor visas.")], set(), set(), "test"
    )
    assert relevant == []
    assert rejected[0]["reason"] == "local: no visa sponsorship"


def test_needs_visa_sponsorship_reads_confirmed_answers_only(monkeypatch, tmp_path):
    monkeypatch.delenv("NEEDS_VISA_SPONSORSHIP", raising=False)
    path = tmp_path / "personal_info.yaml"
    monkeypatch.setattr(candidate, "PERSONAL_INFO_PATH", path)
    monkeypatch.setattr(candidate, "SCREENING_ANSWERS_PATH", tmp_path / "screening_answers.yaml")
    assert candidate.needs_visa_sponsorship() is None          # no file
    path.write_text("needs_visa_sponsorship:\n", encoding="utf-8")
    assert candidate.needs_visa_sponsorship() is None          # unset
    path.write_text("needs_visa_sponsorship: maybe\n", encoding="utf-8")
    assert candidate.needs_visa_sponsorship() is None          # not a yes or no
    path.write_text("needs_visa_sponsorship: false\n", encoding="utf-8")
    assert candidate.needs_visa_sponsorship() is False
    path.write_text("", encoding="utf-8")
    monkeypatch.setenv("NEEDS_VISA_SPONSORSHIP", "yes")
    assert candidate.needs_visa_sponsorship() is True          # environment alone (Railway)


def test_sponsorship_has_one_answer(monkeypatch, tmp_path):
    monkeypatch.delenv("NEEDS_VISA_SPONSORSHIP", raising=False)
    personal = tmp_path / "personal_info.yaml"
    screening = tmp_path / "screening_answers.yaml"
    monkeypatch.setattr(candidate, "PERSONAL_INFO_PATH", personal)
    monkeypatch.setattr(candidate, "SCREENING_ANSWERS_PATH", screening)
    screening.write_text('require_sponsorship: "Yes"\n', encoding="utf-8")
    assert candidate.needs_visa_sponsorship() is True          # the form answer counts
    personal.write_text("needs_visa_sponsorship: true\n", encoding="utf-8")
    assert candidate.needs_visa_sponsorship() is True          # agreeing sources
    personal.write_text("needs_visa_sponsorship: false\n", encoding="utf-8")
    assert candidate.needs_visa_sponsorship() is None          # contradiction: unknown
    personal.write_text("", encoding="utf-8")
    monkeypatch.setenv("NEEDS_VISA_SPONSORSHIP", "no")
    assert candidate.needs_visa_sponsorship() is None          # environment disagrees
