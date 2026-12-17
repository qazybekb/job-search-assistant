"""Question patterns map form labels to answer keys (restored from df64142^)."""

import pytest

from agent.tools.question_matcher import (
    OPTION_EQUIVALENCES,
    QUESTION_PATTERNS,
    fuzzy_match_option,
    match_question,
)


@pytest.mark.parametrize(
    "label, key",
    [
        ("Legal first name", "legal_first_name"),
        ("Preferred name", "preferred_name"),
        ("LinkedIn Profile", "linkedin_url"),
        ("Are you legally authorized to work in the United States?", "authorized_to_work"),
        ("Will you now or in the future require sponsorship for employment visa status?", "require_sponsorship"),
        ("Do you require visa sponsorship?", "require_sponsorship"),
        ("Are you open to relocation?", "willing_to_relocate"),
        ("Are you willing to relocate?", "willing_to_relocate"),
        ("When can you start?", "start_date"),
        ("What are your salary expectations?", "salary_expectation"),
        ("Desired compensation", "desired_compensation"),
        ("Have you ever interviewed with us before?", "previous_interview"),
        ("How did you hear about this job?", "how_did_you_hear"),
        ("Gender", "gender"),
        ("Are you Hispanic/Latino?", "hispanic_latino"),
        ("Veteran Status", "veteran_status"),
        ("Disability Status", "disability_status"),
        ("Why Anthropic?", "why_company"),
        ("Additional Information", "additional_info"),
        ("What is your favourite colour?", None),
    ],
)
def test_match_question_keys(label, key):
    assert match_question(label)[0] == key


def test_match_question_returns_answer_when_given():
    assert match_question("Do you require visa sponsorship?", {"require_sponsorship": "No"}) == (
        "require_sponsorship",
        "No",
    )
    assert match_question("Do you require visa sponsorship?", {"require_sponsorship": None}) == (
        "require_sponsorship",
        None,
    )
    assert match_question("Do you require visa sponsorship?", {"require_sponsorship": "  "}) == (
        "require_sponsorship",
        None,
    )


def test_patterns_compile_and_equivalences_load():
    assert len(QUESTION_PATTERNS) > 50
    assert "yes" in OPTION_EQUIVALENCES and "phd" in OPTION_EQUIVALENCES


@pytest.mark.parametrize(
    "answer, options, expected",
    [
        ("Yes", ["Yes", "No"], "Yes"),
        ("yes", ["No", "Yes, I do"], "Yes, I do"),
        ("No", ["Yes, I will", "No, I will not"], "No, I will not"),
        ("Master's", ["Bachelor's Degree", "Master's Degree", "PhD"], "Master's Degree"),
        ("phd", ["Bachelor's", "Doctorate"], "Doctorate"),
        ("Maybe", ["Yes", "No"], None),
    ],
)
def test_fuzzy_match_option(answer, options, expected):
    assert fuzzy_match_option(answer, options)[0] == expected


def test_fuzzy_match_uses_picker_only_as_last_resort():
    calls = []

    def picker(question, options):
        calls.append(question)
        return options[1]

    assert fuzzy_match_option("Yes", ["Yes", "No"], "Q?", llm_picker=picker) == ("Yes", False)
    assert calls == []
    assert fuzzy_match_option("Maybe", ["A", "B"], "Q?", llm_picker=picker) == ("B", True)
