"""Test helpers shared across test modules."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

import httpx

# Re-exported for the test modules.
from oas_common.testing import Database as Database
from oas_common.testing import bootstrap_database as bootstrap_database
from oas_common.testing import fetch_rows as fetch_rows
from oas_common.testing import seaweedfs_container as seaweedfs_container

__all__ = ["Database", "bootstrap_database", "fetch_rows", "seaweedfs_container"]

BASE_URL = "https://api.oas.test"
API = "/api/identity/v1"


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
        f"{API}/auth/login", json={"tenant": tenant, "login": email, "password": password}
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
