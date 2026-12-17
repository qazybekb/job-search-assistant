"""Location parsing and scoring (finding B2)."""

import pytest

from agent.tools.composite_scorer import compute_location_score
from agent.tools.location import parse_location


@pytest.mark.parametrize(
    "text, countries",
    [
        ("Berlin, DE", {"DE"}),
        ("Wilmington, DE", {"US"}),
        ("Bangalore, IN", {"IN"}),
        ("Bengaluru, India", {"IN"}),
        ("Indianapolis, IN", {"US"}),
        ("Atlanta, GA", {"US"}),
        ("San Francisco, CA", {"US"}),
        ("Toronto, ON", {"CA"}),
        ("Vancouver, BC", {"CA"}),
        ("Toronto, Canada", {"CA"}),
        ("Bucharest, Romania", {"RO"}),
        ("Romania", {"RO"}),
        ("Muscat, Oman", {"OM"}),
        ("Dubai, UAE", {"AE"}),
        ("Riyadh, Saudi Arabia", {"SA"}),
        ("London, UK", {"GB"}),
        ("London", {"GB"}),
        ("Washington, DC", {"US"}),
        ("New York", {"US"}),
        ("US, CA, Santa Clara", {"US"}),
        ("India, Bengaluru", {"IN"}),
        ("Germany, Munich", {"DE"}),
        ("San Francisco, CA; London, UK", {"US", "GB"}),
        ("New York, NY | Toronto, Canada", {"US", "CA"}),
        ("Austin, TX, US", {"US"}),
        ("United States", {"US"}),
        ("USA", {"US"}),
        ("Remote - US", {"US"}),
        ("Remote in Europe", set()),
        ("Remote", set()),
        ("", set()),
        ("Hybrid", set()),
        ("Cambridge, UK", {"GB"}),
        ("Cambridge, MA", {"US"}),
        ("Santa Clara, California", {"US"}),
        ("Austin, Texas", {"US"}),
        ("Remote - New Jersey", {"US"}),
        ("Albuquerque, New Mexico", {"US", "MX"}),
    ],
)
def test_parse_location_countries(text, countries):
    assert parse_location(text).countries == frozenset(countries)


def test_parse_location_remote_and_regions():
    loc = parse_location("Remote in Europe")
    assert loc.remote is True
    assert loc.regions == frozenset({"EUROPE"})
    assert parse_location("Remote (EMEA)").regions == frozenset({"EMEA"})
    assert parse_location("Remote - US").remote is True
    assert parse_location("San Francisco, CA").remote is False
    assert parse_location("Anywhere").remote is True
    assert parse_location(None).countries == frozenset()


@pytest.mark.parametrize(
    "location, salary, is_remote, expected",
    [
        # Reproduced in the review: foreign jobs scored as US jobs.
        ("Berlin, DE", "", False, 0.40),
        ("Bangalore, IN", "", False, 0.40),
        ("Remote in Europe", "", False, 0.40),
        ("Bucharest, Romania", "", False, 0.40),
        ("London, UK", "$120,000 - $150,000", False, 0.40),
        # US and Middle East
        ("Wilmington, DE", "", False, 1.0),
        ("Indianapolis, IN", "", False, 1.0),
        ("Muscat, Oman", "", False, 1.0),
        ("Dubai, UAE", "", False, 1.0),
        ("San Francisco, CA; London, UK", "", False, 1.0),
        ("Remote - US", "", False, 1.0),
        ("US, CA, Santa Clara", "", False, 1.0),
        # Other countries and regions
        ("Toronto, ON", "", False, 0.40),
        ("Remote (EMEA)", "", False, 0.40),
        ("London, UK | Remote", "", False, 0.40),
        # Salary currency
        ("", "$100,000 - $150,000 USD", False, 1.0),
        ("Remote", "$150,000 - $200,000", False, 1.0),
        ("Remote", "CAD 100,000 - 120,000", False, 0.40),
        ("Toronto, Canada", "CA$120,000", False, 0.40),
        ("", "A$150,000", False, 0.40),
        ("New York", "£80,000", False, 0.40),
        ("", "€70,000 - €100,000 EUR", False, 0.40),
        # No geography
        ("Remote", "", False, 0.85),
        ("Anywhere", "", False, 0.85),
        ("", "", True, 0.85),
        ("", "", False, 0.70),
        (None, "", False, 0.70),
        ("Hybrid", "", False, 0.70),
    ],
)
@pytest.mark.usefixtures("ai_data_profile")
def test_compute_location_score(location, salary, is_remote, expected):
    assert compute_location_score(location, salary, is_remote) == expected
