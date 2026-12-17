"""Hard rules run before any ranker; they reject only on confirmed answers."""

import pytest

from agent.ranking.rules import check_hard_rules, location_reject_reason
from config import candidate

NO_SPONSOR = "We are unable to sponsor visas for this role."
US = frozenset({"US"})


def job(**extra):
    base = {"title": "Machine Learning Engineer", "description": "Build models in Python.",
            "location": "New York, NY"}
    base.update(extra)
    return base


@pytest.mark.parametrize("location, countries, rejected", [
    ("Berlin, DE", US, True),
    ("Bangalore, India", US, True),
    ("New York, NY", US, False),
    ("London or New York", US, False),        # one acceptable country is enough
    ("Remote", US, False),                    # no country named: kept
    ("Remote in Europe", US, False),          # a region, not a country: kept
    ("", US, False),
    ("Berlin, DE", None, False),              # countries unset: no rule
    ("Dubai, UAE", frozenset({"US", "AE"}), False),
])
def test_location_rule(location, countries, rejected):
    assert (location_reject_reason(location, countries) is not None) is rejected


def test_location_reason_names_the_countries():
    assert location_reject_reason("Berlin, DE", US) == "location outside your countries (DE)"


def test_no_sponsorship_is_flagged_while_the_answer_is_unset():
    result = check_hard_rules(job(description=NO_SPONSOR), needs_sponsorship=None, work_countries=None)
    assert not result.rejected
    assert result.flags == ["no visa sponsorship"]


def test_no_sponsorship_rejects_when_the_user_needs_it():
    result = check_hard_rules(job(description=NO_SPONSOR), needs_sponsorship=True, work_countries=None)
    assert result.reason == "no visa sponsorship"


def test_no_sponsorship_is_only_a_flag_when_the_user_does_not_need_it():
    result = check_hard_rules(job(description=NO_SPONSOR), needs_sponsorship=False, work_countries=None)
    assert not result.rejected and result.flags == ["no visa sponsorship"]


def test_title_and_description_rules_still_apply():
    assert check_hard_rules(job(title="Senior Recruiter"), needs_sponsorship=None, work_countries=None).rejected
    clearance = job(description="Active TS/SCI security clearance required.")
    assert check_hard_rules(clearance, needs_sponsorship=None, work_countries=None).rejected


def test_existing_flags_are_kept_once():
    result = check_hard_rules(job(description=NO_SPONSOR, flags=["no visa sponsorship"]),
                              needs_sponsorship=None, work_countries=None)
    assert result.flags == ["no visa sponsorship"]


def test_work_countries_setting(monkeypatch, ai_data_profile, use_profile, tmp_path):
    from tests.profiles import NURSE_RESUME, NURSE_SEARCH, write_profile

    monkeypatch.delenv("WORK_COUNTRIES", raising=False)
    assert candidate.work_countries() is None              # countries: [] in search.yaml
    write_profile(tmp_path / "p", search={**NURSE_SEARCH, "countries": ["de", "AT"]},
                  resumes=[{"name": NURSE_RESUME, "file": "resumes/cv.pdf", "description": "Nurse"}])
    use_profile(tmp_path / "p")
    assert candidate.work_countries() == frozenset({"DE", "AT"})
    monkeypatch.setenv("WORK_COUNTRIES", "US")
    assert candidate.work_countries() == frozenset({"US"})
    monkeypatch.setenv("WORK_COUNTRIES", " , ")
    assert candidate.work_countries() is None
