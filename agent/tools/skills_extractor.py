"""Extract skills from text.

The skills are the profile's ``skills`` list (search.yaml) when it has one,
otherwise the built-in list in config/skills.yaml, which is tuned to
technology, data and analytics jobs.

Provides skills coverage computation for composite job scoring.
Module-level caching for compiled patterns and resume skills.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from agent.tools.resume_loader import load_all_variants
from config.profile import get_profile, on_reset

_SKILLS_PATH = Path(__file__).parent.parent.parent / "config" / "skills.yaml"

# Module-level cache
_compiled_patterns: dict[str, list[re.Pattern]] | None = None
_resume_skills_cache: dict[str, set[str]] = {}


@on_reset
def _clear_caches() -> None:
    global _compiled_patterns
    _compiled_patterns = None
    _resume_skills_cache.clear()


def _get_patterns() -> dict[str, list[re.Pattern]]:
    """Load and compile skill regex patterns from skills.yaml (once)."""
    global _compiled_patterns
    if _compiled_patterns is not None:
        return _compiled_patterns

    own = get_profile().skills
    if own:
        # The profile's own list: each entry is a plain word or phrase, matched
        # whole, in any case, with an optional plural "s".
        _compiled_patterns = {}
        for skill in own:
            phrase = r"\s+".join(re.escape(w) for w in skill.lower().split())
            _compiled_patterns[skill] = [
                re.compile(rf"(?<![a-z0-9])(?:{phrase})s?(?![a-z0-9])", re.IGNORECASE)
            ]
        return _compiled_patterns

    with open(_SKILLS_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f)

    _compiled_patterns = {}
    for skill, info in data.get("skills", {}).items():
        patterns = []
        for alias in info.get("aliases", []):
            try:
                # Whole-word (or whole-phrase) matching only: an alias must not
                # be embedded inside a longer alphanumeric token, so "trust"
                # never counts as "rust". An optional plural "s" is allowed.
                wrapped = f"(?<![a-z0-9])(?:{alias})s?(?![a-z0-9])"
                patterns.append(re.compile(wrapped, re.IGNORECASE))
            except re.error:
                continue
        if patterns:
            _compiled_patterns[skill] = patterns
    return _compiled_patterns


def extract_skills(text: str) -> set[str]:
    """Return set of canonical skill names found in text via regex matching."""
    if not text:
        return set()
    patterns = _get_patterns()
    found = set()
    lower = text.lower()
    for skill, regexes in patterns.items():
        for regex in regexes:
            if regex.search(lower):
                found.add(skill)
                break
    return found


def get_resume_skills(variant: str) -> set[str]:
    """Extract and cache skills for a resume variant."""
    if variant in _resume_skills_cache:
        return _resume_skills_cache[variant]

    variants = load_all_variants()
    text = variants.get(variant, "")
    skills = extract_skills(text)
    _resume_skills_cache[variant] = skills
    return skills


def compute_skills_coverage(
    jd_text: str, variant: str
) -> tuple[float, list[str], list[str]]:
    """Compute what fraction of JD-required skills appear on the resume.

    Returns:
        (coverage, matched_skills, missing_skills)
        coverage = |intersection| / |jd_skills|. If the JD is empty/blank or
        contains no detectable skills, returns (0.0, [], []) without loading
        resume skills (no skill coverage can be credited in that case).
    """
    if not jd_text or not jd_text.strip():
        return 0.0, [], []

    jd_skills = extract_skills(jd_text)
    if not jd_skills:
        return 0.0, [], []

    resume_skills = get_resume_skills(variant)
    matched = jd_skills & resume_skills
    missing = jd_skills - resume_skills
    coverage = len(matched) / len(jd_skills)
    return coverage, sorted(matched), sorted(missing)
