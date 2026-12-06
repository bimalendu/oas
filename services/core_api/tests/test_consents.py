import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.helpers import API, TenantFactory, bearer, fetch_rows, login_admin


async def test_grant_is_idempotent_and_versioned(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    token = await login_admin(client, await tenant_factory())
    h = bearer(token)
    grant = {"purpose": "results_email", "version": "2026-01"}

    first = (await client.post(f"{API}/me/consents", headers=h, json=grant)).json()
    again = (await client.post(f"{API}/me/consents", headers=h, json=grant)).json()
    assert again["id"] == first["id"]
    assert first["revoked_at"] is None

    newer = (
        await client.post(f"{API}/me/consents", headers=h, json=grant | {"version": "2026-07"})
    ).json()
    assert newer["id"] != first["id"]

    history = (await client.get(f"{API}/me/consents", headers=h)).json()
    by_version = {c["version"]: c for c in history}
    assert by_version["2026-01"]["revoked_at"] is not None
    assert by_version["2026-07"]["revoked_at"] is None


async def test_withdraw_is_as_easy_as_grant_and_emits_event(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, superuser_engine: AsyncEngine
) -> None:
    t = await tenant_factory()
    h = bearer(await login_admin(client, t))
    await client.post(
        f"{API}/me/consents", headers=h, json={"purpose": "results_storage", "version": "v1"}
    )

    r = await client.post(f"{API}/me/consents/results_storage/withdraw", headers=h)
    assert r.status_code == 200
    assert r.json()["revoked_at"] is not None

    r = await client.post(f"{API}/me/consents/results_storage/withdraw", headers=h)
    assert r.status_code == 404

    events = await fetch_rows(
        superuser_engine,
        "SELECT event_type, payload FROM identity.outbox "
        "WHERE tenant_id = :t AND event_type LIKE 'consent.%' ORDER BY created_at",
        t=t.id,
    )
    assert [e["event_type"] for e in events] == ["consent.granted", "consent.withdrawn"]
    assert events[1]["payload"] == {
        "user_id": str(t.admin_id),
        "purpose": "results_storage",
        "version": "v1",
    }


async def test_proctoring_purposes_exist_and_unknown_rejected(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    h = bearer(await login_admin(client, await tenant_factory()))
    for purpose in ("proctoring_camera", "proctoring_microphone"):
        r = await client.post(
            f"{API}/me/consents", headers=h, json={"purpose": purpose, "version": "v1"}
        )
        assert r.status_code == 200
    r = await client.post(
        f"{API}/me/consents", headers=h, json={"purpose": "marketing", "version": "v1"}
    )
    assert r.status_code == 422
    r = await client.post(f"{API}/me/consents/marketing/withdraw", headers=h)
    assert r.status_code == 422
