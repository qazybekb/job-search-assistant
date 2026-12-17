"""End-to-end pipeline tests for scraping and scoring.

All tests use unittest.mock -- no real network or DB needed.
"""

import os
import sys
import types
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

if "jobspy" not in sys.modules:
    _jobspy_stub = types.ModuleType("jobspy")
    _jobspy_stub.scrape_jobs = lambda *a, **k: []
    sys.modules["jobspy"] = _jobspy_stub


# ---------------------------------------------------------------------------
# 1. Salary Parser
# ---------------------------------------------------------------------------


class TestSalaryParser(unittest.TestCase):
    """Unit tests for salary_parser.parse_salary and format_salary."""

    def test_usd_range(self):
        from agent.tools.salary_parser import parse_salary

        lo, hi, cur = parse_salary("$100,000 - $150,000 USD")
        self.assertEqual(lo, 100_000.0)
        self.assertEqual(hi, 150_000.0)
        self.assertEqual(cur, "USD")

    def test_eur_range(self):
        from agent.tools.salary_parser import parse_salary

        lo, hi, cur = parse_salary("EUR 70,000 - 100,000")
        self.assertEqual(lo, 70_000.0)
        self.assertEqual(hi, 100_000.0)
        self.assertEqual(cur, "EUR")

    def test_gbp_range(self):
        from agent.tools.salary_parser import parse_salary

        lo, hi, cur = parse_salary("£80,000 - £120,000")
        self.assertEqual(lo, 80_000.0)
        self.assertEqual(hi, 120_000.0)
        self.assertEqual(cur, "GBP")

    def test_single_value_with_plus(self):
        from agent.tools.salary_parser import parse_salary

        lo, hi, cur = parse_salary("$100,000+")
        self.assertEqual(lo, 100_000.0)
        self.assertIsNone(hi)
        self.assertEqual(cur, "USD")

    def test_empty_string(self):
        from agent.tools.salary_parser import parse_salary

        lo, hi, cur = parse_salary("")
        self.assertIsNone(lo)
        self.assertIsNone(hi)
        self.assertEqual(cur, "")

    def test_unparseable(self):
        from agent.tools.salary_parser import parse_salary

        lo, hi, cur = parse_salary("competitive salary")
        self.assertIsNone(lo)
        self.assertIsNone(hi)
        self.assertEqual(cur, "")

    def test_format_roundtrip(self):
        from agent.tools.salary_parser import format_salary, parse_salary

        lo, hi, cur = parse_salary("$100,000 - $150,000 USD")
        formatted = format_salary(lo, hi, cur)
        self.assertIn("100,000", formatted)
        self.assertIn("150,000", formatted)

    def test_format_empty(self):
        from agent.tools.salary_parser import format_salary

        self.assertEqual(format_salary(None, None, ""), "")


if __name__ == "__main__":
    unittest.main()
