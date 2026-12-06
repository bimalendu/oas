"""Test helpers shared across test modules."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import asyncpg
import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testcontainers.community.postgres import PostgresContainer

BASE_URL = "https://api.oas.test"
API = "/api/identity/v1"
OWNER_ROLE, OWNER_PASSWORD = "oas_owner", "owner-test-pw"
APP_ROLE, APP_PASSWORD = "oas_app", "app-test-pw"


@dataclass(frozen=True)
class TenantInfo:
    id: UUID
    slug: str
    admin_id: UUID
    admin_email: str
    admin_password: str


TenantFactory = Callable[..., Awaitable[TenantInfo]]


async def login(client: httpx.AsyncClient, tenant: str, email: str, password: str) -> str:
    r = await client.post(
        f"{API}/auth/login", json={"tenant": tenant, "email": email, "password": password}
    )
    assert r.status_code == 200, r.text
    token: str = r.json()["access_token"]
    return token


async def login_admin(client: httpx.AsyncClient, tenant: TenantInfo) -> str:
    return await login(client, tenant.slug, tenant.admin_email, tenant.admin_password)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def csrf_headers(client: httpx.AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("oas_csrf") or ""}


async def fetch_rows(engine: AsyncEngine, sql: str, **params: Any) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        result = await conn.execute(text(sql), params)
        return [dict(r) for r in result.mappings()]


@dataclass(frozen=True)
class Database:
    owner_url: str
    app_url: str
    superuser_dsn: str


def _dsn(pg: PostgresContainer, user: str, password: str, db: str) -> str:
    host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


async def bootstrap_database(pg: PostgresContainer, name: str) -> Database:
    """Mirror deploy/compose/postgres-init: an owner role for migrations and a
    NOBYPASSRLS application role, then an empty database owned by the owner."""
    superuser = _dsn(pg, "postgres", "postgres", "postgres")
    conn = await asyncpg.connect(superuser)
    try:
        for role, pw, extra in (
            (OWNER_ROLE, OWNER_PASSWORD, ""),
            (APP_ROLE, APP_PASSWORD, " NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE"),
        ):
            exists = await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role)
            if not exists:
                await conn.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{pw}'{extra}")
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{name}" OWNER {OWNER_ROLE}')
        await conn.execute(f'GRANT CONNECT ON DATABASE "{name}" TO {APP_ROLE}')
    finally:
        await conn.close()
    owner = _dsn(pg, OWNER_ROLE, OWNER_PASSWORD, name)
    app = _dsn(pg, APP_ROLE, APP_PASSWORD, name)
    return Database(
        owner_url=owner.replace("postgresql://", "postgresql+asyncpg://"),
        app_url=app.replace("postgresql://", "postgresql+asyncpg://"),
        superuser_dsn=_dsn(pg, "postgres", "postgres", name),
    )
