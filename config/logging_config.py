"""Structured logging configuration with correlation IDs.

Usage:
    from config.logging_config import setup_logging, LogContext
    setup_logging()
    LogContext.set_run(42)

Env vars:
    LOG_FORMAT: "json" for JSON (production/Railway), "text" for readable (dev). Default: "text".
    LOG_LEVEL: DEBUG, INFO, WARNING, ERROR. Default: "INFO".
"""

import json
import logging
import os
import sys
from contextvars import ContextVar
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Correlation ID context (thread/async-safe via contextvars)
# ---------------------------------------------------------------------------

_run_id: ContextVar[int | None] = ContextVar("run_id", default=None)
_job_id: ContextVar[int | None] = ContextVar("job_id", default=None)
_app_id: ContextVar[int | None] = ContextVar("app_id", default=None)
_company: ContextVar[str | None] = ContextVar("company", default=None)


class LogContext:
    """Static helpers to set/get correlation IDs stored in contextvars."""

    @staticmethod
    def set_run(run_id: int) -> None:
        _run_id.set(run_id)

    @staticmethod
    def set_job(job_id: int | None, company: str | None = None) -> None:
        _job_id.set(job_id)
        _company.set(company)

    @staticmethod
    def set_app(app_id: int | None) -> None:
        _app_id.set(app_id)

    @staticmethod
    def clear_job() -> None:
        _job_id.set(None)
        _app_id.set(None)
        _company.set(None)

    @staticmethod
    def get_context() -> dict:
        """Return non-None correlation IDs as a dict."""
        ctx: dict = {}
        for key, var in (("run_id", _run_id), ("job_id", _job_id),
                         ("app_id", _app_id), ("company", _company)):
            val = var.get()
            if val is not None:
                ctx[key] = val
        return ctx


class JsonFormatter(logging.Formatter):
    """JSON log formatter for production (Railway, Docker)."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            log_entry["exception"] = self.formatException(record.exc_info)
        # Merge correlation IDs from context
        log_entry.update(LogContext.get_context())
        # Merge any extra fields attached to the record
        for key in ("variant", "ats_type", "event"):
            val = getattr(record, key, None)
            if val is not None:
                log_entry[key] = val
        return json.dumps(log_entry, default=str)


class ReadableFormatter(logging.Formatter):
    """Human-readable formatter for local development."""

    _base_fmt = "%(asctime)s %(levelname)-8s [%(name)s] %(message)s"
    datefmt = "%H:%M:%S"

    def __init__(self):
        super().__init__(fmt=self._base_fmt, datefmt=self.datefmt)

    def format(self, record: logging.LogRecord) -> str:
        ctx = LogContext.get_context()
        if ctx:
            parts = []
            if "run_id" in ctx:
                parts.append(f"R={ctx['run_id']}")
            if "job_id" in ctx:
                parts.append(f"J={ctx['job_id']}")
            if "app_id" in ctx:
                parts.append(f"A={ctx['app_id']}")
            prefix = f"[{' '.join(parts)}] "
            original_msg = record.msg
            record.msg = prefix + str(record.msg)
            result = super().format(record)
            record.msg = original_msg
            return result
        return super().format(record)


def safe_console() -> None:
    """Never crash on a character the console cannot show (a Windows code
    page cannot show every company name or city)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def setup_logging() -> None:
    """Configure root logger based on LOG_FORMAT and LOG_LEVEL env vars."""
    safe_console()
    log_format = os.getenv("LOG_FORMAT", "text").lower()
    log_level = os.getenv("LOG_LEVEL", "INFO").upper()

    formatter = JsonFormatter() if log_format == "json" else ReadableFormatter()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, log_level, logging.INFO))

    # Suppress noisy third-party loggers
    for name in ("httpx", "urllib3", "httpcore", "openai", "anthropic", "sentence_transformers"):
        logging.getLogger(name).setLevel(logging.WARNING)
