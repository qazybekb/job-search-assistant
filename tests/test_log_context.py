"""Tests for LogContext correlation IDs in both formatters."""

import json
import logging

from config.logging_config import JsonFormatter, LogContext, ReadableFormatter


def _make_record(msg="test message"):
    return logging.LogRecord(
        name="test", level=logging.INFO, pathname="", lineno=0,
        msg=msg, args=(), exc_info=None,
    )


class TestLogContext:
    def setup_method(self):
        LogContext.clear_job()
        # Reset run_id
        from config.logging_config import _run_id
        _run_id.set(None)

    def teardown_method(self):
        LogContext.clear_job()
        from config.logging_config import _run_id
        _run_id.set(None)

    def test_get_context_empty(self):
        assert LogContext.get_context() == {}

    def test_set_run(self):
        LogContext.set_run(42)
        ctx = LogContext.get_context()
        assert ctx["run_id"] == 42

    def test_set_job(self):
        LogContext.set_job(99, "Acme Corp")
        ctx = LogContext.get_context()
        assert ctx["job_id"] == 99
        assert ctx["company"] == "Acme Corp"

    def test_set_app(self):
        LogContext.set_app(7)
        ctx = LogContext.get_context()
        assert ctx["app_id"] == 7

    def test_clear_job(self):
        LogContext.set_run(1)
        LogContext.set_job(2, "Co")
        LogContext.set_app(3)
        LogContext.clear_job()
        ctx = LogContext.get_context()
        assert ctx == {"run_id": 1}

    def test_json_formatter_includes_ids(self):
        LogContext.set_run(10)
        LogContext.set_job(20, "TestCo")
        LogContext.set_app(30)
        fmt = JsonFormatter()
        output = fmt.format(_make_record())
        data = json.loads(output)
        assert data["run_id"] == 10
        assert data["job_id"] == 20
        assert data["app_id"] == 30
        assert data["company"] == "TestCo"

    def test_json_formatter_no_ids(self):
        fmt = JsonFormatter()
        output = fmt.format(_make_record())
        data = json.loads(output)
        assert "run_id" not in data
        assert "job_id" not in data

    def test_readable_formatter_includes_ids(self):
        LogContext.set_run(5)
        LogContext.set_job(6)
        LogContext.set_app(7)
        fmt = ReadableFormatter()
        output = fmt.format(_make_record("hello"))
        assert "[R=5 J=6 A=7]" in output
        assert "hello" in output

    def test_readable_formatter_no_ids(self):
        fmt = ReadableFormatter()
        output = fmt.format(_make_record("hello"))
        assert "[R=" not in output
        assert "hello" in output

    def test_readable_formatter_partial_ids(self):
        LogContext.set_run(42)
        fmt = ReadableFormatter()
        output = fmt.format(_make_record("msg"))
        assert "[R=42]" in output
        assert "J=" not in output
