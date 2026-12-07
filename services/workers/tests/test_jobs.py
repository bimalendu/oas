import json
from typing import Any
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app import jobs

TOKEN = SecretStr("internal")


class FakeService:
    """Records requests and answers them from a route table."""

    def __init__(self, routes: dict[tuple[str, str], Any]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str, Any]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["X-OAS-Internal-Token"] == "internal"
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.path, body))
        route = self.routes.get((request.method, request.url.path))
        if route is None:
            return httpx.Response(404)
        if isinstance(route, httpx.Response):
            return route
        return httpx.Response(200, json=route(request) if callable(route) else route)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler), base_url="http://svc")


def services(core: FakeService, exam: FakeService) -> jobs.Services:
    return jobs.Services(core_api=core.client(), exam_api=exam.client(), token=TOKEN)


def empty_outboxes(*schemas: str) -> dict[tuple[str, str], Any]:
    return {("POST", f"/internal/v1/outbox/{s}/pending"): [] for s in schemas}


def test_relay_dispatches_subscribed_events_then_acks() -> None:
    tenant, session = str(uuid4()), str(uuid4())
    events = [
        {
            "id": "e1",
            "tenant_id": tenant,
            "event_type": "session.submitted",
            "payload": {"session_id": session, "exam_id": "x", "user_id": "u", "paper_set_id": "p"},
            "created_at": "2027-03-01T09:00:00Z",
        },
        {
            "id": "e2",
            "tenant_id": tenant,
            "event_type": "user.created",
            "payload": {"user_id": "u"},
            "created_at": "2027-03-01T09:00:01Z",
        },
    ]
    core = FakeService(empty_outboxes("identity", "content", "results"))
    exam = FakeService(
        {
            ("POST", "/internal/v1/outbox/exam/pending"): events,
            ("POST", "/internal/v1/outbox/exam/ack"): {"published": 2},
        }
    )
    sent: list[tuple[str, dict[str, Any]]] = []
    assert jobs.relay(services(core, exam), lambda t, kw: sent.append((t, kw))) == 2
    assert sent == [
        (
            "oas.score_session",
            {
                "tenant_id": tenant,
                "event_id": "e1",
                "session_id": session,
                "exam_id": "x",
                "user_id": "u",
                "paper_set_id": "p",
            },
        )
    ]
    # Both events are acknowledged, including the one nobody consumes yet.
    assert exam.calls[-1] == ("POST", "/internal/v1/outbox/exam/ack", {"ids": ["e1", "e2"]})


def test_events_stay_pending_if_dispatch_fails() -> None:
    events = [
        {
            "id": "e1",
            "tenant_id": str(uuid4()),
            "event_type": "session.submitted",
            "payload": {"session_id": str(uuid4())},
            "created_at": "2027-03-01T09:00:00Z",
        }
    ]
    core = FakeService(empty_outboxes("identity", "content", "results"))
    exam = FakeService({("POST", "/internal/v1/outbox/exam/pending"): events})

    def broken(_task: str, _kwargs: dict[str, Any]) -> None:
        raise ConnectionError("broker down")

    with pytest.raises(ConnectionError):
        jobs.relay(services(core, exam), broken)
    assert all(path != "/internal/v1/outbox/exam/ack" for _m, path, _b in exam.calls)


def test_score_session_fetches_answers_and_key_and_records_result() -> None:
    tenant, session, paper_set = uuid4(), uuid4(), str(uuid4())
    exam = FakeService(
        {
            ("GET", f"/internal/v1/exam/sessions/{session}/scoring"): {
                "session_id": str(session),
                "exam_id": "exam",
                "user_id": "user",
                "paper_set_id": paper_set,
                "status": "submitted",
                "needs_review": False,
                "show_results": True,
                "answers": [{"question_id": "q1", "selected": ["B"]}],
            }
        }
    )
    core = FakeService(
        {
            ("GET", f"/internal/v1/content/paper-sets/{paper_set}/scoring"): {
                "paper_set_id": paper_set,
                "paper_id": "paper",
                "sections": [{"id": "s", "title": "A", "marks_correct": "4", "marks_wrong": "1"}],
                "items": [
                    {
                        "question_id": "q1",
                        "section_id": "s",
                        "type": "single",
                        "correct_keys": ["B"],
                    }
                ],
            },
            ("PUT", f"/internal/v1/results/sessions/{session}"): httpx.Response(204),
        }
    )
    result = jobs.score_session(services(core, exam), tenant_id=tenant, session_id=session)
    assert result["score"] == "4"
    method, path, body = core.calls[-1]
    assert (method, path) == ("PUT", f"/internal/v1/results/sessions/{session}")
    assert body["items"][0]["outcome"] == "correct"


def test_score_session_raises_for_retry_when_a_service_is_down() -> None:
    exam = FakeService({})  # every route 404s
    core = FakeService({})
    with pytest.raises(httpx.HTTPStatusError):
        jobs.score_session(services(core, exam), tenant_id=uuid4(), session_id=uuid4())


def test_close_expired() -> None:
    exam = FakeService({("POST", "/internal/v1/exam/sessions/close-expired"): {"closed": 3}})
    assert jobs.close_expired(services(FakeService({}), exam)) == 3
