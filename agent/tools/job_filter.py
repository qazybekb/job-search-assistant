"""Free, local job filters, run before any paid model call.

1. Title rules from the profile (search.yaml: skip_titles, no_description)
2. Description rules: a required language you do not speak, an active
   security clearance, a professional licence (each set in search.yaml)
3. "No visa sponsorship" detection (used by agent/ranking/rules.py)

Cost: $0 (runs locally). Latency: instant.
"""

import logging
import re

from config.profile import get_profile

logger = logging.getLogger(__name__)

_WS_RE = re.compile(r"\s+")


def _norm(text: str) -> str:
    return _WS_RE.sub(" ", (text or "").lower()).strip()


# ---------------------------------------------------------------------------
# Title rules (from the profile)
# ---------------------------------------------------------------------------

def title_reject_reason(title: str) -> str | None:
    """The reason to skip a job from its title alone, or None.

    Rules come from skip_titles in the profile's search.yaml and are checked
    in order; the first that matches gives the reason.
    """
    t = _norm(title)
    if not t:
        return None
    for rule in get_profile().skip_titles:
        reason = rule.check(t)
        if reason:
            return reason
    return None


def _heuristic_reject_reason(title: str, description: str) -> str | None:
    """Title rules, plus the rule for jobs that come without a description."""
    t = _norm(title)
    d = _norm(description)

    if not t and not d:
        return "missing title/description"

    reason = title_reject_reason(title)
    if reason:
        return reason

    rule = get_profile().no_description
    if not d and rule is not None:
        # The rule lists words a title must have; a title without them is skipped.
        if not rule.pattern.search(t) or (rule.unless is not None and rule.unless.search(t)):
            return rule.reason or "no description and the title is not in your field"

    return None


# ---------------------------------------------------------------------------
# Description disqualifiers (language, clearance, license)
# ---------------------------------------------------------------------------

# Languages a description may require. Those in languages_i_speak (search.yaml)
# are removed from the list; English is never on it.
_LANGUAGES = (
    "french", "german", "spanish", "mandarin", "chinese", "japanese", "korean", "portuguese",
    "italian", "dutch", "arabic", "hindi", "polish", "czech", "swedish", "norwegian", "danish",
    "finnish", "turkish", "greek", "hebrew", "thai", "vietnamese", "indonesian", "malay",
    "cantonese", "tagalog", "bengali", "urdu", "persian", "farsi", "romanian", "hungarian",
)

# Split text into clauses so a requirement word in one clause (e.g. about
# English) is never attributed to a language named in a separate clause
# ("Fluency in English required; Spanish is a plus.").
_CLAUSE_RE = re.compile(r"[;.,\n]")

# Language names are only a disqualifier when required. These qualifiers mean
# the language is a nice-to-have, not a requirement.
_LANGUAGE_SOFT_QUALIFIER_RE = re.compile(
    r"\b(?:plus|preferred|preference|nice to have|bonus|advantage)\b",
    re.IGNORECASE,
)

_language_re_cache: dict[frozenset, re.Pattern | None] = {}


def _language_name_re() -> re.Pattern | None:
    spoken = get_profile().languages_i_speak
    if spoken not in _language_re_cache:
        names = [n for n in _LANGUAGES if n not in spoken]
        _language_re_cache[spoken] = (
            re.compile(rf"\b(?:{'|'.join(names)})\b", re.IGNORECASE) if names else None
        )
    return _language_re_cache[spoken]

# Requirement words that must appear NEAR the language name (either side):
# "fluent French", "French fluency", "native-level Japanese", "must speak German".
# Note: bare "proficien" can never match because \b would follow it inside
# "proficient"/"proficiency", so match the full forms instead.
_LANGUAGE_REQ_NEAR_RE = re.compile(
    r"\b(?:fluent|fluency|native|proficien(?:t|cy)|business[\s-]?level|must[\s-]?speak)\b",
    re.IGNORECASE,
)

# Or the language name is followed closely by one of these: "German required",
# "French (mandatory)", "Japanese language skills are required".
_LANGUAGE_REQUIRED_AFTER_RE = re.compile(
    r"^[^;]{0,30}?\b(?:required|mandatory|essential)\b",
    re.IGNORECASE,
)

# How many characters on each side of a language name count as "near".
_LANGUAGE_WINDOW = 45


def _language_disqualifier(description: str) -> str | None:
    """A required language the user does not speak, named in the description."""
    name_re = _language_name_re()
    if name_re is None:
        return None
    for clause in _CLAUSE_RE.split(description):
        if not clause.strip():
            continue
        for match in name_re.finditer(clause):
            lo = max(0, match.start() - _LANGUAGE_WINDOW)
            hi = min(len(clause), match.end() + _LANGUAGE_WINDOW)
            window = clause[lo:hi]
            if _LANGUAGE_SOFT_QUALIFIER_RE.search(window):
                continue  # only "a plus" / preferred / nice to have / bonus / advantage
            if _LANGUAGE_REQ_NEAR_RE.search(window) or _LANGUAGE_REQUIRED_AFTER_RE.search(
                clause[match.end():]
            ):
                return f"requires a non-English language ({match.group(0).lower()})"
    return None


# An active/current/held clearance disqualifies; "ability to obtain one" does
# not (no active/current/held trigger word).
_CLEARANCE_RE = re.compile(
    r"\b(active.{0,10}(security clearance|secret|top secret|ts.?sci)|"
    r"must hold.{0,20}clearance|held.{0,10}clearance|"
    r"current.{0,10}clearance|dod clearance)\b",
    re.IGNORECASE,
)

_LICENSE_RE = re.compile(
    r"\b(active cpa|licensed (cpa|nurse|physician|attorney)|"
    r"bar admission|nursing license|medical license|pe license|"
    r"must.{0,15}(cpa|nursing|medical|bar) licen)\b",
    re.IGNORECASE,
)


def description_disqualifier(description: str) -> str | None:
    """Check description for hard disqualifiers (public).

    Returns a reason containing "language", "clearance" or "license" when the
    description disqualifies the job, else None. Which checks run is set in
    the profile (languages_i_speak, skip_jobs_needing_security_clearance,
    skip_jobs_needing_a_licence).
    """
    if not description:
        return None
    reason = _language_disqualifier(description)
    if reason:
        return reason
    profile = get_profile()
    if profile.skip_clearance and _CLEARANCE_RE.search(description):
        return "requires security clearance"
    if profile.skip_licence and _LICENSE_RE.search(description):
        return "requires professional license"
    return None


# Keep the private name working as an alias of the public function.
_description_disqualifier = description_disqualifier


# ---------------------------------------------------------------------------
# Sponsorship check
# ---------------------------------------------------------------------------

_NEGATION = (
    r"(?:unable|not able|cannot|can'?t|can not|won'?t|will not|do(?:es)?n'?t|do(?:es)? not|"
    r"not in a position)"
)
_FEW_WORDS = r"(?:[\w/-]+\s+){0,3}?"

# Each alternative needs a form of "sponsor", so equal-opportunity text such
# as "we do not discriminate on the basis of ... immigration status" never
# matches.
_SPONSORSHIP_REFUSAL_RE = re.compile(
    rf"\b{_NEGATION}\s+(?:to\s+)?{_FEW_WORDS}sponsor"
    r"|\bsponsorship\s+(?:is\s+|will\s+)?not\s+(?:be\s+)?(?:available|provided|offered|possible)"
    r"|\bno\s+(?:visa\s+|immigration\s+|h-?1b\s+|employer\s+)?sponsorship\b"
    rf"|\bnot\s+eligible\s+for\s+{_FEW_WORDS}sponsorship\b"
    rf"|\bwithout\s+(?:the\s+)?(?:need\s+(?:for|of)\s+)?{_FEW_WORDS}sponsorship\b",
    re.IGNORECASE,
)


def sponsorship_not_offered(description: str) -> str | None:
    """Detect "no visa sponsorship offered" statements (public).

    Returns "no visa sponsorship" when the employer says it will not or
    cannot sponsor a visa/work permit, or when sponsorship is not available
    or the candidate must already be authorized to work. Returns None when
    sponsorship is offered or "sponsor" is about something else.
    """
    if not description:
        return None
    if _SPONSORSHIP_REFUSAL_RE.search(description):
        return "no visa sponsorship"
    return None
