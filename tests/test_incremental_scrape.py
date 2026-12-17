"""Tests for incremental scraping freshness logic."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from agent.nodes.scrape import _is_fresh


class TestIsFresh:
    @patch("agent.nodes.scrape.SCRAPE_FRESHNESS_HOURS", 6)
    @patch("agent.nodes.scrape.get_board_last_scraped")
    def test_never_scraped(self, mock_last):
        mock_last.return_value = None
        assert not _is_fresh("greenhouse", "anthropic")

    @patch("agent.nodes.scrape.SCRAPE_FRESHNESS_HOURS", 6)
    @patch("agent.nodes.scrape.get_board_last_scraped")
    def test_scraped_recently(self, mock_last):
        mock_last.return_value = datetime.now(timezone.utc) - timedelta(hours=1)
        assert _is_fresh("greenhouse", "anthropic")

    @patch("agent.nodes.scrape.SCRAPE_FRESHNESS_HOURS", 6)
    @patch("agent.nodes.scrape.get_board_last_scraped")
    def test_scraped_too_long_ago(self, mock_last):
        mock_last.return_value = datetime.now(timezone.utc) - timedelta(hours=7)
        assert not _is_fresh("greenhouse", "anthropic")

    @patch("agent.nodes.scrape.SCRAPE_FRESHNESS_HOURS", 6)
    @patch("agent.nodes.scrape.get_board_last_scraped")
    def test_just_inside_cutoff(self, mock_last):
        # 5h59m ago — should still be fresh
        mock_last.return_value = datetime.now(timezone.utc) - timedelta(hours=5, minutes=59)
        assert _is_fresh("greenhouse", "anthropic")

    @patch("agent.nodes.scrape.SCRAPE_FRESHNESS_HOURS", 6)
    @patch("agent.nodes.scrape.get_board_last_scraped")
    def test_naive_datetime_treated_as_utc(self, mock_last):
        """DB may return naive datetime — should be treated as UTC."""
        mock_last.return_value = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
        assert _is_fresh("greenhouse", "anthropic")
