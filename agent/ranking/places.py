"""only_places in search.yaml: on-site jobs only in the cities and states you name.

Big employers post jobs all over the country, and "countries" alone lets all
of them through. The rule never guesses, so it keeps:

- a remote job ("Remote", "Work from home", "Virtual", "Home based", ...);
- a job with no place, or a place that is not clear: "3 Locations",
  "United States", "EMEA", "Field based";
- a job with several places when one of them is yours, or one of them is not
  clear ("Dallas, TX; Multiple Locations").

How a place in the list is matched:

- Case does not matter, except for two-letter state codes, which count only
  in capitals: "IN" is Indiana, "in" is not.
- A state or province finds both ways of writing it: "IL" finds
  "Chicago, Illinois", and "Ontario" finds "Toronto, ON".
- A name that is a city and a state ("New York", "Washington") counts as both,
  so nothing you may have meant is lost: "New York" keeps "Albany, NY" and
  "Brooklyn, NY", and also "Manhattan", "Brooklyn", "Queens", "Bronx" and
  "Staten Island" written without the state. "Washington" keeps
  "Seattle, WA" and "Washington, DC". A code is exact: "WA" is the state only.
- "New York City" or "NYC" means the city only: it keeps every place that says
  "New York", "NYC" or one of the five boroughs, but not "Albany, NY".
- In "Chicago, IL" written as one item, the part before the first comma is the
  place, so it keeps Chicago and not the rest of Illinois.
"""

from __future__ import annotations

import re

from agent.tools.location import _COUNTRY_ALIASES, parse_location

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
    "ON": "Ontario", "BC": "British Columbia", "QC": "Quebec", "AB": "Alberta", "MB": "Manitoba",
    "NS": "Nova Scotia", "NB": "New Brunswick", "SK": "Saskatchewan",
}
_CODES = {name.lower(): code for code, name in STATES.items()}

# New York City's parts, often written without the state ("Brooklyn", "Manhattan").
_NYC_PARTS = ("NYC", "Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island", "Long Island City")
_NYC_NAMES = {"new york city", "nyc", "new york city, ny"}

# Other names employers use for a city and the area around it.
_ALSO = {"chicago": ("Chicagoland",), "san francisco": ("Bay Area", "SF"), "washington": ("D.C.",)}
# "D.C.", "D. C." and "DC" for the District of Columbia.
_DC = re.compile(r"(?<![A-Za-z])D\.?\s?C\b\.?")

# Words that mean the job is not in one place. parse_location knows "remote",
# "work from home" and "anywhere"; these are other ways employers write it.
_AWAY = re.compile(
    r"\b(?:virtual|tele-?commut\w*|tele-?work\w*|home[- ]?based|from home|work at home|distributed)\b",
    re.IGNORECASE)

# Several places in one text: "Chicago, IL; Dallas, TX", "Boston | Remote", "US/Canada".
# " or " only in small letters, so that "OR" (Oregon) is not split.
_SPLIT = re.compile(r";|\||/| or |\n")

# Country names, longest first, so "United States of America" goes before "United States" can leave "of America".
_COUNTRIES = [
    re.compile(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", 0 if upper else re.IGNORECASE)
    for alias, _code, upper in sorted(_COUNTRY_ALIASES, key=lambda a: -len(a[0]))
]
_REGIONS = re.compile(
    r"\b(?:europe(?:an)?|emea|apac|asia|latam|latin america|middle east|gcc|north america|americas|worldwide|"
    r"global|international)\b", re.IGNORECASE)

# Words that say nothing about where a job is.
_NO_PLACE = re.compile(
    r"\b(?:locations?|multiple|various|several|many|other|countries|hybrid|on-?site|in-?office|office|field|"
    r"based|flexible|nationwide|national|travel|required|and|or|in|at|the|of|any|"
    r"stores?|retail|restaurants?|branch(?:es)?|corporate|headquarters|hq|campus|sites?|plants?|warehouses?|"
    r"centers?|centres?|sales|territory|regions?|regional|area|districts?|"
    r"midwest|northeast|northwest|southeast|southwest|east coast|west coast|"
    r"north|south|east|west|central)\b|[\W\d_]+", re.IGNORECASE)


def _pattern(text: str, *, exact_case: bool = False) -> re.Pattern[str]:
    words = re.escape(text)
    saint = re.match(r"(?:st\.?|saint)\s+(.+)", text, re.IGNORECASE)     # "St. Louis" is also "Saint Louis"
    if saint:
        words = rf"(?:St\.?|Saint)\s+{re.escape(saint.group(1))}"
    return re.compile(rf"(?<!\w){words}(?!\w)", 0 if exact_case else re.IGNORECASE)


def _patterns(place: str) -> list[re.Pattern[str]]:
    """The ways a place is written."""
    place = place.split(",")[0].strip()          # "Chicago, IL" -> "Chicago"
    if not place:
        return []
    if place.lower() in _NYC_NAMES:
        return [_pattern("New York")] + [_pattern(p) for p in _NYC_PARTS]
    if place == "WA":
        return [_pattern("WA", exact_case=True), re.compile(r"\bWashington\b(?!\W*(?:D\W?C\b|District))", re.IGNORECASE)]
    if place in STATES:
        code, name = place, STATES[place]
        found = [_pattern(code, exact_case=True), _pattern(name)]
    else:
        code = _CODES.get(place.lower())
        found = [_pattern(place)] + ([_pattern(code, exact_case=True)] if code else [])
    if code == "NY":
        found += [_pattern(p) for p in _NYC_PARTS]
    if code == "DC":
        found.append(_DC)
    found += [_pattern(p, exact_case=p.isupper()) for p in _ALSO.get(place.lower(), ())]
    return found


def _unclear(piece: str) -> bool:
    """True when a place says nothing more precise than a country or a region."""
    for country in _COUNTRIES:
        piece = country.sub(" ", piece)
    return not _NO_PLACE.sub("", _REGIONS.sub(" ", piece))


def is_a_place(place: str) -> bool:
    """False for a country, a region or words that name no place ("United States", "EMEA", "Remote")."""
    place = place.split(",")[0].strip()
    if place in STATES:          # "IN" and "OR" are states here, not words
        return True
    return bool(place) and not _unclear(place) and not _AWAY.search(place) \
        and not parse_location(place).remote


def place_reject_reason(location: str, is_remote: bool, places: tuple[str, ...]) -> str | None:
    """Why ``only_places`` turns a job away, or None to keep it."""
    location = (location or "").strip()
    patterns = [p for place in places for p in _patterns(place)]
    if not patterns or is_remote or not location or parse_location(location).remote or _AWAY.search(location):
        return None
    if any(p.search(location) for p in patterns):
        return None
    if any(_unclear(piece) for piece in _SPLIT.split(location) if piece.strip()):
        return None
    return f"not in your places ({location[:60]})"


# --- Is it the same place? (for the same job found on two sites) ------------------

_PROVINCES = {"ON", "BC", "QC", "AB", "MB", "NS", "NB", "SK"}
_STATE_BY_NAME = {name.lower(): code for code, name in STATES.items()}
_COUNTRY_CODES = [
    (re.compile(rf"{re.escape(alias)}", 0 if upper else re.IGNORECASE), code) for alias, code, upper in _COUNTRY_ALIASES
]
_CITY_NAMES = {"new york city": "new york", "nyc": "new york"}


def _state(part: str) -> str | None:
    code = re.sub(r"[.\s\d-]", "", part)
    if code in STATES:
        return code
    return _STATE_BY_NAME.get(re.sub(r"[\d-]", " ", part).strip().lower())


def _country(part: str) -> str | None:
    return next((code for pattern, code in _COUNTRY_CODES if pattern.fullmatch(part.strip())), None)


def _town_state_country(piece: str) -> tuple[str | None, str | None, str | None]:
    """"Austin, Texas, United States" -> ("austin", "TX", "US"). The town is None when only a state or a
    country is named. A US state or a Canadian province also gives the country."""
    parts = [p.strip() for p in re.split(r",|\s-\s", piece) if p.strip()]
    town = state = country = None
    for i, part in enumerate(parts):
        if _country(part):
            country = country or _country(part)
        elif _state(part) and (i > 0 or not any(_state(p) for p in parts[1:])) \
                and not (i == 0 and part.lower() == "new york"):     # "New York" alone is the city
            state = state or _state(part)       # "Washington, DC": the first part is the town
        elif town is None:
            town = " ".join(re.findall(r"[^\W\d_]+", part.lower())) or None
    if state and not country:
        country = "CA" if state in _PROVINCES else "US"
    return _CITY_NAMES.get(town, town), state, country


def _remote(location: str) -> bool:
    return bool(parse_location(location).remote or _AWAY.search(location))


def same_place(a: str, b: str, *, remote_a: bool = False, remote_b: bool = False) -> bool:
    """True only when two places clearly agree: both remote, or both name the same towns, with the
    same state and country whenever both name one. "New York" = "New York City" = "NYC".

    A missing place, a country only, or remote against a town is not the same place: when
    unsure, both jobs are kept.
    """
    a, b = (a or "").strip(), (b or "").strip()
    remote_a, remote_b = remote_a or _remote(a), remote_b or _remote(b)
    if remote_a or remote_b:
        return remote_a and remote_b

    def towns(location: str) -> list[tuple[str, str | None, str | None]] | None:
        found = [_town_state_country(p) for p in _SPLIT.split(location) if p.strip()]
        return found if found and all(t[0] for t in found) else None

    ta, tb = towns(a), towns(b)
    if not ta or not tb or len(ta) != len(tb):
        return False

    def agree(x, y) -> bool:
        return x[0] == y[0] and all(p is None or q is None or p == q for p, q in zip(x[1:], y[1:]))

    return all(any(agree(x, y) for y in tb) for x in ta) and all(any(agree(x, y) for x in ta) for y in tb)
