import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.helpers import (
    API,
    TenantFactory,
    bearer,
    csrf_headers,
    fetch_rows,
    login,
    login_admin,
)


def new_user(
    email: str = "Author.One@Example.TEST", roles: list[str] | None = None
) -> dict[str, object]:
    return {
        "email": email,
        "full_name": "  Author One ",
        "password": "correct-horse-battery",
        "roles": roles or ["author"],
    }


async def test_admin_creates_user_who_can_sign_in(
    client: httpx.AsyncClient, make_client, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)
    r = await client.post(
        f"{API}/users", headers=bearer(token), json=new_user(roles=["reviewer", "author"])
    )
    assert r.status_code == 201, r.text
    user = r.json()
    assert user["email"] == "author.one@example.test"
    assert user["full_name"] == "Author One"
    assert user["roles"] == ["author", "reviewer"]
    assert "password" not in user and "password_hash" not in user

    author = make_client()
    author_token = await login(author, t.slug, "AUTHOR.one@example.test", "correct-horse-battery")
    me = (await author.get(f"{API}/me", headers=bearer(author_token))).json()
    assert me["id"] == user["id"]
    assert me["tenant"]["slug"] == t.slug
    assert me["roles"] == ["author", "reviewer"]


async def test_duplicate_email_is_conflict(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)
    assert (
        await client.post(f"{API}/users", headers=bearer(token), json=new_user())
    ).status_code == 201
    r = await client.post(
        f"{API}/users", headers=bearer(token), json=new_user(email="AUTHOR.ONE@example.test")
    )
    assert r.status_code == 409


async def test_only_admins_manage_users(
    client: httpx.AsyncClient, make_client, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    admin_token = await login_admin(client, t)
    created = (
        await client.post(f"{API}/users", headers=bearer(admin_token), json=new_user())
    ).json()

    author = make_client()
    token = await login(author, t.slug, created["email"], "correct-horse-battery")
    assert (await author.get(f"{API}/users", headers=bearer(token))).status_code == 403
    r = await author.post(f"{API}/users", headers=bearer(token), json=new_user("x@y.test"))
    assert r.status_code == 403
    r = await author.put(
        f"{API}/users/{created['id']}/roles", headers=bearer(token), json={"roles": ["admin"]}
    )
    assert r.status_code == 403

    # Non-admins can read themselves but nobody else, and can't tell whether an id exists.
    assert (
        await author.get(f"{API}/users/{created['id']}", headers=bearer(token))
    ).status_code == 200
    assert (await author.get(f"{API}/users/{t.admin_id}", headers=bearer(token))).status_code == 404


async def test_role_changes_apply_on_next_refresh_and_are_audited(
    client: httpx.AsyncClient,
    make_client,
    tenant_factory: TenantFactory,
    superuser_engine: AsyncEngine,
) -> None:
    t = await tenant_factory()
    admin_token = await login_admin(client, t)
    created = (
        await client.post(f"{API}/users", headers=bearer(admin_token), json=new_user())
    ).json()
    user_client = make_client()
    await login(user_client, t.slug, created["email"], "correct-horse-battery")

    r = await client.put(
        f"{API}/users/{created['id']}/roles",
        headers=bearer(admin_token),
        json={"roles": ["reviewer", "reviewer"]},
    )
    assert r.status_code == 200
    assert r.json()["roles"] == ["reviewer"]

    r = await user_client.post(f"{API}/auth/refresh", headers=csrf_headers(user_client))
    me = (await user_client.get(f"{API}/me", headers=bearer(r.json()["access_token"]))).json()
    assert me["roles"] == ["reviewer"]

    audit = await fetch_rows(
        superuser_engine,
        "SELECT action, actor_user_id, details FROM identity.audit_log "
        "WHERE tenant_id = :t AND target_id = :u AND action LIKE 'user.%' ORDER BY occurred_at",
        t=t.id,
        u=created["id"],
    )
    actions = [a["action"] for a in audit]
    assert actions == ["user.created", "user.roles_changed"]
    assert audit[1]["details"] == {"from": ["author"], "to": ["reviewer"]}
    assert audit[1]["actor_user_id"] == t.admin_id
    # The audit log holds ids and codes, never PII.
    assert "example.test" not in repr(audit)

    events = await fetch_rows(
        superuser_engine,
        "SELECT event_type, payload FROM identity.outbox WHERE tenant_id = :t ORDER BY created_at",
        t=t.id,
    )
    assert [e["event_type"] for e in events] == [
        "tenant.created",
        "user.created",
        "user.created",
        "user.roles_changed",
    ]
    assert "example.test" not in repr(events)


async def test_admin_cannot_remove_own_admin_role(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)
    r = await client.put(
        f"{API}/users/{t.admin_id}/roles", headers=bearer(token), json={"roles": ["author"]}
    )
    assert r.status_code == 409


async def test_list_users_paginates(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)
    for i in range(3):
        await client.post(f"{API}/users", headers=bearer(token), json=new_user(f"u{i}@x.test"))
    page1 = (await client.get(f"{API}/users?limit=2", headers=bearer(token))).json()
    page2 = (await client.get(f"{API}/users?limit=2&offset=2", headers=bearer(token))).json()
    ids = [u["id"] for u in page1["items"] + page2["items"]]
    assert len(ids) == 4 and len(set(ids)) == 4
    assert (await client.get(f"{API}/users?limit=501", headers=bearer(token))).status_code == 422


async def test_validation_errors_do_not_echo_passwords(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)
    body = new_user() | {"password": "short-pw", "roles": ["superuser"]}
    r = await client.post(f"{API}/users", headers=bearer(token), json=body)
    assert r.status_code == 422
    assert "short-pw" not in r.text
    assert {tuple(e["loc"]) for e in r.json()["errors"]} >= {("body", "password")}


async def test_roles_catalogue(client: httpx.AsyncClient, tenant_factory: TenantFactory) -> None:
    token = await login_admin(client, await tenant_factory())
    r = await client.get(f"{API}/roles", headers=bearer(token))
    assert [role["code"] for role in r.json()] == ["admin", "author", "candidate", "reviewer"]
