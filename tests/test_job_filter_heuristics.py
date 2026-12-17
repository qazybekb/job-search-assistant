import os
import sys
import unittest


# Allow running tests from repo root without installing the package.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


import pytest  # noqa: E402

from agent.tools import job_filter  # noqa: E402


@pytest.mark.usefixtures("ai_data_profile")
class TestJobFilterHeuristics(unittest.TestCase):
    def test_rejects_qa_titles(self):
        reason = job_filter._heuristic_reject_reason("QA Engineer", "Write tests and automate QA.")
        self.assertIsNotNone(reason)

    def test_rejects_generic_software_engineer_without_ai_data(self):
        reason = job_filter._heuristic_reject_reason(
            "Software Engineer",
            "Build web services and APIs. Work with microservices and Kubernetes.",
        )
        self.assertIsNotNone(reason)
        self.assertIn("software", reason.lower())

    def test_allows_software_engineer_with_ml_signal(self):
        reason = job_filter._heuristic_reject_reason(
            "Software Engineer, Machine Learning",
            "Build ML services in Python and deploy models.",
        )
        self.assertIsNone(reason)

    def test_rejects_devops_without_ai_data(self):
        reason = job_filter._heuristic_reject_reason(
            "DevOps Engineer",
            "Manage infrastructure, CI/CD, and on-call rotations.",
        )
        self.assertIsNotNone(reason)

    def test_allows_data_scientist(self):
        self.assertIsNone(job_filter._heuristic_reject_reason(
            "Senior Data Scientist", "Python, SQL, experimentation, machine learning models."))

    def test_allows_data_platform_engineer(self):
        reason = job_filter._heuristic_reject_reason(
            "Data Platform Engineer",
            "Build ETL/ELT pipelines with Airflow and BigQuery.",
        )
        self.assertIsNone(reason)

    def test_allows_neural_network_engineer(self):
        reason = job_filter._heuristic_reject_reason(
            "Neural Network Engineer",
            "Deep learning and transformer models in Python.",
        )
        self.assertIsNone(reason)

    def test_rejects_plain_network_engineer(self):
        reason = job_filter._heuristic_reject_reason(
            "Network Engineer",
            "Manage routers, switches, and corporate network security.",
        )
        self.assertIsNotNone(reason)

    def test_rejects_sales(self):
        self.assertEqual(job_filter._heuristic_reject_reason(
            "Account Executive", "Own pipeline and close deals."), "pure sales role")


if __name__ == "__main__":
    unittest.main()
