import json

import pytest
import structlog

from oas_common.logging import REDACTED, configure_logging, redact_sensitive


def test_redacts_top_level_and_nested_sensitive_keys() -> None:
    event = {
        "event": "x",
        "email": "a@b.c",
        "Password": "hunter2",
        "tenant_id": "t1",
        "details": {"full_name": "A B", "count": 3, "items": [{"selected": ["A"]}]},
    }
    out = redact_sensitive(None, "info", event)
    assert out["email"] == REDACTED
    assert out["Password"] == REDACTED
    assert out["tenant_id"] == "t1"
    assert out["details"]["full_name"] == REDACTED
    assert out["details"]["count"] == 3
    assert out["details"]["items"][0]["selected"] == REDACTED


def test_configured_logger_never_prints_pii(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(service_name="test", level="INFO", json_output=True)
    try:
        structlog.get_logger().info("login", email="someone@example.com", answers=["B"])
        line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    finally:
        structlog.reset_defaults()
        structlog.contextvars.clear_contextvars()
    assert "someone@example.com" not in json.dumps(line)
    assert line["email"] == REDACTED
    assert line["answers"] == REDACTED
    assert line["service"] == "test"
