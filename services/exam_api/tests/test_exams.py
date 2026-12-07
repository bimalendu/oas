from datetime import timedelta
from uuid import uuid4

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from oas_common.testing import fetch_rows
from tests.conftest import API, FakeClock, World
from tests.helpers import create_exam, enrolled_candidate, start


async def test_admin_creates_exam_from_published_paper(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam = await create_exam(client, world, clock, integrity_log=False)
    assert exam["title"] == "Maths"
    assert exam["duration_seconds"] == 3600
    assert exam["offline_grace_seconds"] == 300
    assert exam["total_marks"] == "8.00"
    assert [s["label"] for s in exam["sets"]] == ["A", "B"]
    assert exam["rules"] == {
        "offline_time_counts": True,
        "integrity_log": False,
        "device_switch_requires_approval": True,
        "show_results": True,
    }
    r = await client.get(f"{API}/exams/{exam['id']}", headers=world.admin)
    assert r.json()["counts"]["enrolled"] == 0
    r = await client.get(f"{API}/exams", headers=world.admin)
    assert [e["id"] for e in r.json()] == [exam["id"]]


async def test_exam_validation(client: httpx.AsyncClient, world: World, clock: FakeClock) -> None:
    base = {
        "title": "X",
        "paper_id": str(world.paper_id),
        "window_start": clock.now.isoformat(),
        "window_end": (clock.now + timedelta(hours=1)).isoformat(),
        "duration_minutes": 30,
    }
    for change in (
        {"window_end": clock.now.isoformat()},
        {"window_start": "2027-03-01T09:00:00"},  # naive time
        {"duration_minutes": 0},
    ):
        r = await client.post(f"{API}/exams", headers=world.admin, json={**base, **change})
        assert r.status_code == 422, change
    r = await client.post(
        f"{API}/exams", headers=world.admin, json={**base, "paper_id": str(uuid4())}
    )
    assert r.status_code == 400


async def test_only_admins_manage_exams(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam = await create_exam(client, world, clock)
    for role in ("candidate", "author", "reviewer"):
        headers = world.token(uuid4(), role)
        assert (await client.get(f"{API}/exams", headers=headers)).status_code == 403
        r = await client.post(
            f"{API}/exams/{exam['id']}/enrolments",
            headers=headers,
            json={"user_ids": [str(uuid4())]},
        )
        assert r.status_code == 403
    assert (await client.get(f"{API}/exams")).status_code == 401


async def test_enrolment_spreads_sets_and_is_idempotent(
    client: httpx.AsyncClient, world: World, clock: FakeClock, superuser_engine: AsyncEngine
) -> None:
    exam = await create_exam(client, world, clock)
    users = [str(uuid4()) for _ in range(5)]
    r = await client.post(
        f"{API}/exams/{exam['id']}/enrolments", headers=world.admin, json={"user_ids": users}
    )
    assert r.json() == {"enrolled": 5, "already_enrolled": 0}
    r = await client.post(
        f"{API}/exams/{exam['id']}/enrolments",
        headers=world.admin,
        json={"user_ids": [*users[:2], str(uuid4())]},
    )
    assert r.json() == {"enrolled": 1, "already_enrolled": 2}
    rows = (await client.get(f"{API}/exams/{exam['id']}/enrolments", headers=world.admin)).json()
    labels = sorted(row["paper_set_label"] for row in rows)
    assert labels == ["A", "A", "A", "B", "B", "B"]  # spread evenly across the sets
    assert all(row["session_status"] is None for row in rows)
    audit = await fetch_rows(
        superuser_engine,
        "SELECT details FROM exam.audit_log WHERE tenant_id = :t AND action = 'exam.enrolled'",
        t=world.tenant_id,
    )
    assert [a["details"] for a in audit] == [{"count": 5}, {"count": 1}]


async def test_enrolments_show_session_progress(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam = await create_exam(client, world, clock)
    user_id, headers = await enrolled_candidate(client, world, exam["id"])
    session = (await start(client, headers, exam["id"])).json()
    rows = (await client.get(f"{API}/exams/{exam['id']}/enrolments", headers=world.admin)).json()
    assert rows[0]["user_id"] == str(user_id)
    assert rows[0]["session_id"] == session["session_id"]
    assert rows[0]["session_status"] == "active"
    detail = (await client.get(f"{API}/exams/{exam['id']}", headers=world.admin)).json()
    assert detail["counts"] == {
        "enrolled": 1,
        "started": 1,
        "submitted": 0,
        "needs_review": 0,
        "pending_device_approvals": 0,
    }


async def test_exams_are_tenant_scoped(
    client: httpx.AsyncClient, make_world, clock: FakeClock
) -> None:
    a, b = make_world(), make_world()
    exam = await create_exam(client, a, clock)
    assert (await client.get(f"{API}/exams/{exam['id']}", headers=b.admin)).status_code == 404
    assert (await client.get(f"{API}/exams", headers=b.admin)).json() == []
    r = await client.post(
        f"{API}/exams/{exam['id']}/enrolments",
        headers=b.admin,
        json={"user_ids": [str(uuid4())]},
    )
    assert r.status_code == 404
    # B can't create an exam on A's paper either (content is tenant-scoped too).
    r = await client.post(
        f"{API}/exams",
        headers=b.admin,
        json={
            "title": "X",
            "paper_id": str(a.paper_id),
            "window_start": clock.now.isoformat(),
            "window_end": (clock.now + timedelta(hours=1)).isoformat(),
            "duration_minutes": 30,
        },
    )
    assert r.status_code == 400
