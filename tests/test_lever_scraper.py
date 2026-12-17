"""Lever descriptions must be readable text (finding A4)."""

from unittest.mock import MagicMock, patch

from agent.nodes.scrapers import lever
from agent.nodes.scrapers._text import html_to_text


def test_html_to_text_strips_tags_and_entities():
    html = "<ul><li>Provide <b>support</b></li><li>Build &amp; ship</li></ul>"
    assert html_to_text(html) == "Provide support Build & ship"


def test_html_to_text_handles_double_escaped_html():
    assert html_to_text("&lt;p&gt;Hello&lt;/p&gt;") == "Hello"


def test_html_to_text_line_breaks_and_nbsp():
    assert html_to_text("a<br>b&nbsp;c\n\n d") == "a b c d"


def test_html_to_text_empty_and_none():
    assert html_to_text("") == ""
    assert html_to_text(None) == ""


POSTING = {
    "id": "abc-123",
    "text": "Machine Learning Engineer",
    "hostedUrl": "https://jobs.lever.co/palantir/abc-123",
    "categories": {"location": "New York, NY"},
    "descriptionPlain": "We build things.",
    "additionalPlain": "Benefits included.",
    # The public API returns list content as one HTML string.
    "lists": [
        {"text": "What you'll do", "content": "<li>Provide model training support</li><li>Ship features</li>"},
        {"text": "Pay", "content": "<li>Salary range: $150,000 - $200,000</li>"},
    ],
}


def _scrape(posting):
    resp = MagicMock(status_code=200)
    resp.json.return_value = [posting]
    with patch.object(lever, "http_get", return_value=resp), patch.object(
        lever, "classify_and_filter", side_effect=lambda raw, seen, bl, label: (raw, [])
    ):
        relevant, _ = lever.scrape_lever("palantir", set(), set())
    return relevant


def test_lever_description_is_readable():
    jobs = _scrape(POSTING)
    assert len(jobs) == 1
    desc = jobs[0]["description"]
    assert "Provide model training support" in desc
    assert "Ship features" in desc
    assert "We build things." in desc
    assert "P r o v i d e" not in desc
    assert "<li>" not in desc


def test_lever_salary_found_in_list_html():
    jobs = _scrape(POSTING)
    assert jobs[0]["salary_range"] == "$150,000 - $200,000"


def test_lever_list_content_as_list_of_strings_still_works():
    posting = dict(POSTING, lists=[{"text": "Do", "content": ["<li>Train models</li>", "Ship"]}])
    desc = _scrape(posting)[0]["description"]
    assert "Train models" in desc
    assert "Ship" in desc
    assert "<li>" not in desc
