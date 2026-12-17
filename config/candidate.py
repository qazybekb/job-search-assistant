"""Facts about the candidate that change which jobs are kept.

Only answers the user has confirmed are used. Nothing here is guessed: an
unset answer is None, and callers must treat None as "unknown", for example
by flagging a job instead of rejecting it.

Sponsorship has one answer, read from (first one set wins):
  1. Environment variable NEEDS_VISA_SPONSORSHIP (for the Railway worker)
  2. profile/screening_answers.yaml, key ``require_sponsorship``, the same
     answer the apply tool puts on forms
  3. profile/personal_info.yaml, older key ``needs_visa_sponsorship``
If two of these are set and disagree the answer is None (unknown), so jobs are
flagged rather than dropped; the apply tool refuses to run until it is fixed.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import yaml

# None: the files in the profile folder. Tests may point these elsewhere.
PERSONAL_INFO_PATH: Path | None = None
SCREENING_ANSWERS_PATH: Path | None = None

logger = logging.getLogger(__name__)

_TRUE = {"1", "true", "yes", "y"}
_FALSE = {"0", "false", "no", "n"}


def _parse_bool(value) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    return None


def _personal_path() -> Path:
    from config.profile import PERSONAL_FILE, profile_dir

    return PERSONAL_INFO_PATH or profile_dir() / PERSONAL_FILE


def _screening_path() -> Path:
    from config.profile import SCREENING_FILE, profile_dir

    return SCREENING_ANSWERS_PATH or profile_dir() / SCREENING_FILE


def _read_yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return data if isinstance(data, dict) else {}


def sponsorship_answers() -> dict[str, bool]:
    """Every place the sponsorship answer is set, as {source: answer}."""
    found = {
        "NEEDS_VISA_SPONSORSHIP": _parse_bool(os.environ.get("NEEDS_VISA_SPONSORSHIP")),
        "screening_answers.yaml require_sponsorship": _parse_bool(
            _read_yaml(_screening_path()).get("require_sponsorship")
        ),
        "personal_info.yaml needs_visa_sponsorship": _parse_bool(
            _read_yaml(_personal_path()).get("needs_visa_sponsorship")
        ),
    }
    return {source: value for source, value in found.items() if value is not None}


def needs_visa_sponsorship() -> bool | None:
    """True or False if the user has said; None while unset or contradictory."""
    answers = sponsorship_answers()
    if len(set(answers.values())) > 1:
        logger.warning("Sponsorship answers disagree (%s); treating as unknown", answers)
        return None
    return next(iter(answers.values()), None)


def work_countries() -> frozenset[str] | None:
    """ISO country codes the user would work in, or None while unset.

    Environment WORK_COUNTRIES ("US,AE") first, then ``countries`` in the
    profile's search.yaml. Unset means no location rule.
    """
    raw = os.environ.get("WORK_COUNTRIES")
    if raw is None:
        from config.profile import get_profile

        return get_profile().countries
    codes = frozenset(c.strip().upper() for c in raw.split(",") if c.strip())
    return codes or None
