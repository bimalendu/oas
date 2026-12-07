"""Celery app: `celery -A app.celery_app worker` and `celery -A app.celery_app beat`.

Valkey is the broker (redis:// URL). Beat runs the outbox relay and the deadline sweeper.
"""

from functools import cache
from typing import Any
from uuid import UUID

import httpx
from celery import Celery
from celery.signals import setup_logging

from oas_common.logging import configure_logging

from . import jobs
from .config import Settings

settings = Settings()

app = Celery("oas", broker=settings.valkey_url.get_secret_value())
app.conf.update(
    task_acks_late=True,  # a task killed mid-way (Spot reclaim) is redelivered
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
    beat_schedule_filename="/tmp/celerybeat-schedule",
    beat_schedule={
        "outbox-relay": {"task": "oas.relay_outbox", "schedule": settings.relay_interval_seconds},
        "close-expired-sessions": {
            "task": "oas.close_expired_sessions",
            "schedule": settings.sweep_interval_seconds,
        },
    },
)


@setup_logging.connect
def _logging(**_kwargs: Any) -> None:
    """Use OAS structured logging (with PII redaction) instead of Celery's."""
    configure_logging(
        service_name=settings.service_name, level=settings.log_level, json_output=settings.log_json
    )


@cache
def services() -> jobs.Services:
    if settings.internal_token is None:
        raise RuntimeError("Set OAS_INTERNAL_TOKEN")
    timeout = httpx.Timeout(settings.http_timeout_seconds)
    return jobs.Services(
        core_api=httpx.Client(base_url=settings.core_api_internal_url, timeout=timeout),
        exam_api=httpx.Client(base_url=settings.exam_api_internal_url, timeout=timeout),
        token=settings.internal_token,
    )


def _dispatch(task: str, kwargs: dict[str, Any]) -> None:
    app.send_task(task, kwargs=kwargs)


@app.task(name="oas.relay_outbox", ignore_result=True)
def relay_outbox() -> int:
    return jobs.relay(services(), _dispatch)


@app.task(name="oas.close_expired_sessions", ignore_result=True)
def close_expired_sessions() -> int:
    return jobs.close_expired(services())


@app.task(
    name="oas.score_session",
    autoretry_for=(httpx.HTTPError,),
    retry_backoff=True,
    retry_backoff_max=300,
    max_retries=20,
    ignore_result=True,
)
def score_session(tenant_id: str, session_id: str, **_event: Any) -> None:
    jobs.score_session(services(), tenant_id=UUID(tenant_id), session_id=UUID(session_id))
