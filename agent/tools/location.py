"""Parse free-form job locations into countries, regions and a remote flag.

Fixes finding B2: naive substring matching scored foreign jobs as US jobs
("Berlin, DE" matched Delaware, "Bangalore, IN" matched Indiana, "Romania"
matched "Oman", ...). Country names and known cities are matched case-
insensitively with word boundaries; two-letter uppercase parts are treated as
US state / Canadian province codes only when no other part of the same
location names a known non-US city or country.

Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Location:
    """Parsed job location.

    Attributes:
        countries: ISO 3166 alpha-2 codes mentioned in the text ("US", "GB", ...).
        regions: Subset of {"EUROPE", "EMEA", "APAC", "LATAM", "MIDDLE_EAST",
            "GLOBAL"} mentioned in the text.
        remote: True when the text signals remote work ("remote", "work from
            home", "wfh", "anywhere").
    """

    countries: frozenset[str]
    regions: frozenset[str]
    remote: bool


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

_US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID",
    "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS",
    "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK",
    "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV",
    "WI", "WY", "DC",
}

_CA_PROVINCES = {"ON", "BC", "QC", "AB", "MB", "NS"}

# (alias, ISO alpha-2 code, uppercase-only). Aliases are matched on
# alphanumeric word boundaries; case-insensitive unless uppercase_only.
_COUNTRY_ALIASES: list[tuple[str, str, bool]] = [
    # United States
    ("United States", "US", False),
    ("United States of America", "US", False),
    ("USA", "US", False),
    ("U.S.", "US", False),
    ("US", "US", True),  # bare "us" is a common English word
    # United Kingdom & Ireland
    ("United Kingdom", "GB", False),
    ("Great Britain", "GB", False),
    ("UK", "GB", True),
    ("England", "GB", False),
    ("Ireland", "IE", False),
    # Europe
    ("Germany", "DE", False),
    ("France", "FR", False),
    ("Netherlands", "NL", False),
    ("Spain", "ES", False),
    ("Portugal", "PT", False),
    ("Italy", "IT", False),
    ("Poland", "PL", False),
    ("Sweden", "SE", False),
    ("Denmark", "DK", False),
    ("Norway", "NO", False),
    ("Finland", "FI", False),
    ("Switzerland", "CH", False),
    ("Austria", "AT", False),
    ("Belgium", "BE", False),
    ("Czech Republic", "CZ", False),
    ("Czechia", "CZ", False),
    ("Ukraine", "UA", False),
    ("Romania", "RO", False),
    # Middle East & Africa
    ("Israel", "IL", False),
    ("United Arab Emirates", "AE", False),
    ("UAE", "AE", False),
    ("Saudi Arabia", "SA", False),
    ("Saudi", "SA", False),
    ("Qatar", "QA", False),
    ("Bahrain", "BH", False),
    ("Kuwait", "KW", False),
    ("Oman", "OM", False),
    ("Turkey", "TR", False),
    ("Egypt", "EG", False),
    ("South Africa", "ZA", False),
    ("Nigeria", "NG", False),
    # Asia-Pacific
    ("India", "IN", False),
    ("Singapore", "SG", False),
    ("Japan", "JP", False),
    ("China", "CN", False),
    ("South Korea", "KR", False),
    ("Taiwan", "TW", False),
    ("Hong Kong", "HK", False),
    ("Australia", "AU", False),
    ("New Zealand", "NZ", False),
    ("Philippines", "PH", False),
    ("Vietnam", "VN", False),
    ("Indonesia", "ID", False),
    ("Malaysia", "MY", False),
    ("Kazakhstan", "KZ", False),
    # Americas
    ("Canada", "CA", False),
    ("Brazil", "BR", False),
    ("Mexico", "MX", False),
    ("Argentina", "AR", False),
    ("Colombia", "CO", False),
    # Georgia (country). Bare "Georgia" is ambiguous with the US state and
    # is handled per-piece in parse_location instead.
    ("Georgia (country)", "GE", False),
]

# US state names. "New Mexico" also matches the Mexico alias; the US match
# keeps such a job preferred. "Georgia" is not listed: it is ambiguous with
# the country and only counts as the US with a US signal in the same piece.
_US_STATE_NAMES = (
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado",
    "Connecticut", "Delaware", "Florida", "Hawaii", "Idaho",
    "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine",
    "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi",
    "Missouri", "Montana", "Nebraska", "Nevada", "New Hampshire", "New Jersey",
    "New Mexico", "New York State", "North Carolina", "North Dakota", "Ohio",
    "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina",
    "South Dakota", "Tennessee", "Texas", "Utah", "Vermont", "Virginia",
    "West Virginia", "Wisconsin", "Wyoming",
)

# Known cities -> country. Includes the major US tech cities from
# composite_scorer._US_CITIES plus the cities common on job boards.
_CITY_COUNTRY: dict[str, str] = {
    # United States
    "new york": "US", "san francisco": "US", "los angeles": "US",
    "chicago": "US", "seattle": "US", "austin": "US", "boston": "US",
    "denver": "US", "atlanta": "US", "miami": "US", "dallas": "US",
    "houston": "US", "phoenix": "US", "philadelphia": "US", "san jose": "US",
    "san diego": "US", "portland": "US", "minneapolis": "US", "nashville": "US",
    "raleigh": "US", "charlotte": "US", "pittsburgh": "US", "detroit": "US",
    "columbus": "US", "indianapolis": "US", "salt lake city": "US",
    "tampa": "US", "orlando": "US", "las vegas": "US", "washington": "US",
    "palo alto": "US", "mountain view": "US", "menlo park": "US",
    "sunnyvale": "US", "cupertino": "US", "redmond": "US", "bellevue": "US",
    "cambridge": "US", "brooklyn": "US", "santa clara": "US",
    "san mateo": "US", "oakland": "US", "irvine": "US", "jersey city": "US",
    "arlington": "US", "reston": "US", "mclean": "US", "boulder": "US",
    "savannah": "US", "alpharetta": "US", "marietta": "US",
    # Canada
    "toronto": "CA", "vancouver": "CA", "montreal": "CA", "ottawa": "CA",
    # United Kingdom & Ireland
    "london": "GB", "manchester": "GB", "dublin": "IE",
    # Germany
    "berlin": "DE", "munich": "DE", "hamburg": "DE", "frankfurt": "DE",
    # France
    "paris": "FR",
    # Netherlands
    "amsterdam": "NL",
    # Spain
    "madrid": "ES", "barcelona": "ES",
    # Portugal
    "lisbon": "PT",
    # Switzerland
    "zurich": "CH",
    # Nordics
    "stockholm": "SE", "copenhagen": "DK",
    # Poland
    "warsaw": "PL", "krakow": "PL",
    # Romania
    "bucharest": "RO",
    # Czechia
    "prague": "CZ",
    # Austria
    "vienna": "AT",
    # Israel
    "tel aviv": "IL",
    # India
    "bangalore": "IN", "bengaluru": "IN", "hyderabad": "IN", "pune": "IN",
    "chennai": "IN", "mumbai": "IN", "delhi": "IN", "new delhi": "IN",
    "gurgaon": "IN", "gurugram": "IN", "noida": "IN",
    # Singapore
    "singapore": "SG",
    # Japan
    "tokyo": "JP",
    # South Korea
    "seoul": "KR",
    # Taipei
    "taipei": "TW",
    # Australia
    "sydney": "AU", "melbourne": "AU",
    # Brazil
    "sao paulo": "BR",
    # Mexico
    "mexico city": "MX",
    # Middle East
    "dubai": "AE", "abu dhabi": "AE", "riyadh": "SA", "jeddah": "SA",
    "doha": "QA", "manama": "BH", "kuwait city": "KW", "muscat": "OM",
    # Georgia (country)
    "tbilisi": "GE", "batumi": "GE",
}

# ---------------------------------------------------------------------------
# Compiled patterns
# ---------------------------------------------------------------------------


def _boundary_pattern(name: str, *, flags: int = re.IGNORECASE) -> re.Pattern[str]:
    """Compile ``name`` as a whole-word match on alphanumeric boundaries."""
    return re.compile(
        rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", flags
    )


_COUNTRY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (_boundary_pattern(alias, flags=(0 if uppercase_only else re.IGNORECASE)), code)
    for alias, code, uppercase_only in _COUNTRY_ALIASES
]

_CITY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (_boundary_pattern(city), code) for city, code in _CITY_COUNTRY.items()
]

_STATE_NAME_PATTERNS: list[re.Pattern[str]] = [
    _boundary_pattern(name) for name in _US_STATE_NAMES
]

# "Georgia" (state) is handled separately from _US_STATE_NAMES because it
# doubles as the country name; see _has_us_signal below.
_GEORGIA_PATTERN = _boundary_pattern("Georgia")

_REGION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bEurope(?:an)?\b", re.IGNORECASE), "EUROPE"),
    (re.compile(r"\bEMEA\b", re.IGNORECASE), "EMEA"),
    (re.compile(r"\bAPAC\b|\bAsia\b", re.IGNORECASE), "APAC"),
    (re.compile(r"\bLATAM\b|\bLatin America\b", re.IGNORECASE), "LATAM"),
    (re.compile(r"\bMiddle East\b|\bGCC\b", re.IGNORECASE), "MIDDLE_EAST"),
    (re.compile(r"\bWorldwide\b|\bGlobal\b|\bAnywhere\b", re.IGNORECASE), "GLOBAL"),
]

_REMOTE_PATTERN = re.compile(
    r"\bremote\b|\bwork from home\b|\bwfh\b|\banywhere\b", re.IGNORECASE
)

# Split multi-location strings: "San Francisco, CA; London, UK",
# "New York, NY | Toronto, Canada", "US/Canada", "Remote or US".
# " or " is matched case-sensitively with surrounding spaces so that the
# Oregon abbreviation "OR" is not treated as the English word "or".
_SPLIT_RE = re.compile(r";|\||/| or ")


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _is_foreign_indicator(part: str) -> bool:
    """True when ``part`` names a known city or country outside the US."""
    for pattern, code in _CITY_PATTERNS:
        if code != "US" and pattern.search(part):
            return True
    for pattern, code in _COUNTRY_PATTERNS:
        if code != "US" and pattern.search(part):
            return True
    return False


def _has_us_signal(piece: str, parts: list[str]) -> bool:
    """True when ``piece`` also carries a US signal: a known US city, the
    "GA" state code, or a US country alias. Used to decide whether the
    ambiguous state name "Georgia" may be read as the US."""
    for pattern, code in _CITY_PATTERNS:
        if code == "US" and pattern.search(piece):
            return True
    for pattern, code in _COUNTRY_PATTERNS:
        if code == "US" and pattern.search(piece):
            return True
    return "GA" in parts


def parse_location(text: str | None) -> Location:
    """Parse a free-form location string into a :class:`Location`."""
    if not text or not text.strip():
        return Location(frozenset(), frozenset(), False)

    regions = {
        region for pattern, region in _REGION_PATTERNS if pattern.search(text)
    }
    remote = bool(_REMOTE_PATTERN.search(text))

    countries: set[str] = set()

    # Country names/aliases anywhere in the text (word-bounded).
    for pattern, code in _COUNTRY_PATTERNS:
        if pattern.search(text):
            countries.add(code)

    # Two-letter codes and cities are interpreted per location piece, since
    # "Berlin, DE" must not read "DE" as Delaware while the piece also names
    # a non-US city. A piece that names its country explicitly is not
    # second-guessed by a city name ("Cambridge, UK" is not Massachusetts).
    for piece in _SPLIT_RE.split(text):
        parts = [p.strip() for p in piece.split(",") if p.strip()]
        if not parts:
            continue
        if any(p.search(piece) for p in _STATE_NAME_PATTERNS):
            countries.add("US")
        # "Georgia" is read as the US state only when the same piece also
        # carries a US signal; a bare "Georgia" (or "Tbilisi, Georgia")
        # stays ambiguous / names the country.
        if _GEORGIA_PATTERN.search(piece) and _has_us_signal(piece, parts):
            countries.add("US")
        named_country = any(p.search(piece) for p, _ in _COUNTRY_PATTERNS)
        foreign = any(_is_foreign_indicator(part) for part in parts)
        for part in parts:
            if not named_country:
                for pattern, code in _CITY_PATTERNS:
                    if pattern.search(part):
                        countries.add(code)
            # Only an exactly two-letter, all-uppercase, alphabetic part is a
            # code; lowercase words such as "in" are never codes.
            if len(part) == 2 and part.isalpha() and part.isupper():
                if part in _US_STATES and not foreign:
                    countries.add("US")
                elif part in _CA_PROVINCES and not foreign:
                    countries.add("CA")

    return Location(frozenset(countries), frozenset(regions), remote)


_UNION_PATTERN = re.compile(r"\bEU\b|\bEEA\b|\bEuropean Union\b")


def places_named(text: str | None) -> tuple[frozenset[str], frozenset[str]]:
    """Countries and regions a sentence names outright, for form questions.

    Country, US state and city names count; two-letter codes other than the
    country aliases ("US", "UK") do not, so "(e.g. H1B, OPT, TN)" names no
    place. A bare "Georgia" counts as Georgia the country (GE): it is
    ambiguous, and callers treat any non-US place as a reason to ask.
    """
    if not text:
        return frozenset(), frozenset()
    countries = {code for pattern, code in _COUNTRY_PATTERNS if pattern.search(text)}
    countries |= {code for pattern, code in _CITY_PATTERNS if pattern.search(text)}
    if any(p.search(text) for p in _STATE_NAME_PATTERNS):
        countries.add("US")
    if _GEORGIA_PATTERN.search(text):
        countries.add("GE")
    regions = {region for pattern, region in _REGION_PATTERNS if pattern.search(text)}
    if _UNION_PATTERN.search(text):
        regions.add("EUROPE")
    return frozenset(countries), frozenset(regions)
