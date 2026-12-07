import httpx
import pytest
import structlog
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.modules.identity.api import AUTH_PATH
from oas_common.auth import JWKSKeySource, TokenVerifier
from tests.helpers import API, TenantFactory, csrf_headers, login_admin


async def test_login_issues_access_token_and_secure_cookies(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, app: FastAPI
) -> None:
    t = await tenant_factory()
    r = await client.post(
        f"{API}/auth/login",
        json={
            "tenant": t.slug.upper(),
            "login": t.admin_email.upper(),
            "password": t.admin_password,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 900

    principal = await app.state.token_verifier.verify(body["access_token"])
    assert principal.tenant_id == t.id
    assert principal.user_id == t.admin_id
    assert principal.roles == frozenset({"admin"})

    cookies = {c.split("=", 1)[0]: c.lower() for c in r.headers.get_list("set-cookie")}
    assert f"path={AUTH_PATH.lower()}" in cookies["oas_refresh"]
    for name in ("oas_refresh", "oas_csrf"):
        assert "secure" in cookies[name] and "samesite=strict" in cookies[name]
    assert "httponly" in cookies["oas_refresh"]
    assert "httponly" not in cookies["oas_csrf"]


@pytest.mark.parametrize("case", ["wrong_password", "unknown_email", "unknown_tenant"])
async def test_login_failures_are_indistinguishable(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, case: str
) -> None:
    t = await tenant_factory()
    payload = {"tenant": t.slug, "login": t.admin_email, "password": t.admin_password}
    if case == "wrong_password":
        payload["password"] = "not-the-password"
    elif case == "unknown_email":
        payload["login"] = "nobody@nowhere.test"
    else:
        payload["tenant"] = "no-such-tenant"
    r = await client.post(f"{API}/auth/login", json=payload)
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid organisation, login or password"
    assert "set-cookie" not in r.headers


async def test_disabled_user_cannot_log_in_or_refresh(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, superuser_engine: AsyncEngine
) -> None:
    t = await tenant_factory()
    await login_admin(client, t)
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text("UPDATE identity.users SET status = 'disabled' WHERE id = :id"), {"id": t.admin_id}
        )
    r = await client.post(f"{API}/auth/refresh", headers=csrf_headers(client))
    assert r.status_code == 401
    r = await client.post(
        f"{API}/auth/login",
        json={"tenant": t.slug, "login": t.admin_email, "password": t.admin_password},
    )
    assert r.status_code == 401


async def test_refresh_requires_csrf_header(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    await login_admin(client, await tenant_factory())
    assert (await client.post(f"{API}/auth/refresh")).status_code == 403
    r = await client.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": "forged"})
    assert r.status_code == 403
    r = await client.post(f"{API}/auth/refresh", headers=csrf_headers(client))
    assert r.status_code == 200


async def test_refresh_rotates_and_reuse_revokes_the_family(
    client: httpx.AsyncClient, make_client, tenant_factory: TenantFactory
) -> None:
    await login_admin(client, await tenant_factory())
    stolen = client.cookies.get("oas_refresh")
    stolen_csrf = client.cookies.get("oas_csrf")

    r = await client.post(f"{API}/auth/refresh", headers=csrf_headers(client))
    assert r.status_code == 200
    assert client.cookies.get("oas_refresh") != stolen

    # An attacker replays the old token: rejected, and the whole session family dies.
    attacker: httpx.AsyncClient = make_client()
    attacker.cookies.set("oas_refresh", stolen or "", domain="api.oas.test", path=AUTH_PATH)
    attacker.cookies.set("oas_csrf", stolen_csrf or "", domain="api.oas.test", path="/")
    r = await attacker.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": stolen_csrf or ""})
    assert r.status_code == 401

    r = await client.post(f"{API}/auth/refresh", headers=csrf_headers(client))
    assert r.status_code == 401, "legitimate holder must also be signed out after reuse"


async def test_logout_revokes_refresh_token(
    client: httpx.AsyncClient, make_client, tenant_factory: TenantFactory
) -> None:
    await login_admin(client, await tenant_factory())
    refresh_cookie = client.cookies.get("oas_refresh")
    csrf = client.cookies.get("oas_csrf") or ""
    r = await client.post(f"{API}/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 204

    replay: httpx.AsyncClient = make_client()
    replay.cookies.set("oas_refresh", refresh_cookie or "", domain="api.oas.test", path=AUTH_PATH)
    replay.cookies.set("oas_csrf", csrf, domain="api.oas.test", path="/")
    r = await replay.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 401


async def test_refresh_with_garbage_cookie_is_401(client: httpx.AsyncClient) -> None:
    client.cookies.set("oas_csrf", "c" * 43, domain="api.oas.test", path="/")
    client.cookies.set("oas_refresh", "not-a-token", domain="api.oas.test", path=AUTH_PATH)
    r = await client.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": "c" * 43})
    assert r.status_code == 401


async def test_login_is_rate_limited_per_ip_and_account(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    payload = {"tenant": t.slug, "login": t.admin_email, "password": "wrong-password"}
    statuses = [
        (await client.post(f"{API}/auth/login", json=payload)).status_code for _ in range(11)
    ]
    assert statuses[:10] == [401] * 10
    assert statuses[10] == 429
    r = await client.post(f"{API}/auth/login", json=payload)
    assert int(r.headers["retry-after"]) >= 1


@pytest.mark.parametrize(
    "header",
    [None, "Bearer not-a-jwt", "Basic dXNlcjpwYXNz"],
)
async def test_protected_endpoints_require_valid_bearer(
    client: httpx.AsyncClient, header: str | None
) -> None:
    headers = {"Authorization": header} if header else {}
    r = await client.get(f"{API}/me", headers=headers)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"
    assert r.headers["content-type"] == "application/problem+json"


async def test_jwks_lets_other_services_verify_tokens(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, app: FastAPI
) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)

    r = await client.get("/.well-known/jwks.json")
    assert r.status_code == 200
    [jwk] = r.json()["keys"]
    assert jwk["kty"] == "RSA" and jwk["alg"] == "RS256" and "d" not in jwk

    # This is how exam-api (phase 2) will verify: JWKS over HTTP, no shared secret.
    settings = app.state.settings
    verifier = TokenVerifier(
        JWKSKeySource(f"{client.base_url}/.well-known/jwks.json", client),
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
    )
    principal = await verifier.verify(token)
    assert principal.user_id == t.admin_id


async def test_login_logs_no_credentials_or_pii(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    with structlog.testing.capture_logs() as logs:
        await login_admin(client, t)
        await client.post(
            f"{API}/auth/login",
            json={"tenant": t.slug, "login": t.admin_email, "password": "wrong-password"},
        )
    assert any(e["event"] == "request" for e in logs), "expected access-log events"
    dumped = repr(logs)
    assert t.admin_email not in dumped
    assert t.admin_password not in dumped
    assert "wrong-password" not in dumped
