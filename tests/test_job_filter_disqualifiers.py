"""Description rules: language, clearance, licence, sponsorship (finding B4)."""

import pytest

from agent.tools import job_filter
from agent.tools.job_filter import (
    description_disqualifier,
    sponsorship_not_offered,
    title_reject_reason,
)

pytestmark = pytest.mark.usefixtures("ai_data_profile")


@pytest.mark.parametrize(
    "text, word",
    [
        ("Fluency in German is required.", "language"),
        ("Must be fluent in French and English.", "language"),
        ("Native-level Japanese required.", "language"),
        ("Business-level Mandarin proficiency is mandatory.", "language"),
        ("You are proficient in Spanish (required).", "language"),
        ("Active Top Secret clearance required.", "clearance"),
        ("Must hold an active TS/SCI clearance.", "clearance"),
        ("Candidates must have a current security clearance.", "clearance"),
        ("Active CPA license required.", "license"),
    ],
)
def test_disqualifiers_found(text, word):
    reason = description_disqualifier(text)
    assert reason is not None
    assert word in reason


@pytest.mark.parametrize(
    "text",
    [
        "Fluency in English required; Spanish is a plus.",
        "Spanish or French a plus.",
        "We work with customers in Germany and France.",
        "Experience with Japanese markets preferred.",
        "German language skills are nice to have.",
        "Ability to obtain a security clearance is a plus.",
        "We are proficient at building ML systems.",
        "Russian or Kazakh language skills required.",
        "You must enjoy working with Japanese partners.",
        "",
    ],
)
def test_disqualifiers_not_found(text):
    assert description_disqualifier(text) is None


def test_private_alias_kept():
    assert job_filter._description_disqualifier("Active Top Secret clearance required.") is not None


@pytest.mark.parametrize(
    "text",
    [
        "We are unable to sponsor visas for this role.",
        "This position is not eligible for visa sponsorship.",
        "Visa sponsorship is not available.",
        "Applicants must be authorized to work in the U.S. without the need for employer sponsorship now or in the future.",
        "We do not offer immigration sponsorship.",
        "No visa sponsorship.",
        "The company will not sponsor applicants for work visa status.",
        "Sponsorship is not available for this position.",
        "We cannot provide H-1B sponsorship.",
    ],
)
def test_no_sponsorship_found(text):
    assert sponsorship_not_offered(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "Visa sponsorship available.",
        "We sponsor visas for qualified candidates.",
        "We are open to sponsoring H-1B visas.",
        "We sponsor hackathons and community events.",
        "We do not discriminate on the basis of race, religion, national origin, citizenship or immigration status.",
        "We will not tolerate discrimination. Visa sponsorship is available.",
        "",
    ],
)
def test_no_sponsorship_not_found(text):
    assert sponsorship_not_offered(text) is None


@pytest.mark.parametrize(
    "title, rejected",
    [
        ("QA Engineer", True),
        ("Recruiter", True),
        ("Software Engineer", True),
        ("Software Engineer, Machine Learning", False),
        ("Senior Data Scientist", False),
        ("ML Engineer", False),
        ("Office Manager", False),
    ],
)
def test_title_reject_reason(title, rejected):
    assert (title_reject_reason(title) is not None) == rejected


def test_heuristic_reject_reason_still_rejects_vague_title_without_description():
    assert job_filter._heuristic_reject_reason("Office Manager", "") is not None
    assert job_filter._heuristic_reject_reason("Data Scientist", "") is None


def test_sponsorship_is_a_flag_not_a_title_or_description_rule():
    """Whether sponsorship matters depends on the user's answer, which is unset."""
    from agent.ranking.rules import check_hard_rules

    job = {"title": "Senior Data Scientist",
           "description": "Build ML models in Python. We are unable to sponsor visas."}
    result = check_hard_rules(job, needs_sponsorship=None, work_countries=None)
    assert result.reason is None and result.flags == ["no visa sponsorship"]
