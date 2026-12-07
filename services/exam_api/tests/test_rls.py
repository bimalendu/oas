"""Tenant A can never read or write tenant B's exam data. Tables are discovered from the
catalog, so a new exam table without RLS (or without seed data here) fails the suite."""

from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from oas_common.testing import fetch_rows
from tests.conftest import API, FakeClock, World
from tests.helpers import answer, save, started

SCHEMA = "exam"
INSUFFICIENT_PRIVILEGE = "42501"


@pytest.fixture
async def seeded(
    client: httpx.AsyncClient, make_world, clock: FakeClock, internal_token: SecretStr
) -> tuple[World, World]:
    worlds = (make_world(), make_world())
    for w in worlds:
        _, headers, s = await started(client, w, clock)
        await save(client, headers, s["session_id"], answer(w.q_single, ["A"], 1, clock.now))
        r = await client.post(
            f"{API}/sessions/{s['session_id']}/events",
            headers=headers,
            json={
                "events": [
                    {
                        "id": str(UUID(int=1)),
                        "type": "window_blur",
                        "client_ts": clock.now.isoformat(),
                    }
                ]
            },
        )
        assert r.status_code == 200
        r = await client.post(
            f"{API}/sessions/{s['session_id']}/submit",
            headers=headers,
            json={"client_ts": clock.now.isoformat()},
        )
        assert r.status_code == 200
    clock.advance(minutes=1)
    return worlds


@pytest.fixture
async def app_conn(app_engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    async with app_engine.connect() as conn:
        yield conn
        await conn.rollback()


async def as_tenant(conn: AsyncConnection, tenant_id: UUID | None) -> None:
    await conn.rollback()
    await conn.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id or "")}
    )


async def tables(engine: AsyncEngine) -> list[str]:
    rows = await fetch_rows(
        engine,
        "SELECT tablename FROM pg_tables WHERE schemaname = :s AND tablename <> 'alembic_version'",
        s=SCHEMA,
    )
    return sorted(f"{SCHEMA}.{r['tablename']}" for r in rows)


async def test_every_table_has_forced_rls(superuser_engine: AsyncEngine) -> None:
    rows = await fetch_rows(
        superuser_engine,
        """
        SELECT c.relname AS table, c.relrowsecurity AS rls, c.relforcerowsecurity AS force,
               EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid
                       AND p.polname = 'tenant_isolation') AS policy,
               EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid
                       AND a.attname = 'tenant_id' AND NOT a.attisdropped) AS has_tenant_id
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = :s AND c.relkind = 'r' AND c.relname <> 'alembic_version'
        """,
        s=SCHEMA,
    )
    assert len(rows) == 8
    for row in rows:
        assert row["rls"] and row["force"] and row["policy"] and row["has_tenant_id"], row


async def test_cross_tenant_policies_are_owner_only(superuser_engine: AsyncEngine) -> None:
    rows = await fetch_rows(
        superuser_engine,
        """
        SELECT c.relname AS table, p.polname AS name, p.polcmd AS cmd,
               array(SELECT rolname FROM pg_roles WHERE oid = ANY(p.polroles)) AS roles
        FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = :s AND p.polname <> 'tenant_isolation'
        ORDER BY 1
        """,
        s=SCHEMA,
    )
    assert [(r["table"], r["name"], r["roles"]) for r in rows] == [
        ("outbox", "outbox_relay", ["oas_owner"]),
        ("sessions", "sweep_expired", ["oas_owner"]),
    ]
    assert rows[1]["cmd"] in (b"r", "r")  # the sweeper's policy only reads (SELECT)


async def test_reads_and_writes_stay_inside_the_tenant(
    seeded: tuple[World, World], app_conn: AsyncConnection, superuser_engine: AsyncEngine
) -> None:
    a, b = seeded
    for table in await tables(superuser_engine):
        for me, other in ((a, b), (b, a)):
            await as_tenant(app_conn, me.tenant_id)
            seen = {
                r[0]
                for r in await app_conn.execute(text(f"SELECT DISTINCT tenant_id FROM {table}"))
            }
            assert seen == {me.tenant_id}, f"{table}: saw {seen}"
        await as_tenant(app_conn, None)
        count = (await app_conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
        assert count == 0, f"{table}: visible without a tenant"

        await as_tenant(app_conn, a.tenant_id)
        has_update = (
            await app_conn.execute(text("SELECT has_table_privilege(:t, 'UPDATE')"), {"t": table})
        ).scalar_one()
        if has_update:
            result = await app_conn.execute(
                text(f"UPDATE {table} SET tenant_id = tenant_id WHERE tenant_id = :b"),
                {"b": b.tenant_id},
            )
            assert result.rowcount == 0, table
            with pytest.raises(DBAPIError) as exc_info:
                await app_conn.execute(
                    text(f"UPDATE {table} SET tenant_id = :b WHERE tenant_id = :a"),
                    {"a": a.tenant_id, "b": b.tenant_id},
                )
            assert getattr(exc_info.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE, table


async def test_api_isolation(seeded: tuple[World, World], client: httpx.AsyncClient) -> None:
    a, b = seeded
    exams_b = (await client.get(f"{API}/exams", headers=b.admin)).json()
    assert len(exams_b) == 1
    exam_b = exams_b[0]["id"]
    assert (await client.get(f"{API}/exams/{exam_b}", headers=a.admin)).status_code == 404
    r = await client.get(f"{API}/exams/{exam_b}/enrolments", headers=a.admin)
    assert r.status_code == 404
    session_b = (await client.get(f"{API}/exams/{exam_b}/enrolments", headers=b.admin)).json()[0][
        "session_id"
    ]
    r = await client.post(f"{API}/sessions/{session_b}/approve-device", headers=a.admin)
    assert r.status_code == 404


async def test_app_role_owns_nothing(superuser_engine: AsyncEngine) -> None:
    owned = await fetch_rows(
        superuser_engine,
        "SELECT tablename FROM pg_tables WHERE schemaname = :s AND tableowner = 'oas_app'",
        s=SCHEMA,
    )
    assert owned == []
