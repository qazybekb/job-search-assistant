"""Tests for Greenhouse public API question fetching."""

from unittest.mock import MagicMock, patch

from agent.nodes.scrapers.greenhouse import (
    _STANDARD_FIELDS,
    _normalize_greenhouse_questions,
    fetch_greenhouse_questions,
)


# ── Sample API response data ────────────────────────────────────────────────

SAMPLE_RAW_QUESTIONS = [
    {
        "label": "First Name",
        "required": True,
        "fields": [{"name": "first_name", "type": "input_text", "values": []}],
    },
    {
        "label": "Email",
        "required": True,
        "fields": [{"name": "email", "type": "input_text", "values": []}],
    },
    {
        "label": "Resume",
        "required": True,
        "fields": [{"name": "resume", "type": "input_file", "values": []}],
    },
    {
        "label": "Are you authorized to work in the US?",
        "required": True,
        "fields": [
            {
                "name": "question_123",
                "type": "multi_value_single_select",
                "values": [
                    {"label": "Yes", "value": 1},
                    {"label": "No", "value": 0},
                ],
            }
        ],
    },
    {
        "label": "Years of experience",
        "required": False,
        "fields": [{"name": "question_456", "type": "input_text", "values": []}],
    },
]


# ── _normalize_greenhouse_questions ──────────────────────────────────────────


class TestNormalizeGreenhouseQuestions:
    def test_filters_standard_fields(self):
        result = _normalize_greenhouse_questions(SAMPLE_RAW_QUESTIONS)
        ids = {q["id"] for q in result}
        assert ids.isdisjoint(_STANDARD_FIELDS)

    def test_custom_questions_normalized(self):
        result = _normalize_greenhouse_questions(SAMPLE_RAW_QUESTIONS)
        assert len(result) == 2

        auth_q = result[0]
        assert auth_q["id"] == "question_123"
        assert auth_q["label"] == "Are you authorized to work in the US?"
        assert auth_q["type"] == "multi_value_single_select"
        assert auth_q["required"] is True
        assert len(auth_q["options"]) == 2
        assert auth_q["options"][0] == {"label": "Yes", "value": 1}
        assert auth_q["options"][1] == {"label": "No", "value": 0}

        exp_q = result[1]
        assert exp_q["id"] == "question_456"
        assert exp_q["label"] == "Years of experience"
        assert exp_q["type"] == "input_text"
        assert exp_q["required"] is False
        assert exp_q["options"] == []

    def test_empty_input(self):
        assert _normalize_greenhouse_questions([]) == []

    def test_missing_fields_key(self):
        result = _normalize_greenhouse_questions([{"label": "Q", "required": False}])
        assert result == []

    def test_label_fallback_to_name(self):
        raw = [{"label": "", "required": False, "fields": [{"name": "q_789", "type": "input_text", "values": []}]}]
        result = _normalize_greenhouse_questions(raw)
        assert result[0]["label"] == "q_789"


# ── fetch_greenhouse_questions ───────────────────────────────────────────────


class TestFetchGreenhouseQuestions:
    @patch("agent.nodes.scrapers.greenhouse.http_get")
    def test_success(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"questions": SAMPLE_RAW_QUESTIONS}
        mock_get.return_value = mock_resp

        result = fetch_greenhouse_questions("acme", "42")
        assert len(result) == 2
        assert result[0]["id"] == "question_123"
        mock_get.assert_called_once_with(
            "https://boards-api.greenhouse.io/v1/boards/acme/jobs/42?questions=true",
        )

    @patch("agent.nodes.scrapers.greenhouse.http_get")
    def test_http_404_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_get.return_value = mock_resp

        result = fetch_greenhouse_questions("acme", "999")
        assert result == []

    @patch("agent.nodes.scrapers.greenhouse.http_get")
    def test_exception_returns_empty(self, mock_get):
        mock_get.side_effect = Exception("connection timeout")

        result = fetch_greenhouse_questions("acme", "42")
        assert result == []
