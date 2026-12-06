"""structlog setup. Sensitive keys are redacted before any renderer sees them."""

import logging
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog
from opentelemetry import trace

# Keys whose values must never reach a log line: credentials, PII and candidate answers.
SENSITIVE_KEYS = frozenset(
    {
        "access_token",
        "answer",
        "answers",
        "authorization",
        "client_ip",
        "cookie",
        "cookies",
        "date_of_birth",
        "dob",
        "email",
        "full_name",
        "ip",
        "name",
        "password",
        "phone",
        "refresh_token",
        "secret",
        "selected",
        "set-cookie",
        "token",
    }
)
REDACTED = "[redacted]"


def _redact(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            k: REDACTED if str(k).lower() in SENSITIVE_KEYS else _redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [_redact(v) for v in value]
    return value


def redact_sensitive(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key in list(event_dict):
        if key.lower() in SENSITIVE_KEYS:
            event_dict[key] = REDACTED
        else:
            event_dict[key] = _redact(event_dict[key])
    return event_dict


def add_trace_context(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    ctx = trace.get_current_span().get_span_context()
    if ctx.is_valid:
        event_dict["trace_id"] = format(ctx.trace_id, "032x")
        event_dict["span_id"] = format(ctx.span_id, "016x")
    return event_dict


def _service_adder(service_name: str) -> structlog.typing.Processor:
    def add_service(
        _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
    ) -> MutableMapping[str, Any]:
        event_dict.setdefault("service", service_name)
        return event_dict

    return add_service


def configure_logging(
    *,
    service_name: str,
    level: str = "INFO",
    json_output: bool = True,
    cache_loggers: bool = True,
) -> None:
    """cache_loggers=False lets structlog.testing.capture_logs() see every logger in tests."""
    renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer() if json_output else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            _service_adder(service_name),
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            add_trace_context,
            redact_sensitive,
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping()[level]),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=cache_loggers,
    )
    # Third-party libraries log through stdlib logging; keep them quiet unless they warn.
    logging.basicConfig(stream=sys.stdout, level=logging.WARNING, format="%(message)s")
