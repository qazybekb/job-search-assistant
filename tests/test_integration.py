"""Integration tests for scraping/scoring reliability.

Tests cover:
1. Async scraper partial results (return_exceptions=True)
2. Model download graceful degradation
"""

import asyncio
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# 1. Async scraper partial results
# ---------------------------------------------------------------------------


class TestAsyncScraperPartialResults:
    """asyncio.gather with return_exceptions=True should keep partial results."""

    @patch("agent.nodes.scrapers.workday.async_post")
    @patch("agent.nodes.scrapers.workday._fetch_detail")
    def test_workday_partial_results(self, mock_detail, mock_post):
        """One failing fetch_one should not kill the entire batch."""
        # Mock the listing response
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "jobPostings": [
                {"title": "Eng 1", "externalPath": "/job/1", "bulletFields": ["ID1"],
                 "locationsText": "SF", "remoteType": ""},
                {"title": "Eng 2", "externalPath": "/job/2", "bulletFields": ["ID2"],
                 "locationsText": "NY", "remoteType": ""},
            ],
            "total": 2,
        }

        async def mock_post_fn(*args, **kwargs):
            return mock_resp

        mock_post.side_effect = mock_post_fn

        call_count = 0

        async def mock_detail_fn(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise ConnectionError("Simulated failure")
            return "$100k", "Great job description"

        mock_detail.side_effect = mock_detail_fn

        from agent.nodes.scrapers import PartialBoard
        from agent.nodes.scrapers.workday import _scrape_async

        entry = {"company": "testco", "wd": "wd1", "site": "TestSite"}
        # The other job survives, and the board is reported as only partly read
        with pytest.raises(PartialBoard, match="could not read 1 job") as err:
            asyncio.run(_scrape_async(entry))
        assert [j["description"] for j in err.value.jobs] == ["Great job description"]


# ---------------------------------------------------------------------------
# 2. Model download graceful degradation
# ---------------------------------------------------------------------------


class TestModelDownloadGracefulDegradation:
    """When model download fails, scoring should return 0.0 without crashing."""

    def test_resume_matcher_degrades(self):
        """jd_resume_match returns 0.0 when model fails to load."""
        import agent.tools.resume_matcher as rm

        # Save original state
        orig_model = rm._model
        orig_tokenizer = rm._tokenizer
        orig_failed = rm._model_failed
        orig_embeddings = rm._variant_embeddings

        try:
            # Simulate failed model
            rm._model = None
            rm._tokenizer = None
            rm._model_failed = True
            rm._variant_embeddings = {}

            result = rm.jd_resume_match("some job description", "Data_Analyst")
            assert result == 0.0
            assert rm._model_failed is True

            result_all = rm.jd_resume_match_all("some job description")
            assert result_all == {}
        finally:
            # Restore original state
            rm._model = orig_model
            rm._tokenizer = orig_tokenizer
            rm._model_failed = orig_failed
            rm._variant_embeddings = orig_embeddings

    def test_resume_matcher_model_load_failure(self):
        """_get_model sets _model_failed on exception."""
        import agent.tools.resume_matcher as rm

        orig_model = rm._model
        orig_tokenizer = rm._tokenizer
        orig_failed = rm._model_failed

        try:
            rm._model = None
            rm._tokenizer = None
            rm._model_failed = False

            with patch.dict("sys.modules", {"transformers": None}):
                model, tokenizer = rm._get_model()
                assert model is None
                assert tokenizer is None
                assert rm._model_failed is True
        finally:
            rm._model = orig_model
            rm._tokenizer = orig_tokenizer
            rm._model_failed = orig_failed

    def test_cross_encoder_degrades(self):
        """compute_cross_encoder_score returns 0.0 when cross-encoder fails."""
        import agent.tools.composite_scorer as cs

        orig_ce = cs._cross_encoder
        orig_failed = cs._cross_encoder_failed

        try:
            cs._cross_encoder = None
            cs._cross_encoder_failed = True

            result = cs.compute_cross_encoder_score("job description", "Data_Analyst")
            assert result == 0.0
        finally:
            cs._cross_encoder = orig_ce
            cs._cross_encoder_failed = orig_failed

    def test_title_relevance_degrades_when_encode_fails(self):
        """compute_title_relevance returns 0.0 when _encode returns None."""
        import agent.tools.composite_scorer as cs

        orig_qe = cs._query_embeddings

        try:
            cs._query_embeddings = None

            with patch("agent.tools.composite_scorer._encode", return_value=None):
                result = cs.compute_title_relevance("AI Engineer")
                assert result == 0.0
        finally:
            cs._query_embeddings = orig_qe
