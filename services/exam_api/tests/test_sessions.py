import base64
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import httpx
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from oas_common.internal import internal_headers
from oas_common.testing import fetch_rows
from tests.conftest import API, FakeClock, World
from tests.helpers import (
    DEVICE,
    answer,
    create_exam,
    enrolled_candidate,
    save,
    saved,
    start,
    started,
)

INTERNAL = "/internal/v1/exam"


def iso(dt: str) -> datetime:
    return datetime.fromisoformat(dt)


# --- start ---------------------------------------------------------------------------------


async def test_start_returns_the_key_and_the_server_deadline(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam = await create_exam(client, world, clock)
    _, headers = await enrolled_candidate(client, world, exam["id"])
    clock.advance(minutes=10)
    r = await start(client, headers, exam["id"])
    assert r.status_code == 200, r.text
    s = r.json()
    assert base64.b64decode(s["key"]) == world.set_keys[UUID(s["paper_set_id"])]
    assert iso(s["server_deadline"]) == clock.now + timedelta(minutes=60)
    assert iso(s["close_at"]) == clock.now + timedelta(minutes=65)
    assert iso(s["server_time"]) == clock.now
    assert s["bundle_url"].startswith("/bundles/")

    # Resuming on the same device returns the same session and deadline.
    clock.advance(minutes=5)
    again = (await start(client, headers, exam["id"])).json()
    assert again["session_id"] == s["session_id"]
    assert again["server_deadline"] == s["server_deadline"]


async def test_deadline_never_passes_the_window_end(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam = await create_exam(client, world, clock, window=timedelta(minutes=90))
    _, headers = await enrolled_candidate(client, world, exam["id"])
    clock.advance(minutes=60)  # a late starter
    s = (await start(client, headers, exam["id"])).json()
    assert iso(s["server_deadline"]) == iso(exam["window_end"])


async def test_start_outside_the_window_or_without_enrolment(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam = await create_exam(client, world, clock, opens_in=timedelta(minutes=30))
    _, headers = await enrolled_candidate(client, world, exam["id"])
    r = await start(client, headers, exam["id"])
    assert (r.status_code, r.json()["code"]) == (409, "exam_not_open")
    clock.advance(hours=3)
    r = await start(client, headers, exam["id"])
    assert (r.status_code, r.json()["code"]) == (409, "exam_closed")

    stranger = world.token(uuid4(), "candidate")
    assert (await start(client, stranger, exam["id"])).status_code == 404
    admin_start = await start(client, world.admin, exam["id"])
    assert admin_start.status_code == 403  # only candidates sit exams


async def test_my_exams_lists_bundle_before_start_but_no_key(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam = await create_exam(client, world, clock)
    _, headers = await enrolled_candidate(client, world, exam["id"])
    mine = (await client.get(f"{API}/me/exams", headers=headers)).json()
    assert len(mine) == 1
    assert mine[0]["exam_id"] == exam["id"]
    assert mine[0]["bundle_url"].startswith("/bundles/")
    assert mine[0]["session"] is None
    assert "key" not in mine[0]
    await start(client, headers, exam["id"])
    mine = (await client.get(f"{API}/me/exams", headers=headers)).json()
    assert mine[0]["session"]["status"] == "active"


# --- autosave ------------------------------------------------------------------------------


async def test_autosave_is_idempotent_and_ordered_by_seq(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    _, headers, s = await started(client, world, clock)
    sid, q1, q2 = s["session_id"], world.q_single, world.q_multi
    t = clock.now

    r = await save(client, headers, sid, answer(q1, ["A"], 1, t), answer(q2, ["A", "C"], 2, t))
    assert r.status_code == 200, r.text
    assert set(r.json()["accepted"]) == {str(q1), str(q2)}
    # A newer answer replaces the older one...
    await save(client, headers, sid, answer(q1, ["B"], 3, t))
    # ...an older one arriving late (out of order) does not...
    await save(client, headers, sid, answer(q1, ["C"], 2, t))
    # ...and a duplicate batch changes nothing.
    await save(client, headers, sid, answer(q1, ["B"], 3, t))
    # Within one batch the highest seq wins.
    await save(client, headers, sid, answer(q2, ["D"], 5, t), answer(q2, ["B"], 4, t))
    assert await saved(client, headers, sid) == {str(q1): (["B"], 3), str(q2): (["D"], 5)}

    # Clearing an answer is an empty selection with a higher seq.
    await save(client, headers, sid, answer(q1, [], 6, t))
    assert (await saved(client, headers, sid))[str(q1)] == ([], 6)


async def test_autosave_validates_answers(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    _, headers, s = await started(client, world, clock)
    sid, t = s["session_id"], clock.now
    for bad in (
        answer(uuid4(), ["A"], 1, t),  # not in the paper
        answer(world.q_single, ["A", "B"], 1, t),  # two picks on single choice
    ):
        assert (await save(client, headers, sid, bad)).status_code == 400
    for bad_shape in (
        answer(world.q_single, ["Z"], 1, t),
        answer(world.q_single, ["A"], 0, t),
        {**answer(world.q_single, ["A"], 1, t), "client_ts": "2027-03-01T09:00:00"},
    ):
        assert (await save(client, headers, sid, bad_shape)).status_code == 422
    assert await saved(client, headers, sid) == {}


async def test_candidates_only_reach_their_own_session(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam, headers, s = await started(client, world, clock)
    _, other = await enrolled_candidate(client, world, exam["id"])
    sid = s["session_id"]
    t = clock.now
    assert (await save(client, other, sid, answer(world.q_single, ["A"], 1, t))).status_code == 404
    assert (await client.get(f"{API}/sessions/{sid}/state", headers=other)).status_code == 404
    r = await client.post(
        f"{API}/sessions/{sid}/submit", headers=other, json={"client_ts": t.isoformat()}
    )
    assert r.status_code == 404


async def test_answers_given_after_the_deadline_do_not_count(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    _, headers, s = await started(client, world, clock)
    sid = s["session_id"]
    deadline = iso(s["server_deadline"])
    clock.advance(minutes=61)  # inside the grace period
    r = await save(
        client,
        headers,
        sid,
        answer(world.q_single, ["A"], 1, deadline - timedelta(seconds=30)),  # given in time
        answer(world.q_multi, ["B"], 2, deadline + timedelta(minutes=1)),  # given too late
    )
    assert r.json()["accepted"] == [str(world.q_single)]
    assert r.json()["rejected"] == [str(world.q_multi)]
    assert await saved(client, headers, sid) == {str(world.q_single): (["A"], 1)}


async def test_offline_answers_syncing_after_close_are_kept_and_flagged(
    client: httpx.AsyncClient,
    world: World,
    clock: FakeClock,
    internal_token: SecretStr,
    superuser_engine: AsyncEngine,
) -> None:
    exam, headers, s = await started(client, world, clock)
    sid = s["session_id"]
    answered_at = clock.now + timedelta(minutes=50)
    clock.advance(minutes=70)  # past deadline + grace: the sweeper submits the session
    r = await client.post(
        f"{INTERNAL}/sessions/close-expired", headers=internal_headers(internal_token)
    )
    assert r.json()["closed"] >= 1
    # The candidate's device comes back online and syncs what it saved at minute 50.
    r = await save(client, headers, sid, answer(world.q_single, ["C"], 1, answered_at))
    assert r.status_code == 200
    assert r.json()["status"] == "submitted"
    assert await saved(client, headers, sid) == {str(world.q_single): (["C"], 1)}

    rows = (await client.get(f"{API}/exams/{exam['id']}/enrolments", headers=world.admin)).json()
    assert rows[0]["needs_review"] is True
    assert rows[0]["review_reasons"] == ["late_sync"]
    events = await fetch_rows(
        superuser_engine,
        "SELECT event_type, payload FROM exam.outbox WHERE payload->>'session_id' = :s",
        s=sid,
    )
    # Submitted by the sweeper, then submitted again so the late answer is scored.
    assert [e["event_type"] for e in events] == ["session.submitted", "session.submitted"]


# --- heartbeat and state -------------------------------------------------------------------


async def test_heartbeat_returns_server_time(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    _, headers, s = await started(client, world, clock)
    clock.advance(seconds=61)
    r = await client.post(f"{API}/sessions/{s['session_id']}/heartbeat", headers=headers)
    assert r.status_code == 200
    assert iso(r.json()["server_time"]) == clock.now
    assert r.json()["server_deadline"] == s["server_deadline"]


# --- submit --------------------------------------------------------------------------------


async def test_submit_is_idempotent_and_emits_one_event(
    client: httpx.AsyncClient, world: World, clock: FakeClock, superuser_engine: AsyncEngine
) -> None:
    exam, headers, s = await started(client, world, clock)
    sid = s["session_id"]
    for _ in range(2):
        r = await client.post(
            f"{API}/sessions/{sid}/submit",
            headers=headers,
            json={"client_ts": clock.now.isoformat()},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "submitted"
    events = await fetch_rows(
        superuser_engine,
        "SELECT event_type, payload FROM exam.outbox WHERE payload->>'session_id' = :s",
        s=sid,
    )
    assert len(events) == 1
    assert set(events[0]["payload"]) == {"session_id", "exam_id", "user_id", "paper_set_id"}
    # A submitted exam can't be started again, and new answers aren't taken.
    r = await start(client, headers, exam["id"])
    assert (r.status_code, r.json()["code"]) == (409, "already_submitted")
    r = await save(client, headers, sid, answer(world.q_single, ["A"], 1, clock.now))
    assert r.json()["accepted"] == [str(world.q_single)]  # given before the deadline: kept


async def test_offline_submit_reaching_server_late(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam, headers, s = await started(client, world, clock)
    sid = s["session_id"]
    pressed = clock.now + timedelta(minutes=59)
    clock.advance(minutes=90)
    r = await client.post(
        f"{API}/sessions/{sid}/submit", headers=headers, json={"client_ts": pressed.isoformat()}
    )
    assert r.json()["status"] == "submitted"
    rows = (await client.get(f"{API}/exams/{exam['id']}/enrolments", headers=world.admin)).json()
    assert rows[0]["submit_reason"] == "late"
    assert rows[0]["review_reasons"] == ["late_sync"]


# --- devices -------------------------------------------------------------------------------


async def test_switching_device_needs_admin_approval(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam, headers, s = await started(client, world, clock)
    tablet = uuid4()
    r = await start(client, headers, exam["id"], device=tablet)
    assert (r.status_code, r.json()["code"]) == (409, "device_approval_required")
    assert "key" not in r.text

    rows = (await client.get(f"{API}/exams/{exam['id']}/enrolments", headers=world.admin)).json()
    assert rows[0]["awaiting_device_approval"] is True
    r = await client.post(f"{API}/sessions/{s['session_id']}/approve-device", headers=world.admin)
    assert r.status_code == 204

    r = await start(client, headers, exam["id"], device=tablet)
    assert r.status_code == 200
    assert r.json()["session_id"] == s["session_id"]
    assert r.json()["server_deadline"] == s["server_deadline"]  # the clock kept running
    # The old device is now the stranger.
    r = await start(client, headers, exam["id"], device=DEVICE)
    assert r.json()["code"] == "device_approval_required"


async def test_device_switch_without_approval_rule(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    exam, headers, s = await started(client, world, clock, device_switch_requires_approval=False)
    r = await start(client, headers, exam["id"], device=uuid4())
    assert r.status_code == 200
    assert r.json()["session_id"] == s["session_id"]


# --- events --------------------------------------------------------------------------------


def event(type_: str, ts: datetime, duration_ms: int | None = None) -> dict[str, object]:
    e: dict[str, object] = {"id": str(uuid4()), "type": type_, "client_ts": ts.isoformat()}
    if duration_ms is not None:
        e["duration_ms"] = duration_ms
    return e


async def test_integrity_events_are_logged_once(
    client: httpx.AsyncClient, world: World, clock: FakeClock, superuser_engine: AsyncEngine
) -> None:
    _, headers, s = await started(client, world, clock)
    sid = s["session_id"]
    batch = [event("visibility_hidden", clock.now), event("fullscreen_exit", clock.now)]
    for _ in range(2):  # a retry of the same batch
        r = await client.post(
            f"{API}/sessions/{sid}/events", headers=headers, json={"events": batch}
        )
        assert r.status_code == 200
    rows = await fetch_rows(
        superuser_engine, "SELECT type FROM exam.session_events WHERE session_id = :s", s=sid
    )
    assert sorted(r["type"] for r in rows) == ["fullscreen_exit", "visibility_hidden"]


async def test_integrity_log_can_be_off(
    client: httpx.AsyncClient, world: World, clock: FakeClock, superuser_engine: AsyncEngine
) -> None:
    _, headers, s = await started(client, world, clock, integrity_log=False)
    sid = s["session_id"]
    r = await client.post(
        f"{API}/sessions/{sid}/events",
        headers=headers,
        json={"events": [event("window_blur", clock.now), event("offline", clock.now, 5000)]},
    )
    assert r.json()["recorded"] == 1
    rows = await fetch_rows(
        superuser_engine, "SELECT type FROM exam.session_events WHERE session_id = :s", s=sid
    )
    assert [r["type"] for r in rows] == ["offline"]


async def test_offline_time_extends_deadline_when_it_does_not_count(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    _, headers, s = await started(client, world, clock, offline_time_counts=False)
    sid = s["session_id"]
    r = await client.post(
        f"{API}/sessions/{sid}/events",
        headers=headers,
        json={"events": [event("offline", clock.now, 120_000)]},
    )
    assert iso(r.json()["server_deadline"]) == iso(s["server_deadline"]) + timedelta(minutes=2)


async def test_offline_time_counts_by_default(
    client: httpx.AsyncClient, world: World, clock: FakeClock
) -> None:
    _, headers, s = await started(client, world, clock)
    r = await client.post(
        f"{API}/sessions/{s['session_id']}/events",
        headers=headers,
        json={"events": [event("offline", clock.now, 120_000)]},
    )
    assert r.json()["server_deadline"] == s["server_deadline"]


# --- internal ------------------------------------------------------------------------------


async def test_scoring_data_for_workers(
    client: httpx.AsyncClient, world: World, clock: FakeClock, internal_token: SecretStr
) -> None:
    _, headers, s = await started(client, world, clock)
    sid = s["session_id"]
    await save(client, headers, sid, answer(world.q_multi, ["A", "C"], 1, clock.now))
    path = f"{INTERNAL}/sessions/{sid}/scoring"
    assert (
        await client.get(path, headers=internal_headers("nope", world.tenant_id))
    ).status_code == 403
    r = await client.get(path, headers=internal_headers(internal_token, world.tenant_id))
    assert r.status_code == 200
    data = r.json()
    assert data["paper_set_id"] == s["paper_set_id"]
    assert data["answers"] == [{"question_id": str(world.q_multi), "selected": ["A", "C"]}]
    assert data["show_results"] is True
    other_tenant = internal_headers(internal_token, uuid4())
    assert (await client.get(path, headers=other_tenant)).status_code == 404


async def test_sweeper_closes_only_expired_sessions_across_tenants(
    client: httpx.AsyncClient, make_world, clock: FakeClock, internal_token: SecretStr
) -> None:
    a, b = make_world(), make_world()
    _, ha, sa = await started(client, a, clock, duration_minutes=30)
    _, hb, sb = await started(client, b, clock, duration_minutes=90, window=timedelta(hours=3))
    clock.advance(minutes=40)  # A: 30 min + 5 grace passed; B still running
    r = await client.post(
        f"{INTERNAL}/sessions/close-expired", headers=internal_headers(internal_token)
    )
    assert r.status_code == 200
    state_a = (await client.get(f"{API}/sessions/{sa['session_id']}/state", headers=ha)).json()
    state_b = (await client.get(f"{API}/sessions/{sb['session_id']}/state", headers=hb)).json()
    assert state_a["status"] == "submitted"
    assert state_b["status"] == "active"
    rows = (await client.get(f"{API}/exams", headers=a.admin)).json()
    assert rows[0]["counts"]["submitted"] == 1
    assert (await client.post(f"{INTERNAL}/sessions/close-expired")).status_code == 403
