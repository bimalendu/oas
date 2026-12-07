from typing import Any
from uuid import uuid4

import httpx
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from oas_common.internal import internal_headers
from tests.helpers import API, TenantFactory, TenantInfo, bearer, fetch_rows, login, login_admin

RESULTS = "/api/results/v1"


def result_body(user_id: str, exam_id: str, **overrides: Any) -> dict[str, Any]:
    section = str(uuid4())
    body: dict[str, Any] = {
        "exam_id": exam_id,
        "user_id": user_id,
        "paper_set_id": str(uuid4()),
        "score": "7.00",
        "max_score": "8.00",
        "section_scores": [
            {
                "section_id": section,
                "title": "Section A",
                "score": "7.00",
                "max_score": "8.00",
                "correct": 2,
                "wrong": 1,
                "unanswered": 0,
            }
        ],
        "status": "final",
        "items": [
            {"question_id": str(uuid4()), "selected": ["B"], "outcome": "correct", "marks": "4"},
            {"question_id": str(uuid4()), "selected": ["A"], "outcome": "wrong", "marks": "-1"},
        ],
    }
    body.update(overrides)
    return body


async def candidate(client: httpx.AsyncClient, tenant: TenantInfo, roll: str) -> tuple[str, str]:
    admin = await login_admin(client, tenant)
    r = await client.post(
        f"{API}/users/import",
        headers=bearer(admin),
        json={"candidates": [{"roll_number": roll, "full_name": "Cand"}]},
    )
    created = r.json()["created"][0]
    token = await login(client, tenant.slug, roll, created["password"])
    return created["id"], token


async def record(
    client: httpx.AsyncClient, token: SecretStr, tenant: TenantInfo, session: str, body: Any
) -> httpx.Response:
    return await client.put(
        f"/internal/v1/results/sessions/{session}",
        headers=internal_headers(token, tenant.id),
        json=body,
    )


async def test_candidate_sees_own_scores_but_not_per_question_outcomes(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, internal_token: SecretStr
) -> None:
    t = await tenant_factory()
    user_id, token = await candidate(client, t, "R-1")
    exam_id = str(uuid4())
    r = await record(client, internal_token, t, str(uuid4()), result_body(user_id, exam_id))
    assert r.status_code == 204, r.text

    r = await client.get(f"{RESULTS}/me/results/{exam_id}", headers=bearer(token))
    assert r.status_code == 200
    mine = r.json()
    assert mine["score"] == "7.00" and mine["max_score"] == "8.00"
    assert mine["section_scores"][0]["correct"] == 2
    assert "items" not in mine and "outcome" not in r.text
    r = await client.get(f"{RESULTS}/me/results", headers=bearer(token))
    assert [x["exam_id"] for x in r.json()] == [exam_id]


async def test_hidden_results_and_other_candidates(
    client: httpx.AsyncClient, make_client, tenant_factory: TenantFactory, internal_token: SecretStr
) -> None:
    t = await tenant_factory()
    u1, token1 = await candidate(make_client(), t, "R-1")
    u2, token2 = await candidate(make_client(), t, "R-2")
    exam_id = str(uuid4())
    await record(client, internal_token, t, str(uuid4()), result_body(u1, exam_id))
    await record(
        client,
        internal_token,
        t,
        str(uuid4()),
        result_body(u2, exam_id, visible_to_candidate=False),
    )
    # Candidate 2's result is hidden from them; candidate 1 can't see candidate 2's.
    assert (
        await client.get(f"{RESULTS}/me/results/{exam_id}", headers=bearer(token2))
    ).status_code == 404
    r = await client.get(f"{RESULTS}/me/results", headers=bearer(token1))
    assert len(r.json()) == 1
    # Candidates can't list everyone's results; admins can.
    assert (await client.get(f"{RESULTS}/results", headers=bearer(token1))).status_code == 403
    admin = await login_admin(client, t)
    r = await client.get(f"{RESULTS}/results", headers=bearer(admin), params={"exam_id": exam_id})
    assert {row["user_id"] for row in r.json()["items"]} == {u1, u2}


async def test_rescoring_is_idempotent_and_audited(
    client: httpx.AsyncClient,
    tenant_factory: TenantFactory,
    internal_token: SecretStr,
    superuser_engine: AsyncEngine,
) -> None:
    t = await tenant_factory()
    user_id, token = await candidate(client, t, "R-9")
    exam_id, session = str(uuid4()), str(uuid4())
    await record(client, internal_token, t, session, result_body(user_id, exam_id))
    r = await record(
        client,
        internal_token,
        t,
        session,
        result_body(user_id, exam_id, score="3.00", status="review"),
    )
    assert r.status_code == 204
    mine = (await client.get(f"{RESULTS}/me/results/{exam_id}", headers=bearer(token))).json()
    assert mine["score"] == "3.00" and mine["status"] == "review"
    rows = await fetch_rows(
        superuser_engine,
        "SELECT count(*) AS n FROM results.results WHERE tenant_id = :t",
        t=t.id,
    )
    assert rows[0]["n"] == 1
    items = await fetch_rows(
        superuser_engine,
        "SELECT count(*) AS n FROM results.result_items WHERE tenant_id = :t",
        t=t.id,
    )
    assert items[0]["n"] == 2
    actions = await fetch_rows(
        superuser_engine,
        "SELECT action FROM results.audit_log WHERE tenant_id = :t ORDER BY occurred_at",
        t=t.id,
    )
    assert [a["action"] for a in actions] == ["result.recorded", "result.rescored"]


async def test_recording_needs_the_internal_token(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    r = await record(
        client, SecretStr("wrong"), t, str(uuid4()), result_body(str(uuid4()), str(uuid4()))
    )
    assert r.status_code == 403
