"""What the Celery tasks do, written against plain httpx clients so tests can drive them
directly. Every step is idempotent: the relay delivers at least once."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
import structlog
from pydantic import SecretStr

from oas_common.internal import internal_headers

from .scoring import score

log = structlog.get_logger(__name__)

# Outboxes the relay drains, per service.
OUTBOXES: Mapping[str, tuple[str, ...]] = {
    "core_api": ("identity", "content", "results"),
    "exam_api": ("exam",),
}
# Celery tasks that consume each event type. Events nobody consumes yet are acknowledged.
SUBSCRIBERS: Mapping[str, tuple[str, ...]] = {
    "session.submitted": ("oas.score_session",),
}

Dispatch = Callable[[str, dict[str, Any]], None]


@dataclass(frozen=True, slots=True)
class Services:
    core_api: httpx.Client  # base_url = core-api's internal URL
    exam_api: httpx.Client
    token: SecretStr

    def client(self, name: str) -> httpx.Client:
        return self.core_api if name == "core_api" else self.exam_api


def relay(services: Services, dispatch: Dispatch, *, batch: int = 100) -> int:
    """Move pending outbox events to their subscribers' tasks, then acknowledge them. If
    dispatching fails, the events stay pending and are retried on the next run."""
    total = 0
    for service, schemas in OUTBOXES.items():
        client = services.client(service)
        for schema in schemas:
            response = client.post(
                f"/internal/v1/outbox/{schema}/pending",
                params={"limit": batch},
                headers=internal_headers(services.token),
            )
            response.raise_for_status()
            events: list[dict[str, Any]] = response.json()
            if not events:
                continue
            for event in events:
                for task in SUBSCRIBERS.get(event["event_type"], ()):
                    dispatch(
                        task,
                        {
                            "tenant_id": event["tenant_id"],
                            "event_id": event["id"],
                            **event["payload"],
                        },
                    )
            ack = client.post(
                f"/internal/v1/outbox/{schema}/ack",
                json={"ids": [e["id"] for e in events]},
                headers=internal_headers(services.token),
            )
            ack.raise_for_status()
            total += len(events)
            log.info("outbox_relayed", schema=schema, events=len(events))
    return total


def score_session(services: Services, *, tenant_id: UUID, session_id: UUID) -> dict[str, Any]:
    """Fetch the candidate's answers and the answer-key snapshot, score, and record the result
    (an idempotent PUT, so re-scoring replaces the earlier result)."""
    headers = internal_headers(services.token, tenant_id)
    data = services.exam_api.get(
        f"/internal/v1/exam/sessions/{session_id}/scoring", headers=headers
    )
    data.raise_for_status()
    answers = data.json()
    key = services.core_api.get(
        f"/internal/v1/content/paper-sets/{answers['paper_set_id']}/scoring", headers=headers
    )
    key.raise_for_status()
    result = score(key.json(), answers)
    put = services.core_api.put(
        f"/internal/v1/results/sessions/{session_id}", json=result, headers=headers
    )
    put.raise_for_status()
    log.info("session_scored", status=result["status"])
    return result


def close_expired(services: Services) -> int:
    response = services.exam_api.post(
        "/internal/v1/exam/sessions/close-expired", headers=internal_headers(services.token)
    )
    response.raise_for_status()
    closed: int = response.json()["closed"]
    if closed:
        log.info("sessions_closed", count=closed)
    return closed
