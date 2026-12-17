"""only_places in search.yaml: on-site jobs only in the cities and states the user names."""

import pytest

from agent.nodes.scrapers._classify import choose_to_read, classify_read, deferred_classification
from agent.ranking.places import place_reject_reason


def kept(location, *places, remote=False):
    return place_reject_reason(location, remote, places) is None


@pytest.mark.parametrize("location, places", [
    ("Chicago, IL", ["Chicago"]),
    ("Chicago, Illinois, United States", ["IL"]),
    ("US-IL-Chicago", ["Illinois"]),
    ("Naperville, IL", ["Illinois"]),
    ("US, CA, San Jose", ["California"]),
    ("Toronto, ON", ["Ontario"]),
    ("London, UK; Austin, TX", ["Boston", "Austin"]),
    ("chicago", ["Chicago"]),
    ("Seattle, Washington", ["WA"]),
    ("Seattle, WA", ["Washington"]),                    # a city and a state: both count
    ("Washington, DC", ["Washington"]),
    ("Bellevue, Washington", ["Washington"]),
    ("Chicago, Illinois", ["Chicago, IL"]),             # one item with a comma: the place before it
    ("DE-Berlin", ["Berlin"]),
    ("London, England", ["London"]),
])
def test_a_job_in_one_of_the_places_is_kept(location, places):
    assert kept(location, *places)


@pytest.mark.parametrize("location, places", [
    ("Dallas, TX", ["Chicago"]),
    ("Dallas, Texas, United States", ["IL", "NY"]),
    ("Washington, DC", ["WA"]),
    ("Washington, D.C.", ["WA"]),
    ("Walk in Clinic, Portland, OR", ["IN"]),             # "in" is not Indiana, "OR" is not "or"
    ("Yorkville, TX", ["York"]),
    ("Naperville, IL", ["Chicago, IL"]),
    ("Bellevue, Washington", ["Chicago", "IL"]),
    ("DE-Berlin", ["Chicago", "IL"]),
    ("London, England", ["Chicago", "IL"]),
    ("New York City, NY", ["Chicago", "IL"]),
    ("Dallas, TX;", ["Chicago"]),                        # an empty piece is not an unclear place
])
def test_a_job_somewhere_else_is_turned_away(location, places):
    assert not kept(location, *places)


@pytest.mark.parametrize("location", [
    "", "United States", "3 Locations", "Multiple Locations", "Remote", "Remote - Texas", "US Remote", "Hybrid", "USA; Canada",
    "9 Locations", "United States of America", "Remote-Friendly (Travel-Required) | San Francisco, CA",
    "Ontario - Remote", "Virtual", "Telecommute", "Home Based", "Field Based", "EMEA", "Nationwide",
    "Dallas, TX; Multiple Locations", "Dallas, TX | United States",
])
def test_the_rule_never_guesses(location):
    assert kept(location, "Chicago")


def test_remote_jobs_and_no_rule():
    assert kept("Dallas, TX", "Chicago", remote=True)
    assert kept("Dallas, TX")


@pytest.mark.parametrize("location, kept_or_not", [
    ("New York City, NY", True), ("New York, NY", True), ("Brooklyn, NY", True), ("Manhattan", True),
    ("Queens, New York", True), ("NY-New York", True), ("Albany, NY", True), ("Buffalo, New York", True),
    ("Jersey City, NJ", False), ("Newark, NJ", False), ("Dallas, TX", False),
])
def test_new_york_is_the_city_and_the_state(location, kept_or_not):
    """"New York" names a city and a state: the rule keeps both, so nothing meant is lost."""
    assert kept(location, "New York") is kept_or_not
    assert kept(location, "New York", "NY") is kept_or_not
    assert kept(location, "NY") is kept_or_not


@pytest.mark.parametrize("location, kept_or_not", [
    ("New York, NY", True), ("Brooklyn, NY", True), ("Manhattan", True), ("Staten Island", True),
    ("Albany, NY", False), ("Jersey City, NJ", False),
])
def test_new_york_city_is_the_city_only(location, kept_or_not):
    assert kept(location, "New York City") is kept_or_not
    assert kept(location, "NYC") is kept_or_not


def test_the_rule_is_read_from_the_profile(tmp_path, use_profile):
    from tests.profiles import AI_DATA_RESUMES, AI_DATA_SEARCH, write_profile

    use_profile(write_profile(tmp_path, search={**AI_DATA_SEARCH, "only_places": ["Chicago", "IL"]},
                              resumes=AI_DATA_RESUMES))
    jobs = [{"title": "Data Analyst", "company": "Acme", "url": f"u{n}", "location": place, "description": "SQL"}
            for n, place in enumerate(["Chicago, IL", "Dallas, TX", "United States"])]
    from agent.nodes.scrapers._classify import classify_and_filter

    with deferred_classification():
        passed, rejected = classify_and_filter(jobs, set(), set(), "test")
    assert [j["url"] for j in passed] == ["u0", "u2"]
    assert rejected[0]["reason"] == "local: not in your places (Dallas, TX)"


def test_jobs_past_the_limit_wait_and_skipped_companies_are_not_recorded():
    jobs = [{"title": f"Data Analyst {n}", "company": "Acme", "url": f"u{n}", "location": "US", "description": ""}
            for n in range(4)]
    to_read, others = choose_to_read(jobs, 2, lambda job: "no" if job["url"] == "u0" else None)
    assert [j["url"] for j in to_read] == ["u1", "u2"]
    with deferred_classification():
        passed, rejected = classify_read(to_read + [dict(j) for j in others], set(), set(), "test")
        assert classify_read([dict(j) for j in others], set(), {"acme"}, "test") == ([], [])
    assert [j["url"] for j in passed] == ["u1", "u2"]
    assert [(r["url"], r["reason"] == "local: no", bool(r.get("retry"))) for r in rejected] == [
        ("u0", True, False), ("u3", False, True)]


def test_a_job_turned_away_before_its_page_is_read_is_turned_away_after(tmp_path, use_profile):
    """The free rules give the same answer with or without the description,
    so not reading a page never keeps out a job that reading would have let in."""
    from agent.nodes.scrapers._classify import title_or_place_reason
    from agent.ranking.rules import check_hard_rules
    from tests.profiles import AI_DATA_RESUMES, AI_DATA_SEARCH, write_profile

    use_profile(write_profile(tmp_path, search={**AI_DATA_SEARCH, "countries": ["US"], "only_places": ["Chicago"]},
                              resumes=AI_DATA_RESUMES))
    rule_out = title_or_place_reason()
    jobs = [{"title": title, "location": place, "is_remote": remote, "url": "u", "company": "Acme"}
            for title in ("Data Scientist", "QA Engineer", "Recruiter", "Software Engineer")
            for place in ("Chicago, IL", "Dallas, TX", "London, UK", "Remote", "3 Locations", "")
            for remote in (False, True)]
    for job in jobs:
        before = rule_out(job)
        after = check_hard_rules({**job, "description": "Python, SQL and machine learning."},
                                 needs_sponsorship=None, work_countries=frozenset({"US"}), only_places=("Chicago",))
        assert (before is None) == (after.reason is None), (job, before, after.reason)
        if before:
            assert after.reason == before


@pytest.mark.parametrize("location, places", [
    ("Washington, D.C.", ["DC"]), ("Washington D.C.", ["DC"]), ("Washington, DC", ["DC"]),
    ("Washington, D.C.", ["Washington, DC"]), ("Chicagoland", ["Chicago"]), ("Long Island City, NY", ["NYC"]),
    ("Saint Louis, MO", ["St. Louis"]), ("St Louis, MO", ["Saint Louis"]), ("SF Bay Area", ["San Francisco"]),
])
def test_other_ways_to_write_a_place(location, places):
    assert kept(location, *places)


@pytest.mark.parametrize("location", [
    "Store 1234", "In-Store", "Corporate Office", "Field Sales - Midwest", "Headquarters", "Retail Store #42",
    "Regional Office", "HQ",
])
def test_places_that_say_nothing_are_kept(location):
    assert kept(location, "Chicago")
