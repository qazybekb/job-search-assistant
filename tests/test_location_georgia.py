""""Georgia" is a US state and a country: read it as the US only with a US signal."""

import pytest

from agent.tools.location import parse_location


@pytest.mark.parametrize("text, countries", [
    ("Tbilisi, Georgia", {"GE"}),
    ("Batumi, Georgia", {"GE"}),
    ("Tbilisi", {"GE"}),
    ("Georgia", set()),                         # ambiguous: no country
    ("Remote - Georgia", set()),
    ("Atlanta, Georgia", {"US"}),               # known US city
    ("Savannah, Georgia", {"US"}),
    ("Alpharetta, Georgia", {"US"}),
    ("Georgia, USA", {"US"}),                   # other US signal
    ("Georgia, United States", {"US"}),
    ("Atlanta, GA", {"US"}),
    ("GA", {"US"}),
    ("Georgia (country)", {"GE"}),
    ("Tbilisi, Georgia; New York, NY", {"GE", "US"}),
    ("Georgia; Austin, TX", {"US"}),            # the bare piece stays ambiguous
])
def test_georgia(text, countries):
    assert parse_location(text).countries == frozenset(countries)


@pytest.mark.parametrize("text, countries", [
    ("Virginia", {"US"}),                       # other state names are unchanged
    ("West Virginia", {"US"}),
    ("New York, NY", {"US"}),
    ("Berlin, DE", {"DE"}),
    ("Cambridge, UK", {"GB"}),
])
def test_other_places_unchanged(text, countries):
    assert parse_location(text).countries == frozenset(countries)
