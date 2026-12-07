"""The internal outbox routes the worker relay drives: cross-tenant reads happen only through
the SECURITY DEFINER functions, and only with the internal token."""

import httpx
from pydantic import SecretStr

from oas_common.internal import internal_headers
from tests.helpers import TenantFactory

INTERNAL = "/internal/v1/outbox"


async def test_pending_events_span_tenants_and_ack_marks_them(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, internal_token: SecretStr
) -> None:
    a, b = await tenant_factory(), await tenant_factory()
    headers = internal_headers(internal_token)
    r = await client.post(f"{INTERNAL}/identity/pending", headers=headers, params={"limit": 500})
    assert r.status_code == 200, r.text
    events = r.json()
    tenants = {e["tenant_id"] for e in events}
    assert {str(a.id), str(b.id)} <= tenants
    assert all("@" not in str(e["payload"]) for e in events)  # no email addresses

    ids = [e["id"] for e in events]
    r = await client.post(f"{INTERNAL}/identity/ack", headers=headers, json={"ids": ids})
    assert r.status_code == 200
    assert r.json()["published"] == len(ids)
    # Acknowledging twice is harmless.
    r = await client.post(f"{INTERNAL}/identity/ack", headers=headers, json={"ids": ids})
    assert r.json()["published"] == 0
    r = await client.post(f"{INTERNAL}/identity/pending", headers=headers)
    assert not {e["id"] for e in r.json()} & set(ids)


async def test_outbox_routes_need_the_internal_token(client: httpx.AsyncClient) -> None:
    r = await client.post(f"{INTERNAL}/identity/pending")
    assert r.status_code == 403
    r = await client.post(f"{INTERNAL}/identity/pending", headers=internal_headers("wrong"))
    assert r.status_code == 403


async def test_unknown_outbox_is_404(client: httpx.AsyncClient, internal_token: SecretStr) -> None:
    r = await client.post(
        f"{INTERNAL}/pg_catalog/pending", headers=internal_headers(internal_token)
    )
    assert r.status_code == 404
