"""Tenant A can never read (or write) tenant B's data, in any core-api schema.

The tests discover tables from the catalog, so a new table in any module is covered
automatically, and the test fails if the new table is left without RLS or seed data.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from oas_common.internal import internal_headers
from pydantic import SecretStr
from tests.content_helpers import CONTENT, PNG_1PX, published_paper
from tests.helpers import (
    API,
    TenantFactory,
    TenantInfo,
    bearer,
    csrf_headers,
    fetch_rows,
    login,
    login_admin,
)

SCHEMAS = ("identity", "content", "results")
# Tables that are not tenant-owned. Anything else must be isolated.
NOT_TENANT_OWNED = {"alembic_version", "identity.roles"}
INSUFFICIENT_PRIVILEGE = "42501"


def _exempt(qualified: str) -> bool:
    return qualified in NOT_TENANT_OWNED or qualified.endswith(".alembic_version")


async def tenant_tables(engine: AsyncEngine) -> dict[str, str]:
    """schema.table -> tenant key column, for every table except the exempt ones."""
    rows = await fetch_rows(
        engine,
        """
        SELECT n.nspname || '.' || c.relname AS table
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = ANY(:schemas) AND c.relkind IN ('r', 'p')
        ORDER BY 1
        """,
        schemas=list(SCHEMAS),
    )
    return {
        r["table"]: ("id" if r["table"] == "identity.tenants" else "tenant_id")
        for r in rows
        if not _exempt(r["table"])
    }


@dataclass(frozen=True)
class Seeded:
    a: TenantInfo
    b: TenantInfo


@pytest.fixture
async def seeded(
    client: httpx.AsyncClient,
    make_client,
    tenant_factory: TenantFactory,
    internal_token: SecretStr,
) -> Seeded:
    """Two tenants with rows in every table of every schema."""
    a, b = await tenant_factory(), await tenant_factory()
    for tenant in (a, b):
        c: httpx.AsyncClient = make_client()
        token = await login_admin(c, tenant)
        r = await c.post(
            f"{API}/users",
            headers=bearer(token),
            json={
                "email": f"cand@{tenant.slug}.test",
                "full_name": "Candidate",
                "password": "a-long-password-1",
                "roles": ["candidate"],
            },
        )
        assert r.status_code == 201, r.text
        r = await c.post(
            f"{API}/me/consents",
            headers=bearer(token),
            json={"purpose": "results_storage", "version": "2026-01"},
        )
        assert r.status_code == 200, r.text
        r = await c.post(f"{API}/auth/refresh", headers=csrf_headers(c))
        assert r.status_code == 200, r.text
        token = r.json()["access_token"]

        # content: subject, media, approved questions, a published paper with its sets
        r = await c.post(f"{CONTENT}/subjects", headers=bearer(token), json={"name": "Maths"})
        assert r.status_code == 201, r.text
        r = await c.post(f"{CONTENT}/media", headers=bearer(token), content=PNG_1PX)
        assert r.status_code == 201, r.text
        paper = await published_paper(c, token)

        # results: a scored session, written the way the scoring worker writes it
        question_id = paper["sections"][0]["questions"][0]["id"]
        r = await c.put(
            f"/internal/v1/results/sessions/{uuid4()}",
            headers=internal_headers(internal_token, tenant.id),
            json={
                "exam_id": str(uuid4()),
                "user_id": str(tenant.admin_id),
                "paper_set_id": paper["sets"][0]["id"],
                "score": "4",
                "max_score": "8",
                "section_scores": [],
                "status": "final",
                "items": [
                    {
                        "question_id": question_id,
                        "selected": ["B"],
                        "outcome": "correct",
                        "marks": "4",
                    }
                ],
            },
        )
        assert r.status_code == 204, r.text
    return Seeded(a, b)


@pytest.fixture
async def app_conn(app_engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """A raw connection as the application role (oas_app), the same role requests use."""
    async with app_engine.connect() as conn:
        yield conn
        await conn.rollback()


async def as_tenant(conn: AsyncConnection, tenant_id: UUID | None) -> None:
    await conn.rollback()
    await conn.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"),
        {"t": str(tenant_id) if tenant_id else ""},
    )


async def has_privilege(conn: AsyncConnection, table: str, privilege: str) -> bool:
    result = await conn.execute(
        text("SELECT has_table_privilege(:t, :p)"), {"t": table, "p": privilege}
    )
    return bool(result.scalar_one())


def sqlstate(exc: DBAPIError) -> str | None:
    orig = exc.orig
    return getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)


# --- catalog guarantees ------------------------------------------------------------------


async def test_every_tenant_owned_table_has_rls_policy(superuser_engine: AsyncEngine) -> None:
    rows = await fetch_rows(
        superuser_engine,
        """
        SELECT n.nspname || '.' || c.relname AS table, c.relrowsecurity AS rls,
               c.relforcerowsecurity AS force,
               (SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid
                AND p.polname = 'tenant_isolation') AS policies,
               EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid
                       AND a.attname = 'tenant_id' AND NOT a.attisdropped) AS has_tenant_id
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = ANY(:schemas) AND c.relkind IN ('r', 'p')
        """,
        schemas=list(SCHEMAS),
    )
    checked = 0
    for row in rows:
        if _exempt(row["table"]):
            continue
        checked += 1
        assert row["rls"], f"{row['table']}: RLS not enabled"
        assert row["policies"] == 1, f"{row['table']}: no tenant_isolation policy"
        if row["table"] != "identity.tenants":
            assert row["has_tenant_id"], f"{row['table']}: no tenant_id column"
            assert row["force"], f"{row['table']}: RLS not forced"
    assert checked >= 7 + 12 + 4


async def test_only_the_owner_has_cross_tenant_policies(superuser_engine: AsyncEngine) -> None:
    """Besides tenant_isolation, the only policies are the outbox relay's, for the owner."""
    rows = await fetch_rows(
        superuser_engine,
        """
        SELECT n.nspname || '.' || c.relname AS table, p.polname AS name,
               array(SELECT rolname FROM pg_roles WHERE oid = ANY(p.polroles)) AS roles
        FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = ANY(:schemas) AND p.polname <> 'tenant_isolation'
        """,
        schemas=list(SCHEMAS),
    )
    assert sorted(r["table"] for r in rows) == sorted(f"{s}.outbox" for s in SCHEMAS)
    assert all(r["name"] == "outbox_relay" and r["roles"] == ["oas_owner"] for r in rows)


async def test_app_role_cannot_bypass_rls(superuser_engine: AsyncEngine) -> None:
    [role] = await fetch_rows(
        superuser_engine,
        "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'oas_app'",
    )
    assert role == {"rolsuper": False, "rolbypassrls": False}
    owned = await fetch_rows(
        superuser_engine,
        "SELECT tablename FROM pg_tables " "WHERE schemaname = ANY(:s) AND tableowner = 'oas_app'",
        s=list(SCHEMAS),
    )
    assert owned == [], "the app role must not own tables (owners bypass non-forced RLS)"


# --- data isolation at the database level ------------------------------------------------


async def test_reads_see_only_the_current_tenant(
    seeded: Seeded, app_conn: AsyncConnection, superuser_engine: AsyncEngine
) -> None:
    tables = await tenant_tables(superuser_engine)
    for table, col in tables.items():
        for me, other in ((seeded.a, seeded.b), (seeded.b, seeded.a)):
            await as_tenant(app_conn, me.id)
            seen = {
                r[0] for r in await app_conn.execute(text(f"SELECT DISTINCT {col} FROM {table}"))
            }
            assert seen == {me.id}, f"{table}: saw tenants {seen}, expected only {me.id}"
            leaked = await app_conn.execute(
                text(f"SELECT count(*) FROM {table} WHERE {col} = :o"), {"o": other.id}
            )
            assert leaked.scalar_one() == 0, f"{table}: read another tenant's rows"


async def test_no_tenant_context_sees_nothing(
    seeded: Seeded, app_conn: AsyncConnection, superuser_engine: AsyncEngine
) -> None:
    for table in await tenant_tables(superuser_engine):
        await as_tenant(app_conn, None)
        count = await app_conn.execute(text(f"SELECT count(*) FROM {table}"))
        assert count.scalar_one() == 0, f"{table}: visible without a tenant"
    # A malformed setting is an error, never a wildcard.
    await app_conn.rollback()
    await app_conn.execute(text("SELECT set_config('app.tenant_id', 'not-a-uuid', true)"))
    with pytest.raises(DBAPIError):
        await app_conn.execute(text("SELECT count(*) FROM identity.users"))


async def test_updates_and_deletes_cannot_touch_other_tenant(
    seeded: Seeded, app_conn: AsyncConnection, superuser_engine: AsyncEngine
) -> None:
    a, b = seeded.a, seeded.b
    for table, col in (await tenant_tables(superuser_engine)).items():
        await as_tenant(app_conn, a.id)
        if await has_privilege(app_conn, table, "UPDATE"):
            result = await app_conn.execute(
                text(f"UPDATE {table} SET {col} = {col} WHERE {col} = :b"), {"b": b.id}
            )
            assert result.rowcount == 0, f"{table}: updated another tenant's rows"
        if await has_privilege(app_conn, table, "DELETE"):
            result = await app_conn.execute(
                text(f"DELETE FROM {table} WHERE {col} = :b"), {"b": b.id}
            )
            assert result.rowcount == 0, f"{table}: deleted another tenant's rows"


async def test_rows_cannot_be_moved_or_written_into_other_tenant(
    seeded: Seeded, app_conn: AsyncConnection, superuser_engine: AsyncEngine
) -> None:
    a, b = seeded.a, seeded.b
    for table, col in (await tenant_tables(superuser_engine)).items():
        await as_tenant(app_conn, a.id)
        if not await has_privilege(app_conn, table, "UPDATE"):
            continue
        with pytest.raises(DBAPIError) as exc_info:
            await app_conn.execute(
                text(f"UPDATE {table} SET {col} = :b WHERE {col} = :a"),
                {"a": a.id, "b": b.id},
            )
        assert sqlstate(exc_info.value) == INSUFFICIENT_PRIVILEGE, table

    await as_tenant(app_conn, a.id)
    with pytest.raises(DBAPIError) as exc_info:
        await app_conn.execute(
            text(
                "INSERT INTO identity.users (id, tenant_id, email, full_name) "
                "VALUES (gen_random_uuid(), :b, 'x@evil.test', 'X')"
            ),
            {"b": b.id},
        )
    assert sqlstate(exc_info.value) == INSUFFICIENT_PRIVILEGE

    # Append-only tables refuse UPDATE/DELETE outright, for every tenant.
    await as_tenant(app_conn, a.id)
    append_only = [f"{s}.{t}" for s in SCHEMAS for t in ("audit_log", "outbox")]
    for table in [*append_only, "content.paper_sets", "content.paper_set_items"]:
        assert not await has_privilege(app_conn, table, "UPDATE"), table
        assert not await has_privilege(app_conn, table, "DELETE"), table


# --- isolation through the API -----------------------------------------------------------


async def test_api_never_returns_other_tenant_data(
    seeded: Seeded, client: httpx.AsyncClient, make_client
) -> None:
    a, b = seeded.a, seeded.b
    token_a = await login_admin(client, a)

    r = await client.get(f"{API}/users/{b.admin_id}", headers=bearer(token_a))
    assert r.status_code == 404

    r = await client.put(
        f"{API}/users/{b.admin_id}/roles", headers=bearer(token_a), json={"roles": ["candidate"]}
    )
    assert r.status_code == 404

    r = await client.get(f"{API}/users", headers=bearer(token_a), params={"limit": 200})
    emails = {u["email"] for u in r.json()["items"]}
    assert emails == {a.admin_email, f"cand@{a.slug}.test"}

    r = await client.get(f"{API}/tenant", headers=bearer(token_a))
    assert r.json()["id"] == str(a.id)

    # content: B's questions and papers are invisible to A.
    token_b = await login_admin(make_client(), b)
    b_papers = (await client.get(f"{CONTENT}/papers", headers=bearer(token_b))).json()
    b_paper = b_papers[0]["id"]
    b_question = (await client.get(f"{CONTENT}/questions", headers=bearer(token_b))).json()[
        "items"
    ][0]["id"]
    for path in (f"{CONTENT}/papers/{b_paper}", f"{CONTENT}/questions/{b_question}"):
        assert (await client.get(path, headers=bearer(token_a))).status_code == 404
    r = await client.put(f"{CONTENT}/questions/{b_question}", headers=bearer(token_a), json={})
    assert r.status_code in (404, 422)
    a_papers = (await client.get(f"{CONTENT}/papers", headers=bearer(token_a))).json()
    assert b_paper not in {p["id"] for p in a_papers}
    # results
    r = await client.get("/api/results/v1/results", headers=bearer(token_a))
    assert {row["user_id"] for row in r.json()["items"]} == {str(a.admin_id)}


async def test_same_email_in_two_tenants_is_two_accounts(
    seeded: Seeded, client: httpx.AsyncClient, make_client
) -> None:
    a, b = seeded.a, seeded.b
    shared_email = "shared.person@example.test"
    for tenant, password in ((a, "password-for-tenant-a"), (b, "password-for-tenant-b")):
        token = await login_admin(make_client(), tenant)
        r = await client.post(
            f"{API}/users",
            headers=bearer(token),
            json={
                "email": shared_email,
                "full_name": "Shared",
                "password": password,
                "roles": ["candidate"],
            },
        )
        assert r.status_code == 201, r.text

    # Tenant A's password never opens tenant B's account.
    r = await client.post(
        f"{API}/auth/login",
        json={"tenant": b.slug, "login": shared_email, "password": "password-for-tenant-a"},
    )
    assert r.status_code == 401
    token = await login(client, b.slug, shared_email, "password-for-tenant-b")
    me = (await client.get(f"{API}/me", headers=bearer(token))).json()
    assert me["tenant"]["id"] == str(b.id)
