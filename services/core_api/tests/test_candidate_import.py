import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from app.modules.identity.services import generate_password
from tests.helpers import API, TenantFactory, bearer, fetch_rows, login, login_admin


def roster(*rolls: str) -> dict[str, object]:
    return {"candidates": [{"roll_number": r, "full_name": f"Candidate {r}"} for r in rolls]}


async def test_import_creates_candidates_who_sign_in_with_roll_numbers(
    client: httpx.AsyncClient, make_client, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)
    body = roster("ba-2026/001", "BA-2026/002")
    body["candidates"][1]["email"] = "Second@Example.test"  # type: ignore[index]
    r = await client.post(f"{API}/users/import", headers=bearer(token), json=body)
    assert r.status_code == 201, r.text
    created = r.json()["created"]
    assert [c["roll_number"] for c in created] == ["BA-2026/001", "BA-2026/002"]
    assert all(len(c["password"]) == 14 for c in created)

    candidate = make_client()
    # Roll numbers are case-insensitive at sign-in.
    cand_token = await login(candidate, t.slug, "ba-2026/001", created[0]["password"])
    me = (await candidate.get(f"{API}/me", headers=bearer(cand_token))).json()
    assert me["roles"] == ["candidate"]
    assert me["roll_number"] == "BA-2026/001"
    assert me["email"] is None
    # The optional email works as a login too.
    await login(make_client(), t.slug, "second@example.test", created[1]["password"])

    # Passwords are only shown once: listing users never returns them.
    r = await client.get(f"{API}/users", headers=bearer(token), params={"role": "candidate"})
    assert {u["roll_number"] for u in r.json()["items"]} == {"BA-2026/001", "BA-2026/002"}
    assert "password" not in r.text


async def test_import_is_all_or_nothing(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)
    r = await client.post(f"{API}/users/import", headers=bearer(token), json=roster("R1"))
    assert r.status_code == 201
    r = await client.post(f"{API}/users/import", headers=bearer(token), json=roster("R2", "r1"))
    assert r.status_code == 409
    assert "R1" in r.json()["detail"]
    r = await client.get(f"{API}/users", headers=bearer(token), params={"role": "candidate"})
    assert [u["roll_number"] for u in r.json()["items"]] == ["R1"]


async def test_import_validation(client: httpx.AsyncClient, tenant_factory: TenantFactory) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)
    bodies: list[dict[str, object]] = [
        roster("R1", "r1"),  # duplicate within the file
        roster("bad roll"),
        {"candidates": []},
    ]
    for body in bodies:
        r = await client.post(f"{API}/users/import", headers=bearer(token), json=body)
        assert r.status_code == 422, body
        assert "bad roll" not in r.text  # submitted values are never echoed


async def test_only_admins_import(
    client: httpx.AsyncClient, make_client, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)
    created = (
        await client.post(f"{API}/users/import", headers=bearer(token), json=roster("C1"))
    ).json()["created"]
    cand = make_client()
    cand_token = await login(cand, t.slug, "C1", created[0]["password"])
    r = await cand.post(f"{API}/users/import", headers=bearer(cand_token), json=roster("C2"))
    assert r.status_code == 403


async def test_import_is_audited_without_pii(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, superuser_engine: AsyncEngine
) -> None:
    t = await tenant_factory()
    token = await login_admin(client, t)
    await client.post(f"{API}/users/import", headers=bearer(token), json=roster("P1", "P2"))
    rows = await fetch_rows(
        superuser_engine,
        "SELECT details FROM identity.audit_log WHERE tenant_id = :t "
        "AND action = 'user.candidates_imported'",
        t=t.id,
    )
    assert rows == [{"details": {"count": 2}}]


def test_generated_passwords_are_unambiguous() -> None:
    for _ in range(200):
        p = generate_password()
        assert len(p) == 14 and p.count("-") == 2
        assert not set(p) & set("0O1lI")
