"""Tests for agent.tools.composite_scorer — location scoring, title relevance, and composite formula."""

from unittest.mock import patch, MagicMock

import numpy as np
import pytest

from agent.tools.composite_scorer import (
    W_CROSS_ENCODER,
    W_LOCATION,
    W_SKILLS,
    W_TITLE,
    compute_location_score,
    compute_title_relevance,
    score_candidate,
)


# ---------------------------------------------------------------------------
# compute_location_score  (pure function, no mocking)
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("ai_data_profile")
class TestComputeLocationScore:
    """Test location scoring heuristics."""

    # US locations → 1.0
    @pytest.mark.parametrize("location", [
        "San Francisco, CA",
        "New York, NY",
        "Austin, TX",
        "Seattle, WA",
        "United States",
        "Palo Alto",
        "Mountain View",
        "Washington, DC",
    ])
    def test_us_locations(self, location):
        assert compute_location_score(location, "", False) == 1.0

    # Middle East → 1.0
    @pytest.mark.parametrize("location", [
        "Dubai, UAE",
        "Abu Dhabi",
        "Riyadh, Saudi Arabia",
        "Doha, Qatar",
    ])
    def test_middle_east_locations(self, location):
        assert compute_location_score(location, "", False) == 1.0

    # Remote → 0.85
    def test_remote_no_geo(self):
        assert compute_location_score("Remote", "", False) == 0.85

    def test_is_remote_flag(self):
        assert compute_location_score("", "", True) == 0.85

    # Empty → 0.70
    def test_empty_location(self):
        assert compute_location_score("", "", False) == 0.70

    def test_none_location(self):
        assert compute_location_score(None, "", False) == 0.70

    # Non-preferred → 0.40
    @pytest.mark.parametrize("location", [
        "London, UK",
        "Berlin, Germany",
        "Toronto, Canada",
        "Sydney, Australia",
    ])
    def test_non_preferred_locations(self, location):
        assert compute_location_score(location, "", False) == 0.40

    # Currency detection
    def test_usd_salary(self):
        assert compute_location_score("", "$100,000 - $150,000 USD", False) == 1.0

    def test_gbp_salary(self):
        assert compute_location_score("", "£80,000 - £120,000", False) == 0.40

    def test_eur_salary(self):
        assert compute_location_score("", "€70,000 - €100,000 EUR", False) == 0.40

    def test_currency_overrides_location(self):
        # GBP currency trumps US city
        assert compute_location_score("New York", "£80,000", False) == 0.40


# ---------------------------------------------------------------------------
# compute_title_relevance  (mock _encode + _get_query_embeddings)
# ---------------------------------------------------------------------------


class TestComputeTitleRelevance:
    """Test title relevance via cosine similarity."""

    def test_empty_title_returns_zero(self):
        assert compute_title_relevance("") == 0.0

    @patch("agent.tools.composite_scorer._get_query_embeddings")
    @patch("agent.tools.composite_scorer._encode")
    def test_known_vectors(self, mock_encode, mock_get_queries):
        # Title vector
        title_vec = np.array([1.0, 0.0, 0.0])
        mock_encode.return_value = title_vec

        # Query vectors: one aligned, one orthogonal
        mock_get_queries.return_value = [
            np.array([1.0, 0.0, 0.0]),  # perfect match
            np.array([0.0, 1.0, 0.0]),  # orthogonal
        ]

        result = compute_title_relevance("AI Engineer")
        assert result == pytest.approx(1.0, abs=0.01)

    @patch("agent.tools.composite_scorer._get_query_embeddings")
    @patch("agent.tools.composite_scorer._encode")
    def test_partial_similarity(self, mock_encode, mock_get_queries):
        title_vec = np.array([1.0, 1.0, 0.0]) / np.sqrt(2)
        mock_encode.return_value = title_vec

        mock_get_queries.return_value = [
            np.array([1.0, 0.0, 0.0]),
        ]

        result = compute_title_relevance("Some Title")
        assert result == pytest.approx(1.0 / np.sqrt(2), abs=0.01)


# ---------------------------------------------------------------------------
# score_candidate  (mock all sub-score functions)
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _no_calibration(monkeypatch):
    """Keep the feedback adjustment (a database read) out of formula tests."""
    monkeypatch.setattr("agent.tools.composite_scorer.get_score_adjustment", lambda c: 0.0)


class TestScoreCandidate:
    """Test composite score formula and return structure."""

    @patch("agent.tools.composite_scorer.compute_location_score", return_value=0.90)
    @patch("agent.tools.composite_scorer.compute_title_relevance", return_value=0.75)
    @patch("agent.tools.composite_scorer.compute_cross_encoder_score", return_value=0.80)
    @patch("agent.tools.composite_scorer.compute_skills_coverage", return_value=(0.60, ["python", "sql"], ["java"]))
    def test_composite_with_cross_encoder(self, mock_skills, mock_ce, mock_title, mock_loc):
        result = score_candidate(
            jd_text="job description",
            resume_variant="Data_Analyst",
            title="AI Engineer",
            location="San Francisco, CA",
            run_cross_encoder=True,
        )

        expected = round(
            W_CROSS_ENCODER * 0.80
            + W_SKILLS * 0.60
            + W_TITLE * 0.75
            + W_LOCATION * 0.90,
            4,
        )
        assert result["composite_score"] == expected
        assert result["cross_encoder_score"] == 0.80
        assert result["skills_coverage"] == 0.60
        assert result["title_relevance"] == 0.75
        assert result["location_score"] == 0.90
        assert result["skills_matched"] == ["python", "sql"]
        assert result["skills_missing"] == ["java"]

    @patch("agent.tools.composite_scorer.compute_location_score", return_value=0.85)
    @patch("agent.tools.composite_scorer.compute_title_relevance", return_value=0.70)
    @patch("agent.tools.composite_scorer.compute_skills_coverage", return_value=(0.50, ["python"], ["go", "rust"]))
    def test_composite_without_cross_encoder(self, mock_skills, mock_title, mock_loc):
        result = score_candidate(
            jd_text="job description",
            resume_variant="Data_Analyst",
            title="Backend Engineer",
            run_cross_encoder=False,
        )

        # Without the cross-encoder its term is zero; the weights do not change.
        expected = round(
            W_SKILLS * 0.50
            + W_TITLE * 0.70
            + W_LOCATION * 0.85,
            4,
        )
        assert result["composite_score"] == expected
        assert result["cross_encoder_score"] == 0.0

    @patch("agent.tools.composite_scorer.compute_location_score", return_value=1.0)
    @patch("agent.tools.composite_scorer.compute_title_relevance", return_value=1.0)
    @patch("agent.tools.composite_scorer.compute_cross_encoder_score", return_value=1.0)
    @patch("agent.tools.composite_scorer.compute_skills_coverage", return_value=(1.0, [], []))
    def test_return_dict_keys(self, mock_skills, mock_ce, mock_title, mock_loc):
        result = score_candidate("jd", "variant", "title", run_cross_encoder=True)
        expected_keys = {
            "composite_score",
            "cross_encoder_score",
            "skills_coverage",
            "title_relevance",
            "location_score",
            "skills_matched",
            "skills_missing",
        }
        assert set(result.keys()) == expected_keys

    @patch("agent.tools.composite_scorer.compute_location_score", return_value=1.0)
    @patch("agent.tools.composite_scorer.compute_title_relevance", return_value=1.0)
    @patch("agent.tools.composite_scorer.compute_cross_encoder_score", return_value=1.0)
    @patch("agent.tools.composite_scorer.compute_skills_coverage", return_value=(1.0, [], []))
    def test_perfect_score_is_one(self, mock_skills, mock_ce, mock_title, mock_loc):
        result = score_candidate("jd", "variant", "title", run_cross_encoder=True)
        assert result["composite_score"] == pytest.approx(1.0, abs=0.01)
