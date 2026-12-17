"""Composite job scoring: cross-encoder + skills coverage + title relevance + location.

Combines four signals into a single score:
  composite = 0.40 * cross_encoder + 0.25 * skills + 0.15 * title + 0.20 * location

Cross-encoder runs on all candidates (~25ms/pair, negligible vs scraping time).
"""

from __future__ import annotations

import logging
import re

import numpy as np

from agent.tools.location import parse_location
from agent.tools.resume_loader import load_all_variants
from agent.tools.resume_matcher import _encode, _cosine_similarity
from agent.tools.skills_extractor import compute_skills_coverage
from config.profile import get_profile, on_reset

logger = logging.getLogger(__name__)

W_CROSS_ENCODER = 0.40
W_SKILLS = 0.25
W_TITLE = 0.15
W_LOCATION = 0.20

_CROSS_ENCODER_MODEL = "cross-encoder/stsb-roberta-base"

# Module-level cache
_cross_encoder = None
_cross_encoder_failed = False
_query_embeddings: list[np.ndarray] | None = None
_resume_text_cache: dict[str, str] = {}

# Feedback calibration cache
_calibration_cache: dict = {}
_calibration_loaded = False


@on_reset
def _clear_profile_caches() -> None:
    global _query_embeddings
    _query_embeddings = None
    _resume_text_cache.clear()

# --- Location scoring (parsing lives in agent.tools.location) ---
#
# The profile says which places are preferred: preferred_countries (ISO codes,
# default: countries) and preferred_regions in search.yaml.

# Currencies other than a bare dollar, and the countries that use them:
# £/€, ISO codes, and dollar signs with a country prefix (CA$, C$, A$, AU$,
# NZ$, S$, HK$, MX$). The lookbehind keeps "S$" inside "US$" from matching.
_EURO_COUNTRIES = frozenset({
    "AT", "BE", "CY", "DE", "EE", "ES", "FI", "FR", "GR", "HR", "IE", "IT", "LT", "LU",
    "LV", "MT", "NL", "PT", "SI", "SK",
})
_CURRENCIES: list[tuple[re.Pattern, frozenset[str]]] = [
    (re.compile(r"£|\bGBP\b", re.IGNORECASE), frozenset({"GB"})),
    (re.compile(r"€|\bEUR\b", re.IGNORECASE), _EURO_COUNTRIES),
    (re.compile(r"\bCAD\b|(?<![A-Za-z])(?:CA|C)\$", re.IGNORECASE), frozenset({"CA"})),
    (re.compile(r"\bAUD\b|(?<![A-Za-z])(?:AU|A)\$", re.IGNORECASE), frozenset({"AU"})),
    (re.compile(r"\bNZD\b|(?<![A-Za-z])NZ\$", re.IGNORECASE), frozenset({"NZ"})),
    (re.compile(r"\bSGD\b|(?<![A-Za-z])S\$", re.IGNORECASE), frozenset({"SG"})),
    (re.compile(r"\bCHF\b", re.IGNORECASE), frozenset({"CH"})),
    (re.compile(r"\bINR\b", re.IGNORECASE), frozenset({"IN"})),
    (re.compile(r"(?<![A-Za-z])HK\$", re.IGNORECASE), frozenset({"HK"})),
    (re.compile(r"(?<![A-Za-z])MX\$", re.IGNORECASE), frozenset({"MX"})),
]

# Any dollar sign or USD counts as US dollars unless a prefix above names
# another country's dollar.
_USD_CURRENCY = re.compile(r"\$|\bUSD\b")


def compute_location_score(
    location: str | None, salary_range: str, is_remote: bool,
    preferred_countries: frozenset[str] | None = None,
    preferred_regions: frozenset[str] | None = None,
) -> float:
    """Score how well a job's place fits the profile's preferred places.

    Returns:
        1.0  — a preferred country or region (or a salary in its currency)
        0.85 — Remote (no specific location)
        0.70 — Unknown / empty
        0.40 — Somewhere else (detected via currency or location text)

    With no preferred countries or regions every place counts as preferred.
    """
    if preferred_countries is None or preferred_regions is None:
        profile = get_profile()
        preferred_countries = profile.preferred_countries if preferred_countries is None else preferred_countries
        preferred_regions = profile.preferred_regions if preferred_regions is None else preferred_regions
    if not preferred_countries and not preferred_regions:
        return 1.0

    loc = parse_location(location)
    sal = salary_range or ""

    # (a) A currency of somewhere else is a strong signal the job is elsewhere.
    others = [codes for pattern, codes in _CURRENCIES if pattern.search(sal)]
    if any(not (codes & preferred_countries) for codes in others):
        return 0.40
    usd = bool(_USD_CURRENCY.search(sal))
    if usd and not others and "US" not in preferred_countries:
        return 0.40

    # (b) Explicit geography. GLOBAL alone does not count as a region here.
    if loc.countries or (loc.regions - {"GLOBAL"}):
        preferred = bool(loc.countries & preferred_countries) or bool(loc.regions & preferred_regions)
        return 1.0 if preferred else 0.40

    # (c) A salary in a preferred currency with no other geography.
    if others or usd:
        return 1.0

    # (d) Remote with no other geo signal.
    if loc.remote or is_remote:
        return 0.85

    # (e) Unknown / empty
    return 0.70


def _get_cross_encoder():
    """Lazy-load the cross-encoder model (one-time ~2s cold start)."""
    global _cross_encoder, _cross_encoder_failed
    if _cross_encoder_failed:
        return None
    if _cross_encoder is None:
        try:
            from sentence_transformers import CrossEncoder
            _cross_encoder = CrossEncoder(_CROSS_ENCODER_MODEL)
        except Exception as e:
            logger.error("Failed to load cross-encoder model: %s", e)
            _cross_encoder_failed = True
            return None
    return _cross_encoder


def _get_query_embeddings() -> list[np.ndarray]:
    """Cache bi-encoder embeddings for the profile's search_words (title relevance)."""
    global _query_embeddings
    if _query_embeddings is None:
        raw = [_encode(q) for q in get_profile().search_words]
        _query_embeddings = [e for e in raw if e is not None]
    return _query_embeddings


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + np.exp(-x))


def _get_resume_text(variant: str) -> str:
    """Get cached resume text for a variant."""
    if variant not in _resume_text_cache:
        _resume_text_cache.update(load_all_variants())
    return _resume_text_cache.get(variant, "")


def compute_cross_encoder_score(jd_text: str, variant: str) -> float:
    """Pairwise cross-encoder score between JD and resume, normalized to 0-1."""
    resume_text = _get_resume_text(variant)
    if not resume_text or not jd_text:
        return 0.0

    model = _get_cross_encoder()
    if model is None:
        return 0.0
    score = model.predict([(jd_text[:2048], resume_text[:2048])])
    raw = float(score[0]) if hasattr(score, '__len__') else float(score)
    # stsb-roberta-base outputs ~0-1 (STS similarity); clamp directly
    return max(0.0, min(1.0, raw))


def compute_title_relevance(title: str) -> float:
    """Max cosine similarity between job title and the profile's search_words."""
    if not title or not get_profile().search_words:
        return 0.0

    title_emb = _encode(title)
    if title_emb is None:
        return 0.0
    query_embs = _get_query_embeddings()
    if not query_embs:
        return 0.0
    similarities = [_cosine_similarity(title_emb, q) for q in query_embs]
    return max(similarities)


def _load_calibrations() -> None:
    """Load feedback calibrations from the database."""
    global _calibration_cache, _calibration_loaded
    try:
        from db.database import get_score_calibrations
        _calibration_cache = get_score_calibrations()
    except Exception as e:
        logger.warning("Failed to load score calibrations: %s", e)
        _calibration_cache = {}
    _calibration_loaded = True


def reset_calibration_cache() -> None:
    """Reset calibration cache so next scoring run picks up fresh feedback."""
    global _calibration_cache, _calibration_loaded
    _calibration_cache = {}
    _calibration_loaded = False


def get_score_adjustment(composite: float) -> float:
    """Return a small ±adjustment (max ±0.05) based on feedback calibrations.

    Requires >=10 total signals. Returns 0.0 if insufficient data.
    """
    global _calibration_loaded
    if not _calibration_loaded:
        _load_calibrations()

    interested = _calibration_cache.get("interested", {})
    not_interested = _calibration_cache.get("not_interested", {})

    total_count = interested.get("count", 0) + not_interested.get("count", 0)
    if total_count < 10:
        return 0.0

    avg_int = interested.get("avg", 0.5)
    avg_not = not_interested.get("avg", 0.5)
    midpoint = (avg_int + avg_not) / 2.0

    if avg_int == avg_not:
        return 0.0

    # Linear adjustment: how far the score is from midpoint, scaled to ±0.05
    spread = abs(avg_int - avg_not)
    if spread == 0:
        return 0.0

    deviation = composite - midpoint
    adjustment = (deviation / spread) * 0.05
    return max(-0.05, min(0.05, adjustment))


def score_candidate(
    jd_text: str,
    resume_variant: str,
    title: str,
    *,
    location: str = "",
    salary_range: str = "",
    is_remote: bool = False,
    run_cross_encoder: bool = True,
) -> dict:
    """Compute composite score from four signals.

    Args:
        jd_text: Full job description text.
        resume_variant: Resume name from the profile.
        title: Job title string.
        location: Job location string.
        salary_range: Salary range string (used for currency detection).
        is_remote: Whether the job is remote.
        run_cross_encoder: If False, skip cross-encoder.

    Returns:
        Dict with composite_score, sub-scores, and skills lists.
    """
    # Skills coverage (cheap: ~0.5ms)
    skills_coverage, skills_matched, skills_missing = compute_skills_coverage(
        jd_text, resume_variant
    )

    # Title relevance (cheap: ~2ms, reuses bi-encoder)
    title_relevance = compute_title_relevance(title)

    # Location preference (instant)
    location_score = compute_location_score(location, salary_range, is_remote)

    # Cross-encoder (~25ms per pair)
    if run_cross_encoder and jd_text:
        cross_encoder_score = compute_cross_encoder_score(jd_text, resume_variant)
    else:
        cross_encoder_score = 0.0

    # Composite (always 4-signal formula)
    composite = (
        W_CROSS_ENCODER * cross_encoder_score
        + W_SKILLS * skills_coverage
        + W_TITLE * title_relevance
        + W_LOCATION * location_score
    )

    # Apply feedback calibration adjustment
    composite += get_score_adjustment(composite)
    composite = max(0.0, min(1.0, composite))

    return {
        "composite_score": round(composite, 4),
        "cross_encoder_score": round(cross_encoder_score, 4),
        "skills_coverage": round(skills_coverage, 4),
        "title_relevance": round(title_relevance, 4),
        "location_score": round(location_score, 4),
        "skills_matched": skills_matched,
        "skills_missing": skills_missing,
    }
