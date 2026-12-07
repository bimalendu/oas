from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx

from tests.conftest import API, FakeClock, World


async def create_exam(
    client: httpx.AsyncClient,
    world: World,
    clock: FakeClock,
    *,
    opens_in: timedelta = timedelta(minutes=0),
    window: timedelta = timedelta(hours=2),
    duration_minutes: int = 60,
    grace_minutes: int = 5,
    **rules: bool,
) -> dict[str, Any]:
    start = clock.now + opens_in
    r = await client.post(
        f"{API}/exams",
        headers=world.admin,
        json={
            "title": "Maths",
            "paper_id": str(world.paper_id),
            "window_start": start.isoformat(),
            "window_end": (start + window).isoformat(),
            "duration_minutes": duration_minutes,
            "offline_grace_minutes": grace_minutes,
            "rules": rules,
        },
    )
    assert r.status_code == 201, r.text
    exam: dict[str, Any] = r.json()
    return exam


async def enrolled_candidate(
    client: httpx.AsyncClient, world: World, exam_id: str
) -> tuple[UUID, dict[str, str]]:
    user_id = uuid4()
    r = await client.post(
        f"{API}/exams/{exam_id}/enrolments",
        headers=world.admin,
        json={"user_ids": [str(user_id)]},
    )
    assert r.status_code == 200, r.text
    return user_id, world.token(user_id, "candidate")


async def start(
    client: httpx.AsyncClient, headers: dict[str, str], exam_id: str, device: UUID | None = None
) -> httpx.Response:
    return await client.post(
        f"{API}/sessions/start",
        headers=headers,
        json={"exam_id": exam_id, "device_id": str(device or DEVICE)},
    )


async def started(
    client: httpx.AsyncClient, world: World, clock: FakeClock, **exam_kwargs: Any
) -> tuple[dict[str, Any], dict[str, str], dict[str, Any]]:
    """An open exam, an enrolled candidate and their started session."""
    exam = await create_exam(client, world, clock, **exam_kwargs)
    _, headers = await enrolled_candidate(client, world, exam["id"])
    r = await start(client, headers, exam["id"])
    assert r.status_code == 200, r.text
    return exam, headers, r.json()


def answer(question: UUID, selected: list[str], seq: int, ts: datetime) -> dict[str, Any]:
    return {
        "question_id": str(question),
        "selected": selected,
        "client_seq": seq,
        "client_ts": ts.isoformat(),
    }


async def save(
    client: httpx.AsyncClient, headers: dict[str, str], session_id: str, *answers: dict[str, Any]
) -> httpx.Response:
    return await client.put(
        f"{API}/sessions/{session_id}/responses",
        headers=headers,
        json={"answers": list(answers)},
    )


async def saved(
    client: httpx.AsyncClient, headers: dict[str, str], session_id: str
) -> dict[str, Any]:
    r = await client.get(f"{API}/sessions/{session_id}/state", headers=headers)
    assert r.status_code == 200, r.text
    return {a["question_id"]: (a["selected"], a["client_seq"]) for a in r.json()["answers"]}


DEVICE = UUID("11111111-1111-4111-8111-111111111111")
