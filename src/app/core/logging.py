"""Centralized application logging with trace/execution correlation and secret redaction."""

import logging
import re
import sys
from contextvars import ContextVar, Token
from typing import Optional

from opentelemetry import trace

_execution_id_ctx: ContextVar[Optional[str]] = ContextVar("execution_id", default=None)

_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")
_JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b")
_DSN_CRED_PATTERN = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^:\s/@]+:[^@\s/@]+@")
_API_KEY_PATTERN = re.compile(
    r"\b(?:sk-or-[A-Za-z0-9_-]{12,}|sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|gsk_[A-Za-z0-9_-]{16,})\b"
)
_HEADER_SECRET_PATTERN = re.compile(
    r"(?i)\b(authorization|x-api-key|cookie|set-cookie)\s*[:=]\s*[^\s,;\"']+"
)


def redact_sensitive_text(text: str) -> str:
    """Scrub inline credentials, Bearer JWTs, API keys, and DSN passwords from text."""
    if not text:
        return text
    scrubbed = _BEARER_PATTERN.sub("Bearer [REDACTED]", text)
    scrubbed = _JWT_PATTERN.sub("[REDACTED_JWT]", scrubbed)
    scrubbed = _DSN_CRED_PATTERN.sub(r"\1[REDACTED]@", scrubbed)
    scrubbed = _API_KEY_PATTERN.sub("[REDACTED_KEY]", scrubbed)
    scrubbed = _HEADER_SECRET_PATTERN.sub(r"\1=[REDACTED]", scrubbed)
    return scrubbed


def get_execution_id() -> Optional[str]:
    """Return active correlation execution ID for the current async/thread context."""
    return _execution_id_ctx.get()


def set_execution_id(execution_id: Optional[str]) -> Token[Optional[str]]:
    """Bind a correlation execution ID to the current async/thread context."""
    return _execution_id_ctx.set(execution_id)


def reset_execution_id(token: Token[Optional[str]]) -> None:
    """Restore previous correlation execution ID from context token."""
    _execution_id_ctx.reset(token)


class CorrelationAndRedactionFilter(logging.Filter):
    """Enrich log records with trace_id and execution_id and sanitize secret material."""

    def filter(self, record: logging.LogRecord) -> bool:
        exec_id = get_execution_id()
        record.execution_id = exec_id if exec_id else "-"

        span = trace.get_current_span()
        ctx = span.get_span_context() if span else None
        if ctx and ctx.is_valid:
            record.trace_id = trace.format_trace_id(ctx.trace_id)
        else:
            record.trace_id = "-"

        try:
            rendered = record.getMessage()
            scrubbed = redact_sensitive_text(rendered)
            if scrubbed != rendered:
                record.msg = scrubbed
                record.args = None
        except Exception:
            record.msg = redact_sensitive_text(str(record.msg))
            record.args = None

        return True


class SanitizingFormatter(logging.Formatter):
    """Structured log formatter that also scrubs sensitive tokens inside formatted tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return redact_sensitive_text(formatted)


def setup_logging(log_level: str = "INFO") -> None:
    """Configure standard structured application logging format, correlation, and redaction."""
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)

    log_format = (
        "%(asctime)s | %(levelname)-8s | trace_id=%(trace_id)s | "
        "execution_id=%(execution_id)s | %(name)s:%(funcName)s:%(lineno)d - %(message)s"
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(SanitizingFormatter(log_format))
    handler.addFilter(CorrelationAndRedactionFilter())

    logging.basicConfig(
        level=numeric_level,
        handlers=[handler],
        force=True,
    )

    # Silence overly verbose external loggers
    logging.getLogger("uvicorn.access").setLevel(numeric_level)
    logging.getLogger("uvicorn.error").setLevel(numeric_level)


def get_logger(name: str) -> logging.Logger:
    """Return a logger instance with the specified name."""
    return logging.getLogger(name)
