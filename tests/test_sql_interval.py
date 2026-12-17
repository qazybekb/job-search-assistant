"""Tests for SQL INTERVAL parameterization in database.py.

Verifies that cleanup_old_data() and get_recent_applications_by_company()
use proper parameterized INTERVAL expressions instead of broken '%s days'
string interpolation, and that cleanup never deletes applications.
"""

from unittest.mock import MagicMock, patch


class TestCleanupOldDataSQL:
    @patch("db.database.get_conn")
    def test_uses_parameterized_interval(self, mock_get_conn):
        from db.database import cleanup_old_data

        mock_conn = MagicMock()
        mock_result = MagicMock()
        mock_result.rowcount = 0
        mock_conn.execute.return_value = mock_result
        mock_get_conn.return_value.__enter__ = lambda s: mock_conn
        mock_get_conn.return_value.__exit__ = MagicMock(return_value=False)

        cleanup_old_data(rejected_days=60)

        # Only old rejected-job URLs are forgotten; applications are never
        # deleted (finding C2).
        assert mock_conn.execute.call_count == 1
        sql_1, params_1 = mock_conn.execute.call_args_list[0][0]
        assert "DELETE FROM rejected_jobs" in sql_1
        assert "(%s * INTERVAL '1 day')" in sql_1
        assert "'%s days'" not in sql_1
        assert params_1 == (60,)


class TestGetRecentApplicationsByCompanySQL:
    @patch("db.database.get_conn")
    def test_uses_parameterized_interval(self, mock_get_conn):
        from db.database import get_recent_applications_by_company

        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchall.return_value = []
        mock_get_conn.return_value.__enter__ = lambda s: mock_conn
        mock_get_conn.return_value.__exit__ = MagicMock(return_value=False)

        get_recent_applications_by_company(days=14)

        sql, params = mock_conn.execute.call_args[0]
        assert "(%s * INTERVAL '1 day')" in sql
        assert "'%s days'" not in sql
        assert params == (["held", "not_interested", "withdrawn"], 14)
