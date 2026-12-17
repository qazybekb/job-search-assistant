"""Tests for agent.tools.skills_extractor — skill extraction and coverage computation."""

from unittest.mock import patch

import pytest

from agent.tools.skills_extractor import (
    extract_skills,
    compute_skills_coverage,
)


# ---------------------------------------------------------------------------
# extract_skills  (uses real config/skills.yaml — integration test)
# ---------------------------------------------------------------------------


class TestExtractSkills:
    """Test skill extraction from text using config/skills.yaml patterns."""

    def test_known_jd_text(self):
        text = (
            "We are looking for someone with strong Python and SQL skills. "
            "Experience with PyTorch, TensorFlow, and Kubernetes is a plus."
        )
        skills = extract_skills(text)
        assert "python" in skills
        assert "sql" in skills
        assert "pytorch" in skills
        assert "tensorflow" in skills
        assert "kubernetes" in skills

    def test_case_insensitive(self):
        text = "PYTHON and SQL and PYTORCH required"
        skills = extract_skills(text)
        assert "python" in skills
        assert "sql" in skills
        assert "pytorch" in skills

    def test_empty_text(self):
        assert extract_skills("") == set()

    def test_none_text(self):
        # None should be handled gracefully
        assert extract_skills(None) == set()

    def test_no_match_text(self):
        text = "Looking for a great communicator with leadership skills."
        skills = extract_skills(text)
        # Should match very few or no technical skills
        assert len(skills) <= 2  # might match some generic terms

    def test_java_vs_javascript_distinction(self):
        """Ensure 'Java' doesn't match 'JavaScript' (negative lookahead)."""
        java_text = "Strong Java experience required. Spring Boot preferred."
        js_text = "JavaScript and TypeScript expertise. React and Node.js."

        java_skills = extract_skills(java_text)
        js_skills = extract_skills(js_text)

        assert "java" in java_skills
        assert "javascript" in js_skills

    def test_multiple_aliases(self):
        """Test that different aliases for the same skill all resolve to the canonical name."""
        text = "Experience with sklearn and Hugging Face transformers."
        skills = extract_skills(text)
        assert "scikit_learn" in skills
        assert "huggingface" in skills


# ---------------------------------------------------------------------------
# compute_skills_coverage  (mock get_resume_skills)
# ---------------------------------------------------------------------------


class TestComputeSkillsCoverage:
    """Test skills coverage computation."""

    @patch("agent.tools.skills_extractor.get_resume_skills")
    def test_full_coverage(self, mock_resume_skills):
        mock_resume_skills.return_value = {"python", "sql", "pytorch", "docker"}
        jd_text = "Requires Python and SQL experience."
        coverage, matched, missing = compute_skills_coverage(jd_text, "Data_Analyst")
        # All JD skills present on resume
        assert coverage == pytest.approx(1.0)
        assert "python" in matched
        assert "sql" in matched
        assert missing == []

    @patch("agent.tools.skills_extractor.get_resume_skills")
    def test_partial_coverage(self, mock_resume_skills):
        mock_resume_skills.return_value = {"python", "sql"}
        jd_text = "Requires Python, SQL, Go, and Kubernetes."
        coverage, matched, missing = compute_skills_coverage(jd_text, "Data_Analyst")
        assert 0.0 < coverage < 1.0
        assert "python" in matched
        assert "sql" in matched
        assert len(missing) > 0

    @patch("agent.tools.skills_extractor.get_resume_skills")
    def test_zero_coverage(self, mock_resume_skills):
        mock_resume_skills.return_value = set()
        jd_text = "Requires Python and SQL experience."
        coverage, matched, missing = compute_skills_coverage(jd_text, "Data_Analyst")
        assert coverage == 0.0
        assert matched == []
        assert len(missing) > 0

    def test_no_jd_skills_gives_zero(self):
        """If JD has no detectable skills, coverage is 0.0 — no free credit."""
        jd_text = "We want a friendly person who enjoys sunny weather."
        coverage, matched, missing = compute_skills_coverage(jd_text, "Data_Analyst")
        assert (coverage, matched, missing) == (0.0, [], [])

    @patch("agent.tools.skills_extractor.get_resume_skills")
    def test_matched_and_missing_lists_correct(self, mock_resume_skills):
        mock_resume_skills.return_value = {"python", "pytorch", "docker"}
        jd_text = "Requires Python, PyTorch, Go, and Kubernetes."
        coverage, matched, missing = compute_skills_coverage(jd_text, "Data_Analyst")

        # Lists should be sorted
        assert matched == sorted(matched)
        assert missing == sorted(missing)

        # Matched should contain skills in both JD and resume
        assert "python" in matched
        assert "pytorch" in matched

        # Missing should contain JD skills not on resume
        for skill in missing:
            assert skill not in mock_resume_skills.return_value
