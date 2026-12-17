"""Skills must match whole words only (finding B3)."""

from unittest.mock import patch

import pytest

from agent.tools.skills_extractor import compute_skills_coverage, extract_skills


@pytest.mark.parametrize(
    "text, absent",
    [
        ("Build trust with our clients and partners.", {"rust", "javascript"}),
        ("Design scalable, reliable systems.", {"scala"}),
        ("Our results speak for themselves; tests pass.", {"javascript"}),
        ("Lead our R&D team.", {"r"}),
        ("Own the go-to-market strategy and go live in Q3.", {"go"}),
        ("We raised a Series C. Report to the C-suite.", {"c_cpp"}),
        ("Strong storytelling and pptx skills.", {"rust", "scala", "javascript"}),
    ],
)
def test_no_partial_word_matches(text, absent):
    assert extract_skills(text).isdisjoint(absent)


@pytest.mark.parametrize(
    "text, present",
    [
        ("Rust and Scala experience.", {"rust", "scala"}),
        ("TypeScript, JavaScript and Node.js.", {"javascript"}),
        ("Experience with R and Python.", {"r", "python"}),
        ("Golang microservices.", {"go"}),
        ("Modern C++ and CUDA.", {"c_cpp"}),
        ("Docker containers and containerization.", {"docker"}),
        ("Orchestration of pipelines with Airflow DAGs.", {"airflow"}),
        ("Mentoring junior engineers.", {"mentoring"}),
        ("Partner with stakeholders across teams.", {"stakeholder_management"}),
        ("Data modeling and dimensional models.", {"data_modeling"}),
        ("Experience with ChatGPT and other LLMs.", {"llm"}),
        ("Kubernetes (k8s) and Terraform.", {"kubernetes", "terraform"}),
        ("CI/CD with GitHub Actions.", {"ci_cd"}),
        ("A/B tests and experimentation.", {"ab_testing"}),
        ("Hugging Face transformers and PyTorch.", {"huggingface", "pytorch"}),
    ],
)
def test_whole_word_matches(text, present):
    assert present <= extract_skills(text)


def test_empty_description_gets_no_credit():
    assert compute_skills_coverage("", "Data_Analyst") == (0.0, [], [])
    assert compute_skills_coverage("   ", "Data_Analyst") == (0.0, [], [])


@patch("agent.tools.skills_extractor.get_resume_skills", return_value={"python"})
def test_description_without_known_skills_gets_no_credit(_):
    assert compute_skills_coverage("We want a friendly person.", "Data_Analyst") == (0.0, [], [])


@pytest.mark.parametrize(
    "text, absent",
    [
        ("Please send your CV and cover letter.", {"computer_vision"}),
        ("Paid bi-weekly.", {"analytics"}),
        ("Experience with model training at scale.", {"mentoring"}),
    ],
)
def test_more_false_matches(text, absent):
    assert extract_skills(text).isdisjoint(absent)


def test_more_whole_word_matches():
    found = extract_skills("OpenCV, data modelling, containerised services, mentorship.")
    assert {"computer_vision", "data_modeling", "docker", "mentoring"} <= found
